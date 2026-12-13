#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == "true" ]] || { echo "This fixture requires a disposable GitHub Actions runner." >&2; exit 1; }
# A dedicated project validates actual systemd installation without reusing Docker-test secrets.
sudo env ZENBEEL_PROJECT=zenbeel-native python3 artifacts/container/scripts/install/install.py --skip-dependencies --port 7144
trap 'sudo systemctl stop zenbeel.service zenbeel-infra.service; sudo systemctl disable zenbeel.service zenbeel-infra.service' EXIT
for attempt in {1..120}; do
    if curl --fail --silent http://127.0.0.1:7144/readyz >/dev/null; then break; fi
    if [[ "$attempt" == 120 ]]; then sudo journalctl -u zenbeel.service --no-pager; exit 1; fi
    sleep 1
done
ZENBEEL_BASE_URL=http://127.0.0.1:7144 ZENBEEL_BROWSERS=chromium .venv/bin/python tests/e2e/playwright/library.py
sudo systemctl restart zenbeel.service
for attempt in {1..60}; do
    if curl --fail --silent http://127.0.0.1:7144/readyz >/dev/null; then break; fi
    if [[ "$attempt" == 60 ]]; then exit 1; fi
    sleep 1
done
