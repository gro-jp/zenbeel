# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('mobile_device', Path(__file__).resolve().parents[1] / 'scripts/mobile/device.py')
device = importlib.util.module_from_spec(spec)
spec.loader.exec_module(device)

class AndroidSdkInstallationTests(unittest.TestCase):
    def install(self):
        device.install_android_packages(Path('/sdk'), 'system-images;android-35;default;x86_64')

    def result(self, code=0, message='Installed'):
        return subprocess.CompletedProcess(['sdkmanager'], code, stdout=message)

    def test_success_requires_only_one_install(self):
        with patch.object(device.subprocess, 'run', return_value=self.result()) as command:
            self.install()
            self.assertEqual(command.call_count, 1)
            self.assertIn('system-images;android-35;default;x86_64', command.call_args.args[0])

    def test_a_corrupt_download_can_recover_without_skipping_installation(self):
        results = [self.result(1, 'Warning: Error on ZipFile unknown archive.'), self.result()]
        with patch.object(device.subprocess, 'run', side_effect=results) as command, patch.object(device.time, 'sleep'):
            self.install()
            self.assertEqual(command.call_count, 2)
            self.assertEqual(command.call_args_list[0].args, command.call_args_list[1].args)

    def test_unrecognized_errors_are_not_retried_or_ignored(self):
        with patch.object(device.subprocess, 'run', return_value=self.result(1, 'License not accepted')) as command:
            with self.assertRaises(subprocess.CalledProcessError): self.install()
            self.assertEqual(command.call_count, 1)

    def test_repeated_archive_errors_remain_failures(self):
        with patch.object(device.subprocess, 'run', return_value=self.result(1, 'Error on ZipFile unknown archive.')) as command, patch.object(device.time, 'sleep'):
            with self.assertRaises(subprocess.CalledProcessError): self.install()
            self.assertEqual(command.call_count, 3)

    def test_retries_share_the_original_install_deadline(self):
        with patch.object(device.subprocess, 'run', return_value=self.result(1, 'Error on ZipFile unknown archive.')) as command, patch.object(device.time, 'monotonic', side_effect=[0, 0, 900]), patch.object(device.time, 'sleep'):
            with self.assertRaises(subprocess.TimeoutExpired): self.install()
            self.assertEqual(command.call_count, 1)
            self.assertEqual(command.call_args.kwargs['timeout'], 900)

class NativeDeviceOwnershipTests(unittest.TestCase):
    def test_existing_connected_or_offline_device_cannot_be_claimed(self):
        for status in ['device', 'offline']:
            with self.subTest(status=status), patch.object(device, 'output', return_value='List of devices attached\nemulator-5560\t' + status):
                with self.assertRaises(SystemExit): device.available_android_serial('/sdk/adb')

    def test_unrelated_devices_are_left_alone(self):
        with patch.object(device, 'output', return_value='List of devices attached\nemulator-5554\tdevice\nphysical-phone\tdevice') as command:
            self.assertEqual(device.available_android_serial('/sdk/adb'), 'emulator-5560')
            command.assert_called_once_with('/sdk/adb', 'devices')

    def test_an_explicit_port_preserves_an_existing_preview(self):
        with patch.object(device, 'output', return_value='List of devices attached\nemulator-5560\tdevice'):
            self.assertEqual(device.available_android_serial('/sdk/adb', 5562), 'emulator-5562')
        with patch.object(device, 'output', return_value='List of devices attached\nemulator-5562\toffline'):
            with self.assertRaises(SystemExit): device.available_android_serial('/sdk/adb', 5562)

    def test_emulator_ports_must_be_even_and_in_the_supported_range(self):
        for port in [5553, 5555, 5684, -1]:
            with self.subTest(port=port), patch.object(device, 'output') as command:
                with self.assertRaises(SystemExit): device.available_android_serial('/sdk/adb', port)
                command.assert_not_called()

if __name__ == '__main__': unittest.main()
