# Zenbeel (زنبیل)

[![CI](https://github.com/gro-jp/zenbeel/actions/workflows/ci.yml/badge.svg)](https://github.com/gro-jp/zenbeel/actions/workflows/ci.yml)

A self-hosted personal file library. Keep files in your own workspace, organize them into folders, and download the originals whenever you need them.

**v0.0.5** adds explicit upload Retry in the native Android and iOS previews. An unconfirmed upload stays in memory while the app remains open; retrying preserves its original bytes and destination without duplicating a file already saved. Android supports scans of up to five pages, with page review and removal before saving one PDF. Zenbeel includes native SwiftUI and Kotlin/Compose mobile previews alongside the Rust server and responsive HARM web interface. It supports single-level folders, one-file uploads up to 25 MiB, filename search, rename, move, download, trash, and restore. PostgreSQL stores metadata with forced row-level security; originals are envelope-encrypted with XChaCha20-Poly1305 and checked with BLAKE3. Browser, HTTP, database, storage and native upload activity emits OpenTelemetry to the included ClickStack service. See the [mobile guide](docs/mobile.md) and [upload retry contract](docs/upload-retries.md).

**Local workspace only:** authentication is intentionally deferred to an external Keycloak integration. Native and Docker HTTP ports bind to loopback; Kubernetes uses ClusterIP and loopback port forwarding. Use an SSH tunnel for a remote server. Everyone who can reach the app has access to this workspace.

## Install

Download the installer from the [release](https://github.com/gro-jp/zenbeel/releases/tag/v0.0.5), inspect it, and run:

```sh
curl -fL https://github.com/gro-jp/zenbeel/releases/download/v0.0.5/install.sh -o install-zenbeel.sh
sh install-zenbeel.sh
```

Then open **http://127.0.0.1:7140**. The installer verifies release checksums, downloads the correct binary, generates credentials/configuration, starts PostgreSQL and ClickStack, and registers a Linux systemd service or macOS launch agent. macOS supports Intel and Apple Silicon; Linux supports x64 and ARM64 on systemd distributions supported by Docker Engine. macOS uses a dedicated Colima profile without switching your default Docker context. Allow about 6 GiB of memory and space for container images and your files.

Choose an alternative deployment with the same installer:

```sh
sh install-zenbeel.sh --mode docker
sh install-zenbeel.sh --mode k8s
```

Docker and Kubernetes use release container archives; no registry account is required. Kubernetes creates an isolated kind cluster and kubeconfig by default, applies the generated manifests, and starts a loopback port forward. Existing clusters can use the [Kubernetes installer](docs/install.md#kubernetes). See the [installation guide](docs/install.md) for service control, backups, upgrades and remote access.

## Native apps

The [mobile guide](docs/mobile.md) covers the Android development APK, iOS simulator bundle, native builds and required Maestro/Appium tests. Both apps support library operations, system import/share, and basic document capture. Store distribution, background sync and remote authentication remain future work.

## Build and test

Install Rust from `rust-toolchain.toml`, Python 3.11+, Docker Engine and Compose. The application has no Node.js runtime, package manifest or frontend build pipeline.

```sh
docker compose -f deploy/compose.yaml up -d
cargo run -p zenbeel-server
# Open http://127.0.0.1:7140
```

```sh
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo deny check licenses
cargo xtask codegen --check
cargo test --locked --workspace --lib --bins
bash tests/integration/rust/run.sh
bash tests/integration/harm/run.sh
bash tests/e2e/rust/run.sh
bash tests/e2e/playwright/run.sh
python3 -m unittest discover -s tests -v
```

Tests cover the real database, encryption/tamper boundaries, HTTP protections, graceful shutdown, all three browser engines, correlated ClickStack telemetry, installer configuration, release counters and artifact integrity. CI also builds all four native targets and exercises Docker and Kubernetes installations. [CI details](docs/ci.md).

## Scope and community

The [v0.0.1 plan](docs/v0.0.1-plan.md) defines the server baseline; the [mobile guide](docs/mobile.md) defines the v0.0.5 preview. Keycloak, multi-user sharing, background mobile sync, OCR, accounting, content search, AI sorting, nested folders and large/resumable uploads remain on the [roadmap](docs/roadmap.md). Specification documents describe future architecture, not shipping functionality. Trashed files remain recoverable; permanent deletion is not available yet.

`main` is protected, including for administrators. Changes require PRs and the successful, up-to-date **Merge gate**. Source branches are deleted after merging. Releases use a base-100 sequential counter: `v0.0.1` … `v0.0.99`, `v0.1.0` … ([policy](docs/releases.md)). Repository settings and all deployment configuration are versioned under `deploy/`.

[Contribute](CONTRIBUTING.md) · [Discussions](https://github.com/gro-jp/zenbeel/discussions) · [Issues](https://github.com/gro-jp/zenbeel/issues/new/choose) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Support](SUPPORT.md)

Original Zenbeel code is dual-licensed **MIT OR Apache-2.0**, at your choice. See [LICENSE](LICENSE), [LICENSE-MIT](LICENSE-MIT), [LICENSE-APACHE](LICENSE-APACHE) and [third-party notices](THIRD_PARTY_NOTICES.md). [Trademark guidance](TRADEMARK.md) is separate from the software licenses.
