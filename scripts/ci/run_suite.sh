#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail

require_harness() {
    if [[ ! -f "$1" ]]; then
        printf '::error::Required test harness is missing: %s. See docs/ci.md.\n' "$1" >&2
        exit 1
    fi
    exec bash "$1"
}

case "${1:?A test suite name is required}" in
    rust-unit)
        exec cargo test --locked --workspace --lib --bins
        ;;
    harm-unit)
        exec cargo test --locked -p zenbeel-web-ui --lib
        ;;
    android-unit)
        cd apps/android
        exec ./gradlew --no-daemon testDebugUnitTest
        ;;
    rust-integration) require_harness tests/integration/rust/run.sh ;;
    rust-e2e) require_harness tests/e2e/rust/run.sh ;;
    harm-integration) require_harness tests/integration/harm/run.sh ;;
    harm-e2e) require_harness tests/e2e/harm/run.sh ;;
    android-integration) require_harness tests/integration/android/run.sh ;;
    android-e2e) require_harness tests/e2e/android/run.sh ;;
    ios-unit) require_harness tests/unit/ios/run.sh ;;
    ios-integration) require_harness tests/integration/ios/run.sh ;;
    ios-e2e) require_harness tests/e2e/ios/run.sh ;;
    maestro-android) require_harness tests/e2e/maestro/android/run.sh ;;
    maestro-ios) require_harness tests/e2e/maestro/ios/run.sh ;;
    appium-android) require_harness tests/e2e/appium/android/run.sh ;;
    appium-ios) require_harness tests/e2e/appium/ios/run.sh ;;
    playwright) require_harness tests/e2e/playwright/run.sh ;;
    *)
        printf 'Unknown test suite: %s\n' "$1" >&2
        exit 1
        ;;
esac
