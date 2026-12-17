# SPDX-License-Identifier: MIT OR Apache-2.0
import hashlib
import importlib.util
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/mobile'))
spec = importlib.util.spec_from_file_location('mobile_upgrade', ROOT / 'scripts/mobile/upgrade.py')
upgrade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upgrade)
COMMIT = 'a' * 40


class UpgradeBaselineTests(unittest.TestCase):
    def test_latest_baseline_is_pinned_and_legacy_baseline_remains_available(self):
        for platform in ('android', 'ios'):
            with self.subTest(platform=platform):
                legacy = upgrade.baseline(platform, 'v0.0.7')
                latest = upgrade.baseline(platform, 'v0.0.9')
                self.assertIn('v0.0.7', legacy['filename'])
                self.assertIn('v0.0.9', latest['filename'])
                self.assertNotEqual(legacy['commit'], latest['commit'])
                self.assertRegex(latest['commit'], r'^[0-9a-f]{40}$')
                self.assertRegex(latest['digest'], r'^[0-9a-f]{64}$')
        with patch.object(upgrade.urllib.request, 'urlopen') as download:
            for platform, version in [('web', 'v0.0.9'), ('ios', 'latest'), ('ios', '../v0.0.9')]:
                with self.subTest(platform=platform, version=version), self.assertRaises(ValueError):
                    upgrade.prepare(platform, version)
            download.assert_not_called()

    def test_published_acceptance_never_resigns_an_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'artifacts/mobile-upgrade' / upgrade.baseline('android', 'v0.0.9')['filename']
            archive.parent.mkdir(parents=True); archive.write_bytes(b'verified published fixture')
            with patch.object(upgrade, 'ROOT', root), patch.object(upgrade, 'verify_baseline') as verify, \
                    patch.object(upgrade, 'verify_published_certificate') as certificate, patch.object(upgrade, 'run') as command:
                self.assertEqual(upgrade.prepare('android', 'v0.0.9', published=True), archive)
                verify.assert_called_once()
                certificate.assert_called_once_with(archive)
                command.assert_not_called()
            with patch.object(upgrade.urllib.request, 'urlopen') as download:
                with self.assertRaises(ValueError): upgrade.prepare('android', 'v0.0.7', published=True)
                download.assert_not_called()

    def test_upgrade_sessions_explicitly_preserve_app_data(self):
        for platform in ('iOS', 'Android'):
            original = {'platformName': platform, 'appium:udid': 'owned-device'}
            result = upgrade.preserving_capabilities(original)
            self.assertIs(result['appium:noReset'], True)
            self.assertIs(result['appium:fullReset'], False)
            self.assertEqual(result['appium:udid'], original['appium:udid'])
            self.assertNotIn('appium:noReset', original)
        for destructive in [{'appium:noReset': False}, {'appium:fullReset': True},
                            {'appium:noReset': 'true'}, {'appium:fullReset': 'false'}]:
            with self.subTest(capabilities=destructive), self.assertRaises(ValueError):
                upgrade.preserving_capabilities(destructive)

    def test_container_relocation_keeps_record_identity_and_bytes(self):
        old = '/old-container/Library/Application Support/pending-upload-v1'
        new = '/new-container/Library/Application Support/pending-upload-v1'
        expected = {'queue-first/pending.enc': b'encrypted first', 'queue-second/pending.enc': b'encrypted second'}
        before = upgrade.relative_records({old + '/' + key: value for key, value in expected.items()}, old)
        after = upgrade.relative_records({new + '/' + key: value for key, value in expected.items()}, new)
        self.assertEqual(before, expected)
        self.assertEqual(after, before)
        self.assertNotEqual(before, upgrade.relative_records({new + '/queue-first/pending.enc': b'changed'}, new))
        self.assertNotEqual(before, upgrade.relative_records({new + '/queue-renamed/pending.enc': b'encrypted first',
                                                               new + '/queue-second/pending.enc': b'encrypted second'}, new))
        self.assertEqual(upgrade.relative_records({'no_backup/pending-upload-v1/pending.enc': b'legacy'},
                                                   'no_backup/pending-upload-v1'), {'pending.enc': b'legacy'})

    def test_record_comparison_rejects_outside_paths_traversal_and_duplicate_identities(self):
        root = '/container/journal'
        for records in [{'/container/other/pending.enc': b'x'},
                        {root + '/queue/../pending.enc': b'x'},
                        {root + '/pending.enc': b'x', root + '/./pending.enc': b'y'},
                        {root: b'x'}]:
            with self.subTest(records=records), self.assertRaises(ValueError):
                upgrade.relative_records(records, root)
        with self.assertRaises(ValueError): upgrade.relative_records({}, '/container/../journal')

    def test_upgrade_evidence_contains_fingerprints_without_ciphertext_or_container_paths(self):
        records = {'queue-one/pending.enc': b'sensitive encrypted bytes'}
        evidence = upgrade.record_fingerprints(records)
        self.assertEqual(evidence, {'queue-one/pending.enc': hashlib.sha256(records['queue-one/pending.enc']).hexdigest()})
        self.assertNotIn('sensitive', str(evidence))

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

    def test_ios_archive_prefix_must_match_the_selected_release(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'baseline.tar.gz'
            with tarfile.open(path, 'w:gz') as archive:
                for name, data in [('SOURCE_COMMIT', (COMMIT + '\n').encode()), ('Zenbeel.app/Zenbeel', b'binary')]:
                    member = tarfile.TarInfo('zenbeel-v0.0.9-ios-simulator/' + name); member.size = len(data)
                    archive.addfile(member, io.BytesIO(data))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            upgrade.verify_baseline(path, 'ios', digest, COMMIT, 'v0.0.9')
            with self.assertRaises(ValueError): upgrade.verify_baseline(path, 'ios', digest, COMMIT, 'v0.0.7')


if __name__ == '__main__': unittest.main()
