#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Put synthetic documents in a selected test device's real system picker."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import time


def fixture_content(marker, count=3):
    if not re.fullmatch(r'[a-zA-Z0-9-]{1,32}', marker) or not 1 <= count <= 6:
        raise ValueError('Invalid fixture identifier or document count')
    return {f'Batch-{marker}-{index}.txt': f'Original batch document {index}: {marker}\n日本語\n'.encode() for index in range(1, count + 1)}


def ios_storage(listing, device, home=Path.home()):
    matches = [line.split('\t', 1)[1] for line in listing.splitlines() if line.startswith('group.com.apple.FileProvider.LocalStorage\t')]
    if len(matches) != 1:
        raise ValueError('A single local file-provider container is required')
    path = Path(matches[0]).resolve()
    expected = (home / 'Library/Developer/CoreSimulator/Devices' / device / 'data/Containers/Shared/AppGroup').resolve()
    if not path.is_relative_to(expected) or path == expected or not path.is_dir():
        raise ValueError('The provider container does not belong to this simulator')
    return path / 'File Provider Storage'


class DocumentFixtures:
    def __init__(self, platform, device, marker, count=3):
        self.platform, self.device, self.marker = platform, device, marker
        self.files = fixture_content(marker, count)
        self.folder_name = 'ZenbeelImport-' + marker
        self.directory = None
        self.adb = None
        self.remote = []

    def __enter__(self):
        if self.platform == 'ios':
            if not re.fullmatch(r'[A-Fa-f0-9-]{36}', self.device):
                raise ValueError('A test simulator identifier is required')
            subprocess.run(['xcrun', 'simctl', 'launch', self.device, 'com.apple.DocumentsApp'], check=True, capture_output=True, timeout=120)
            listing = subprocess.check_output(['xcrun', 'simctl', 'get_app_container', self.device, 'com.apple.DocumentsApp', 'groups'], text=True, timeout=30)
            storage = ios_storage(listing, self.device)
            deadline = time.monotonic() + 35
            while not storage.is_dir():
                if time.monotonic() > deadline: raise RuntimeError('Files has not initialized its local provider')
                time.sleep(.25)
            self.directory = storage / self.folder_name
            self.directory.mkdir(mode=0o700)
            for name, content in self.files.items():
                (self.directory / name).write_bytes(content)
            subprocess.run(['xcrun', 'simctl', 'terminate', self.device, 'com.apple.DocumentsApp'], check=True, capture_output=True, timeout=30)
        elif self.platform == 'android':
            if not re.fullmatch(r'emulator-[0-9]+', self.device):
                raise ValueError('Only an owned test emulator may receive fixtures')
            self.adb = [str(Path(os.environ['ANDROID_HOME']) / 'platform-tools/adb'), '-s', self.device]
            # Use the same pinned, open-source media scanner as Appium. Maestro
            # runs first in CI, so install that helper before indexing fixtures.
            apks = list(Path(os.environ['APPIUM_HOME']).rglob('settings_apk-debug.apk'))
            if len(apks) != 1: raise RuntimeError('The pinned Appium Settings APK is required')
            # Match Appium's helper installation, including runtime grants;
            # otherwise its location foreground service cannot start on API 35.
            subprocess.run([*self.adb, 'install', '--no-streaming', '-r', '-g', str(apks[0])], check=True, capture_output=True, timeout=120)
            self.directory = Path('artifacts/mobile/import-fixtures') / self.marker
            self.directory.mkdir(parents=True, exist_ok=False)
            for name, content in self.files.items():
                local = self.directory / name; local.write_bytes(content)
                remote = '/sdcard/Download/' + name
                self.remote.append(remote)
                subprocess.run([*self.adb, 'push', str(local), remote], check=True, capture_output=True, timeout=30)
                indexed = subprocess.run([*self.adb, 'shell', 'am', 'broadcast', '-n', 'io.appium.settings/.receivers.MediaScannerReceiver', '-a', 'io.appium.settings.scan_media', '--es', 'path', remote, '--receiver-foreground'], check=True, capture_output=True, text=True, timeout=30)
                if 'result=-1' not in indexed.stdout: raise RuntimeError('The native document fixture was not indexed')
        else:
            raise ValueError('Unknown native platform')
        return self

    def replace(self, name, content):
        if name not in self.files or self.directory is None:
            raise ValueError('Only this fixture may be changed')
        self.files[name] = content
        local = self.directory / name
        local.write_bytes(content)
        if self.adb:
            remote = '/sdcard/Download/' + name
            subprocess.run([*self.adb, 'push', str(local), remote], check=True, capture_output=True, timeout=30)
            indexed = subprocess.run([*self.adb, 'shell', 'am', 'broadcast', '-n', 'io.appium.settings/.receivers.MediaScannerReceiver', '-a', 'io.appium.settings.scan_media', '--es', 'path', remote, '--receiver-foreground'], check=True, capture_output=True, text=True, timeout=30)
            if 'result=-1' not in indexed.stdout: raise RuntimeError('The modified fixture was not indexed')

    def __exit__(self, *_):
        if self.adb:
            for remote in self.remote:
                subprocess.run([*self.adb, 'shell', 'rm', '--', remote], check=True, capture_output=True, timeout=30)
        if self.directory is not None:
            shutil.rmtree(self.directory)
