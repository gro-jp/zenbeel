// SPDX-License-Identifier: MIT OR Apache-2.0
use sqlx::{
    Connection, PgConnection,
    migrate::Migrate,
    postgres::{PgConnectOptions, PgPoolOptions},
};
use std::str::FromStr;
use uuid::Uuid;
use zenbeel_core::{LibraryQuery, content_hash, new_id};
use zenbeel_db::{Db, FileUpload};

#[tokio::test]
async fn upload_receipts_are_atomic_immutable_and_scoped_to_actor_and_ring() {
    let admin =
        std::env::var("ZENBEEL_TEST_DATABASE_URL").expect("Integration database is required");
    let name = format!("zb_upload_{}", Uuid::new_v4().simple());
    let options = PgConnectOptions::from_str(&admin).unwrap();
    let mut connection = PgConnection::connect_with(&options).await.unwrap();
    sqlx::query(&format!("CREATE DATABASE {name}"))
        .execute(&mut connection)
        .await
        .unwrap();
    eprintln!("Owned upload test database: {name}");
    let url = format!("{}/{}", admin.rsplit_once('/').unwrap().0, name);
    let alice = new_id();
    let bob = new_id();
    // Start with the v0.0.3 schema and a real existing row, then migrate normally.
    let mut legacy = PgConnection::connect(&url).await.unwrap();
    legacy.ensure_migrations_table().await.unwrap();
    let migrations = sqlx::migrate!("./migrations");
    legacy
        .apply(
            migrations
                .iter()
                .find(|migration| migration.version == 1)
                .unwrap(),
        )
        .await
        .unwrap();
    let legacy_id = new_id();
    let mut seed = legacy.begin().await.unwrap();
    sqlx::query(
        "SELECT set_config('app.actor_id', $1, true), set_config('app.verified_rings', '0', true)",
    )
    .bind(alice.to_string())
    .execute(&mut *seed)
    .await
    .unwrap();
    sqlx::query("INSERT INTO items (id, owner_id, name, kind, byte_size, blake3_hash) VALUES ($1, $2, 'existing.txt', 'file', 5, $3)")
        .bind(legacy_id).bind(alice).bind(content_hash(b"hello")).execute(&mut *seed).await.unwrap();
    seed.commit().await.unwrap();
    legacy.close().await.unwrap();
    let db = Db::initialize(&url, "zenbeel_test_app_pw").await.unwrap();
    let existing = db.get(alice, legacy_id).await.unwrap();
    assert_eq!(existing.name, "existing.txt");
    assert_eq!(
        existing.blake3_hash.as_deref(),
        Some(content_hash(b"hello").as_str())
    );
    let key = Uuid::new_v4();
    let file = FileUpload {
        parent: None,
        name: "A note.txt".into(),
        size: 5,
        hash: content_hash(b"hello"),
    };
    let pending = db.begin_upload(alice, key, &file).await.unwrap();
    assert!(!pending.is_replay());
    let id = pending.item().id;
    assert_eq!(
        db.library(alice, &LibraryQuery::default())
            .await
            .unwrap()
            .items
            .iter()
            .map(|item| item.id)
            .collect::<Vec<_>>(),
        vec![legacy_id],
        "Uncommitted uploads must stay invisible"
    );
    drop(pending);
    let retry = db.begin_upload(alice, key, &file).await.unwrap();
    assert_eq!(
        retry.item().id,
        id,
        "An aborted attempt must reuse the same encrypted blob identity"
    );
    let original = retry.commit().await.unwrap();
    let replay = db.begin_upload(alice, key, &file).await.unwrap();
    assert!(replay.is_replay());
    assert_eq!(replay.item().id, original.id);
    assert_eq!(replay.item().created_at, original.created_at);
    replay.commit().await.unwrap();
    for changed in [
        FileUpload {
            name: "Changed.txt".into(),
            ..file.clone()
        },
        FileUpload {
            size: 4,
            ..file.clone()
        },
        FileUpload {
            hash: content_hash(b"other"),
            ..file.clone()
        },
        FileUpload {
            parent: Some(new_id()),
            ..file.clone()
        },
    ] {
        assert!(matches!(
            db.begin_upload(alice, key, &changed).await,
            Err(zenbeel_db::Error::UploadConflict)
        ));
    }
    let other = db
        .begin_upload(bob, key, &file)
        .await
        .unwrap()
        .commit()
        .await
        .unwrap();
    assert_ne!(
        other.id, original.id,
        "An actor must not collide with another actor's request ID"
    );
    assert!(db.get(bob, original.id).await.is_err());
    let reopened = Db::initialize(&url, "zenbeel_test_app_pw").await.unwrap();
    assert!(
        reopened
            .begin_upload(alice, key, &file)
            .await
            .unwrap()
            .is_replay()
    );

    let pool = PgPoolOptions::new()
        .max_connections(1)
        .connect_with(
            options
                .database(&name)
                .username("zenbeel_app")
                .password("zenbeel_test_app_pw"),
        )
        .await
        .unwrap();
    let forced: bool = sqlx::query_scalar("SELECT relforcerowsecurity AND relrowsecurity FROM pg_class WHERE relname = 'upload_receipts'")
        .fetch_one(&pool).await.unwrap();
    assert!(forced);
    let unscoped: i64 = sqlx::query_scalar("SELECT count(*) FROM upload_receipts")
        .fetch_one(&pool)
        .await
        .unwrap();
    assert_eq!(unscoped, 0);
    for ring in 0..=5 {
        let mut tx = pool.begin().await.unwrap();
        sqlx::query("SELECT set_config('app.actor_id', $1, true), set_config('app.verified_rings', $2, true)")
            .bind(alice.to_string()).bind(ring.to_string()).execute(&mut *tx).await.unwrap();
        let owners: Vec<Uuid> = sqlx::query_scalar("SELECT owner_id FROM upload_receipts")
            .fetch_all(&mut *tx)
            .await
            .unwrap();
        assert_eq!(owners, if ring == 0 { vec![alice] } else { vec![] });
        tx.rollback().await.unwrap();
    }
    let mut tx = pool.begin().await.unwrap();
    sqlx::query(
        "SELECT set_config('app.actor_id', $1, true), set_config('app.verified_rings', '0', true)",
    )
    .bind(alice.to_string())
    .execute(&mut *tx)
    .await
    .unwrap();
    assert!(
        sqlx::query("UPDATE upload_receipts SET name = 'forged'")
            .execute(&mut *tx)
            .await
            .is_err(),
        "Runtime code must not rewrite an upload receipt"
    );
    tx.rollback().await.unwrap();
    pool.close().await;
    drop(db);
    drop(reopened);
    sqlx::query(&format!("DROP DATABASE {name} WITH (FORCE)"))
        .execute(&mut connection)
        .await
        .unwrap();
}
