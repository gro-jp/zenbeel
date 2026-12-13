#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail
export ZENBEEL_BROWSERS=chromium
exec bash tests/e2e/playwright/run.sh
