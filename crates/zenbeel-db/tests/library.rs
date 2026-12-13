// SPDX-License-Identifier: MIT OR Apache-2.0
use sqlx::{
    Connection, PgConnection,
    postgres::{PgConnectOptions, PgPoolOptions},
};
use std::str::FromStr;
use uuid::Uuid;
use zenbeel_core::{LibraryQuery, new_id};
use zenbeel_db::Db;

#[path = "library/uploads.rs"]
mod uploads;

#[tokio::test]
async fn persisted_operations_and_forced_row_security() {
    let admin = std::env::var("ZENBEEL_TEST_DATABASE_URL")
        .expect("Set ZENBEEL_TEST_DATABASE_URL; integration tests never silently skip");
    let name = format!("zb_test_{}", Uuid::new_v4().simple());
    let options = PgConnectOptions::from_str(&admin).unwrap();
    let mut connection = PgConnection::connect_with(&options).await.unwrap();
    sqlx::query(&format!("CREATE DATABASE {name}"))
        .execute(&mut connection)
        .await
        .unwrap();
    let test_url = format!("{}/{}", admin.rsplit_once('/').unwrap().0, name);
    let db = Db::initialize(&test_url, "zenbeel_test_app_pw")
        .await
        .unwrap();
    let alice = new_id();
    let bob = new_id();
    let folder = db.create_folder(alice, "Trips").await.unwrap();
    assert!(db.create_folder(alice, "Trips").await.is_err());
    assert!(db.create_folder(alice, "../outside").await.is_err());
    assert!(db.get(bob, folder.id).await.is_err());
    assert!(db.rename(bob, folder.id, "stolen").await.is_err());
    let file = db
        .create_file(
            alice,
            new_id(),
            Some(folder.id),
            "100% notes.txt",
            4,
            &"a".repeat(64),
        )
        .await
        .unwrap();
    assert!(
        db.create_file(
            bob,
            new_id(),
            Some(folder.id),
            "cross-owner",
            0,
            &"b".repeat(64)
        )
        .await
        .is_err()
    );
    assert!(db.trash(alice, folder.id).await.is_err());
    assert_eq!(
        db.library(
            alice,
            &LibraryQuery {
                q: "%".into(),
                ..Default::default()
            }
        )
        .await
        .unwrap()
        .items
        .len(),
        1
    );
    assert_eq!(
        db.library(bob, &LibraryQuery::default())
            .await
            .unwrap()
            .items
            .len(),
        0
    );
    db.rename(alice, file.id, "trip notes.txt").await.unwrap();
    db.move_file(alice, file.id, None).await.unwrap();
    assert!(db.move_file(alice, folder.id, Some(file.id)).await.is_err());
    db.trash(alice, file.id).await.unwrap();
    assert!(db.get(alice, file.id).await.is_err());
    assert_eq!(
        db.library(
            alice,
            &LibraryQuery {
                trash: true,
                ..Default::default()
            }
        )
        .await
        .unwrap()
        .items
        .len(),
        1
    );
    db.restore(alice, file.id).await.unwrap();
    db.trash(alice, folder.id).await.unwrap();
    db.restore(alice, folder.id).await.unwrap();
    let reopened = Db::initialize(&test_url, "zenbeel_test_app_pw")
        .await
        .unwrap();
    assert_eq!(
        reopened.get(alice, file.id).await.unwrap().name,
        "trip notes.txt"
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
    let flags: (bool, bool) =
        sqlx::query_as("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            .fetch_one(&pool)
            .await
            .unwrap();
    assert_eq!(flags, (false, false));
    let forced: bool =
        sqlx::query_scalar("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'items'")
            .fetch_one(&pool)
            .await
            .unwrap();
    assert!(forced);
    let count: i64 = sqlx::query_scalar("SELECT count(*) FROM items")
        .fetch_one(&pool)
        .await
        .unwrap();
    assert_eq!(count, 0, "unscoped connections cannot read domain rows");
    for ring in 0..=5 {
        let mut tx = pool.begin().await.unwrap();
        sqlx::query("SELECT set_config('app.actor_id', $1, true), set_config('app.verified_rings', $2, true)")
            .bind(alice.to_string()).bind(ring.to_string()).execute(&mut *tx).await.unwrap();
        let count: i64 = sqlx::query_scalar("SELECT count(*) FROM items")
            .fetch_one(&mut *tx)
            .await
            .unwrap();
        assert_eq!(
            count,
            if ring == 0 { 2 } else { 0 },
            "unexpected exposure for ring {ring}"
        );
        tx.rollback().await.unwrap();
    }
    pool.close().await;
    drop(db);
    drop(reopened);
    sqlx::query(&format!("DROP DATABASE {name} WITH (FORCE)"))
        .execute(&mut connection)
        .await
        .unwrap();
}
