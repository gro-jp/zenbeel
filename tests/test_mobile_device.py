# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('mobile_device', Path(__file__).resolve().parents[1] / 'scripts/mobile/device.py')
device = importlib.util.module_from_spec(spec)
spec.loader.exec_module(device)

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
