#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail
# CI workers are isolated. Local runs reuse only Zenbeel's explicit dev services.
docker compose -f deploy/compose.yaml up -d --wait --wait-timeout 300
export ZENBEEL_TEST_DATABASE_URL=${ZENBEEL_TEST_DATABASE_URL:-postgres://zenbeel:zenbeel_dev_pw@127.0.0.1:5432/zenbeel}
for attempt in {1..120}; do
    if curl -s -o /dev/null http://127.0.0.1:4318/; then break; fi
    if [[ "$attempt" == 120 ]]; then exit 1; fi
    sleep 1
done
