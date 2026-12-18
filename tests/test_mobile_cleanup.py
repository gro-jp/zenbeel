# SPDX-License-Identifier: MIT OR Apache-2.0
from pathlib import Path
import subprocess
import signal
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/mobile'))
import cleanup


class FixtureCleanupTests(unittest.TestCase):
    def test_diagnostic_copy_failure_does_not_skip_backend_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); device = root/'device'; device.mkdir()
            (device/'device.json').write_text('{}')
            with patch.object(cleanup, 'run_phase') as run, patch.object(cleanup.shutil, 'copy2', side_effect=OSError('disk full')):
                with self.assertRaisesRegex(RuntimeError, 'diagnostics'):
                    cleanup.stop_fixtures(device, root/'backend', root/'diagnostics')
            self.assertEqual(run.call_count, 2)

    def test_device_evidence_is_retained_without_copying_backend_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); device = root/'device'; device.mkdir()
            (device/'shutdown.phase.json').write_text('{"status":"timed_out"}')
            (device/'device.json').write_text('{"device":"emulator-5566"}')
            (device/'backend.env').write_text('DO_NOT_PUBLISH=secret')
            with patch.object(cleanup, 'run_phase'):
                cleanup.stop_fixtures(device, root/'backend', root/'diagnostics')
            retained = root/'diagnostics/device'
            self.assertEqual({path.name for path in retained.iterdir()}, {'device.json', 'shutdown.phase.json'})

    def test_cancellation_still_attempts_backend_cleanup_and_remains_cancelled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(cleanup, 'run_phase', side_effect=[cleanup.Cancelled(signal.SIGTERM), None]) as run:
                with self.assertRaises(cleanup.Cancelled) as cancelled:
                    cleanup.stop_fixtures(root/'device', root/'backend', root/'diagnostics')
            self.assertEqual(cancelled.exception.code, 143)
            self.assertEqual(run.call_count, 2)

    def test_backend_cleanup_runs_even_when_device_cleanup_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            failure = subprocess.TimeoutExpired(['owned-device-stop'], 150)
            with patch.object(cleanup, 'run_phase', side_effect=[failure, subprocess.CompletedProcess([], 0)]) as run:
                with self.assertRaisesRegex(RuntimeError, 'device'):
                    cleanup.stop_fixtures(root/'device', root/'backend', root/'diagnostics')
            self.assertEqual(run.call_count, 2)
            self.assertIn(str(root/'device'), run.call_args_list[0].args[0])
            self.assertIn(str(root/'backend'), run.call_args_list[1].args[0])
            self.assertEqual(run.call_args_list[0].kwargs['timeout'], 150)
            self.assertEqual(run.call_args_list[1].kwargs['timeout'], 90)
            self.assertEqual(run.call_args_list[0].kwargs['grace'], 15)

    def test_failed_backend_cleanup_cannot_turn_the_job_green(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(cleanup, 'run_phase', side_effect=[
                    subprocess.CompletedProcess([], 0), subprocess.CalledProcessError(1, ['backend'])]):
                with self.assertRaisesRegex(RuntimeError, 'backend'):
                    cleanup.stop_fixtures(root/'device', root/'backend', root/'diagnostics')


if __name__ == '__main__': unittest.main()
