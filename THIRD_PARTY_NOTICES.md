<!-- SPDX-License-Identifier: MIT OR Apache-2.0 -->
# Third-party notices

Original Zenbeel code is licensed under `MIT OR Apache-2.0`. Third-party code retains its own copyright and license.

- HTMX 4.0.2, copyright Big Sky Software: BSD Zero-Clause. Vendored license: `crates/zenbeel-web-ui/assets/vendor/htmx.LICENSE`; release copy: `licenses/htmx-4.0.2-LICENSE`.
- Public CA certificate data in `webpki-root-certs` uses [CDLA-Permissive-2.0](https://cdla.dev/permissive-2-0/); its complete agreement is retained in the applicable release license inventory.
- Rust dependencies are locked in `Cargo.lock` and checked by `cargo deny check licenses`. Every native release includes `licenses/inventory.json` and the upstream license/notice files from the resolved runtime/build crate sources for that target. Notices omitted from published crate archives are preserved under `third_party/licenses`, with exact upstream commit URLs and SHA-256 hashes. Permissive alternatives are selected for multi-license dependencies; no GPL/LGPL alternative is used.
- PostgreSQL/pgvector, ClickStack/ClickHouse, Docker/Moby, Colima, Kubernetes and kind are separate system services/tools, downloaded from their upstream distributors. Their licenses remain with those distributions. They are not relicensed by Zenbeel.
- The macOS CI database fixture builds checksum-pinned PostgreSQL 17.12 from its official source archive. Its PostgreSQL License is preserved as `COPYRIGHT` beside the cached tools; this fixture is not bundled into Zenbeel release archives.
- Android runtime dependencies, including Apache-2.0 Tink for upload encryption, and their preserved upstream notices are inventoried in `apps/android/app/src/main/assets/third-party/inventory.json` and bundled in the APK. `scripts/mobile/licenses.py --check` fails on an unreviewed or restricted runtime license. The generated Gradle wrapper is Apache-2.0 software from Gradle, Inc.; its notices are retained in the wrapper scripts/JAR.
- Swift uses system frameworks, the original local ZenbeelKit package, and ISC-licensed Swift-Sodium/libsodium for upload encryption. The exact source revision, bundled binary hashes and preserved notices are recorded in `apps/ios/Zenbeel/ThirdParty/inventory.json`. `scripts/mobile/ios_licenses.py` verifies that inventory against the pinned checkout; the `ThirdParty` folder is included in the distributed app. Packaging checks the required notices inside both native applications.
- macOS, Linux distribution packages, and certificate trust stores are supplied by the operating system. No proprietary mobile scanner SDK is included.

CI checks the native application dependency graph against `deny.toml`; bundled dependency licenses must be retained when redistributing binary archives.
