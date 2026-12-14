# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('native_results', Path(__file__).resolve().parent / 'e2e/support/native_results.py')
results = importlib.util.module_from_spec(spec)
spec.loader.exec_module(results)


class AcceptanceResultTests(unittest.TestCase):
    def test_only_executed_passing_cases_satisfy_acceptance(self):
        def passed(): pass
        def skipped(): raise unittest.SkipTest('A required device is missing')
        def failed(): raise AssertionError('The upload was duplicated')
        def errored(): raise RuntimeError('The test service stopped')
        for operation in [None, passed, skipped, failed, errored]:
            suite = unittest.TestSuite([] if operation is None else [unittest.FunctionTestCase(operation)])
            result = suite.run(unittest.TestResult())
            if operation is passed: results.require_passing_unittest(result)
            else:
                with self.assertRaises(SystemExit): results.require_passing_unittest(result)


if __name__ == '__main__': unittest.main()
