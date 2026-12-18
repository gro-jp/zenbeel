// SPDX-License-Identifier: MIT OR Apache-2.0
use axum::{
    Form, Json, Router,
    body::Body,
    extract::{DefaultBodyLimit, MatchedPath, Multipart, Path, Query, Request, State},
    http::{HeaderMap, HeaderValue, Method, StatusCode},
    middleware::{self, Next},
    response::{Html, IntoResponse, Redirect, Response},
    routing::{get, post},
};
use rand::{RngCore, rngs::OsRng};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    path::PathBuf,
    sync::Arc,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};
use tracing::Instrument;
use uuid::Uuid;
use zenbeel_core::{LOCAL_ACTOR, LibraryQuery, MAX_UPLOAD_BYTES, validate_name, validate_size};
use zenbeel_db::Db;
use zenbeel_storage::Vault;

#[derive(Clone)]
pub struct Config {
    pub data_dir: PathBuf,
    pub database_url: String,
    pub database_password: String,
    pub port: u16,
    pub container: bool,
    pub otlp_endpoint: String,
    pub otlp_key: String,
}
struct AppState {
    db: Db,
    vault: Arc<Vault>,
    csrf: String,
    otlp_endpoint: String,
    otlp_key: String,
    client: reqwest::Client,
}
type Shared = Arc<AppState>;
type Result<T> = std::result::Result<T, AppError>;
struct AppError(StatusCode, String);
impl AppError {
    fn invalid(message: impl Into<String>) -> Self {
        Self(StatusCode::BAD_REQUEST, message.into())
    }
    fn internal() -> Self {
        Self(
            StatusCode::INTERNAL_SERVER_ERROR,
            "The operation could not be completed. Please check the service and try again.".into(),
        )
    }
    fn forbidden() -> Self {
        Self(
            StatusCode::FORBIDDEN,
            "Refresh this page before trying again.".into(),
        )
    }
}
impl From<zenbeel_db::Error> for AppError {
    fn from(error: zenbeel_db::Error) -> Self {
        use zenbeel_db::Error;
        let status = match &error {
            Error::NotFound => StatusCode::NOT_FOUND,
            Error::Conflict | Error::NotEmpty | Error::UploadConflict => StatusCode::CONFLICT,
            Error::Invalid(_) => StatusCode::BAD_REQUEST,
            _ => StatusCode::INTERNAL_SERVER_ERROR,
        };
        Self(status, error.to_string())
    }
}
impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        tracing::warn!(status = self.0.as_u16(), "request rejected");
        (self.0, Json(json!({"error": self.1}))).into_response()
    }
}

pub async fn app(config: Config) -> anyhow::Result<Router> {
    let db = Db::initialize(&config.database_url, &config.database_password).await?;
    let vault = Arc::new(Vault::open(&config.data_dir)?);
    let mut token = [0u8; 32];
    OsRng.fill_bytes(&mut token);
    let state = Arc::new(AppState {
        db,
        vault,
        csrf: hex::encode(token),
        otlp_endpoint: config.otlp_endpoint.trim_end_matches('/').to_owned(),
        otlp_key: config.otlp_key,
        client: reqwest::Client::builder()
            .timeout(Duration::from_secs(5))
            .build()?,
    });
    Ok(Router::new()
        .route("/", get(index))
        .route(
            "/healthz",
            get(|| async { Json(json!({"status":"ok", "version":env!("CARGO_PKG_VERSION")})) }),
        )
        .route("/readyz", get(ready))
        .route("/api/v1/session", get(session))
        .route("/api/v1/items", get(items))
        .route("/api/v1/folders", post(create_folder))
        .route("/api/v1/files", post(upload))
        .route("/items/{id}/rename", post(rename))
        .route("/items/{id}/move", post(move_file))
        .route("/items/{id}/trash", post(trash))
        .route("/items/{id}/restore", post(restore))
        .route("/files/{id}/download", get(download))
        .route("/files/{id}/preview", get(text_preview))
        .route("/assets/{name}", get(asset))
        .route("/favicon.svg", get(favicon))
        .route("/api/v1/rum", post(rum).layer(DefaultBodyLimit::max(8192)))
        .fallback(|| async { AppError(StatusCode::NOT_FOUND, "Page not found".into()) })
        .layer(DefaultBodyLimit::max(MAX_UPLOAD_BYTES + 65536))
        .layer(middleware::from_fn_with_state(
            state.clone(),
            request_context,
        ))
        .with_state(state))
}

async fn request_context(State(_state): State<Shared>, request: Request, next: Next) -> Response {
    let route = request
        .extensions()
        .get::<MatchedPath>()
        .map(|p| p.as_str().to_owned())
        .unwrap_or_else(|| "unmatched".into());
    let span = tracing::info_span!("http.request", otel.kind="server", http.request.method=%request.method(), http.route=%route,
        http.response.status_code=tracing::field::Empty, rum.sessionId=tracing::field::Empty);
    zenbeel_telemetry::parent(&span, request.headers());
    if let Some(session) = request
        .headers()
        .get("baggage")
        .and_then(|h| h.to_str().ok())
        .and_then(|b| {
            b.split(',')
                .find_map(|part| part.trim().strip_prefix("rum.sessionId="))
        })
        .and_then(|s| Uuid::parse_str(s).ok())
    {
        span.record("rum.sessionId", session.to_string());
    }
    let started = Instant::now();
    let trace = zenbeel_telemetry::traceparent(&span);
    let host = request
        .headers()
        .get("host")
        .and_then(|h| h.to_str().ok())
        .unwrap_or("");
    let authority = host.parse::<axum::http::uri::Authority>().ok();
    let host_ok = !host.contains('@')
        && authority
            .as_ref()
            .is_some_and(|a| matches!(a.host(), "127.0.0.1" | "localhost" | "[::1]" | "::1"));
    let origin_ok = request
        .headers()
        .get("origin")
        .is_none_or(|origin| origin.to_str().ok() == Some(format!("http://{host}").as_str()));
    let unsafe_method = !matches!(
        *request.method(),
        Method::GET | Method::HEAD | Method::OPTIONS
    );
    let mut response = if !host_ok {
        AppError::invalid("Only local workspace addresses are accepted").into_response()
    } else if unsafe_method
        && (!origin_ok
            || request
                .headers()
                .get("sec-fetch-site")
                .is_some_and(|v| v == "cross-site"))
    {
        AppError::forbidden().into_response()
    } else {
        next.run(request).instrument(span.clone()).await
    };
    span.record("http.response.status_code", response.status().as_u16());
    zenbeel_telemetry::record_request(
        &route,
        response.status().as_u16(),
        started.elapsed().as_secs_f64(),
    );
    let headers = response.headers_mut();
    headers.insert(
        "traceparent",
        HeaderValue::from_str(&trace).expect("traceparent is ASCII"),
    );
    headers.insert(
        "server-timing",
        HeaderValue::from_str(&format!("traceparent;desc=\"{trace}\""))
            .expect("traceparent is ASCII"),
    );
    headers.insert(
        "x-content-type-options",
        HeaderValue::from_static("nosniff"),
    );
    headers.insert("referrer-policy", HeaderValue::from_static("same-origin"));
    headers.insert("content-security-policy", HeaderValue::from_static("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"));
    headers.insert(
        "permissions-policy",
        HeaderValue::from_static("camera=(), microphone=(), geolocation=()"),
    );
    if !headers.contains_key("cache-control") {
        headers.insert("cache-control", HeaderValue::from_static("no-store"));
    }
    response
}
fn check_csrf(state: &AppState, headers: &HeaderMap, form: Option<&str>) -> Result<()> {
    let provided = headers
        .get("x-zenbeel-csrf")
        .and_then(|h| h.to_str().ok())
        .or(form)
        .unwrap_or("");
    use subtle::ConstantTimeEq;
    if provided.as_bytes().ct_eq(state.csrf.as_bytes()).into() {
        Ok(())
    } else {
        Err(AppError::forbidden())
    }
}
fn is_partial(headers: &HeaderMap) -> bool {
    headers.get("hx-request").is_some_and(|v| v == "true")
}
fn wants_json(headers: &HeaderMap) -> bool {
    headers
        .get("accept")
        .and_then(|v| v.to_str().ok())
        .is_some_and(|v| v.contains("application/json"))
}
async fn index(
    State(state): State<Shared>,
    Query(query): Query<LibraryQuery>,
    headers: HeaderMap,
) -> Result<Html<String>> {
    let library = state.db.library(LOCAL_ACTOR, &query).await?;
    Ok(Html(
        zenbeel_web_ui::render(&library, &state.csrf, is_partial(&headers), None).into_string(),
    ))
}
async fn items(
    State(state): State<Shared>,
    Query(query): Query<LibraryQuery>,
) -> Result<Json<zenbeel_core::Library>> {
    Ok(Json(state.db.library(LOCAL_ACTOR, &query).await?))
}
async fn session(State(state): State<Shared>) -> Json<Value> {
    Json(
        json!({"mode":"local", "csrf":state.csrf, "version":env!("CARGO_PKG_VERSION"), "capabilities":["upload-idempotency-v1", "text-preview-v1"]}),
    )
}
async fn ready(State(state): State<Shared>) -> Result<Json<Value>> {
    state.db.health().await.map_err(|_| {
        AppError(
            StatusCode::SERVICE_UNAVAILABLE,
            "Database is unavailable".into(),
        )
    })?;
    Ok(Json(json!({"status":"ready"})))
}
#[derive(Default, Deserialize)]
struct Action {
    csrf: Option<String>,
    name: Option<String>,
    folder: Option<String>,
    return_folder: Option<String>,
    return_trash: Option<bool>,
}
fn folder_id(raw: Option<&str>) -> Result<Option<Uuid>> {
    match raw.filter(|v| !v.is_empty()) {
        Some(value) => Uuid::parse_str(value)
            .map(Some)
            .map_err(|_| AppError::invalid("Invalid folder")),
        None => Ok(None),
    }
}
impl Action {
    fn query(&self) -> Result<LibraryQuery> {
        Ok(LibraryQuery {
            folder: folder_id(self.return_folder.as_deref())?,
            trash: self.return_trash.unwrap_or(false),
            ..Default::default()
        })
    }
}
async fn finish(
    state: &AppState,
    headers: &HeaderMap,
    query: LibraryQuery,
    value: Value,
    message: &str,
) -> Result<Response> {
    if wants_json(headers) {
        return Ok(Json(value).into_response());
    }
    if is_partial(headers) {
        let library = state.db.library(LOCAL_ACTOR, &query).await?;
        return Ok(Html(
            zenbeel_web_ui::render(&library, &state.csrf, true, Some(message)).into_string(),
        )
        .into_response());
    }
    let url = if query.trash {
        "/?trash=true".into()
    } else if let Some(folder) = query.folder {
        format!("/?folder={folder}")
    } else {
        "/".into()
    };
    Ok(Redirect::to(&url).into_response())
}
async fn create_folder(
    State(state): State<Shared>,
    headers: HeaderMap,
    Form(form): Form<Action>,
) -> Result<Response> {
    check_csrf(&state, &headers, form.csrf.as_deref())?;
    let folder = state
        .db
        .create_folder(LOCAL_ACTOR, form.name.as_deref().unwrap_or(""))
        .await?;
    finish(
        &state,
        &headers,
        LibraryQuery::default(),
        json!(folder),
        "Your new folder is ready.",
    )
    .await
}
async fn upload(
    State(state): State<Shared>,
    headers: HeaderMap,
    mut multipart: Multipart,
) -> Result<Response> {
    let mut csrf = None;
    let mut folder = None;
    let mut file = None;
    while let Some(field) = multipart
        .next_field()
        .await
        .map_err(|_| AppError::invalid("The upload is invalid or exceeds 25 MiB"))?
    {
        match field.name().unwrap_or("") {
            "csrf" => {
                csrf = Some(
                    field
                        .text()
                        .await
                        .map_err(|_| AppError::invalid("Invalid form"))?,
                )
            }
            "folder" => {
                folder = folder_id(Some(
                    &field
                        .text()
                        .await
                        .map_err(|_| AppError::invalid("Invalid folder"))?,
                ))?
            }
            "file" => {
                if file.is_some() {
                    return Err(AppError::invalid("Upload one file at a time"));
                }
                let name =
                    validate_name(field.file_name().unwrap_or("")).map_err(AppError::invalid)?;
                let bytes = field
                    .bytes()
                    .await
                    .map_err(|_| AppError::invalid("The file exceeds the 25 MiB upload limit"))?;
                validate_size(bytes.len()).map_err(AppError::invalid)?;
                file = Some((name, bytes));
            }
            _ => return Err(AppError::invalid("Unknown upload field")),
        }
    }
    check_csrf(&state, &headers, csrf.as_deref())?;
    let (name, bytes) = file.ok_or_else(|| AppError::invalid("Choose a file to upload"))?;
    let size = bytes.len() as i64;
    let keys: Vec<_> = headers.get_all("idempotency-key").iter().collect();
    let request = match keys.as_slice() {
        [] => Uuid::new_v4(), // Older clients retain their one-request behavior.
        [value] => value
            .to_str()
            .ok()
            .filter(|value| value.len() == 36)
            .and_then(|value| Uuid::parse_str(value).ok())
            .ok_or_else(|| AppError::invalid("Idempotency-Key must contain one UUID"))?,
        _ => return Err(AppError::invalid("Idempotency-Key must contain one UUID")),
    };
    let metadata = zenbeel_db::FileUpload {
        parent: folder,
        name,
        size,
        hash: zenbeel_core::content_hash(&bytes),
    };
    let pending = state
        .db
        .begin_upload(LOCAL_ACTOR, request, &metadata)
        .await?;
    let id = pending.item().id;
    let replayed = pending.is_replay();
    if !replayed {
        let vault = state.vault.clone();
        let span = tracing::Span::current();
        tokio::task::spawn_blocking(move || span.in_scope(|| vault.write_or_verify(id, &bytes)))
            .await
            .map_err(|_| AppError::internal())?
            .map_err(|_| AppError::internal())?;
    }
    // A failed COMMIT acknowledgement may still mean success. Keep the encrypted
    // blob: the same request identity verifies/reuses it after a rollback or crash.
    let item = pending.commit().await?;
    tracing::info!(item.id=%id, byte_size=size, replayed, "upload completed");
    finish(
        &state,
        &headers,
        LibraryQuery {
            folder,
            ..Default::default()
        },
        json!(item),
        "File uploaded. A little more organized.",
    )
    .await
}
async fn rename(
    State(state): State<Shared>,
    Path(id): Path<Uuid>,
    headers: HeaderMap,
    Form(form): Form<Action>,
) -> Result<Response> {
    check_csrf(&state, &headers, form.csrf.as_deref())?;
    let query = form.query()?;
    state
        .db
        .rename(LOCAL_ACTOR, id, form.name.as_deref().unwrap_or(""))
        .await?;
    finish(&state, &headers, query, json!({"ok":true}), "Name updated.").await
}
async fn move_file(
    State(state): State<Shared>,
    Path(id): Path<Uuid>,
    headers: HeaderMap,
    Form(form): Form<Action>,
) -> Result<Response> {
    check_csrf(&state, &headers, form.csrf.as_deref())?;
    let query = form.query()?;
    state
        .db
        .move_file(LOCAL_ACTOR, id, folder_id(form.folder.as_deref())?)
        .await?;
    finish(
        &state,
        &headers,
        query,
        json!({"ok":true}),
        "File moved to its new home.",
    )
    .await
}
async fn trash(
    State(state): State<Shared>,
    Path(id): Path<Uuid>,
    headers: HeaderMap,
    Form(form): Form<Action>,
) -> Result<Response> {
    check_csrf(&state, &headers, form.csrf.as_deref())?;
    let query = form.query()?;
    state.db.trash(LOCAL_ACTOR, id).await?;
    finish(
        &state,
        &headers,
        query,
        json!({"ok":true}),
        "Moved to Trash. You can restore it any time.",
    )
    .await
}
async fn restore(
    State(state): State<Shared>,
    Path(id): Path<Uuid>,
    headers: HeaderMap,
    Form(form): Form<Action>,
) -> Result<Response> {
    check_csrf(&state, &headers, form.csrf.as_deref())?;
    let query = form.query()?;
    state.db.restore(LOCAL_ACTOR, id).await?;
    finish(
        &state,
        &headers,
        query,
        json!({"ok":true}),
        "File restored to your library.",
    )
    .await
}
#[tracing::instrument(skip_all, name = "text.preview")]
async fn text_preview(
    State(state): State<Shared>,
    Path(id): Path<Uuid>,
) -> Result<Json<zenbeel_core::TextPreview>> {
    let item = state.db.get(LOCAL_ACTOR, id).await?;
    let hash = item
        .blake3_hash
        .ok_or_else(|| AppError::invalid("Folders do not have a text preview"))?;
    let too_large = || {
        AppError(
            StatusCode::PAYLOAD_TOO_LARGE,
            "Text previews are limited to 256 KiB. Download the original to open this file.".into(),
        )
    };
    if item.byte_size > zenbeel_core::MAX_TEXT_PREVIEW_BYTES as i64 {
        return Err(too_large());
    }
    let vault = state.vault.clone();
    let span = tracing::Span::current();
    let bytes = tokio::task::spawn_blocking(move || span.in_scope(|| vault.read(id, &hash)))
        .await
        .map_err(|_| AppError::internal())?
        .map_err(|_| AppError::internal())?;
    if bytes.len() as i64 != item.byte_size {
        return Err(AppError::internal());
    }
    let text = zenbeel_core::preview_text(&bytes).map_err(|error| match error {
        zenbeel_core::TextPreviewError::TooLarge => too_large(),
        zenbeel_core::TextPreviewError::Unsupported => AppError(StatusCode::UNSUPPORTED_MEDIA_TYPE,
            "This file is not supported UTF-8 text. Download the original to open it in another app.".into()),
    })?;
    Ok(Json(zenbeel_core::TextPreview {
        id,
        name: item.name,
        byte_size: item.byte_size,
        text: text.to_owned(),
    }))
}

async fn download(State(state): State<Shared>, Path(id): Path<Uuid>) -> Result<Response> {
    let item = state.db.get(LOCAL_ACTOR, id).await?;
    let hash = item
        .blake3_hash
        .ok_or_else(|| AppError::invalid("Folders cannot be downloaded"))?;
    let vault = state.vault.clone();
    let span = tracing::Span::current();
    let bytes = tokio::task::spawn_blocking(move || span.in_scope(|| vault.read(id, &hash)))
        .await
        .map_err(|_| AppError::internal())?
        .map_err(|_| AppError::internal())?;
    let name: String = item
        .name
        .bytes()
        .map(|b| {
            if b.is_ascii_alphanumeric() || b"-._".contains(&b) {
                (b as char).to_string()
            } else {
                format!("%{b:02X}")
            }
        })
        .collect();
    let mut response = Response::new(Body::from(bytes));
    response.headers_mut().insert(
        "content-type",
        HeaderValue::from_static("application/octet-stream"),
    );
    response.headers_mut().insert(
        "content-disposition",
        HeaderValue::from_str(&format!("attachment; filename*=UTF-8''{name}"))
            .map_err(|_| AppError::internal())?,
    );
    Ok(response)
}
async fn asset(Path(name): Path<String>) -> Result<Response> {
    let path = format!("/assets/{name}");
    let (_, mime, bytes) = zenbeel_web_ui::ASSETS
        .iter()
        .find(|(url, _, _)| *url == path)
        .ok_or_else(|| AppError(StatusCode::NOT_FOUND, "Asset not found".into()))?;
    Ok((
        [
            ("content-type", *mime),
            ("cache-control", "public, max-age=31536000, immutable"),
        ],
        *bytes,
    )
        .into_response())
}
async fn favicon() -> impl IntoResponse {
    (
        [("content-type", "image/svg+xml")],
        "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 32 32\"><rect width=\"32\" height=\"32\" rx=\"8\" fill=\"#183e37\"/><path d=\"M9 10h14L9 22h14M9 16h14\" fill=\"none\" stroke=\"#e8ab79\" stroke-width=\"2\"/></svg>",
    )
}
#[derive(Deserialize)]
struct Rum {
    name: String,
    trace_id: String,
    span_id: String,
    session: String,
    start: String,
    end: String,
    route: String,
    parent_id: Option<String>,
    platform: Option<String>,
    action: Option<String>,
}
async fn rum(
    State(state): State<Shared>,
    headers: HeaderMap,
    Json(event): Json<Rum>,
) -> Result<StatusCode> {
    check_csrf(&state, &headers, None)?;
    let hex_id = |s: &str, len| {
        s.len() == len && s.bytes().all(|b| b.is_ascii_hexdigit()) && s.bytes().any(|b| b != b'0')
    };
    let allowed = [
        "browser.request",
        "browser.htmx.swap",
        "browser.navigation",
        "browser.error",
        "mobile.request",
        "mobile.action",
        "mobile.screen",
    ];
    let platform = event.platform.as_deref().unwrap_or("web");
    let mobile = matches!(platform, "ios" | "android");
    let actions = [
        "library",
        "trash",
        "settings",
        "transfers",
        "transfer_queued",
        "transfer_resume",
        "transfer_select",
        "search",
        "refresh",
        "new_folder",
        "new_note",
        "import_file",
        "import_batch",
        "import_skip",
        "import_cancel",
        "import_pause",
        "import_continue",
        "import_read_failed",
        "import_photo",
        "scan",
        "scanner",
        "scan_capture",
        "scan_page_added",
        "scan_review",
        "scan_rotate",
        "scan_move_earlier",
        "scan_move_later",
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
        "clear_name",
        "cancel",
        "open_item",
        "rename",
        "move",
        "restore",
        "share",
        "preview_open",
        "preview_close",
        "preview_failed",
        "text_preview",
        "connect",
        "background",
        "foreground",
    ];
    let routes = [
        "/",
        "/api/v1/folders",
        "/api/v1/files",
        "/api/v1/items",
        "/api/v1/session",
        "/items/{id}/rename",
        "/items/{id}/move",
        "/items/{id}/trash",
        "/items/{id}/restore",
        "/files/{id}/download",
        "/files/{id}/preview",
    ];
    let start = event
        .start
        .parse::<u64>()
        .map_err(|_| AppError::invalid("Invalid timestamp"))?;
    let end = event
        .end
        .parse::<u64>()
        .map_err(|_| AppError::invalid("Invalid timestamp"))?;
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| AppError::internal())?
        .as_nanos() as u64;
    if !allowed.contains(&event.name.as_str())
        || !matches!(platform, "web" | "ios" | "android")
        || event.name.starts_with("mobile.") != mobile
        || event
            .action
            .as_ref()
            .is_some_and(|action| !actions.contains(&action.as_str()))
        || !routes.contains(&event.route.as_str())
        || !hex_id(&event.trace_id, 32)
        || !hex_id(&event.span_id, 16)
        || event.parent_id.as_ref().is_some_and(|id| !hex_id(id, 16))
        || Uuid::parse_str(&event.session).is_err()
        || start > end
        || end > now + 5_000_000_000
        || now.saturating_sub(start) > 3_600_000_000_000
    {
        return Err(AppError::invalid("Invalid telemetry event"));
    }
    let mut span = json!({"traceId":event.trace_id, "spanId":event.span_id, "name":event.name, "kind":1,
        "startTimeUnixNano":event.start, "endTimeUnixNano":event.end,
        "attributes":[{"key":"rum.sessionId","value":{"stringValue":event.session}}, {"key":"session.id","value":{"stringValue":event.session}}, {"key":"http.route","value":{"stringValue":event.route}}]});
    if let Some(parent) = event.parent_id {
        span["parentSpanId"] = json!(parent);
    }
    if let Some(action) = &event.action {
        span["attributes"]
            .as_array_mut()
            .expect("attributes is an array")
            .push(json!({"key":"ui.action", "value":{"stringValue":action}}));
    }
    let service = format!("zenbeel-{platform}");
    let payload = json!({"resourceSpans":[{"resource":{"attributes":[{"key":"service.name","value":{"stringValue":service}}, {"key":"client.platform","value":{"stringValue":platform}}]},"scopeSpans":[{"scope":{"name":"zenbeel.rum"},"spans":[span]}]}]});
    let response = state
        .client
        .post(format!("{}/v1/traces", state.otlp_endpoint))
        .header("authorization", &state.otlp_key)
        .json(&payload)
        .send()
        .await
        .map_err(|_| {
            AppError(
                StatusCode::BAD_GATEWAY,
                "Telemetry collector is unavailable".into(),
            )
        })?;
    if !response.status().is_success() {
        return Err(AppError(
            StatusCode::BAD_GATEWAY,
            "Telemetry collector rejected the event".into(),
        ));
    }
    zenbeel_telemetry::record_client_event(
        platform,
        &event.name,
        (end - start) as f64 / 1_000_000_000.0,
    );
    tracing::info!(client.platform = platform, client.event = %event.name, rum.sessionId = %event.session, "client event collected");
    Ok(StatusCode::ACCEPTED)
}
