// SPDX-License-Identifier: MIT OR Apache-2.0
use reqwest::{Client, Response, multipart};
use serde_json::Value;
use sqlx::{Connection, PgConnection};
use uuid::Uuid;
use zenbeel_server::{Config, app};

async fn start(mut config: Config) -> (tokio::task::JoinHandle<()>, String, String) {
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    config.port = listener.local_addr().unwrap().port();
    let base = format!("http://127.0.0.1:{}", config.port);
    let router = app(config).await.unwrap();
    let task = tokio::spawn(async move { axum::serve(listener, router).await.unwrap() });
    let session: Value = Client::new()
        .get(format!("{base}/api/v1/session"))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert!(
        session["capabilities"]
            .as_array()
            .is_some_and(|values| values.contains(&serde_json::json!("upload-idempotency-v1"))),
        "Clients must discover retry support before relying on it"
    );
    (task, base, session["csrf"].as_str().unwrap().to_owned())
}

async fn upload(
    client: &Client,
    base: &str,
    csrf: &str,
    key: &str,
    name: &str,
    bytes: &[u8],
    folder: Option<&str>,
) -> Response {
    let mut form = multipart::Form::new().part(
        "file",
        multipart::Part::bytes(bytes.to_vec()).file_name(name.to_owned()),
    );
    if let Some(folder) = folder {
        form = form.text("folder", folder.to_owned());
    }
    client
        .post(format!("{base}/api/v1/files"))
        .header("x-zenbeel-csrf", csrf)
        .header("accept", "application/json")
        .header("Idempotency-Key", key)
        .multipart(form)
        .send()
        .await
        .unwrap()
}

#[tokio::test]
async fn upload_retries_survive_lost_responses_concurrency_and_restart() {
    let admin =
        std::env::var("ZENBEEL_TEST_DATABASE_URL").expect("Integration database is required");
    let name = format!("zb_upload_{}", Uuid::new_v4().simple());
    let mut connection = PgConnection::connect(&admin).await.unwrap();
    sqlx::query(&format!("CREATE DATABASE {name}"))
        .execute(&mut connection)
        .await
        .unwrap();
    eprintln!("Owned upload test database: {name}");
    let data = tempfile::tempdir().unwrap();
    let config = Config {
        data_dir: data.path().to_owned(),
        database_url: format!("{}/{}", admin.rsplit_once('/').unwrap().0, name),
        database_password: "zenbeel_test_app_pw".into(),
        port: 0,
        container: false,
        otlp_endpoint: "http://127.0.0.1:4318".into(),
        otlp_key: "zenbeel-dev-telemetry".into(),
    };
    let (task, base, csrf) = start(config.clone()).await;
    let client = Client::builder().pool_max_idle_per_host(0).build().unwrap();
    let key = Uuid::new_v4().to_string();
    let bytes = b"A document whose successful response was lost.\n";
    let first = upload(&client, &base, &csrf, &key, "retry.txt", bytes, None).await;
    assert_eq!(first.status(), 200);
    let receipt: Value = first.json().await.unwrap();
    let repeated = upload(&client, &base, &csrf, &key, "retry.txt", bytes, None).await;
    assert_eq!(
        repeated.status(),
        200,
        "Retrying a committed upload must return its receipt"
    );
    assert_eq!(repeated.json::<Value>().await.unwrap(), receipt);

    for (filename, content) in [
        ("changed.txt", bytes.as_slice()),
        ("retry.txt", b"changed bytes".as_slice()),
    ] {
        assert_eq!(
            upload(&client, &base, &csrf, &key, filename, content, None)
                .await
                .status(),
            409
        );
    }
    let folder: Value = client
        .post(format!("{base}/api/v1/folders"))
        .header("x-zenbeel-csrf", &csrf)
        .header("accept", "application/json")
        .form(&[("name", "Receipts")])
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    let folder_id = folder["id"].as_str().unwrap();
    assert_eq!(
        upload(
            &client,
            &base,
            &csrf,
            &key,
            "retry.txt",
            bytes,
            Some(folder_id)
        )
        .await
        .status(),
        409
    );

    let concurrent = Uuid::new_v4().to_string();
    let (other_server, other_base, other_csrf) = start(config.clone()).await;
    let (left, right) = tokio::join!(
        upload(
            &client,
            &other_base,
            &other_csrf,
            &concurrent,
            "concurrent.txt",
            bytes,
            None
        ),
        upload(
            &client,
            &base,
            &csrf,
            &concurrent,
            "concurrent.txt",
            bytes,
            None
        )
    );
    assert_eq!(left.status(), 200);
    assert_eq!(right.status(), 200);
    assert_eq!(
        left.json::<Value>().await.unwrap(),
        right.json::<Value>().await.unwrap()
    );
    other_server.abort();
    let _ = other_server.await;

    // Model a crash after the encrypted blob reached disk but before COMMIT.
    let interrupted = Uuid::new_v4();
    let interrupted_id = zenbeel_core::upload_id(zenbeel_core::LOCAL_ACTOR, interrupted);
    zenbeel_storage::Vault::open(data.path())
        .unwrap()
        .write(interrupted_id, bytes)
        .unwrap();
    let path = data
        .path()
        .join("blobs")
        .join(format!("{interrupted_id}.enc"));
    let ciphertext = std::fs::read(&path).unwrap();
    let recovered = upload(
        &client,
        &base,
        &csrf,
        &interrupted.to_string(),
        "interrupted.txt",
        bytes,
        None,
    )
    .await;
    assert_eq!(recovered.status(), 200);
    assert_eq!(
        recovered.json::<Value>().await.unwrap()["id"],
        interrupted_id.to_string()
    );
    assert_eq!(std::fs::read(&path).unwrap(), ciphertext);
    for invalid in [
        "",
        "not-a-uuid",
        "00000000-0000-0000-0000-000000000000,00000000-0000-0000-0000-000000000001",
    ] {
        assert_eq!(
            upload(&client, &base, &csrf, invalid, "invalid.txt", bytes, None)
                .await
                .status(),
            400
        );
    }
    let duplicate_header = client
        .post(format!("{base}/api/v1/files"))
        .header("x-zenbeel-csrf", &csrf)
        .header("Idempotency-Key", Uuid::new_v4().to_string())
        .header("Idempotency-Key", Uuid::new_v4().to_string())
        .multipart(multipart::Form::new().part(
            "file",
            multipart::Part::bytes(bytes.to_vec()).file_name("invalid.txt"),
        ))
        .send()
        .await
        .unwrap();
    assert_eq!(duplicate_header.status(), 400);

    let id = receipt["id"].as_str().unwrap();
    for (action, fields) in [
        ("rename", vec![("name", "renamed.txt")]),
        ("move", vec![("folder", folder_id)]),
        ("trash", vec![]),
    ] {
        client
            .post(format!("{base}/items/{id}/{action}"))
            .header("x-zenbeel-csrf", &csrf)
            .form(&fields)
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap();
    }
    assert_eq!(
        upload(&client, &base, &csrf, &key, "retry.txt", bytes, None)
            .await
            .json::<Value>()
            .await
            .unwrap(),
        receipt,
        "A retry must replay the original receipt without renaming, moving or restoring the file"
    );
    let library: Value = client
        .get(format!("{base}/api/v1/items"))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(library["total_files"], 2);
    assert_eq!(library["trash_count"], 1);
    client
        .post(format!("{base}/items/{id}/restore"))
        .header("x-zenbeel-csrf", &csrf)
        .form(&[("csrf", &csrf)])
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap();

    task.abort();
    let _ = task.await;
    let (restarted, base, csrf) = start(config).await;
    assert_eq!(
        upload(&client, &base, &csrf, &key, "retry.txt", bytes, None)
            .await
            .json::<Value>()
            .await
            .unwrap(),
        receipt
    );
    let downloaded = client
        .get(format!("{base}/files/{id}/download"))
        .send()
        .await
        .unwrap()
        .bytes()
        .await
        .unwrap();
    assert_eq!(downloaded.as_ref(), bytes);
    assert_eq!(
        std::fs::read_dir(data.path().join("blobs"))
            .unwrap()
            .count(),
        3,
        "Retries must not create additional encrypted blobs"
    );
    restarted.abort();
    let _ = restarted.await;
    sqlx::query(&format!("DROP DATABASE {name} WITH (FORCE)"))
        .execute(&mut connection)
        .await
        .unwrap();
}
