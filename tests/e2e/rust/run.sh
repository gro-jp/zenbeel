#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail
source scripts/ci/infra.sh
cargo build --locked -p zenbeel-server
python3 tests/e2e/rust/process.py
