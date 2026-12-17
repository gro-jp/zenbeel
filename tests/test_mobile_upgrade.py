# SPDX-License-Identifier: MIT OR Apache-2.0
import hashlib
import importlib.util
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/mobile'))
spec = importlib.util.spec_from_file_location('mobile_upgrade', ROOT / 'scripts/mobile/upgrade.py')
upgrade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upgrade)
COMMIT = 'a' * 40


class UpgradeBaselineTests(unittest.TestCase):
    def test_only_the_ios_installation_busy_error_can_delay_launch(self):
        busy = ('Error Domain=FBSOpenApplicationServiceErrorDomain Code=1 "Open failed." '
                'UserInfo={NSUnderlyingError={Error Domain=FBSOpenApplicationErrorDomain Code=6 '
                '"Application "org.zenbeel.app" is installing or uninstalling, and cannot be launched."}}')
        self.assertTrue(upgrade.ios_install_in_progress(busy))
        preflight = ('Error Domain=FBSOpenApplicationServiceErrorDomain Code=1 '
                     '"The request to open "org.zenbeel.app" failed." '
                     'UserInfo={BSErrorCodeDescription=RequestDenied, NSUnderlyingError=0x123 {'
                     'Error Domain=FBSOpenApplicationErrorDomain Code=6 "Application failed preflight checks" '
                     'UserInfo={BSErrorCodeDescription=Busy, NSLocalizedFailureReason=Application failed preflight checks}}}')
        self.assertTrue(upgrade.ios_install_in_progress(preflight))
        for message in [preflight.replace('Code=6 ', 'Code=60 '),
                        preflight.replace('Code=1 ', 'Code=10 '),
                        preflight.replace('FBSOpenApplicationErrorDomain', 'OtherErrorDomain'),
                        preflight.replace('org.zenbeel.app', 'org.other.app'),
                        preflight.replace('BSErrorCodeDescription=Busy,', 'BSErrorCodeDescription=InvalidSignature,'),
                        preflight.replace('Application failed preflight checks', 'Application has crashed')]:
            with self.subTest(message=message):
                self.assertFalse(upgrade.ios_install_in_progress(message))
        for message in [busy.replace('Code=6 ', 'Code=60 '),
                        busy.replace('FBSOpenApplicationErrorDomain', 'OtherErrorDomain'),
                        busy.replace('org.zenbeel.app', 'org.other.app'),
                        busy.replace('installing or uninstalling', 'crashing'),
                        'Application is not installed', 'Invalid application signature', '', None]:
            with self.subTest(message=message):
                self.assertFalse(upgrade.ios_install_in_progress(message))

    def test_upgrade_uses_the_matching_gradle_debug_store_outside_the_default_home(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Path(directory) / 'runner preferences' / 'debug.keystore'
            store.parent.mkdir(); store.write_bytes(b'disposable debug key')
            certificate = 'ab' * 32
            report = ('Variant: release\nConfig: release\nStore: /unrelated/release.jks\n'
                      'Alias: release\n----------\nVariant: debug\nConfig: debug\n'
                      f'Store: {store}\nAlias: AndroidDebugKey\nSHA-256: ' + ':'.join(['AB'] * 32) + '\n'
                      '----------\nVariant: debugAndroidTest\nConfig: debug\nStore: /ignored/test.jks\n')
            self.assertEqual(upgrade.debug_keystore_from_report(report, certificate), store)

    def test_upgrade_rejects_missing_ambiguous_or_mismatched_debug_signers(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Path(directory) / 'debug.keystore'; store.write_bytes(b'disposable debug key')
            certificate = 'ab' * 32
            report = f'Variant: debug\nConfig: debug\nStore: {store}\nAlias: AndroidDebugKey\nSHA-256: {certificate}\n'
            for invalid in [report + report, report.replace('Variant: debug', 'Variant: release'),
                            report.replace('AndroidDebugKey', 'production'),
                            report.replace(certificate, 'cd' * 32),
                            report.replace(str(store), 'relative/debug.keystore'),
                            report.replace(str(store), str(store.with_name('missing.keystore')))]:
                with self.subTest(report=invalid), self.assertRaises(ValueError):
                    upgrade.debug_keystore_from_report(invalid, certificate)

    def test_android_baseline_requires_both_pinned_bytes_and_source_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'baseline.apk'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('assets/SOURCE_COMMIT', COMMIT + '\n')
                archive.writestr('classes.dex', b'tested old executable')
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            upgrade.verify_baseline(path, 'android', digest, COMMIT)
            with self.assertRaises(ValueError): upgrade.verify_baseline(path, 'android', 'b' * 64, COMMIT)
            with self.assertRaises(ValueError): upgrade.verify_baseline(path, 'android', digest, 'b' * 40)

    def test_ios_baseline_rejects_unsafe_members_and_wrong_provenance(self):
        prefix = 'zenbeel-v0.0.7-ios-simulator/'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'baseline.tar.gz'
            for extra, commit in [(None, COMMIT), ('../outside', COMMIT), (None, 'b' * 40)]:
                with tarfile.open(path, 'w:gz') as archive:
                    members = [(prefix + 'SOURCE_COMMIT', (commit + '\n').encode()), (prefix + 'Zenbeel.app/Zenbeel', b'binary')]
                    if extra: members.append((extra, b'unsafe'))
                    for name, data in members:
                        member = tarfile.TarInfo(name); member.size = len(data)
                        archive.addfile(member, io.BytesIO(data))
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                if extra or commit != COMMIT:
                    with self.assertRaises(ValueError): upgrade.verify_baseline(path, 'ios', digest, COMMIT)
                else: upgrade.verify_baseline(path, 'ios', digest, COMMIT)


if __name__ == '__main__': unittest.main()
