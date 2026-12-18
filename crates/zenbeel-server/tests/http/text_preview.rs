// SPDX-License-Identifier: MIT OR Apache-2.0
use reqwest::{Client, multipart};
use serde_json::{Value, json};
use zenbeel_core::{MAX_TEXT_PREVIEW_BYTES, content_hash, new_id};
use zenbeel_server::Config;

pub async fn acceptance(
    client: &Client,
    base: &str,
    csrf: &str,
    existing: &str,
    folder: &str,
    config: &Config,
) {
    let response = client
        .get(format!("{base}/files/{existing}/preview"))
        .send()
        .await
        .unwrap();
    assert_eq!(
        response.status(),
        200,
        "A live text file must be readable in the app"
    );
    assert_eq!(response.headers()["cache-control"], "no-store");
    assert_eq!(response.headers()["content-type"], "application/json");
    assert!(response.headers().contains_key("traceparent"));
    assert_eq!(
        response.json::<Value>().await.unwrap()["text"],
        "A small, real file.\n"
    );
    let session: Value = client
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
            .unwrap()
            .contains(&json!("text-preview-v1"))
    );

    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos()
        .to_string();
    for platform in ["ios", "android"] {
        let event = json!({"name":"mobile.request", "platform":platform, "action":"preview_open",
            "trace_id":"12345678901234567890123456789012", "span_id":"1234567890123456",
            "session":new_id().to_string(), "start":now, "end":now, "route":"/files/{id}/preview"});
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
            "Preview tracing must reach OTLP"
        );
    }
    let limit = "é".repeat(MAX_TEXT_PREVIEW_BYTES / 2);
    let cases = [
        ("empty", Vec::new(), 200),
        (
            "unicode",
            "家族 🦀\r\n\t<em>literal</em>".as_bytes().to_vec(),
            200,
        ),
        ("boundary", limit.into_bytes(), 200),
        ("large", vec![b'a'; MAX_TEXT_PREVIEW_BYTES + 1], 413),
        ("binary", vec![0, 1, 255], 415),
        ("invalid-utf8", vec![0xc3], 415),
        ("control", b"before\x1b[31mafter".to_vec(), 415),
    ];
    for (label, bytes, status) in cases {
        let filename = format!("preview-{label}.txt");
        let receipt: Value = client
            .post(format!("{base}/api/v1/files"))
            .header("x-zenbeel-csrf", csrf)
            .header("accept", "application/json")
            .multipart(multipart::Form::new().part(
                "file",
                multipart::Part::bytes(bytes.clone()).file_name(filename.clone()),
            ))
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        let id = receipt["id"].as_str().unwrap();
        let path = config.data_dir.join("blobs").join(format!("{id}.enc"));
        let encrypted = std::fs::read(&path).unwrap();
        let preview = client
            .get(format!("{base}/files/{id}/preview"))
            .send()
            .await
            .unwrap();
        assert_eq!(preview.status(), status, "{label}");
        let body: Value = preview.json().await.unwrap();
        if status == 200 {
            assert_eq!(
                body,
                json!({"id": id, "name":filename, "byte_size":bytes.len(), "text":std::str::from_utf8(&bytes).unwrap()})
            );
        } else {
            assert!(body["error"].as_str().unwrap().contains("Download"));
        }
        assert_eq!(
            std::fs::read(path).unwrap(),
            encrypted,
            "Preview must not rewrite encrypted originals"
        );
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
        client
            .post(format!("{base}/items/{id}/trash"))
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
                .get(format!("{base}/files/{id}/preview"))
                .send()
                .await
                .unwrap()
                .status(),
            404
        );
    }
    assert_eq!(
        client
            .get(format!("{base}/files/{folder}/preview"))
            .send()
            .await
            .unwrap()
            .status(),
        400
    );
    assert_eq!(
        client
            .get(format!("{base}/files/{}/preview", new_id()))
            .send()
            .await
            .unwrap()
            .status(),
        404
    );
    let db = zenbeel_db::Db::initialize(&config.database_url, &config.database_password)
        .await
        .unwrap();
    let foreign = db
        .create_file(
            new_id(),
            new_id(),
            None,
            "other-actor.txt",
            3,
            &content_hash(b"not"),
        )
        .await
        .unwrap();
    assert_eq!(
        client
            .get(format!("{base}/files/{}/preview", foreign.id))
            .send()
            .await
            .unwrap()
            .status(),
        404
    );
    let mismatch = db
        .create_file(
            zenbeel_core::LOCAL_ACTOR,
            new_id(),
            None,
            "mismatched-size.txt",
            1,
            &content_hash(b"whole"),
        )
        .await
        .unwrap();
    zenbeel_storage::Vault::open(&config.data_dir)
        .unwrap()
        .write(mismatch.id, b"whole")
        .unwrap();
    assert_eq!(
        client
            .get(format!("{base}/files/{}/preview", mismatch.id))
            .send()
            .await
            .unwrap()
            .status(),
        500
    );
    assert_eq!(
        client
            .get(format!("{base}/files/{existing}/preview"))
            .header("host", "outside.example")
            .send()
            .await
            .unwrap()
            .status(),
        400
    );

    let receipt: Value = client
        .post(format!("{base}/api/v1/files"))
        .header("x-zenbeel-csrf", csrf)
        .header("accept", "application/json")
        .multipart(multipart::Form::new().part(
            "file",
            multipart::Part::bytes(b"integrity".to_vec()).file_name("preview-integrity.txt"),
        ))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    let id = receipt["id"].as_str().unwrap();
    let path = config.data_dir.join("blobs").join(format!("{id}.enc"));
    let mut encrypted = std::fs::read(&path).unwrap();
    *encrypted.last_mut().unwrap() ^= 1;
    std::fs::write(path, encrypted).unwrap();
    assert_eq!(
        client
            .get(format!("{base}/files/{id}/preview"))
            .send()
            .await
            .unwrap()
            .status(),
        500
    );
}
