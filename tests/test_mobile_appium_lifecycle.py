# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

MOBILE = Path(__file__).resolve().parents[1] / 'scripts/mobile'
sys.path.insert(0, str(MOBILE))
spec = importlib.util.spec_from_file_location('owned_appium_runner', MOBILE/'appium.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class AppiumLifecycleTests(unittest.TestCase):
    def test_unresponsive_startup_is_bounded_and_retains_its_failure_phase(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with socket.socket() as available:
                available.bind(('127.0.0.1', 0)); port = available.getsockname()[1]
            env = dict(os.environ, ZENBEEL_MOBILE_PLATFORM='android', ZENBEEL_APPIUM_PORT=str(port))
            command = [sys.executable, '-c', 'import time;time.sleep(60)']
            started = time.monotonic()
            with patch.object(runner, 'appium_command', return_value=command), self.assertRaises(subprocess.TimeoutExpired):
                runner.run_suite(root, env, ['never-start-this-suite'], startup_timeout=1, grace=.1)
            self.assertLess(time.monotonic()-started, 5)
            report = json.loads((root/'artifacts/mobile/appium-android-startup.phase.json').read_text())
            self.assertEqual(report['status'], 'timed_out')
            cleanup = json.loads((root/'artifacts/mobile/appium-android-server-cleanup.json').read_text())
            self.assertTrue(cleanup['cleanup_complete'], cleanup)
            self.assertFalse((root/'artifacts/mobile/appium-android-suite.log').exists())

    def server_environment(self, root, port):
        fake = root/'appium'
        fake.write_text(f'#!{sys.executable}\n' + (
            "import http.server,os,pathlib,socket,socketserver\n"
            "def no_reverse_dns(*args):raise AssertionError('Loopback fixture must not depend on reverse DNS')\n"
            "socket.getfqdn=no_reverse_dns\n"
            "pathlib.Path(os.environ['SERVER_PID']).write_text(str(os.getpid()))\n"
            "class Handler(http.server.BaseHTTPRequestHandler):\n"
            " def do_GET(self):\n"
            "  self.send_response(200);self.end_headers();self.wfile.write(b'{}')\n"
            " def log_message(self,*args):pass\n"
            # HTTPServer.server_bind performs reverse DNS even for 127.0.0.1.
            # These lifecycle fixtures need an HTTP response, not host discovery.
            "socketserver.TCPServer(('127.0.0.1',int(os.environ['ZENBEEL_APPIUM_PORT'])),Handler).serve_forever()\n"))
        fake.chmod(0o700)
        return dict(os.environ, ZENBEEL_MOBILE_PLATFORM='android', ZENBEEL_APPIUM=str(fake),
                    ZENBEEL_APPIUM_PORT=str(port), SERVER_PID=str(root/'server.pid'))

    def test_cancellation_stops_both_the_acceptance_process_and_its_server(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with socket.socket() as available:
                available.bind(('127.0.0.1', 0)); port = available.getsockname()[1]
            wrapper = root/'wrapper.py'
            suite = "import os,pathlib,time;pathlib.Path('suite.pid').write_text(str(os.getpid()));time.sleep(60)"
            wrapper.write_text("import os,sys;from pathlib import Path\n"
                               f"sys.path.insert(0,{str(MOBILE)!r})\nimport appium\n"
                               f"appium.run_suite(Path({str(root)!r}),os.environ,[sys.executable,'-c',{suite!r}],grace=.1)\n")
            env = self.server_environment(root, port)
            with (root/'wrapper.log').open('wb') as transcript:
                process = subprocess.Popen([sys.executable,str(wrapper)],env=env,stdout=transcript,
                                           stderr=transcript,start_new_session=True)
                try:
                    deadline=time.monotonic()+15
                    while not ((root/'server.pid').exists() and (root/'suite.pid').exists()):
                        if process.poll() is not None or time.monotonic()>=deadline:
                            self.fail('Owned cancellation fixture did not start: ' + (root/'wrapper.log').read_text(errors='replace'))
                        time.sleep(.02)
                    process.send_signal(signal.SIGTERM)
                    self.assertEqual(process.wait(timeout=5),143)
                    report=json.loads((root/'artifacts/mobile/appium-android-suite.phase.json').read_text())
                    self.assertEqual(report['status'],'cancelled')
                    self.assertTrue(report['cleanup_complete'], report)
                    record=json.loads((root/'artifacts/mobile/appium-android-server-cleanup.json').read_text())
                    self.assertTrue(record['cleanup_complete'], record)
                    for file in ['server.pid','suite.pid']:
                        with self.assertRaises(ProcessLookupError): os.kill(int((root/file).read_text()),0)
                finally:
                    for file in ['server.pid','suite.pid']:
                        if (root/file).exists():
                            try:os.kill(int((root/file).read_text()),signal.SIGKILL)
                            except ProcessLookupError:pass
                    if process.poll() is None:os.killpg(process.pid,signal.SIGKILL)
                    process.wait(timeout=5)

    def test_failure_screenshot_uses_only_the_owned_device_and_has_its_own_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            identifier = '11111111-1111-4111-8111-111111111111'
            env = {'ZENBEEL_MOBILE_PLATFORM':'ios', 'ZENBEEL_DEVICE':identifier}
            def capture(args, log, **kwargs):
                self.assertEqual(args[:4], ['xcrun', 'simctl', 'io', identifier])
                self.assertEqual(kwargs['timeout'], 15)
                Path(args[-1]).write_bytes(b'\x89PNG\r\n\x1a\nfixture')
            with patch.object(runner, 'run_phase', side_effect=capture):
                runner.capture_failure(root, env)
            record = json.loads((root/'artifacts/mobile/appium-ios-capture.json').read_text())
            self.assertEqual(record['status'], 'captured')

    def test_capture_failure_is_recorded_and_cannot_replace_the_test_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = {'ZENBEEL_MOBILE_PLATFORM':'android', 'ZENBEEL_DEVICE':'emulator-5566', 'ANDROID_HOME':'/sdk'}
            with patch.object(runner, 'run_phase', side_effect=subprocess.TimeoutExpired(['adb'], 15)):
                runner.capture_failure(root, env)
            record = json.loads((root/'artifacts/mobile/appium-android-capture.json').read_text())
            self.assertEqual(record['status'], 'unavailable')
            self.assertEqual(record['error'], 'TimeoutExpired')
            self.assertFalse((root/'artifacts/mobile/appium-android-failure.png').exists())

    def test_failure_and_timeout_retain_suite_output_and_stop_the_owned_server(self):
        for timeout in [False, True]:
            with self.subTest(timeout=timeout), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with socket.socket() as available:
                    available.bind(('127.0.0.1', 0))
                    port = available.getsockname()[1]
                env = self.server_environment(root, port)
                code = "print('retained acceptance diagnostic',flush=True);"
                code += "import time;time.sleep(60)" if timeout else "raise SystemExit(7)"
                try:
                    expected = subprocess.TimeoutExpired if timeout else subprocess.CalledProcessError
                    with self.assertRaises(expected):
                        runner.run_suite(root, env, [sys.executable, '-c', code],
                                         suite_timeout=2, startup_timeout=15, grace=.1)
                    report = json.loads((root/'artifacts/mobile/appium-android-suite.phase.json').read_text())
                    self.assertEqual(report['status'], 'timed_out' if timeout else 'failed')
                    self.assertIn('retained acceptance diagnostic', (root/'artifacts/mobile/appium-android-suite.log').read_text())
                    cleanup = json.loads((root/'artifacts/mobile/appium-android-server-cleanup.json').read_text())
                    self.assertTrue(cleanup['cleanup_complete'], cleanup)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(int((root/'server.pid').read_text()), 0)
                    with socket.socket() as probe:
                        self.assertNotEqual(probe.connect_ex(('127.0.0.1', port)), 0)
                finally:
                    if (root/'server.pid').exists():
                        try: os.kill(int((root/'server.pid').read_text()), signal.SIGKILL)
                        except ProcessLookupError: pass


if __name__ == '__main__': unittest.main()
