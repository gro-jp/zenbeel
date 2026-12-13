# Contributing to Zenbeel

Zenbeel implements a local Rust/HARM file library with native Android and iOS previews. Documentation reviews, tests, accessible design improvements and focused implementation proposals are welcome.

## Start here

- Read the [README](README.md), [engineering constitution](AGENTS.md), and the
  relevant [specification](docs/specs/00_MASTER_ARCHITECTURE.md).
- Follow the [Code of Conduct](CODE_OF_CONDUCT.md).
- Search existing [issues](https://github.com/gro-jp/zenbeel/issues) before opening
  a bug report or feature proposal. Discuss substantial architecture changes first.
- Use [private vulnerability reporting](SECURITY.md) for security issues.

## Branches and pull requests

`main` is protected. All changes, including maintainer changes, go through a
short-lived branch and pull request. Direct pushes, force pushes, and deletion
of `main` are blocked. CI starts automatically for every PR and the required
`Merge gate` must pass before merging. Merged source branches are deleted
automatically in this repository; contributors may delete their fork branches.
`main` is the single source of truth. Publish a focused branch and PR on GitHub
for each milestone. Merge and delete it before starting the next milestone from
updated `main`; do not keep long-running feature, integration, or release branches.

1. Fork the repository or create a branch if you have write access.
2. Keep the change focused; explain the problem and resulting behavior in the PR.
3. Add meaningful tests before domain, ACL, parser, or API implementation changes.
4. Update documentation and the `Unreleased` section of [CHANGELOG.md](CHANGELOG.md).
5. Review your diff, resolve feedback, and wait for the complete CI gate.

Maintainers use squash merges. External approval is welcome but is not required
for the sole maintainer's own PRs; PR review and passing CI remain required.

## Local checks

Python 3.11 or later and Git run the repository automation checks:

```sh
python3 scripts/check_repository.py
python3 -m unittest discover -s tests -v
python3 scripts/release_version.py
git diff --check
docker compose -f deploy/compose.yaml config --quiet
```

The Compose command validates configuration without starting services. Workflow
changes should also pass `actionlint .github/workflows/*.yml`.

Once the Rust workspace exists, install the pinned toolchain from `mise.toml`,
commit `Cargo.lock`, and run:

```sh
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
cargo deny check licenses
cargo xtask codegen --check
```

Read [the CI contract](docs/ci.md) before adding a crate, web application, or
mobile target. Adding an application activates its test lanes; a missing test
harness fails CI. Native/mobile/browser tests must exercise the real application.
Use synthetic fixtures and never commit private photos, credentials, or personal
documents. Every new request or user action must carry the required telemetry.

## Stack and dependencies

The application uses Rust, HARM, browser-native JavaScript/CSS, native SwiftUI,
and Kotlin/Jetpack Compose. There is no Node.js application build, heavy SPA,
WebView, React Native, Flutter, or proprietary scanner SDK. Test infrastructure
may run the requested Appium server and browser automation tools separately from
the application; it must not introduce an npm project into this repository.

All workspace crates declare `license = "MIT OR Apache-2.0"` or inherit that
value from the workspace. Dependencies require compatible permissive licenses
and must pass `cargo deny check licenses`; adding an exception to `deny.toml`
requires maintainer review. Preserve third-party license notices.

## Contribution licensing

By intentionally submitting a contribution, you agree to license your original
contribution under **MIT OR Apache-2.0**, at the recipient's option. You retain
your copyright. Submit only work you have the right to contribute under those
terms and identify any third-party material. No separate CLA is required.

Add `SPDX-License-Identifier: MIT OR Apache-2.0` to new source and script files
using their native comment syntax. The repository-wide [license](LICENSE)
covers documentation, configuration, and assets as well.

## Releases

Versions are sequential counters, not SemVer compatibility promises. See
[the release policy](docs/releases.md). A version-changing PR triggers publication
only after the protected main commit passes the complete CI and deployment gates.

Application changes also require the Rust, PostgreSQL, browser and license checks listed in [README](README.md). Write a failing behavioral test before implementing domain, parser, API or installer logic. Include the regression test with the fix. CI builds every supported release target and exercises Docker/Kubernetes installations; do not weaken these gates to merge a change.

Native app changes must include failing tests before behavior changes, then pass their unit, API integration, native instrumentation, Maestro and Appium suites. See [mobile development](docs/mobile.md) for the pinned toolchains and isolated device setup. Retain upstream notices when updating Android dependencies and regenerate the checked-in license inventory.
