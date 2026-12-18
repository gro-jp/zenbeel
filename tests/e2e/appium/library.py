#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""The same native library lifecycle on XCUITest and UiAutomator2."""
import os
import json
import re
import struct
import subprocess
import urllib.parse
import urllib.request
import zlib
from pathlib import Path
import time
import unittest
import uuid
import sys
from contextlib import contextmanager
from appium import webdriver
from appium.options.android import UiAutomator2Options
from appium.options.ios import XCUITestOptions
from appium.webdriver.common.appiumby import AppiumBy
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import InvalidArgumentException, StaleElementReferenceException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from upload_faults import UploadFaultServer
from native_results import require_passing_unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts/mobile'))
from upgrade import (prepare as prepare_upgrade, CURRENT as CURRENT_PREVIEW, ios_install_in_progress,
                     baseline, preserving_capabilities, relative_records, record_fingerprints)
from import_fixture import DocumentFixtures

PLATFORM = os.environ['ZENBEEL_MOBILE_PLATFORM']

def prepare_ios_photo():
    marker = uuid.uuid4().hex[:10]
    def chunk(kind, value):
        return struct.pack('>I', len(value)) + kind + value + struct.pack('>I', zlib.crc32(kind + value) & 0xffffffff)
    original = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 32, 32, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress((b'\0' + bytes.fromhex(marker[:6]) * 32) * 32)) + chunk(b'IEND', b'')
    fixture = Path('artifacts/mobile/import-' + marker + '.png')
    fixture.parent.mkdir(parents=True, exist_ok=True); fixture.write_bytes(original)
    # A fresh hosted simulator may spend several minutes initializing Photos.
    # Fixture preparation must finish before the live Appium session starts.
    print('Preparing the iOS photo fixture before starting Appium...', flush=True)
    subprocess.run(['xcrun', 'simctl', 'addmedia', os.environ['ZENBEEL_DEVICE'], str(fixture)], check=True, timeout=600)
    print('iOS photo fixture ready.', flush=True)
    return original

class NativeLibraryTests(unittest.TestCase):
    current_preview = CURRENT_PREVIEW
    candidate = {'version': 'v' + Path('VERSION').read_text().strip(), 'kind': 'ci'}
    @classmethod
    def setUpClass(cls):
        cls.upgrade_baseline = prepare_upgrade(PLATFORM)
        cls.queue_upgrade_baseline = prepare_upgrade(PLATFORM, 'v0.0.9')
        if PLATFORM == 'ios':
            cls.photo_bytes = prepare_ios_photo()
        cls.start_session()

    @classmethod
    def start_session(cls, workspace=None):
        if PLATFORM == 'ios':
            options = XCUITestOptions().load_capabilities(preserving_capabilities({
                'platformName': 'iOS', 'appium:automationName': 'XCUITest',
                'appium:udid': os.environ['ZENBEEL_DEVICE'], 'appium:bundleId': 'org.zenbeel.app',
                'appium:processArguments': {'args': ['--workspace', workspace or os.environ['ZENBEEL_MOBILE_URL']]},
                'appium:useNewWDA': True, 'appium:showXcodeLog': True, 'appium:isHeadless': True,
                'appium:wdaLaunchTimeout': 300000, 'appium:newCommandTimeout': 180,
                'appium:derivedDataPath': str(Path('artifacts/appium-ios-build').resolve()),
            }))
        else:
            options = UiAutomator2Options().load_capabilities(preserving_capabilities({
                'platformName': 'Android', 'appium:automationName': 'UiAutomator2',
                'appium:udid': os.environ['ZENBEEL_DEVICE'], 'appium:appPackage': 'org.zenbeel.app',
                'appium:appActivity': '.MainActivity', 'appium:autoGrantPermissions': True,
                'appium:settings': {'disableIdLocatorAutocompletion': True}, 'appium:newCommandTimeout': 180,
                'appium:hideKeyboard': True, 'appium:uiautomator2ServerLaunchTimeout': 180000,
            }))
        cls.driver = webdriver.Remote('http://127.0.0.1:' + os.environ.get('ZENBEEL_APPIUM_PORT', '4723'), options=options)
        cls.wait = WebDriverWait(cls.driver, 35, ignored_exceptions=(StaleElementReferenceException,))
        # Transfer completion can include the native client's 90-second resource
        # timeout plus telemetry and rendering. Control discovery stays at 35s.
        cls.transfer_wait = WebDriverWait(cls.driver, 120, ignored_exceptions=(StaleElementReferenceException,))

    @classmethod
    def tearDownClass(cls): cls.driver.quit()

    def setUp(self):
        self.addCleanup(self.capture_failed_test)
        # A failed system picker must not leave subsequent cases behind its sheet.
        self.driver.terminate_app('org.zenbeel.app')
        if PLATFORM == 'android':
            # Clear the app's task too: a system document picker belongs to a
            # different process and can otherwise survive terminating the app.
            self.driver.execute_script('mobile: startActivity', {'intent': 'org.zenbeel.app/.MainActivity', 'flags': '0x10008000', 'wait': True})
        else:
            self.driver.activate_app('org.zenbeel.app')
        address = os.environ['ZENBEEL_MOBILE_URL'] if PLATFORM == 'ios' else 'http://127.0.0.1:7140'
        self.connect_workspace(address)

    def element(self, identifier):
        strategy = AppiumBy.ACCESSIBILITY_ID if PLATFORM == 'ios' else AppiumBy.ID
        return self.wait.until(lambda driver: driver.find_element(strategy, identifier))

    def tap(self, identifier):
        self.tap_locator(AppiumBy.ACCESSIBILITY_ID if PLATFORM == 'ios' else AppiumBy.ID, identifier)

    def tap_locator(self, strategy, value):
        def click(driver):
            for element in driver.find_elements(strategy, value):
                if element.is_displayed() and element.is_enabled():
                    element.click()
                    return True
            return False
        self.wait.until(click)

    def fill(self, identifier, value):
        element = self.element(identifier); element.click()
        if PLATFORM == 'android':
            # Compose may retain text after the driver's clear command. Use
            # normal Select All/Delete input and observe the empty field first.
            self.driver.press_keycode(29, metastate=4096)  # Ctrl+A
            self.driver.press_keycode(67)  # Delete the selection.
            self.wait.until(lambda _: self.element(identifier).text == '',
                            f'Text entry {identifier} did not clear')
        else:
            element.clear()
        self.element(identifier).send_keys(value)

    def set_workspace_address(self, address):
        self.fill('workspace_url', address)
        self.wait.until(lambda _: (self.element('workspace_url').get_attribute('value') if PLATFORM == 'ios'
                                   else self.element('workspace_url').text) == address,
                        'Workspace URL entry did not finish')

    def connect_workspace(self, address, proxy=None):
        self.tap('settings_tab'); self.set_workspace_address(address)
        self.tap('connect_workspace')
        if proxy is not None:
            self.wait.until(lambda _: proxy.library_connected.is_set(),
                            'The app did not load the library through the fault workspace')
        self.tap('library_tab')

    def search(self, name):
        self.wait.until(lambda _: self.element('refresh').is_enabled())
        self.fill('search_input', name); self.tap('search_button')

    def items(self, query):
        with urllib.request.urlopen(os.environ['ZENBEEL_MOBILE_URL'] + '/api/v1/items?q=' + urllib.parse.quote(query), timeout=5) as response:
            return json.load(response)['items']

    @contextmanager
    def fault_workspace(self, fault='response'):
        with UploadFaultServer(os.environ['ZENBEEL_MOBILE_URL'], fault=fault) as proxy:
            adb = str(Path(os.environ['ANDROID_HOME']) / 'platform-tools/adb') if PLATFORM == 'android' else None
            if adb: subprocess.run([adb, '-s', os.environ['ZENBEEL_DEVICE'], 'reverse', f'tcp:{proxy.port}', f'tcp:{proxy.port}'], check=True, capture_output=True)
            try:
                self.connect_workspace(proxy.address, proxy)
                yield proxy
            finally:
                evidence = proxy.snapshot()
                directory = Path('artifacts/mobile'); directory.mkdir(parents=True, exist_ok=True)
                (directory / f'appium-{PLATFORM}-{self._testMethodName}-fault.json').write_text(json.dumps(evidence, indent=2))
                if adb: subprocess.run([adb, '-s', os.environ['ZENBEEL_DEVICE'], 'reverse', '--remove', f'tcp:{proxy.port}'], check=True, capture_output=True)

    def save_note(self, name, text):
        self.tap('new_note'); self.fill('name_input', name); self.fill('note_body', text); self.tap('save_note')

    def test_text_preview_is_exact_read_only_and_reports_unsupported_files(self):
        base = os.environ['ZENBEEL_MOBILE_URL']
        with urllib.request.urlopen(base + '/api/v1/session', timeout=5) as response:
            csrf = json.load(response)['csrf']
        cases = [('text', '家族 🦀\n<em>literal text</em>'.encode(), None), ('empty', b'', None),
                 ('binary', b'\0\xff', 'UTF-8'), ('large', b'a' * (256 * 1024 + 1), '256 KiB')]
        for label, original, failure in cases:
            with self.subTest(kind=label):
                name = 'AppiumPreview-' + uuid.uuid4().hex[:8] + '.txt'
                boundary = uuid.uuid4().hex
                body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                        'Content-Type: application/octet-stream\r\n\r\n').encode() + original + f'\r\n--{boundary}--\r\n'.encode()
                request = urllib.request.Request(base + '/api/v1/files', data=body, headers={
                    'X-Zenbeel-CSRF': csrf, 'Accept': 'application/json', 'Content-Type': 'multipart/form-data; boundary=' + boundary})
                with urllib.request.urlopen(request, timeout=15) as response: item = json.load(response)
                self.search(name); self.tap('item_' + name); self.tap('preview_item')
                if failure:
                    self.wait.until(lambda _: failure in self.element('error_message').text)
                    self.assertFalse(self.has_element('preview_content'))
                else:
                    self.wait.until(lambda _: self.element('preview_name').text == name)
                    if original:
                        self.assertEqual(self.element('preview_content').text, original.decode())
                    else:
                        self.assertEqual(self.element('preview_empty').text, 'This file is empty.')
                    self.tap('close_preview')
                    self.wait.until(lambda _: not self.has_element('preview_name'))
                with urllib.request.urlopen(base + '/files/' + item['id'] + '/download', timeout=10) as response:
                    self.assertEqual(response.read(), original)
                request = urllib.request.Request(base + '/items/' + item['id'] + '/trash', data=b'',
                    headers={'X-Zenbeel-CSRF': csrf, 'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded'})
                with urllib.request.urlopen(request, timeout=10) as response: self.assertEqual(response.status, 200)

    def upload_status(self, title):
        self.transfer_wait.until(lambda _: self.element('upload_status').text == title)

    def has_element(self, identifier):
        return bool(self.driver.find_elements(AppiumBy.ACCESSIBILITY_ID if PLATFORM == 'ios' else AppiumBy.ID, identifier))

    def reopen_app(self):
        self.driver.terminate_app('org.zenbeel.app')
        self.driver.activate_app('org.zenbeel.app')

    def install_preview(self, path, downgrade=False):
        self.driver.terminate_app('org.zenbeel.app')
        if PLATFORM == 'ios':
            subprocess.run(['xcrun', 'simctl', 'install', os.environ['ZENBEEL_DEVICE'], str(path)], check=True, timeout=120)
        else:
            adb = str(Path(os.environ['ANDROID_HOME']) / 'platform-tools/adb')
            subprocess.run([adb, '-s', os.environ['ZENBEEL_DEVICE'], 'install', '--no-streaming', '-r', *(['-d'] if downgrade else []), str(path)], check=True, timeout=180)
        def activate_installed(driver):
            try: driver.activate_app('org.zenbeel.app')
            except InvalidArgumentException as error:
                # simctl can finish before SpringBoard releases its install lock.
                # Retry only that explicit state within the existing UI deadline.
                if PLATFORM != 'ios' or not ios_install_in_progress(error.msg): raise
                return False
            return True
        self.wait.until(activate_installed, 'The installed app did not become launchable')

    def journal_directory(self):
        if PLATFORM == 'android': return 'no_backup/pending-upload-v1'
        container = subprocess.check_output(['xcrun', 'simctl', 'get_app_container', os.environ['ZENBEEL_DEVICE'], 'org.zenbeel.app', 'data'], text=True).strip()
        return Path(container) / 'Library/Application Support/pending-upload-v1'

    def device_command(self, *args, **kwargs):
        adb = str(Path(os.environ['ANDROID_HOME']) / 'platform-tools/adb')
        # Shell v2 carries stdin EOF and the remote exit status; exec-out can
        # leave a binary writer waiting forever. No PTY keeps ciphertext exact.
        return subprocess.run([adb, '-s', os.environ['ZENBEEL_DEVICE'], 'shell', '-T', 'run-as', 'org.zenbeel.app', *args], check=True, timeout=15, **kwargs)

    def record_paths(self):
        root = self.journal_directory()
        if PLATFORM == 'ios': return sorted(root.rglob('pending.enc'))
        paths = self.device_command('find', root, '-type', 'f', '-name', 'pending.enc', capture_output=True).stdout.decode().splitlines()
        assert all(path.startswith(root + '/') and '..' not in Path(path).parts for path in paths)
        return sorted(paths)

    def encrypted_records(self):
        records = {str(path): path.read_bytes() if PLATFORM == 'ios' else self.device_command('cat', path, capture_output=True).stdout
                   for path in self.record_paths()}
        return relative_records(records, self.journal_directory())

    def encrypted_record(self):
        records = self.encrypted_records()
        self.assertEqual(len(records), 1, 'This scenario must retain exactly one encrypted request')
        return next(iter(records.values()))

    def write_encrypted_record(self, encrypted):
        paths = self.record_paths(); self.assertEqual(len(paths), 1)
        if PLATFORM == 'ios': paths[0].write_bytes(encrypted)
        else: self.device_command('tee', paths[0], input=encrypted, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    def journal_permissions(self, mode):
        assert mode in {0o500, 0o700}
        root = self.journal_directory()
        if PLATFORM == 'ios':
            for directory in [*root.glob('queue-*'), root]: directory.chmod(mode)
        else:
            directories = self.device_command('find', root, '-type', 'd', capture_output=True).stdout.decode().splitlines()
            assert all(path == root or path.startswith(root + '/queue-') for path in directories)
            for directory in reversed(directories): self.device_command('chmod', format(mode, 'o'), directory, capture_output=True)

    def test_upload_retry_preserves_a_committed_file_and_workspace(self):
        name = 'Retry-' + uuid.uuid4().hex[:10] + '.txt'
        content = 'Saved once despite a lost response.'
        with self.fault_workspace() as proxy:
            self.save_note(name, content); self.upload_status('Upload not confirmed')
            encrypted = self.encrypted_record()
            self.assertNotIn(content.encode(), encrypted)
            self.assertNotIn(name.encode(), encrypted)
            self.wait.until(lambda _: self.element('new_note').is_enabled(),
                            'A durable pending file must leave room for another queued file after refresh')
            self.tap('discard_upload'); self.tap('cancel_discard_upload')
            self.assertTrue(self.element('retry_upload').is_enabled())
            self.tap('settings_tab'); self.set_workspace_address('http://127.0.0.1:1')
            self.assertFalse(self.element('connect_workspace').is_enabled(), 'A pending upload must stay bound to its original workspace')
            self.reopen_app()
            self.upload_status('Upload not confirmed')
            self.assertEqual(len(proxy.uploads), 1, 'Recovery must wait for an explicit Retry')
            # Recovery publishes the pending status before its library refresh
            # finishes. Check the control when that asynchronous work completes.
            self.wait.until(lambda _: self.element('new_note').is_enabled(),
                            'Recovery must enable another queued file after loading the original workspace')
            self.tap('settings_tab')
            recovered_address = self.element('workspace_url').get_attribute('value') if PLATFORM == 'ios' else self.element('workspace_url').text
            self.assertEqual(recovered_address, proxy.address, 'Recovery must restore the original workspace')
            self.assertFalse(self.element('connect_workspace').is_enabled())
            self.tap('library_tab'); self.tap('retry_upload'); self.upload_status('Saved')
            self.assertFalse(self.has_element('retry_upload'))
            self.assertEqual(len(proxy.uploads), 2)
            self.assertEqual(len({attempt['key'] for attempt in proxy.uploads}), 1)
            uuid.UUID(proxy.uploads[0]['key'])
            self.assertEqual(proxy.uploads[0]['digest'], proxy.uploads[1]['digest'])
            self.assertEqual(proxy.uploads[0]['receipt'], proxy.uploads[1]['receipt'])
            items = self.items(name)
            self.assertEqual(len(items), 1)
            with urllib.request.urlopen(os.environ['ZENBEEL_MOBILE_URL'] + '/files/' + items[0]['id'] + '/download', timeout=5) as response:
                self.assertEqual(response.read(), content.encode())
            self.driver.save_screenshot(str(Path('artifacts/mobile') / f'appium-{PLATFORM}-upload-retry.png'))

    def test_queue_capacity_discard_restart_and_serial_resume_preserve_each_request(self):
        names = ['Batch-' + uuid.uuid4().hex[:8] + '-' + str(index) + '.txt' for index in range(5)]
        with self.fault_workspace() as proxy:
            for index, name in enumerate(names):
                self.save_note(name, 'Queued original ' + str(index))
                self.upload_status('Upload not confirmed' if index == 0 else 'Queued')
            self.assertEqual(len(proxy.uploads), 1, 'Adding queued files must never retry existing work')
            self.assertFalse(self.element('new_note').is_enabled(), 'The sixth file must be blocked at capacity')
            self.assertEqual(len(self.encrypted_records()), 5)
            self.tap('transfers_tab')
            self.assertIn('5 pending', self.element('transfer_count').text)
            if PLATFORM == 'ios':
                # SwiftUI materializes rows as the list scrolls. A name-based
                # scroll cannot find an off-screen row that does not exist yet.
                for _ in range(5):
                    rows = self.driver.find_elements(AppiumBy.ACCESSIBILITY_ID, 'transfer_' + names[-1])
                    if any(row.is_displayed() for row in rows): break
                    collection = self.driver.find_element(AppiumBy.CLASS_NAME, 'XCUIElementTypeCollectionView')
                    self.driver.execute_script('mobile: scroll', {'elementId': collection.id, 'direction': 'down'})
                else: self.fail('The fifth transfer did not become visible after scrolling its list')
            else:
                self.driver.execute_script('mobile: scroll', {'strategy': 'id', 'selector': 'transfer_' + names[-1], 'maxSwipes': 5})
            self.tap('transfer_' + names[-1])
            self.tap('discard_upload'); self.tap('cancel_discard_upload')
            self.assertEqual(len(self.encrypted_records()), 5)
            self.tap('discard_upload'); self.tap('confirm_discard_upload')
            self.wait.until(lambda _: '4 pending' in self.element('transfer_count').text)
            before = self.encrypted_records()
            self.assertEqual(len(before), 4)
            self.assertEqual(self.items(names[-1]), [], 'Discarding an unsent file must not upload it')
            self.reopen_app(); self.upload_status('Upload not confirmed')
            self.assertEqual(self.encrypted_records(), before, 'Recovery must not rewrite retained ciphertext')
            self.assertEqual(len(proxy.uploads), 1, 'Process restart must not automatically transmit any file')
            self.wait.until(lambda _: self.element('new_note').is_enabled(),
                            'Recovering four pending files must leave one queue slot after the library loads')
            self.tap('transfers_tab')
            # Lose the first result again: Resume must stop before the second file.
            with proxy.lock: proxy.injected = False
            self.tap('resume_transfers'); self.upload_status('Upload not confirmed')
            self.wait.until(lambda _: self.element('resume_transfers').is_enabled())
            self.assertEqual(len(proxy.uploads), 2)
            self.assertEqual(self.encrypted_records(), before)
            self.tap('resume_transfers')
            self.transfer_wait.until(lambda _: '0 pending' in self.element('transfer_count').text)
            self.upload_status('Saved')
            self.assertEqual(len(proxy.uploads), 6)
            self.assertEqual(len({attempt['key'] for attempt in proxy.uploads[:3]}), 1)
            self.assertEqual(len({attempt['digest'] for attempt in proxy.uploads[:3]}), 1)
            self.assertEqual(len({attempt['key'] for attempt in proxy.uploads}), 4)
            self.assertEqual(self.encrypted_records(), {})
            for index, name in enumerate(names[:-1]):
                saved = self.items(name); self.assertEqual(len(saved), 1)
                with urllib.request.urlopen(os.environ['ZENBEEL_MOBILE_URL'] + '/files/' + saved[0]['id'] + '/download', timeout=5) as response:
                    self.assertEqual(response.read(), ('Queued original ' + str(index)).encode())
            self.driver.save_screenshot(str(Path('artifacts/mobile') / f'appium-{PLATFORM}-transfers.png'))

    def test_v007_pending_upload_survives_an_in_place_upgrade(self):
        name = 'Upgrade-' + uuid.uuid4().hex[:10] + '.txt'
        second = 'After-' + name
        self.install_preview(self.upgrade_baseline, downgrade=True)
        try:
            with self.fault_workspace() as proxy:
                self.save_note(name, 'Retained by the published v0.0.7 app.'); self.upload_status('Upload not confirmed')
                legacy = self.encrypted_record()
                self.assertEqual(len(self.record_paths()), 1)
                self.assertEqual(str(self.record_paths()[0]), str(self.journal_directory()) + '/pending.enc')
                self.install_preview(self.current_preview[PLATFORM])
                self.upload_status('Upload not confirmed')
                self.assertEqual(self.encrypted_record(), legacy, 'Upgrade must retain the v0.0.7 ciphertext and device key')
                self.assertEqual(len(proxy.uploads), 1, 'Upgrade recovery must not upload automatically')
                self.save_note(second, 'Queued after the upgrade.'); self.upload_status('Queued')
                self.assertEqual(len(self.encrypted_records()), 2)
                self.assertIn(legacy, self.encrypted_records().values())
                self.assertEqual(len(proxy.uploads), 1)
                self.tap('transfers_tab'); self.tap('resume_transfers')
                self.transfer_wait.until(lambda _: '0 pending' in self.element('transfer_count').text)
                self.upload_status('Saved')
                self.assertEqual(len(proxy.uploads), 3)
                self.assertEqual(proxy.uploads[0], proxy.uploads[1], 'Legacy Retry must keep its request ID, bytes and receipt')
                self.assertNotEqual(proxy.uploads[1]['key'], proxy.uploads[2]['key'])
                self.assertEqual(self.encrypted_records(), {})
                for filename, content in [(name, b'Retained by the published v0.0.7 app.'), (second, b'Queued after the upgrade.')]:
                    saved = [item for item in self.items(filename) if item['name'] == filename]
                    self.assertEqual(len(saved), 1)
                    with urllib.request.urlopen(os.environ['ZENBEEL_MOBILE_URL'] + '/files/' + saved[0]['id'] + '/download', timeout=5) as response:
                        self.assertEqual(response.read(), content)
        finally:
            self.install_preview(self.current_preview[PLATFORM])

    def test_v009_queue_survives_upgrade_and_a_new_driver_session(self):
        report = Path(os.environ.get('ZENBEEL_UPGRADE_REPORT', f'artifacts/mobile/appium-{PLATFORM}-upgrade-v009.json'))
        report.unlink(missing_ok=True)
        self.assertEqual(self.encrypted_records(), {}, 'Upgrade acceptance requires an empty owned fixture')
        marker = uuid.uuid4().hex[:10]
        originals = [(f'Upgrade-nine-{marker}-{index}.txt', f'Retained v0.0.9 original {index}.'.encode())
                     for index in range(2)]
        self.install_preview(self.queue_upgrade_baseline, downgrade=True)
        try:
            with self.fault_workspace() as proxy:
                for index, (name, original) in enumerate(originals):
                    self.save_note(name, original.decode())
                    self.upload_status('Upload not confirmed' if index == 0 else 'Queued')
                before = self.encrypted_records()
                self.assertEqual(len(before), 2)
                for _, original in originals:
                    for encrypted in before.values(): self.assertNotIn(original, encrypted)
                self.assertEqual(len(proxy.uploads), 1, 'The second file must remain unsent')
                self.install_preview(self.current_preview[PLATFORM])
                self.upload_status('Upload not confirmed')
                installed = self.encrypted_records()
                self.assertEqual(installed, before, 'Upgrade must preserve both record identities, ciphertext and device keys')
                self.assertEqual(len(proxy.uploads), 1, 'Installing an upgrade must not resume uploads')
                # A new automation session used to reset app data by default.
                # Reattach to the same fault workspace without resetting data.
                self.driver.quit()
                type(self).start_session(workspace=proxy.address)
                self.upload_status('Upload not confirmed')
                reattached = self.encrypted_records()
                self.assertEqual(reattached, before, 'Attaching Appium must preserve both encrypted records')
                self.assertEqual(len(proxy.uploads), 1, 'Reattaching must not resume uploads')
                self.tap('transfers_tab'); self.tap('resume_transfers')
                self.transfer_wait.until(lambda _: '0 pending' in self.element('transfer_count').text)
                self.upload_status('Saved')
                attempts = proxy.snapshot()['uploads']
                self.assertEqual(len(attempts), 3)
                self.assertEqual(attempts[0], attempts[1], 'Retry must retain the request ID, multipart bytes and server receipt')
                self.assertIsNotNone(attempts[0]['receipt'])
                self.assertNotEqual(attempts[1]['key'], attempts[2]['key'])
                self.assertEqual(self.encrypted_records(), {})
                downloads = {}
                for name, original in originals:
                    saved = [item for item in self.items(name) if item['name'] == name]
                    self.assertEqual(len(saved), 1)
                    with urllib.request.urlopen(os.environ['ZENBEEL_MOBILE_URL'] + '/files/' + saved[0]['id'] + '/download', timeout=5) as response:
                        downloaded = response.read()
                    self.assertEqual(downloaded, original)
                    downloads[name] = downloaded
                report.parent.mkdir(parents=True, exist_ok=True)
                report.write_text(json.dumps({
                    'schema_version': 1, 'platform': PLATFORM, 'outcome': 'passed',
                    'baseline': dict(version='v0.0.9', **baseline(PLATFORM, 'v0.0.9')),
                    'candidate': self.candidate,
                    'records_before': record_fingerprints(before),
                    'records_after_install': record_fingerprints(installed),
                    'records_after_reattach': record_fingerprints(reattached),
                    'attempts_before_resume': 1, 'attempts': attempts,
                    'download_sha256': record_fingerprints(downloads), 'pending_records': 0,
                }, indent=2) + '\n')
        finally:
            self.install_preview(self.current_preview[PLATFORM])

    def test_corrupt_recovery_is_visible_and_keeps_the_original_copy(self):
        name = 'Recovery-' + uuid.uuid4().hex[:10] + '.txt'
        with self.fault_workspace() as proxy:
            self.save_note(name, 'Recover this exact copy.'); self.upload_status('Upload not confirmed')
            original = self.encrypted_record(); saved = self.items(name)
            corrupted = original[:-1] + bytes([original[-1] ^ 1])
            self.driver.terminate_app('org.zenbeel.app')
            self.write_encrypted_record(corrupted)
            self.driver.activate_app('org.zenbeel.app')
            self.upload_status('Upload recovery unavailable')
            self.assertFalse(self.element('new_note').is_enabled())
            self.assertFalse(self.has_element('retry_upload'))
            self.tap('retry_recovery')
            self.wait.until(lambda _: self.element('retry_recovery').is_enabled())
            self.upload_status('Upload recovery unavailable')
            self.assertEqual(self.encrypted_record(), corrupted)
            self.assertEqual(len(proxy.uploads), 1)
            self.write_encrypted_record(original)
            self.tap('retry_recovery'); self.upload_status('Upload not confirmed')
            self.assertEqual(self.encrypted_record(), original)
            self.assertEqual(len(proxy.uploads), 1, 'Unlocking recovery must not send an upload')
            self.tap('discard_upload'); self.tap('confirm_discard_upload')
            self.wait.until(lambda _: not self.has_element('upload_status') and self.element('new_note').is_enabled())
            self.assertEqual(self.items(name), saved)

    def test_unwritable_storage_prevents_transmission_and_explicit_retry_recovers(self):
        name = 'Storage-' + uuid.uuid4().hex[:10] + '.txt'
        with self.fault_workspace() as proxy:
            self.journal_permissions(0o500)
            try:
                self.save_note(name, 'Wait for durable storage.'); self.upload_status('Upload not confirmed')
                self.assertIn('No upload was sent', self.element('upload_message').text)
                self.assertEqual(proxy.uploads, [])
                self.assertEqual(self.items(name), [])
            finally: self.journal_permissions(0o700)
            self.tap('retry_upload')
            self.wait.until(lambda _: proxy.committed.is_set(),
                            'Retry must reach the server after storage access returns')
            self.upload_status('Upload not confirmed')
            self.wait.until(lambda _: self.element('retry_upload').is_enabled())
            self.assertEqual(len(proxy.uploads), 1)
            self.tap('retry_upload'); self.upload_status('Saved')
            self.assertEqual(len(proxy.uploads), 2)
            self.assertEqual(proxy.uploads[0]['key'], proxy.uploads[1]['key'])
            self.assertEqual(len(self.items(name)), 1)

    def test_saved_file_stays_saved_when_removing_the_local_copy_fails(self):
        name = 'Cleanup-' + uuid.uuid4().hex[:10] + '.txt'
        with self.fault_workspace(fault='response_pause') as proxy:
            self.save_note(name, 'Already saved; do not upload again.')
            self.assertTrue(proxy.committed.wait(10), 'The server must save before its response is released')
            try:
                self.journal_permissions(0o500)
                proxy.release_response.set()
                self.upload_status('Saved')
                self.assertFalse(self.element('new_note').is_enabled())
                self.assertFalse(self.has_element('retry_upload'))
                self.tap('cleanup_upload')
                self.wait.until(lambda _: self.element('cleanup_upload').is_enabled())
                self.upload_status('Saved')
                self.assertEqual(len(proxy.uploads), 1)
            finally:
                self.journal_permissions(0o700)
                proxy.release_response.set()
            self.tap('cleanup_upload')
            self.wait.until(lambda _: self.element('new_note').is_enabled())
            self.upload_status('Saved')
            self.assertFalse(self.has_element('cleanup_upload'))
            self.assertEqual(len(proxy.uploads), 1)
            self.assertEqual(len(self.items(name)), 1)

    def test_discarding_an_unconfirmed_copy_does_not_delete_a_saved_file(self):
        name = 'Discard-' + uuid.uuid4().hex[:10] + '.txt'
        with self.fault_workspace() as proxy:
            self.save_note(name, 'The server copy must remain.'); self.upload_status('Upload not confirmed')
            original = self.items(name)
            self.assertEqual(len(original), 1)
            self.tap('discard_upload'); self.tap('confirm_discard_upload')
            self.wait.until(lambda _: not self.has_element('upload_status') and self.element('new_note').is_enabled())
            self.assertEqual(self.items(name), original)
            self.assertEqual(len(proxy.uploads), 1)

    def test_saved_upload_survives_a_failed_library_refresh(self):
        name = 'Refresh-' + uuid.uuid4().hex[:10] + '.txt'
        with self.fault_workspace(fault='refresh') as proxy:
            self.save_note(name, 'The upload is already saved.'); self.upload_status('Saved')
            self.assertIn('Refresh', self.element('error_message').text)
            self.assertFalse(self.has_element('retry_upload'))
            self.tap('refresh'); self.search(name)
            self.assertTrue(self.element('item_' + name).is_displayed())
            self.assertEqual(len(proxy.uploads), 1)
            self.assertEqual(len(self.items(name)), 1)

    def test_library_file_lifecycle_and_system_share(self):
        name = 'Appium-' + uuid.uuid4().hex[:10] + '.txt'
        renamed = 'Renamed-' + name
        self.tap('library_tab')
        self.tap('new_note'); self.fill('name_input', name); self.fill('note_body', 'Created through native Appium.')
        self.tap('save_note'); self.search(name); self.tap('item_' + name); self.tap('rename_item')
        self.fill('name_input', renamed); self.tap('save_name'); self.search(renamed)
        self.tap('item_' + renamed); self.tap('share_item')
        if PLATFORM == 'ios':
            # Export through the actual system activity into this disposable
            # simulator, then read its File Provider output byte for byte.
            self.tap_locator(AppiumBy.IOS_PREDICATE, 'type == "XCUIElementTypeCell" AND label == "Save to Files"')
            self.tap_locator(AppiumBy.ACCESSIBILITY_ID, 'Save')
            self.wait.until(lambda _: self.element('library_tab').is_displayed())
            devices = json.loads(subprocess.check_output(['xcrun', 'simctl', 'list', 'devices', '--json'], text=True))['devices']
            data = Path(next(device['dataPath'] for group in devices.values() for device in group if device['udid'] == os.environ['ZENBEEL_DEVICE']))
            exported = self.wait.until(lambda _: next((path for path in (data / 'Containers/Shared/AppGroup').rglob(renamed) if 'File Provider Storage' in path.parts and path.is_file()), False))
            self.assertEqual(exported.read_bytes(), b'Created through native Appium.')
        else:
            self.wait.until(lambda d: d.current_package != 'org.zenbeel.app' or d.find_elements(AppiumBy.ID, 'android:id/resolver_list'))
            self.driver.back()
        self.tap('item_' + renamed); self.tap('trash_item'); self.tap('trash_tab')
        self.search(renamed)
        self.tap('item_' + renamed); self.tap('restore_item'); self.tap('library_tab')
        self.search(renamed)
        self.assertTrue(self.element('item_' + renamed).is_displayed())
        directory = Path('artifacts/mobile'); directory.mkdir(parents=True, exist_ok=True)
        self.driver.save_screenshot(str(directory / f'appium-{PLATFORM}.png'))

    def test_native_import_preserves_original_bytes(self):
        self.tap('library_tab')
        marker = uuid.uuid4().hex[:10]
        source_query = 'Photo-' if PLATFORM == 'ios' else 'AppiumImport-'
        previous = {item['id'] for item in self.items(source_query)}
        folder_name = 'Destination-' + marker
        self.tap('new_folder'); self.fill('name_input', folder_name); self.tap('save_name')
        folder = self.wait.until(lambda _: next((item for item in self.items(folder_name) if item['kind'] == 'folder'), False))
        if PLATFORM == 'android':
            name = 'AppiumImport-' + marker + '.txt'
            original = ('Native document import ' + marker + '\n日本語\n').encode()
            fixture = Path('artifacts/mobile') / name
            fixture.parent.mkdir(parents=True, exist_ok=True); fixture.write_bytes(original)
            adb = str(Path(os.environ['ANDROID_HOME']) / 'platform-tools/adb')
            target = '/sdcard/Download/' + name
            device = os.environ['ZENBEEL_DEVICE']
            subprocess.run([adb, '-s', device, 'push', str(fixture), target], check=True, capture_output=True, timeout=30)
            self.addCleanup(subprocess.run, [adb, '-s', device, 'shell', 'rm', '--', target], check=True, capture_output=True, timeout=15)
            # Index this exact fixture before opening DocumentsUI. The pinned
            # Appium pushFile helper passes literal quotes to its media scanner.
            scan = subprocess.run([adb, '-s', device, 'shell', 'am', 'broadcast', '-n', 'io.appium.settings/.receivers.MediaScannerReceiver', '-a', 'io.appium.settings.scan_media', '--es', 'path', target, '--receiver-foreground'], check=True, capture_output=True, text=True, timeout=15)
            self.assertIn('result=-1', scan.stdout, 'The native file fixture was not indexed')
            def select_source():
                self.tap('import_file')
                self.tap_locator(AppiumBy.ACCESSIBILITY_ID, 'Show roots')
                self.tap_locator(AppiumBy.ANDROID_PREDICATE, 'resourceId == "android:id/title" AND text == "Downloads"')
                self.tap_locator(AppiumBy.ANDROID_PREDICATE, 'text == "' + name + '"')
        else:
            original = self.photo_bytes
            def select_source():
                # The horizontal action strip extends beyond a phone's viewport.
                anchor = self.element('new_note').rect
                self.driver.execute_script('mobile: dragFromToForDuration', {'duration': 0.5, 'fromX': self.driver.get_window_size()['width'] - 30, 'fromY': anchor['y'] + anchor['height'] / 2, 'toX': 30, 'toY': anchor['y'] + anchor['height'] / 2})
                self.tap('import_photo')
                # Resolve recycled photo cells inside the bounded tap wait.
                self.tap_locator(AppiumBy.IOS_PREDICATE, 'type == "XCUIElementTypeImage" AND label BEGINSWITH "Photo,"')
        select_source()
        self.element('upload_review')
        self.tap('cancel_upload_review')
        self.wait.until(lambda _: not self.has_element('upload_review'))
        self.assertEqual(previous, {item['id'] for item in self.items(source_query)}, 'Cancelling review must not upload the source')
        select_source()
        self.element('upload_review')
        self.fill('review_name', 'invalid/name'); self.tap('save_upload_review')
        self.assertIn('slashes', self.element('review_error').text)
        self.assertEqual(previous, {item['id'] for item in self.items(source_query)}, 'Invalid metadata must not upload the source')
        reviewed = 'Reviewed-' + marker + ('.png' if PLATFORM == 'ios' else '.txt')
        self.fill('review_name', reviewed)
        self.tap('review_destination'); self.tap('review_folder_' + folder['id'])
        self.tap('save_upload_review'); self.upload_status('Saved')
        item = self.wait.until(lambda _: next(iter(self.items(reviewed)), False))
        self.assertEqual(len(self.items(reviewed)), 1)
        self.assertEqual(item['name'], reviewed)
        self.assertEqual(item['parent_id'], folder['id'])
        with urllib.request.urlopen(os.environ['ZENBEEL_MOBILE_URL'] + '/files/' + item['id'] + '/download', timeout=5) as response:
            downloaded = response.read()
        self.assertEqual(downloaded, original)
        self.search(item['name'])
        self.assertTrue(self.element('item_' + item['name']).is_displayed())

    def select_documents(self, fixture):
        try:
            self.select_documents_in_picker(fixture)
        except Exception:
            # Capture before DocumentFixtures removes its files; otherwise the
            # system picker may navigate away and hide the failed state.
            self.capture_diagnostics('document-picker')
            raise

    def select_documents_in_picker(self, fixture):
        self.tap('import_file')
        names = list(fixture.files)
        if PLATFORM == 'android':
            self.tap_locator(AppiumBy.ACCESSIBILITY_ID, 'Show roots')
            self.tap_locator(AppiumBy.ANDROID_PREDICATE, 'resourceId == "android:id/title" AND text == "Downloads"')
            first = self.wait.until(lambda driver: driver.find_element(AppiumBy.ANDROID_PREDICATE, 'text == "' + names[0] + '"'))
            self.driver.execute_script('mobile: longClickGesture', {'elementId': first.id})
            for name in names[1:]:
                self.tap_locator(AppiumBy.ANDROID_PREDICATE, 'text == "' + name + '"')
            self.tap_locator(AppiumBy.ID, 'com.android.documentsui:id/action_menu_select')
        else:
            # The picker can reopen at Recents, Browse, or the last folder.
            # Navigate only through visible system controls to local storage.
            self.wait.until(lambda driver: driver.find_elements(AppiumBy.IOS_PREDICATE, 'label == "Browse" OR label BEGINSWITH "On My iPhone"'))
            for _ in range(3):
                local = self.driver.find_elements(AppiumBy.IOS_PREDICATE, 'label BEGINSWITH "On My iPhone"')
                if any(item.is_displayed() for item in local): break
                self.tap_locator(AppiumBy.IOS_PREDICATE, 'type == "XCUIElementTypeButton" AND label == "Browse"')
            self.tap_locator(AppiumBy.IOS_PREDICATE, 'label BEGINSWITH "On My iPhone"')
            self.tap_locator(AppiumBy.IOS_PREDICATE, 'label BEGINSWITH "' + fixture.folder_name + '"')
            for name in names:
                self.tap_locator(AppiumBy.IOS_PREDICATE, 'label BEGINSWITH "' + name.removesuffix('.txt') + '"')
            self.tap_locator(AppiumBy.IOS_PREDICATE, 'type == "XCUIElementTypeButton" AND label BEGINSWITH "Open"')

    def test_batch_import_reviews_saved_skipped_and_cancelled_files_individually(self):
        marker = uuid.uuid4().hex[:10]
        folder_name = 'BatchFolder-' + marker
        self.tap('new_folder'); self.fill('name_input', folder_name); self.tap('save_name')
        folder = self.wait.until(lambda _: next((item for item in self.items(folder_name) if item['kind'] == 'folder'), False))
        with DocumentFixtures(PLATFORM, os.environ['ZENBEEL_DEVICE'], marker) as fixture:
            names = list(fixture.files)
            self.driver.activate_app('org.zenbeel.app')
            self.select_documents(fixture)
            # Source loading can replace SwiftUI's progress label after lookup.
            # Read within the wait so stale-element handling also covers text.
            self.wait.until(lambda _: '1 of 3' in self.element('import_progress').text)
            original_name = self.element('review_name').get_attribute('value') if PLATFORM == 'ios' else self.element('review_name').text
            self.assertIn(original_name, fixture.files)
            self.assertFalse(self.items(marker + '-1'))
            renamed = 'ReviewedBatch-' + marker + '.txt'
            self.fill('review_name', renamed)
            self.tap('review_destination'); self.tap('review_folder_' + folder['id'])
            self.tap('pause_import')
            self.element('pending_import')
            self.tap('settings_tab')
            self.assertFalse(self.element('connect_workspace').is_enabled(), 'Unreviewed selections must bind the workspace')
            self.tap('continue_import')
            self.wait.until(lambda _: '1 of 3' in self.element('import_progress').text)
            self.assertEqual(self.element('review_name').get_attribute('value') if PLATFORM == 'ios' else self.element('review_name').text, renamed)
            self.assertEqual(self.element('review_destination_name').text, folder_name)
            self.tap('save_upload_review')
            self.wait.until(lambda _: '2 of 3' in self.element('import_progress').text)
            self.tap('skip_import')
            self.wait.until(lambda _: '3 of 3' in self.element('import_progress').text)
            self.tap('cancel_upload_review')
            self.wait.until(lambda _: not self.has_element('import_progress'))
            saved = self.wait.until(lambda _: next(iter(self.items(renamed)), False))
            self.assertEqual(saved['parent_id'], folder['id'])
            self.assertEqual(len(self.items(renamed)), 1)
            with urllib.request.urlopen(os.environ['ZENBEEL_MOBILE_URL'] + '/files/' + saved['id'] + '/download', timeout=5) as response:
                self.assertEqual(response.read(), fixture.files[original_name])
            for name in names:
                self.assertFalse(self.items(name), 'Only the explicitly saved, renamed document may exist')
            self.tap('settings_tab')
            self.assertTrue(self.element('connect_workspace').is_enabled())
            self.driver.terminate_app('org.zenbeel.app'); self.driver.activate_app('org.zenbeel.app')
            self.assertFalse(self.has_element('pending_import'))
            self.assertEqual(len(self.items(renamed)), 1)

    def test_import_retries_unreadable_source_without_uploading(self):
        marker = uuid.uuid4().hex[:10]
        with DocumentFixtures(PLATFORM, os.environ['ZENBEEL_DEVICE'], marker, count=1) as fixture:
            name = next(iter(fixture.files))
            fixture.replace(name, b'x' * (25 * 1024 * 1024 + 1))
            self.driver.activate_app('org.zenbeel.app')
            self.select_documents(fixture)
            self.wait.until(lambda _: '1 of 1' in self.element('import_progress').text)
            self.assertIn('25', self.element('review_error').text)
            self.tap('retry_import_read')
            self.assertIn('25', self.element('review_error').text)
            self.tap('cancel_upload_review')
            self.assertFalse(self.items(name))

    def test_scanner_capability(self):
        self.tap('library_tab')
        if PLATFORM == 'ios':
            self.assertFalse(self.driver.find_elements(AppiumBy.ACCESSIBILITY_ID, 'scan_document'), 'VisionKit camera capture is unavailable on this simulator')
            return
        previous = {item['id'] for item in self.items('Scan-')}
        def open_scanner():
            self.driver.execute_script('mobile: scroll', {'strategy': 'id', 'selector': 'scan_document', 'direction': 'right', 'maxSwipes': 5})
            self.tap('scan_document')
            self.wait.until(lambda _: self.element('scan_page_count').text == '0 / 5 pages')
        def capture(count):
            self.tap('capture_scan')
            self.wait.until(lambda _: self.element('scan_page_count').text == f'{count} / 5 pages')
        open_scanner()
        self.assertFalse(self.element('save_scan').is_enabled())
        capture(1)
        self.driver.back()
        self.element('new_note')
        self.assertEqual(previous, {item['id'] for item in self.items('Scan-')}, 'Cancel must not upload a partial scan')
        open_scanner()
        for count in range(1, 4): capture(count)
        self.tap('review_scan_page_2')
        self.assertTrue(self.element('reviewed_scan_page').is_displayed())
        self.tap('rotate_scan_page')
        self.assertEqual(self.element('scan_page_rotation').text, 'Rotation 90°')
        self.tap('move_scan_earlier')
        self.assertEqual(self.element('scan_review_position').text, 'Page 1 of 3')
        self.assertFalse(self.element('move_scan_earlier').is_enabled())
        self.tap('move_scan_later')
        self.assertEqual(self.element('scan_review_position').text, 'Page 2 of 3')
        self.tap('move_scan_earlier')
        self.tap('review_scan_page_3'); self.tap('remove_scan_page_3')
        self.wait.until(lambda _: self.element('scan_page_count').text == '2 / 5 pages')
        self.tap('review_scan_page_2')
        self.assertEqual(self.element('scan_page_rotation').text, 'Rotation 90°')
        self.assertEqual(self.element('scan_review_position').text, 'Page 1 of 2')
        self.assertEqual(previous, {item['id'] for item in self.items('Scan-')}, 'Capture must remain local until Save PDF')
        self.tap('save_scan')
        self.element('upload_review')
        self.assertEqual(previous, {item['id'] for item in self.items('Scan-')}, 'Building the PDF must not upload before metadata confirmation')
        reviewed = 'Scan-Appium-' + uuid.uuid4().hex[:10] + '.pdf'
        self.fill('review_name', reviewed)
        self.tap('save_upload_review'); self.upload_status('Saved')
        def scanned(_):
            return next((item for item in self.items('Scan-') if item['id'] not in previous), False)
        item = self.wait.until(scanned)
        self.assertEqual(item['name'], reviewed)
        with urllib.request.urlopen(os.environ['ZENBEEL_MOBILE_URL'] + '/files/' + item['id'] + '/download', timeout=5) as response:
            pdf = response.read()
        self.assertTrue(pdf.startswith(b'%PDF-'))
        self.assertEqual(2, len(re.findall(rb'/Type\s*/Page\b', pdf)), 'The saved scan must contain two PDF page objects')
        Path('artifacts/mobile/appium-android-scan.pdf').write_bytes(pdf)
        self.search(item['name']); self.assertTrue(self.element('item_' + item['name']).is_displayed())

    def test_offline_error_is_visible_and_connection_can_recover(self):
        self.connect_workspace('http://127.0.0.1:1')
        self.assertTrue(self.element('error_message').is_displayed())
        address = os.environ['ZENBEEL_MOBILE_URL'] if PLATFORM == 'ios' else 'http://127.0.0.1:7140'
        self.connect_workspace(address)
        self.assertTrue(self.element('new_note').is_displayed())

    def capture_failed_test(self):
        if any(test is self and error for test, error in self._outcome.result.failures + self._outcome.result.errors):
            self.capture_diagnostics('failure')

    def capture_diagnostics(self, stage):
        directory = Path('artifacts/mobile'); directory.mkdir(parents=True, exist_ok=True)
        prefix = f'appium-{PLATFORM}-{self._testMethodName}-{stage}'
        try:
            self.driver.save_screenshot(str(directory / (prefix + '.png')))
            (directory / (prefix + '.xml')).write_text(self.driver.page_source)
        except Exception as error:
            (directory / (prefix + '-diagnostic-error.txt')).write_text(str(error))

if __name__ == '__main__':
    program = unittest.main(verbosity=2, exit=False)
    require_passing_unittest(program.result)
