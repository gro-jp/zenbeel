# SPDX-License-Identifier: MIT OR Apache-2.0
"""Exercise real child processes without an emulator or external service."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

MOBILE = Path(__file__).resolve().parents[1] / 'scripts/mobile'
sys.path.insert(0, str(MOBILE))
from processes import run_phase
import processes


class OwnedProcessTests(unittest.TestCase):
    def test_live_group_permission_failure_is_not_treated_as_successful_cleanup(self):
        process = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'], start_new_session=True)
        original = os.killpg
        def denied(pid, value):
            if value == signal.SIGTERM: raise PermissionError('owned fixture permission failure')
            return original(pid, value)
        try:
            with patch.object(processes.os, 'killpg', side_effect=denied):
                with self.assertRaises(PermissionError): processes.signal_owned(process, signal.SIGTERM)
            self.assertIsNone(process.poll())
        finally:
            original(process.pid, signal.SIGKILL)
            process.wait(timeout=5)

    def test_darwin_permission_race_after_group_exit_is_reaped_without_false_failure(self):
        original = os.killpg
        for signum in [signal.SIGTERM, signal.SIGKILL]:
            def signal_after_exit(pid, value):
                if value == signum: raise PermissionError('Darwin exited-group race')
                return original(pid, value)
            with self.subTest(signal=signum), patch.object(processes.os, 'killpg', side_effect=signal_after_exit):
                run_phase([sys.executable, '-c', 'pass'], self.log, name='exited group', timeout=5)
            self.assertTrue(self.report()['cleanup_complete'], self.report())
            self.assertEqual(self.report()['status'], 'passed')

    def test_cleanup_errors_fail_a_successful_command_but_preserve_an_existing_failure(self):
        original = processes.stop_owned
        def cleanup_error(process, grace):
            original(process, grace)
            raise RuntimeError('cleanup fixture failure')
        for code, error in [(0, RuntimeError), (7, subprocess.CalledProcessError)]:
            with self.subTest(code=code), patch.object(processes, 'stop_owned', side_effect=cleanup_error):
                with self.assertRaises(error):
                    run_phase([sys.executable, '-c', f'raise SystemExit({code})'],
                              self.log, name='cleanup failure', timeout=5)
            self.assertEqual(self.report()['status'], 'failed')
            self.assertEqual(self.report()['cleanup_error'], 'RuntimeError')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log = self.root / 'phase.log'

    def report(self):
        return json.loads(self.log.with_suffix('.phase.json').read_text())

    def wait_for(self, condition):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if condition(): return
            time.sleep(.02)
        self.fail('Owned fixture did not become ready')

    def heartbeat(self, path):
        return ("import pathlib,signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
                f"p=pathlib.Path({str(path)!r}); "
                "exec('while True:\\n p.write_text(str(time.monotonic_ns()))\\n time.sleep(.02)')")

    def hanging_tree(self):
        ready, heartbeat = self.root / 'ready.json', self.root / 'child.tick'
        code = ("import json,os,pathlib,signal,subprocess,sys,time\n"
                "signal.signal(signal.SIGTERM,signal.SIG_IGN)\n"
                f"child=subprocess.Popen([sys.executable,'-c',{self.heartbeat(heartbeat)!r}])\n"
                f"pathlib.Path({str(ready)!r}).write_text(json.dumps({{'group':os.getpid(),'child':child.pid}}))\n"
                "print('diagnostic before stall',flush=True)\ntime.sleep(60)\n")
        def cleanup():
            if ready.exists():
                try: os.killpg(json.loads(ready.read_text())['group'], signal.SIGKILL)
                except ProcessLookupError: pass
        self.addCleanup(cleanup)
        return code, ready, heartbeat

    def test_success_and_failure_keep_output_and_distinct_results_without_environment(self):
        secret = 'PRIVATE_TEST_VALUE_NOT_FOR_DIAGNOSTICS'
        for code, status in [(0, 'passed'), (7, 'failed')]:
            command = [sys.executable, '-c', f"print('useful test output');raise SystemExit({code})", secret]
            if code:
                with self.assertRaises(subprocess.CalledProcessError) as failure:
                    run_phase(command, self.log, name='acceptance', timeout=5,
                              env=dict(os.environ, PRIVATE_TEST_VALUE=secret))
                self.assertEqual(failure.exception.returncode, 7)
            else:
                self.assertEqual(run_phase(command, self.log, name='acceptance', timeout=5).returncode, 0)
            self.assertIn('useful test output', self.log.read_text())
            report = self.report()
            self.assertEqual(report['status'], status)
            self.assertEqual(report['returncode'], code)
            self.assertNotIn(secret, json.dumps(report))
            self.assertGreaterEqual(report['elapsed_seconds'], 0)

    def test_timeout_stops_stubborn_descendants_and_preserves_an_unrelated_process(self):
        code, ready, heartbeat = self.hanging_tree()
        unrelated_path = self.root / 'unrelated.tick'
        unrelated = subprocess.Popen([sys.executable, '-c', self.heartbeat(unrelated_path)], start_new_session=True)
        try:
            self.wait_for(unrelated_path.exists)
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                run_phase([sys.executable, '-c', code], self.log, name='stalled suite',
                          timeout=2, grace=.1, heartbeat=.1)
            self.assertLess(time.monotonic() - started, 6)
            self.assertTrue(ready.exists())
            self.assertIn('diagnostic before stall', self.log.read_text())
            self.assertEqual(self.report()['status'], 'timed_out')
            self.assertTrue(self.report()['cleanup_complete'])
            before = heartbeat.read_text()
            untouched = unrelated_path.read_text()
            time.sleep(.2)
            self.assertEqual(heartbeat.read_text(), before)
            self.assertNotEqual(unrelated_path.read_text(), untouched)
            self.assertIsNone(unrelated.poll())
        finally:
            os.killpg(unrelated.pid, signal.SIGKILL)
            unrelated.wait(timeout=5)

    def test_sigterm_keeps_a_cancelled_report_and_stops_the_owned_tree(self):
        code, ready, heartbeat = self.hanging_tree()
        runner = ("import sys;from pathlib import Path;"
                  f"sys.path.insert(0,{str(MOBILE)!r});from processes import run_phase;"
                  f"run_phase([sys.executable,'-c',{code!r}],Path({str(self.log)!r}),"
                  "name='cancelled suite',timeout=60,grace=.1,heartbeat=.1)")
        process = subprocess.Popen([sys.executable, '-c', runner], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            self.wait_for(lambda: ready.exists() and heartbeat.exists())
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=5), 128 + signal.SIGTERM)
            report = self.report()
            self.assertEqual(report['status'], 'cancelled')
            self.assertEqual(report['signal'], signal.SIGTERM)
            self.assertTrue(report['cleanup_complete'])
            before = heartbeat.read_text()
            time.sleep(.2)
            self.assertEqual(heartbeat.read_text(), before)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)

    def test_invalid_deadlines_fail_before_starting_a_process(self):
        for timeout in [0, -1, float('inf'), float('nan')]:
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                run_phase([sys.executable, '-c', "raise AssertionError('must not run')"],
                          self.log, name='invalid', timeout=timeout)


if __name__ == '__main__': unittest.main()
