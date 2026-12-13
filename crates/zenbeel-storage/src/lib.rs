// SPDX-License-Identifier: MIT OR Apache-2.0
use anyhow::{Context, Result, bail, ensure};
use chacha20poly1305::{
    XChaCha20Poly1305, XNonce,
    aead::{Aead, KeyInit, Payload},
};
use rand::{RngCore, rngs::OsRng};
use std::{
    fs,
    io::Write,
    path::{Path, PathBuf},
};
use uuid::Uuid;
use zeroize::Zeroizing;

const MAGIC: &[u8; 8] = b"ZENBEEL1";
const HEADER: usize = 8 + 24 + 24 + 48;

pub struct Vault {
    blobs: PathBuf,
    master: Zeroizing<Vec<u8>>,
}

impl Vault {
    #[tracing::instrument(skip_all, name = "storage.open")]
    pub fn open(root: &Path) -> Result<Self> {
        fs::create_dir_all(root)?;
        ensure!(
            !fs::symlink_metadata(root)?.file_type().is_symlink(),
            "Data directory must not be a symlink"
        );
        let blobs = root.join("blobs");
        fs::create_dir_all(&blobs)?;
        ensure!(
            !fs::symlink_metadata(&blobs)?.file_type().is_symlink(),
            "Blob directory must not be a symlink"
        );
        let key_path = root.join("master.key");
        if !key_path.exists() {
            ensure!(
                fs::read_dir(&blobs)?.next().is_none(),
                "Master key is missing for an existing vault; restore the original key from backup"
            );
            let mut key = Zeroizing::new(vec![0u8; 32]);
            OsRng.fill_bytes(&mut key);
            let mut file = tempfile::NamedTempFile::new_in(root)?;
            file.write_all(&key)?;
            file.as_file().sync_all()?;
            if let Err(error) = file.persist_noclobber(&key_path)
                && error.error.kind() != std::io::ErrorKind::AlreadyExists
            {
                return Err(error.error.into());
            }
        }
        let metadata = fs::symlink_metadata(&key_path)?;
        ensure!(
            metadata.is_file() && !metadata.file_type().is_symlink(),
            "Invalid master key file"
        );
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            ensure!(
                metadata.permissions().mode() & 0o077 == 0,
                "Master key permissions must be 0600"
            );
        }
        let master = Zeroizing::new(fs::read(&key_path)?);
        ensure!(
            master.len() == 32,
            "Master key must contain exactly 32 bytes"
        );
        Ok(Self { blobs, master })
    }

    #[tracing::instrument(skip_all, name = "storage.encrypt", fields(item.id = %id, byte_size = bytes.len()))]
    pub fn write(&self, id: Uuid, bytes: &[u8]) -> Result<String> {
        let mut key = Zeroizing::new(vec![0u8; 32]);
        let mut data_nonce = [0u8; 24];
        let mut wrap_nonce = [0u8; 24];
        OsRng.fill_bytes(&mut key);
        OsRng.fill_bytes(&mut data_nonce);
        OsRng.fill_bytes(&mut wrap_nonce);
        let wrapped = XChaCha20Poly1305::new_from_slice(&self.master)
            .map_err(|_| anyhow::anyhow!("Invalid master key"))?
            .encrypt(
                XNonce::from_slice(&wrap_nonce),
                Payload {
                    msg: &key,
                    aad: id.as_bytes(),
                },
            )
            .map_err(|_| anyhow::anyhow!("Key wrapping failed"))?;
        let encrypted = XChaCha20Poly1305::new_from_slice(&key)
            .map_err(|_| anyhow::anyhow!("Invalid data key"))?
            .encrypt(
                XNonce::from_slice(&data_nonce),
                Payload {
                    msg: bytes,
                    aad: id.as_bytes(),
                },
            )
            .map_err(|_| anyhow::anyhow!("Encryption failed"))?;
        let mut file = tempfile::NamedTempFile::new_in(&self.blobs)?;
        for chunk in [
            MAGIC.as_slice(),
            &data_nonce,
            &wrap_nonce,
            &wrapped,
            &encrypted,
        ] {
            file.write_all(chunk)?;
        }
        file.as_file().sync_all()?;
        file.persist_noclobber(self.path(id))
            .context("Blob already exists or cannot be stored")?;
        #[cfg(unix)]
        fs::File::open(&self.blobs)?.sync_all()?;
        Ok(blake3::hash(bytes).to_hex().to_string())
    }

    /// Reuse a durable blob left by an interrupted database commit, but never replace it.
    #[tracing::instrument(skip_all, name = "storage.ensure", fields(item.id = %id, byte_size = bytes.len()))]
    pub fn write_or_verify(&self, id: Uuid, bytes: &[u8]) -> Result<String> {
        let hash = blake3::hash(bytes).to_hex().to_string();
        if !self.path(id).try_exists()? {
            match self.write(id, bytes) {
                Ok(hash) => return Ok(hash),
                Err(error) => {
                    // A concurrent writer may have atomically published the same blob.
                    if !self.path(id).try_exists()? {
                        return Err(error);
                    }
                }
            }
        }
        self.read(id, &hash)?;
        // A previous writer may have stopped after publish but before syncing
        // the directory. Verification alone does not establish durability.
        fs::File::open(self.path(id))?.sync_all()?;
        #[cfg(unix)]
        fs::File::open(&self.blobs)?.sync_all()?;
        Ok(hash)
    }

    #[tracing::instrument(skip_all, name = "storage.decrypt", fields(item.id = %id))]
    pub fn read(&self, id: Uuid, hash: &str) -> Result<Vec<u8>> {
        let file = fs::read(self.path(id)).context("Encrypted file is unavailable")?;
        ensure!(
            file.len() >= HEADER + 16 && &file[..8] == MAGIC,
            "Invalid encrypted file header"
        );
        let key = Zeroizing::new(
            XChaCha20Poly1305::new_from_slice(&self.master)
                .map_err(|_| anyhow::anyhow!("Invalid master key"))?
                .decrypt(
                    XNonce::from_slice(&file[32..56]),
                    Payload {
                        msg: &file[56..HEADER],
                        aad: id.as_bytes(),
                    },
                )
                .map_err(|_| anyhow::anyhow!("Wrapped key authentication failed"))?,
        );
        let bytes = XChaCha20Poly1305::new_from_slice(&key)
            .map_err(|_| anyhow::anyhow!("Invalid data key"))?
            .decrypt(
                XNonce::from_slice(&file[8..32]),
                Payload {
                    msg: &file[HEADER..],
                    aad: id.as_bytes(),
                },
            )
            .map_err(|_| anyhow::anyhow!("File authentication failed"))?;
        ensure!(
            blake3::hash(&bytes).to_hex().as_str() == hash,
            "File checksum mismatch"
        );
        Ok(bytes)
    }

    #[tracing::instrument(skip_all, name = "storage.rollback", fields(item.id = %id))]
    pub fn remove(&self, id: Uuid) -> Result<()> {
        match fs::remove_file(self.path(id)) {
            Ok(()) => Ok(()),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
            Err(_) => bail!("Failed to clean up an uncommitted blob"),
        }
    }

    fn path(&self, id: Uuid) -> PathBuf {
        self.blobs.join(format!("{id}.enc"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn interrupted_upload_reuses_verified_ciphertext_without_overwriting_it() {
        let dir = tempfile::tempdir().unwrap();
        let id = Uuid::new_v4();
        let vault = Vault::open(dir.path()).unwrap();
        let hash = vault.write_or_verify(id, b"pending document").unwrap();
        let path = dir.path().join("blobs").join(format!("{id}.enc"));
        let original = fs::read(&path).unwrap();
        drop(vault);
        let reopened = Vault::open(dir.path()).unwrap();
        assert_eq!(
            reopened.write_or_verify(id, b"pending document").unwrap(),
            hash
        );
        assert_eq!(fs::read(&path).unwrap(), original);
        assert!(reopened.write_or_verify(id, b"different document").is_err());
        assert_eq!(fs::read(&path).unwrap(), original);
        let mut damaged = original.clone();
        *damaged.last_mut().unwrap() ^= 1;
        fs::write(&path, &damaged).unwrap();
        assert!(reopened.write_or_verify(id, b"pending document").is_err());
        assert_eq!(fs::read(&path).unwrap(), damaged);
    }

    #[test]
    #[cfg(unix)]
    fn retry_does_not_hide_a_failed_directory_sync() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        let vault = Vault::open(dir.path()).unwrap();
        let id = Uuid::new_v4();
        let existing = Uuid::new_v4();
        vault.write(existing, b"durability matters").unwrap();
        // Write/search permission allows publishing a blob, but opening the
        // directory for the durability barrier must fail without read access.
        let blobs = dir.path().join("blobs");
        fs::set_permissions(&blobs, fs::Permissions::from_mode(0o300)).unwrap();
        let unavailable = fs::File::open(&blobs).is_err();
        let results = [id, existing].map(|id| vault.write_or_verify(id, b"durability matters"));
        fs::set_permissions(&blobs, fs::Permissions::from_mode(0o700)).unwrap();
        assert!(unavailable, "Run storage tests as an unprivileged user");
        assert!(
            results.iter().all(Result::is_err),
            "A failed durability barrier must not be reported as a saved upload"
        );
        // The encrypted blob is retained and can be recovered once sync works.
        assert!(vault.write_or_verify(id, b"durability matters").is_ok());
    }

    #[test]
    fn encrypted_bytes_round_trip_after_restart() {
        let dir = tempfile::tempdir().unwrap();
        let vault = Vault::open(dir.path()).unwrap();
        for bytes in [
            Vec::new(),
            (0..=255).collect::<Vec<u8>>(),
            b"private receipt GPS 35.6".to_vec(),
        ] {
            let id = Uuid::new_v4();
            let hash = vault.write(id, &bytes).unwrap();
            assert_eq!(hash, blake3::hash(&bytes).to_hex().as_str());
            let again = Vault::open(dir.path()).unwrap();
            assert_eq!(again.read(id, &hash).unwrap(), bytes);
            let stored = fs::read(dir.path().join("blobs").join(format!("{id}.enc"))).unwrap();
            if !bytes.is_empty() {
                assert!(!stored.windows(bytes.len()).any(|w| w == bytes));
            }
        }
    }

    #[test]
    fn each_record_has_fresh_encryption_and_cannot_be_rebound() {
        let dir = tempfile::tempdir().unwrap();
        let vault = Vault::open(dir.path()).unwrap();
        let a = Uuid::new_v4();
        let b = Uuid::new_v4();
        let hash = vault.write(a, b"same contents").unwrap();
        vault.write(b, b"same contents").unwrap();
        let path_a = dir.path().join("blobs").join(format!("{a}.enc"));
        let path_b = dir.path().join("blobs").join(format!("{b}.enc"));
        assert_ne!(fs::read(&path_a).unwrap(), fs::read(&path_b).unwrap());
        fs::copy(path_a, path_b).unwrap();
        assert!(vault.read(b, &hash).is_err());
    }

    #[test]
    fn tampering_wrong_hash_and_duplicate_writes_fail() {
        let dir = tempfile::tempdir().unwrap();
        let vault = Vault::open(dir.path()).unwrap();
        let id = Uuid::new_v4();
        let hash = vault.write(id, b"original").unwrap();
        assert!(vault.write(id, b"replacement").is_err());
        assert_eq!(vault.read(id, &hash).unwrap(), b"original");
        assert!(vault.read(id, &"0".repeat(64)).is_err());
        let path = dir.path().join("blobs").join(format!("{id}.enc"));
        let mut encrypted = fs::read(&path).unwrap();
        *encrypted.last_mut().unwrap() ^= 1;
        fs::write(&path, encrypted).unwrap();
        assert!(vault.read(id, &hash).is_err());
    }

    #[test]
    fn missing_or_invalid_master_key_never_silently_replaces_a_vault() {
        let dir = tempfile::tempdir().unwrap();
        let vault = Vault::open(dir.path()).unwrap();
        vault.write(Uuid::new_v4(), b"existing").unwrap();
        fs::remove_file(dir.path().join("master.key")).unwrap();
        assert!(Vault::open(dir.path()).is_err());
        fs::write(dir.path().join("master.key"), b"short").unwrap();
        assert!(Vault::open(dir.path()).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn master_key_is_private_to_the_service_account() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        Vault::open(dir.path()).unwrap();
        assert_eq!(
            fs::metadata(dir.path().join("master.key"))
                .unwrap()
                .permissions()
                .mode()
                & 0o777,
            0o600
        );
    }
}
