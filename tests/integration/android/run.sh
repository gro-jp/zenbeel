#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail
exec .venv/bin/python scripts/mobile/test.py android-integration
