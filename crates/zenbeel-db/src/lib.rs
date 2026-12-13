// SPDX-License-Identifier: MIT OR Apache-2.0
use chrono::{DateTime, Utc};
use sqlx::{
    ConnectOptions, PgPool, Postgres, Transaction,
    postgres::{PgConnectOptions, PgPoolOptions},
};
use std::str::FromStr;
use uuid::Uuid;
use zenbeel_core::{
    Item, Library, LibraryQuery, MAX_UPLOAD_BYTES, new_id, upload_id, validate_name,
};

#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error("Item not found")]
    NotFound,
    #[error("An item with that name already exists in this folder")]
    Conflict,
    #[error("This upload request was already used for different content, a name or a folder")]
    UploadConflict,
    #[error("This folder still contains files; move them out before putting it in Trash")]
    NotEmpty,
    #[error("{0}")]
    Invalid(String),
    #[error("Database operation failed")]
    Database(#[source] sqlx::Error),
    #[error("Database migration failed")]
    Migration(#[from] sqlx::migrate::MigrateError),
}
impl From<sqlx::Error> for Error {
    fn from(error: sqlx::Error) -> Self {
        if error
            .as_database_error()
            .is_some_and(|e| e.is_unique_violation())
        {
            Self::Conflict
        } else {
            Self::Database(error)
        }
    }
}
pub type Result<T> = std::result::Result<T, Error>;
#[derive(Clone)]
pub struct Db {
    pool: PgPool,
}

#[derive(Clone)]
pub struct FileUpload {
    pub parent: Option<Uuid>,
    pub name: String,
    pub size: i64,
    pub hash: String,
}

/// The item and its immutable receipt remain invisible until the blob is durable.
pub struct Upload<'a> {
    item: Item,
    transaction: Option<Transaction<'a, Postgres>>,
}
impl Upload<'_> {
    pub fn item(&self) -> &Item {
        &self.item
    }
    pub fn is_replay(&self) -> bool {
        self.transaction.is_none()
    }

    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "commit_upload", item.id = %self.item.id))]
    pub async fn commit(self) -> Result<Item> {
        if let Some(tx) = self.transaction {
            tx.commit().await?;
        }
        Ok(self.item)
    }
}
#[derive(sqlx::FromRow)]
struct Record {
    id: Uuid,
    parent_id: Option<Uuid>,
    name: String,
    kind: String,
    byte_size: i64,
    blake3_hash: Option<String>,
    created_at: DateTime<Utc>,
    trashed_at: Option<DateTime<Utc>>,
}
impl From<Record> for Item {
    fn from(r: Record) -> Self {
        Self {
            id: r.id,
            parent_id: r.parent_id,
            name: r.name,
            kind: r.kind,
            byte_size: r.byte_size,
            blake3_hash: r.blake3_hash,
            created_at: r.created_at,
            trashed_at: r.trashed_at,
        }
    }
}
impl Db {
    #[tracing::instrument(skip_all, name = "db.initialize")]
    pub async fn initialize(admin: &str, password: &str) -> Result<Self> {
        let options = PgConnectOptions::from_str(admin)?.disable_statement_logging();
        let admin_pool = PgPoolOptions::new()
            .max_connections(1)
            .connect_with(options.clone())
            .await?;
        sqlx::migrate!("./migrations").run(&admin_pool).await?;
        let exists: bool = sqlx::query_scalar(
            "SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname = 'zenbeel_app')",
        )
        .fetch_one(&admin_pool)
        .await?;
        if !exists {
            let create: String = sqlx::query_scalar("SELECT format('CREATE ROLE zenbeel_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD %L', $1::text)")
                .bind(password).fetch_one(&admin_pool).await?;
            if let Err(error) = sqlx::query(&create).execute(&admin_pool).await
                && !error
                    .as_database_error()
                    .is_some_and(|e| e.code().as_deref() == Some("42710"))
            {
                return Err(error.into());
            }
        }
        sqlx::raw_sql("REVOKE CREATE ON SCHEMA public FROM PUBLIC; GRANT USAGE ON SCHEMA public TO zenbeel_app; GRANT SELECT, INSERT, UPDATE ON items TO zenbeel_app; REVOKE UPDATE, DELETE, TRUNCATE ON upload_receipts FROM zenbeel_app; GRANT SELECT, INSERT ON upload_receipts TO zenbeel_app;")
            .execute(&admin_pool).await?;
        admin_pool.close().await;
        let pool = PgPoolOptions::new()
            .max_connections(8)
            .connect_with(options.username("zenbeel_app").password(password))
            .await?;
        let unsafe_role: bool = sqlx::query_scalar(
            "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user",
        )
        .fetch_one(&pool)
        .await?;
        if unsafe_role {
            return Err(Error::Invalid(
                "The runtime database role must not bypass row security".into(),
            ));
        }
        Ok(Self { pool })
    }
    async fn scoped(&self, actor: Uuid) -> Result<Transaction<'_, Postgres>> {
        let mut tx = self.pool.begin().await?;
        sqlx::query("SELECT set_config('app.actor_id', $1, true), set_config('app.verified_rings', '0', true)")
            .bind(actor.to_string()).execute(&mut *tx).await?;
        Ok(tx)
    }
    #[tracing::instrument(skip_all, name = "db.health")]
    pub async fn health(&self) -> Result<()> {
        sqlx::query("SELECT 1").execute(&self.pool).await?;
        Ok(())
    }
    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "create_folder"))]
    pub async fn create_folder(&self, actor: Uuid, name: &str) -> Result<Item> {
        let name = validate_name(name).map_err(Error::Invalid)?;
        let mut tx = self.scoped(actor).await?;
        let item = sqlx::query_as::<_, Record>("INSERT INTO items (id, owner_id, name, kind) VALUES ($1, $2, $3, 'folder') RETURNING *")
            .bind(new_id()).bind(actor).bind(name).fetch_one(&mut *tx).await?;
        tx.commit().await?;
        Ok(item.into())
    }
    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "create_file"))]
    pub async fn create_file(
        &self,
        actor: Uuid,
        id: Uuid,
        parent: Option<Uuid>,
        name: &str,
        size: i64,
        hash: &str,
    ) -> Result<Item> {
        let name = validate_name(name).map_err(Error::Invalid)?;
        if !(0..=MAX_UPLOAD_BYTES as i64).contains(&size)
            || hash.len() != 64
            || !hash
                .bytes()
                .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
        {
            return Err(Error::Invalid("Invalid file metadata".into()));
        }
        let mut tx = self.scoped(actor).await?;
        check_parent(&mut tx, parent).await?;
        let item = sqlx::query_as::<_, Record>("INSERT INTO items (id, owner_id, parent_id, name, kind, byte_size, blake3_hash) VALUES ($1, $2, $3, $4, 'file', $5, $6) RETURNING *")
            .bind(id).bind(actor).bind(parent).bind(name).bind(size).bind(hash).fetch_one(&mut *tx).await?;
        tx.commit().await?;
        Ok(item.into())
    }

    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "begin_upload"))]
    pub async fn begin_upload(
        &self,
        actor: Uuid,
        request: Uuid,
        file: &FileUpload,
    ) -> Result<Upload<'_>> {
        let name = validate_name(&file.name).map_err(Error::Invalid)?;
        if !(0..=MAX_UPLOAD_BYTES as i64).contains(&file.size)
            || file.hash.len() != 64
            || !file
                .hash
                .bytes()
                .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
        {
            return Err(Error::Invalid("Invalid file metadata".into()));
        }
        let id = upload_id(actor, request);
        let mut tx = self.scoped(actor).await?;
        // Transaction-scoped across all server processes, and released on rollback/crash.
        // Hash collisions only serialize unrelated requests; receipts still match full IDs.
        sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))")
            .bind(id.to_string())
            .execute(&mut *tx)
            .await?;
        let previous = sqlx::query_as::<_, Record>("SELECT item_id AS id, parent_id, name, 'file'::text AS kind, byte_size, blake3_hash, created_at, NULL::timestamptz AS trashed_at FROM upload_receipts WHERE request_id = $1")
            .bind(request).fetch_optional(&mut *tx).await?;
        if let Some(previous) = previous {
            if previous.name != name
                || previous.parent_id != file.parent
                || previous.byte_size != file.size
                || previous.blake3_hash.as_deref() != Some(file.hash.as_str())
            {
                return Err(Error::UploadConflict);
            }
            tx.commit().await?;
            tracing::info!(replayed = true, "upload receipt found");
            return Ok(Upload {
                item: previous.into(),
                transaction: None,
            });
        }
        check_parent(&mut tx, file.parent).await?;
        // Validate name uniqueness and parent access before writing any encrypted bytes.
        let record = sqlx::query_as::<_, Record>("INSERT INTO items (id, owner_id, parent_id, name, kind, byte_size, blake3_hash) VALUES ($1, $2, $3, $4, 'file', $5, $6) RETURNING *")
            .bind(id).bind(actor).bind(file.parent).bind(&name).bind(file.size).bind(&file.hash)
            .fetch_one(&mut *tx).await?;
        sqlx::query("INSERT INTO upload_receipts (owner_id, request_id, item_id, parent_id, name, byte_size, blake3_hash, created_at) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)")
            .bind(actor).bind(request).bind(id).bind(file.parent).bind(&name).bind(file.size)
            .bind(&file.hash).bind(record.created_at).execute(&mut *tx).await?;
        Ok(Upload {
            item: record.into(),
            transaction: Some(tx),
        })
    }
    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "library"))]
    pub async fn library(&self, actor: Uuid, query: &LibraryQuery) -> Result<Library> {
        if query.q.chars().count() > 200 {
            return Err(Error::Invalid(
                "Search must be 200 characters or fewer".into(),
            ));
        }
        let mut tx = self.scoped(actor).await?;
        let parent = if !query.trash {
            if let Some(id) = query.folder {
                let item = record(&mut tx, id, true).await?;
                if item.kind != "folder" {
                    return Err(Error::Invalid("Choose a folder".into()));
                }
                Some(item.into())
            } else {
                None
            }
        } else {
            None
        };
        let pattern = format!(
            "%{}%",
            query
                .q
                .replace('\\', "\\\\")
                .replace('%', "\\%")
                .replace('_', "\\_")
        );
        let items = sqlx::query_as::<_, Record>(r"SELECT * FROM items WHERE (trashed_at IS NOT NULL) = $1 AND ($1 OR $3 <> '' OR parent_id IS NOT DISTINCT FROM $2) AND ($3 = '' OR name ILIKE $4 ESCAPE '\') ORDER BY kind DESC, lower(name), id")
            .bind(query.trash).bind(query.folder).bind(&query.q).bind(pattern).fetch_all(&mut *tx).await?;
        let folders = sqlx::query_as::<_, Record>(
            "SELECT * FROM items WHERE kind = 'folder' AND trashed_at IS NULL ORDER BY lower(name)",
        )
        .fetch_all(&mut *tx)
        .await?;
        let (total_files, total_bytes, trash_count): (i64, i64, i64) = sqlx::query_as("SELECT count(*) FILTER (WHERE kind = 'file' AND trashed_at IS NULL), COALESCE(sum(byte_size) FILTER (WHERE trashed_at IS NULL), 0)::bigint, count(*) FILTER (WHERE trashed_at IS NOT NULL) FROM items")
            .fetch_one(&mut *tx).await?;
        tx.commit().await?;
        Ok(Library {
            items: items.into_iter().map(Into::into).collect(),
            folders: folders.into_iter().map(Into::into).collect(),
            parent,
            total_files,
            total_bytes,
            trash_count,
            search: query.q.clone(),
            trash: query.trash,
        })
    }
    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "get"))]
    pub async fn get(&self, actor: Uuid, id: Uuid) -> Result<Item> {
        let mut tx = self.scoped(actor).await?;
        let item = record(&mut tx, id, true).await?;
        tx.commit().await?;
        Ok(item.into())
    }
    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "rename"))]
    pub async fn rename(&self, actor: Uuid, id: Uuid, name: &str) -> Result<()> {
        let name = validate_name(name).map_err(Error::Invalid)?;
        let mut tx = self.scoped(actor).await?;
        record(&mut tx, id, true).await?;
        sqlx::query("UPDATE items SET name = $1 WHERE id = $2")
            .bind(name)
            .bind(id)
            .execute(&mut *tx)
            .await?;
        tx.commit().await?;
        Ok(())
    }
    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "move"))]
    pub async fn move_file(&self, actor: Uuid, id: Uuid, parent: Option<Uuid>) -> Result<()> {
        let mut tx = self.scoped(actor).await?;
        let item = record(&mut tx, id, true).await?;
        if item.kind != "file" {
            return Err(Error::Invalid(
                "Folders stay at the top level in this version".into(),
            ));
        }
        check_parent(&mut tx, parent).await?;
        sqlx::query("UPDATE items SET parent_id = $1 WHERE id = $2")
            .bind(parent)
            .bind(id)
            .execute(&mut *tx)
            .await?;
        tx.commit().await?;
        Ok(())
    }
    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "trash"))]
    pub async fn trash(&self, actor: Uuid, id: Uuid) -> Result<()> {
        let mut tx = self.scoped(actor).await?;
        let item = record(&mut tx, id, true).await?;
        if item.kind == "folder" {
            let children: bool =
                sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM items WHERE parent_id = $1)")
                    .bind(id)
                    .fetch_one(&mut *tx)
                    .await?;
            if children {
                return Err(Error::NotEmpty);
            }
        }
        sqlx::query("UPDATE items SET trashed_at = NOW() WHERE id = $1")
            .bind(id)
            .execute(&mut *tx)
            .await?;
        tx.commit().await?;
        Ok(())
    }
    #[tracing::instrument(skip_all, name = "db.transaction", fields(db.operation.name = "restore"))]
    pub async fn restore(&self, actor: Uuid, id: Uuid) -> Result<()> {
        let mut tx = self.scoped(actor).await?;
        let item = record(&mut tx, id, false).await?;
        check_parent(&mut tx, item.parent_id).await?;
        sqlx::query("UPDATE items SET trashed_at = NULL WHERE id = $1")
            .bind(id)
            .execute(&mut *tx)
            .await?;
        tx.commit().await?;
        Ok(())
    }
}
async fn record(tx: &mut Transaction<'_, Postgres>, id: Uuid, active: bool) -> Result<Record> {
    sqlx::query_as::<_, Record>(
        "SELECT * FROM items WHERE id = $1 AND (NOT $2 OR trashed_at IS NULL) FOR UPDATE",
    )
    .bind(id)
    .bind(active)
    .fetch_optional(&mut **tx)
    .await?
    .ok_or(Error::NotFound)
}
async fn check_parent(tx: &mut Transaction<'_, Postgres>, parent: Option<Uuid>) -> Result<()> {
    if let Some(id) = parent
        && record(tx, id, true).await?.kind != "folder"
    {
        return Err(Error::Invalid("Choose an active folder".into()));
    }
    Ok(())
}
