// SPDX-License-Identifier: MIT OR Apache-2.0
use anyhow::{Context, Result};
use std::{
    env,
    net::{IpAddr, Ipv4Addr, SocketAddr},
    path::PathBuf,
};
use zenbeel_server::Config;

#[tokio::main]
async fn main() -> Result<()> {
    let args: Vec<String> = env::args().skip(1).collect();
    match args.as_slice() {
        [arg] if arg == "--version" => {
            println!("zenbeel-server {}", env!("CARGO_PKG_VERSION"));
            return Ok(());
        }
        [arg] if arg == "--help" => {
            println!(
                "Zenbeel local file library\n\nUsage: zenbeel-server [--version | --healthcheck]\n\nConfiguration: ZENBEEL_DATA_DIR, DATABASE_URL, ZENBEEL_DB_PASSWORD, ZENBEEL_PORT,\nOTEL_EXPORTER_OTLP_HTTP_ENDPOINT, ZENBEEL_OTLP_KEY. See docs/install.md."
            );
            return Ok(());
        }
        [arg] if arg == "--healthcheck" => {
            let port = env::var("ZENBEEL_PORT").unwrap_or_else(|_| "7140".into());
            reqwest::Client::new()
                .get(format!("http://127.0.0.1:{port}/readyz"))
                .send()
                .await?
                .error_for_status()?;
            return Ok(());
        }
        [] => {}
        _ => anyhow::bail!("Unknown argument; run zenbeel-server --help"),
    }
    let config = Config {
        data_dir: PathBuf::from(env::var("ZENBEEL_DATA_DIR").unwrap_or_else(|_| ".zenbeel".into())),
        database_url: env::var("DATABASE_URL")
            .unwrap_or_else(|_| "postgres://zenbeel:zenbeel_dev_pw@127.0.0.1:5432/zenbeel".into()),
        database_password: env::var("ZENBEEL_DB_PASSWORD")
            .unwrap_or_else(|_| "zenbeel_test_app_pw".into()),
        port: env::var("ZENBEEL_PORT")
            .unwrap_or_else(|_| "7140".into())
            .parse()
            .context("ZENBEEL_PORT must be a valid port")?,
        container: env::var("ZENBEEL_CONTAINER").is_ok_and(|v| v == "1"),
        otlp_endpoint: env::var("OTEL_EXPORTER_OTLP_HTTP_ENDPOINT")
            .unwrap_or_else(|_| "http://127.0.0.1:4318".into()),
        otlp_key: env::var("ZENBEEL_OTLP_KEY").unwrap_or_else(|_| "zenbeel-dev-telemetry".into()),
    };
    let telemetry = zenbeel_telemetry::Telemetry::init(&config.otlp_endpoint, &config.otlp_key)?;
    let address = SocketAddr::new(
        IpAddr::V4(if config.container {
            Ipv4Addr::UNSPECIFIED
        } else {
            Ipv4Addr::LOCALHOST
        }),
        config.port,
    );
    let router = zenbeel_server::app(config).await?;
    let listener = tokio::net::TcpListener::bind(address).await?;
    tracing::info!(version=env!("CARGO_PKG_VERSION"), %address, "Zenbeel local workspace is ready");
    axum::serve(listener, router)
        .with_graceful_shutdown(async {
            #[cfg(unix)]
            {
                let mut terminate =
                    tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
                        .expect("register SIGTERM handler");
                tokio::select! { _ = tokio::signal::ctrl_c() => {}, _ = terminate.recv() => {} }
            }
            #[cfg(not(unix))]
            let _ = tokio::signal::ctrl_c().await;
        })
        .await?;
    telemetry.shutdown();
    Ok(())
}
