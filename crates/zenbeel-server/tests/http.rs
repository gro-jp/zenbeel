// SPDX-License-Identifier: MIT OR Apache-2.0
use axum::http::{Request, StatusCode};
use reqwest::{Client, multipart};
use serde_json::Value;
use sqlx::{Connection, PgConnection};
use tower::ServiceExt;
use zenbeel_server::{Config, app};

#[path = "http/text_preview.rs"]
mod text_preview;
#[path = "http/upload_retry.rs"]
mod upload_retry;

#[tokio::test]
async fn web_and_api_cover_real_local_file_operations_and_security() {
    let admin =
        std::env::var("ZENBEEL_TEST_DATABASE_URL").expect("Integration database is required");
    let database_name = format!("zb_http_{}", uuid::Uuid::new_v4().simple());
    let mut connection = PgConnection::connect(&admin).await.unwrap();
    sqlx::query(&format!("CREATE DATABASE {database_name}"))
        .execute(&mut connection)
        .await
        .unwrap();
    let database_url = format!("{}/{}", admin.rsplit_once('/').unwrap().0, database_name);
    eprintln!("Owned HTTP test database: {database_name}");
    let data = tempfile::tempdir().unwrap();
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let config = Config {
        data_dir: data.path().to_owned(),
        database_url,
        database_password: "zenbeel_test_app_pw".into(),
        port,
        container: false,
        otlp_endpoint: std::env::var("ZENBEEL_TEST_OTLP_ENDPOINT")
            .unwrap_or_else(|_| "http://127.0.0.1:4318".into()),
        otlp_key: "zenbeel-dev-telemetry".into(),
    };
    let _telemetry =
        zenbeel_telemetry::Telemetry::init(&config.otlp_endpoint, &config.otlp_key).unwrap();
    let router = app(config.clone()).await.unwrap();
    let health = router
        .clone()
        .oneshot(
            Request::builder()
                .uri("/healthz")
                .header("host", format!("127.0.0.1:{port}"))
                .body(axum::body::Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(health.status(), StatusCode::OK);
    assert!(health.headers().contains_key("traceparent"));
    let task = tokio::spawn(async move { axum::serve(listener, router).await.unwrap() });
    let base = format!("http://127.0.0.1:{port}");
    let client = Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .unwrap();
    let session: Value = client
        .get(format!("{base}/api/v1/session"))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    let csrf = session["csrf"].as_str().unwrap();
    assert_eq!(session["mode"], "local");
    let page = client.get(&base).send().await.unwrap();
    assert!(page.headers().contains_key("content-security-policy"));
    assert!(page.text().await.unwrap().contains("Local workspace"));
    let partial = client
        .get(&base)
        .header("HX-Request", "true")
        .send()
        .await
        .unwrap()
        .text()
        .await
        .unwrap();
    assert!(!partial.contains("<!DOCTYPE"));
    assert!(partial.contains("id=\"zb-stage\""));
    assert_eq!(
        client
            .get(&base)
            .header("host", "attacker.example")
            .send()
            .await
            .unwrap()
            .status(),
        400
    );
    assert_eq!(
        client
            .post(format!("{base}/api/v1/folders"))
            .form(&[("name", "bad")])
            .send()
            .await
            .unwrap()
            .status(),
        403
    );
    assert_eq!(
        client
            .post(format!("{base}/api/v1/folders"))
            .header("x-zenbeel-csrf", csrf)
            .header("origin", "https://attacker.example")
            .form(&[("name", "bad")])
            .send()
            .await
            .unwrap()
            .status(),
        403
    );
    assert_eq!(
        client
            .post(format!("{base}/api/v1/folders"))
            .header("x-zenbeel-csrf", csrf)
            .form(&[("name", "../bad")])
            .send()
            .await
            .unwrap()
            .status(),
        400
    );
    let folder_name = format!("Trips-{}", uuid::Uuid::new_v4());
    let folder: Value = client
        .post(format!("{base}/api/v1/folders"))
        .header("x-zenbeel-csrf", csrf)
        .header("accept", "application/json")
        .form(&[("name", &folder_name)])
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
        client
            .post(format!("{base}/api/v1/folders"))
            .header("x-zenbeel-csrf", csrf)
            .form(&[("name", &folder_name)])
            .send()
            .await
            .unwrap()
            .status(),
        409
    );
    let filename = format!("notes-{}.txt", uuid::Uuid::new_v4());
    let bytes = b"A small, real file.\n";
    let form = multipart::Form::new()
        .text("folder", folder_id.to_owned())
        .part(
            "file",
            multipart::Part::bytes(bytes.to_vec()).file_name(filename.clone()),
        );
    let file: Value = client
        .post(format!("{base}/api/v1/files"))
        .header("x-zenbeel-csrf", csrf)
        .header("accept", "application/json")
        .multipart(form)
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    let id = file["id"].as_str().unwrap();
    let download = client
        .get(format!("{base}/files/{id}/download"))
        .send()
        .await
        .unwrap();
    assert_eq!(
        download.headers()["content-type"],
        "application/octet-stream"
    );
    assert_eq!(download.bytes().await.unwrap().as_ref(), bytes);
    text_preview::acceptance(&client, &base, csrf, id, folder_id, &config).await;
    let listing: Value = client
        .get(format!("{base}/api/v1/items"))
        .query(&[("q", &filename)])
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(listing["items"].as_array().unwrap().len(), 1);
    assert_eq!(
        client
            .post(format!("{base}/items/{folder_id}/trash"))
            .header("x-zenbeel-csrf", csrf)
            .form(&[("csrf", csrf)])
            .send()
            .await
            .unwrap()
            .status(),
        409
    );
    for (action, fields) in [
        ("rename", vec![("name", "renamed.txt")]),
        ("move", vec![("folder", "")]),
        ("trash", vec![]),
    ] {
        let response = client
            .post(format!("{base}/items/{id}/{action}"))
            .header("x-zenbeel-csrf", csrf)
            .header("accept", "application/json")
            .form(&fields)
            .send()
            .await
            .unwrap();
        assert_eq!(
            response.status(),
            200,
            "{action}: {}",
            response.text().await.unwrap()
        );
    }
    assert_eq!(
        client
            .get(format!("{base}/files/{id}/download"))
            .send()
            .await
            .unwrap()
            .status(),
        404
    );
    client
        .post(format!("{base}/items/{id}/restore"))
        .header("x-zenbeel-csrf", csrf)
        .header("accept", "application/json")
        .form(&[("csrf", csrf)])
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap();
    assert_eq!(
        client
            .get(format!("{base}/files/{id}/download"))
            .send()
            .await
            .unwrap()
            .bytes()
            .await
            .unwrap()
            .as_ref(),
        bytes
    );
    // Boundary and rejection behavior must not create metadata or leftover blobs.
    let before = std::fs::read_dir(data.path().join("blobs"))
        .unwrap()
        .count();
    for size in [0, zenbeel_core::MAX_UPLOAD_BYTES] {
        let filename = format!("boundary-{size}.bin");
        let payload = vec![7_u8; size];
        let form = multipart::Form::new().part(
            "file",
            multipart::Part::bytes(payload.clone()).file_name(filename),
        );
        let response = client
            .post(format!("{base}/api/v1/files"))
            .header("x-zenbeel-csrf", csrf)
            .header("accept", "application/json")
            .multipart(form)
            .send()
            .await
            .unwrap();
        assert_eq!(response.status(), 200);
        let item: Value = response.json().await.unwrap();
        let download = client
            .get(format!(
                "{base}/files/{}/download",
                item["id"].as_str().unwrap()
            ))
            .send()
            .await
            .unwrap();
        assert_eq!(download.bytes().await.unwrap().as_ref(), payload);
    }
    let form = multipart::Form::new().part(
        "file",
        multipart::Part::bytes(vec![0; zenbeel_core::MAX_UPLOAD_BYTES + 1])
            .file_name("too-large.bin"),
    );
    let response = client
        .post(format!("{base}/api/v1/files"))
        .header("x-zenbeel-csrf", csrf)
        .multipart(form)
        .send()
        .await
        .unwrap();
    assert!(response.status().is_client_error());
    let duplicate = multipart::Form::new().part(
        "file",
        multipart::Part::bytes(vec![]).file_name("boundary-0.bin"),
    );
    assert_eq!(
        client
            .post(format!("{base}/api/v1/files"))
            .header("x-zenbeel-csrf", csrf)
            .multipart(duplicate)
            .send()
            .await
            .unwrap()
            .status(),
        409
    );
    assert_eq!(
        std::fs::read_dir(data.path().join("blobs"))
            .unwrap()
            .count(),
        before + 2,
        "failed uploads leave no encrypted object"
    );
    assert_eq!(
        client
            .get(format!("{base}/assets/missing.js"))
            .send()
            .await
            .unwrap()
            .status(),
        404
    );
    let asset = client
        .get(format!("{base}{}", zenbeel_web_ui::JS_URL))
        .send()
        .await
        .unwrap();
    assert_eq!(asset.status(), 200);
    assert!(
        asset.headers()["cache-control"]
            .to_str()
            .unwrap()
            .contains("immutable")
    );
    assert_eq!(
        client
            .get(format!("{base}/favicon.svg"))
            .send()
            .await
            .unwrap()
            .status(),
        200
    );
    assert_eq!(
        client
            .get(format!("{base}/readyz"))
            .send()
            .await
            .unwrap()
            .status(),
        200
    );
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos()
        .to_string();
    let mut event = serde_json::json!({"name":"browser.request", "trace_id":"12345678901234567890123456789012", "span_id":"1234567890123456", "session":uuid::Uuid::new_v4().to_string(), "start":now, "end":now, "route":"/"});
    assert_eq!(
        client
            .post(format!("{base}/api/v1/rum"))
            .header("x-zenbeel-csrf", csrf)
            .json(&event)
            .send()
            .await
            .unwrap()
            .status(),
        202
    );
    event["route"] = serde_json::json!("/?q=private-name");
    assert_eq!(
        client
            .post(format!("{base}/api/v1/rum"))
            .header("x-zenbeel-csrf", csrf)
            .json(&event)
            .send()
            .await
            .unwrap()
            .status(),
        400
    );
    assert_eq!(
        client
            .post(format!("{base}/api/v1/rum"))
            .json(&event)
            .send()
            .await
            .unwrap()
            .status(),
        403
    );
    // Native clients use the same bounded, privacy-preserving OTLP ingress.
    event["route"] = serde_json::json!("/api/v1/items");
    for platform in ["ios", "android"] {
        event["platform"] = serde_json::json!(platform);
        for name in ["mobile.request", "mobile.action", "mobile.screen"] {
            event["name"] = serde_json::json!(name);
            event["action"] = serde_json::json!("library");
            assert_eq!(
                client
                    .post(format!("{base}/api/v1/rum"))
                    .header("x-zenbeel-csrf", csrf)
                    .json(&event)
                    .send()
                    .await
                    .unwrap()
                    .status(),
                202
            );
        }
    }
    for action in [
        "scanner",
        "scan_capture",
        "scan_page_added",
        "scan_review",
        "scan_remove",
        "scan_camera",
        "scan_save",
        "scan_cancel",
        "scan_error",
        "upload_start",
        "upload_retry",
        "upload_failed",
        "upload_saved",
        "upload_discard",
        "upload_dismiss",
        "clear_name",
        "scan_rotate",
        "scan_move_earlier",
        "scan_move_later",
        "upload_review",
        "upload_review_save",
        "upload_review_cancel",
        "upload_destination",
        "upload_persisted",
        "upload_persist_failed",
        "upload_recovered",
        "upload_recovery_failed",
        "upload_recovery_retry",
        "upload_cleanup",
        "transfers",
        "transfer_queued",
        "transfer_resume",
        "transfer_select",
        "import_batch",
        "import_skip",
        "import_cancel",
        "import_pause",
        "import_continue",
        "import_read_failed",
    ] {
        event["action"] = serde_json::json!(action);
        assert_eq!(
            client
                .post(format!("{base}/api/v1/rum"))
                .header("x-zenbeel-csrf", csrf)
                .json(&event)
                .send()
                .await
                .unwrap()
                .status(),
            202,
            "native telemetry action {action} must reach OTLP"
        );
    }
    for (field, value) in [
        ("platform", "untrusted"),
        ("action", "private-filename.jpg"),
        ("route", "/?q=private"),
    ] {
        let mut invalid = event.clone();
        invalid[field] = serde_json::json!(value);
        assert_eq!(
            client
                .post(format!("{base}/api/v1/rum"))
                .header("x-zenbeel-csrf", csrf)
                .json(&invalid)
                .send()
                .await
                .unwrap()
                .status(),
            400
        );
    }
    task.abort();
    let restarted = app(config).await.unwrap();
    let download = restarted
        .oneshot(
            Request::builder()
                .uri(format!("/files/{id}/download"))
                .header("host", format!("127.0.0.1:{port}"))
                .body(axum::body::Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(
        download.status(),
        StatusCode::OK,
        "metadata and encrypted bytes survive restart"
    );
    sqlx::query(&format!("DROP DATABASE {database_name} WITH (FORCE)"))
        .execute(&mut connection)
        .await
        .unwrap();
    _telemetry.flush();
}
