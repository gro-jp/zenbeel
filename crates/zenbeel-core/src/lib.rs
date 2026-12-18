// SPDX-License-Identifier: MIT OR Apache-2.0
use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

pub const MAX_UPLOAD_BYTES: usize = 25 * 1024 * 1024;
pub const MAX_TEXT_PREVIEW_BYTES: usize = 256 * 1024;
pub const LOCAL_ACTOR: Uuid = Uuid::from_u128(1);

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum TextPreviewError {
    TooLarge,
    Unsupported,
}

/// Borrow the exact original text; previews never truncate or repair file bytes.
pub fn preview_text(bytes: &[u8]) -> Result<&str, TextPreviewError> {
    if bytes.len() > MAX_TEXT_PREVIEW_BYTES {
        return Err(TextPreviewError::TooLarge);
    }
    let text = std::str::from_utf8(bytes).map_err(|_| TextPreviewError::Unsupported)?;
    if text
        .chars()
        .any(|c| c.is_control() && !matches!(c, '\t' | '\n' | '\r'))
    {
        return Err(TextPreviewError::Unsupported);
    }
    Ok(text)
}

#[derive(Debug, Serialize)]
pub struct TextPreview {
    pub id: Uuid,
    pub name: String,
    pub byte_size: i64,
    pub text: String,
}

pub fn new_id() -> Uuid {
    Uuid::from_bytes(ulid::Ulid::new().to_bytes())
}

pub fn content_hash(bytes: &[u8]) -> String {
    blake3::hash(bytes).to_hex().to_string()
}

/// Stable blob identity for one actor's upload request, including an interrupted attempt.
/// This identifier is not an authorization token; database access remains actor-scoped.
pub fn upload_id(actor: Uuid, request: Uuid) -> Uuid {
    let mut hash = blake3::Hasher::new();
    hash.update(b"zenbeel-upload-id-v1\0");
    hash.update(actor.as_bytes());
    hash.update(request.as_bytes());
    let mut bytes = [0; 16];
    bytes.copy_from_slice(&hash.finalize().as_bytes()[..16]);
    bytes[6] = (bytes[6] & 0x0f) | 0x80;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    Uuid::from_bytes(bytes)
}

pub fn validate_name(name: &str) -> Result<String, String> {
    let name = name.trim();
    if name.is_empty()
        || name == "."
        || name == ".."
        || name.chars().count() > 200
        || name
            .chars()
            .any(|c| c.is_control() || c == '/' || c == '\\')
    {
        return Err("Use a name of 1–200 characters without slashes or control characters.".into());
    }
    Ok(name.to_owned())
}

pub fn validate_size(size: usize) -> Result<(), String> {
    if size > MAX_UPLOAD_BYTES {
        return Err("Files must be 25 MiB or smaller.".into());
    }
    Ok(())
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Item {
    pub id: Uuid,
    pub parent_id: Option<Uuid>,
    pub name: String,
    pub kind: String,
    pub byte_size: i64,
    pub blake3_hash: Option<String>,
    pub created_at: DateTime<Utc>,
    pub trashed_at: Option<DateTime<Utc>>,
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct Library {
    pub items: Vec<Item>,
    pub folders: Vec<Item>,
    pub parent: Option<Item>,
    pub total_files: i64,
    pub total_bytes: i64,
    pub trash_count: i64,
    pub search: String,
    pub trash: bool,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct LibraryQuery {
    pub folder: Option<Uuid>,
    #[serde(default)]
    pub q: String,
    #[serde(default)]
    pub trash: bool,
}

#[cfg(test)]
mod text_preview_tests;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn upload_identity_is_stable_and_scoped_to_the_actor() {
        let actor = new_id();
        let key = Uuid::new_v4();
        let id = upload_id(actor, key);
        assert_eq!(id, upload_id(actor, key));
        assert_ne!(id, upload_id(new_id(), key));
        assert_ne!(id, upload_id(actor, Uuid::new_v4()));
        assert_eq!(id.get_version_num(), 8);
        assert_eq!(
            content_hash(b"hello"),
            "ea8f163db38682925e4491c5e58d4bb3506ef8c14eb78a86e908c5624a67200f"
        );
    }

    #[test]
    fn names_are_trimmed_and_unicode_is_preserved() {
        assert_eq!(
            validate_name("  家族 notes.txt  ").unwrap(),
            "家族 notes.txt"
        );
        assert!(validate_name(&"a".repeat(200)).is_ok());
        assert!(validate_name(&"a".repeat(201)).is_err());
    }

    #[test]
    fn unsafe_and_empty_names_are_rejected() {
        for name in [
            "",
            "  ",
            ".",
            "..",
            "../secret",
            "a/b",
            "a\\b",
            "a\0b",
            "a\nb",
        ] {
            assert!(validate_name(name).is_err(), "accepted {name:?}");
        }
    }

    #[test]
    fn upload_limit_is_exact_and_empty_files_are_supported() {
        assert!(validate_size(0).is_ok());
        assert!(validate_size(25 * 1024 * 1024).is_ok());
        assert!(validate_size(25 * 1024 * 1024 + 1).is_err());
    }
}
