#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail
source scripts/ci/infra.sh
cargo build --locked -p zenbeel-server
python3 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -r tests/e2e/playwright/requirements.txt
browsers=${ZENBEEL_BROWSERS:-chromium,firefox,webkit}
.venv/bin/python -m playwright install --with-deps ${browsers//,/ }
work=$(mktemp -d)
database="zb_browser_${RANDOM}_${RANDOM}"
docker exec zenbeel-postgres psql -U zenbeel -d zenbeel -c "CREATE DATABASE $database" > /dev/null
export DATABASE_URL="postgres://zenbeel:zenbeel_dev_pw@127.0.0.1:5432/$database"
export ZENBEEL_PORT=7142 ZENBEEL_BASE_URL=http://127.0.0.1:7142 ZENBEEL_DATA_DIR="$work/library"
server_pid=''
cleanup() {
    if [[ -n "$server_pid" ]]; then kill -TERM "$server_pid" 2>/dev/null || true; wait "$server_pid" || true; fi
    mkdir -p artifacts/browser
    cp "$work/server.log" artifacts/browser/server.log
    docker exec zenbeel-postgres psql -U zenbeel -d zenbeel -c "DROP DATABASE $database WITH (FORCE)" > /dev/null
    rm -rf "$work"
}
trap cleanup EXIT
target/debug/zenbeel-server > "$work/server.log" 2>&1 &
server_pid=$!
for attempt in {1..120}; do
    if curl -fsS "$ZENBEEL_BASE_URL/readyz" >/dev/null 2>&1; then break; fi
    if [[ "$attempt" == 120 ]]; then cat "$work/server.log"; exit 1; fi
    sleep 0.5
done
.venv/bin/python tests/e2e/playwright/library.py
python3 tests/e2e/playwright/telemetry.py
