# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('mobile_harness', Path(__file__).resolve().parents[1] / 'scripts/mobile/test.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)

class NativeHarnessTests(unittest.TestCase):
    def test_only_completed_nonempty_native_runs_pass(self):
        harness.validate_native_output('android', 'INSTRUMENTATION_STATUS_CODE: 0\nOK (3 tests)')
        harness.validate_native_output('ios', 'Executed 3 tests, with 0 failures (0 unexpected)')
        for platform, output in [
            ('android', 'OK (0 tests)'), ('android', 'OK (2 tests)\nINSTRUMENTATION_STATUS_CODE: -3'),
            ('android', 'FAILURES!!!\nOK (2 tests)'), ('ios', 'Executed 0 tests'),
            ('ios', 'Executed 3 tests, with 1 test skipped and 0 failures'),
            ('ios', "Test Case 'privacy' skipped\nExecuted 3 tests"),
            ('ios', "Test Case 'privacy' failed\nExecuted 3 tests"),
        ]:
            with self.assertRaises(SystemExit, msg=output): harness.validate_native_output(platform, output)

if __name__ == '__main__': unittest.main()
