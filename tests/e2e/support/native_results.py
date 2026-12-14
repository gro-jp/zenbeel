# SPDX-License-Identifier: MIT OR Apache-2.0
"""Required device acceptance cannot pass without executing every selected test."""


def require_passing_unittest(result):
    if result.testsRun < 1 or result.skipped or not result.wasSuccessful():
        raise SystemExit('Native acceptance failed, skipped a required case, or discovered zero tests')
