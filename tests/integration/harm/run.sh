#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail
source scripts/ci/infra.sh
cargo test --locked -p zenbeel-server --test http
