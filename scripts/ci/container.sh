#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail
version=$(cat VERSION)
arch=$(uname -m)
case "$arch" in x86_64) target=x86_64-unknown-linux-musl; image_arch=amd64 ;; aarch64|arm64) target=aarch64-unknown-linux-musl; image_arch=arm64 ;; *) exit 1 ;; esac
cargo build --locked --release --target "$target" -p zenbeel-server
python3 scripts/package.py --target "$target"
docker build -f deploy/install/Dockerfile -t "zenbeel:v$version" artifacts/container
# Generate secrets and apply exactly the shipped installer configuration.
work=$(mktemp -d)
export ZENBEEL_PROJECT="zenbeel-ci-${RANDOM}-${RANDOM}"
python3 scripts/install/install.py --mode docker --skip-dependencies --prefix "$PWD/artifacts/container" --root "$work" --port 7143
cleanup() {
    python3 - "$work" "$PWD/artifacts/container" <<'PYDOWN'
import sys
from pathlib import Path
sys.path.insert(0, 'scripts/install')
from manage import compose
compose(Path(sys.argv[1]), Path(sys.argv[2]), '--profile', 'app', 'down', '--volumes', '--remove-orphans')
PYDOWN
    rm -rf "$work"
}
trap cleanup EXIT
ZENBEEL_BASE_URL=http://127.0.0.1:7143 ZENBEEL_BROWSERS=chromium .venv/bin/python tests/e2e/playwright/library.py
# Restart must retain database, encrypted objects, and the master key.
python3 scripts/install/manage.py docker-down --root "$work" --prefix "$PWD/artifacts/container"
python3 scripts/install/manage.py docker-up --root "$work" --prefix "$PWD/artifacts/container"
curl --fail http://127.0.0.1:7143/readyz
docker save "zenbeel:v$version" | gzip > "artifacts/release/zenbeel-container-v$version-$image_arch.tar.gz"
