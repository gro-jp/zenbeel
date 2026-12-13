// SPDX-License-Identifier: MIT OR Apache-2.0
use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

pub const MAX_UPLOAD_BYTES: usize = 25 * 1024 * 1024;
pub const LOCAL_ACTOR: Uuid = Uuid::from_u128(1);

pub fn new_id() -> Uuid {
    Uuid::from_bytes(ulid::Ulid::new().to_bytes())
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
mod tests {
    use super::*;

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
