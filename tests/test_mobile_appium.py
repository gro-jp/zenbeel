# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
import json
from pathlib import Path
import subprocess
import socket
import tempfile
import unittest
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location('mobile_appium', Path(__file__).resolve().parents[1] / 'scripts/mobile/appium.py')
appium = importlib.util.module_from_spec(spec)
spec.loader.exec_module(appium)


class AppiumStartupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.env = {'ZENBEEL_MOBILE_PLATFORM': 'ios', 'ZENBEEL_DEVICE': 'owned-simulator',
                    'ZENBEEL_APPIUM': '/tools/appium', 'APPIUM_HOME': str(self.root / 'tools'),
                    'ZENBEEL_APPIUM_PORT': '4729'}
        self.project = self.root / 'tools/node_modules/appium-xcuitest-driver/node_modules/appium-webdriveragent/WebDriverAgent.xcodeproj'
        self.project.mkdir(parents=True)
        self.products = self.root / 'artifacts/appium-ios-build/Build/Products'

    def products_ready(self):
        (self.products / 'Debug-iphonesimulator/WebDriverAgentRunner-Runner.app').mkdir(parents=True)
        (self.products / 'WebDriverAgentRunner_iphonesimulator.xctestrun').write_text('test metadata')

    def test_ios_build_finishes_before_prebuilt_session_configuration_is_returned(self):
        def build(command, **kwargs):
            self.assertIn('build-for-testing', command)
            self.assertNotIn('test-without-building', command)
            self.assertIn('platform=iOS Simulator,id=owned-simulator', command)
            self.assertEqual(command[command.index('-project') + 1], str(self.project))
            self.assertTrue(kwargs['check'])
            self.assertEqual(kwargs['timeout'], 1200)
            self.products_ready()
            return subprocess.CompletedProcess(command, 0)
        with patch.object(appium.subprocess, 'run', side_effect=build) as run:
            command = appium.appium_command(self.root, self.env)
        run.assert_called_once()
        defaults = json.loads(command[command.index('--default-capabilities') + 1])
        self.assertTrue(defaults['appium:usePrebuiltWDA'])
        self.assertEqual(defaults['appium:derivedDataPath'], str(self.root / 'artifacts/appium-ios-build'))
        self.assertEqual(command[command.index('--address') + 1], '127.0.0.1')

    def test_android_never_requires_xcode_or_an_ios_runner(self):
        self.env['ZENBEEL_MOBILE_PLATFORM'] = 'android'
        del self.env['APPIUM_HOME']
        with patch.object(appium.subprocess, 'run') as run:
            command = appium.appium_command(self.root, self.env)
        run.assert_not_called()
        self.assertEqual(command[command.index('--use-drivers') + 1], 'uiautomator2')
        defaults = json.loads(command[command.index('--default-capabilities') + 1])
        self.assertEqual(defaults, {'appium:uiautomator2ServerInstallTimeout': 180000})

    def test_missing_installed_wda_project_fails_before_startup(self):
        self.project.rmdir()
        with patch.object(appium.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'WebDriverAgent project'):
                appium.appium_command(self.root, self.env)
        run.assert_not_called()

    def test_failed_or_timed_out_build_cannot_reuse_old_products(self):
        self.products_ready()
        for error in [subprocess.CalledProcessError(65, ['xcodebuild']), subprocess.TimeoutExpired(['xcodebuild'], 1200)]:
            with self.subTest(error=type(error).__name__), patch.object(appium.subprocess, 'run', side_effect=error):
                with self.assertRaises(type(error)):
                    appium.appium_command(self.root, self.env)

    def test_success_exit_without_both_runner_and_test_metadata_is_rejected(self):
        for missing in ['runner', 'metadata']:
            with self.subTest(missing=missing):
                if missing == 'runner':
                    self.products.mkdir(parents=True)
                    (self.products / 'WebDriverAgentRunner_iphonesimulator.xctestrun').write_text('test metadata')
                else:
                    (self.products / 'WebDriverAgentRunner_iphonesimulator.xctestrun').unlink()
                    (self.products / 'Debug-iphonesimulator/WebDriverAgentRunner-Runner.app').mkdir(parents=True)
                with patch.object(appium.subprocess, 'run'):
                    with self.assertRaisesRegex(RuntimeError, 'build products'):
                        appium.appium_command(self.root, self.env)

    def test_occupied_appium_port_fails_before_building_or_starting_another_server(self):
        with socket.socket() as occupied:
            occupied.bind(('127.0.0.1', 0))
            self.env['ZENBEEL_APPIUM_PORT'] = str(occupied.getsockname()[1])
            with patch.object(appium, 'appium_command') as command, patch.object(appium.subprocess, 'Popen') as start:
                with self.assertRaises(OSError): appium.run_suite(self.root, self.env, ['test-command'])
                command.assert_not_called()
                start.assert_not_called()

    def test_failed_acceptance_stops_its_server_and_propagates_failure(self):
        with socket.socket() as available:
            available.bind(('127.0.0.1', 0))
            self.env['ZENBEEL_APPIUM_PORT'] = str(available.getsockname()[1])
        server = MagicMock(); server.poll.return_value = None
        response = MagicMock(); response.__enter__.return_value.status = 200
        failure = subprocess.CalledProcessError(1, ['failing-test'])
        with patch.object(appium, 'appium_command', return_value=['owned-appium']), \
                patch.object(appium.subprocess, 'Popen', return_value=server) as start, \
                patch.object(appium.urllib.request, 'urlopen', return_value=response), \
                patch.object(appium.subprocess, 'run', side_effect=failure):
            with self.assertRaises(subprocess.CalledProcessError):
                appium.run_suite(self.root, self.env, ['failing-test'])
        self.assertEqual(start.call_args.kwargs['env'], self.env)
        server.terminate.assert_called_once()
        server.wait.assert_called_once_with(timeout=30)


if __name__ == '__main__': unittest.main()
