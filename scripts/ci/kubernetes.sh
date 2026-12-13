#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == "true" ]] || { echo "This fixture requires a disposable GitHub Actions runner." >&2; exit 1; }
version=$(cat VERSION)
work=$(mktemp -d)
python3 scripts/install/kubernetes.py --root "$work" --archive "artifacts/release/zenbeel-container-v$version-amd64.tar.gz" > "$work/kubernetes.log" 2>&1 &
installer=$!
cleanup() {
    pkill -P "$installer" 2>/dev/null || true
    kill "$installer" 2>/dev/null || true
    mkdir -p artifacts/kubernetes
    cp "$work/kubernetes.log" artifacts/kubernetes/install.log
    KUBECONFIG="$work/kubeconfig" kubectl -n zenbeel get pods -o wide > artifacts/kubernetes/pods.txt || true
    KUBECONFIG="$work/kubeconfig" kubectl -n zenbeel logs deployment/zenbeel > artifacts/kubernetes/app.log || true
    kind delete cluster --name zenbeel
    rm -rf "$work"
}
trap cleanup EXIT
for attempt in {1..240}; do
    if curl --fail --silent http://127.0.0.1:7140/readyz > /dev/null; then break; fi
    if ! kill -0 "$installer" 2>/dev/null || [[ "$attempt" == 240 ]]; then cat "$work/kubernetes.log"; exit 1; fi
    sleep 3
done
ZENBEEL_BASE_URL=http://127.0.0.1:7140 ZENBEEL_BROWSERS=chromium .venv/bin/python tests/e2e/playwright/library.py
KUBECONFIG="$work/kubeconfig" kubectl -n zenbeel rollout restart deployment/zenbeel
KUBECONFIG="$work/kubeconfig" kubectl -n zenbeel rollout status deployment/zenbeel --timeout=180s
