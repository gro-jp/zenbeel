# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
import json
import io
from pathlib import Path
import plistlib
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/mobile'))
spec = importlib.util.spec_from_file_location('published_upgrade', ROOT / 'scripts/mobile/verify_published_upgrade.py')
published = importlib.util.module_from_spec(spec)
spec.loader.exec_module(published)


class PublishedUpgradeTests(unittest.TestCase):
    def test_fixture_build_selects_the_pinned_compiler_without_changing_the_callers_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / 'rust-toolchain.toml').write_text('[toolchain]\nchannel = "1.100.1"\n')
            compiler = root / 'toolchain/bin/rustc'; compiler.parent.mkdir(parents=True); compiler.touch()
            environment = {'PATH': '/usr/local/bin:/usr/bin', 'RUSTC': '/usr/local/bin/rustc'}
            with patch.object(published.subprocess, 'check_output', return_value=str(compiler) + '\n') as locate:
                toolchain, actual = published.build_environment(root, environment)
            self.assertEqual(toolchain, '1.100.1')
            self.assertEqual(locate.call_args.args[0], ['rustup', 'which', '--toolchain', '1.100.1', 'rustc'])
            self.assertEqual(actual['RUSTC'], str(compiler))
            self.assertEqual(actual['PATH'].split(':')[0], str(compiler.parent))
            self.assertEqual(environment, {'PATH': '/usr/local/bin:/usr/bin', 'RUSTC': '/usr/local/bin/rustc'})

    def test_only_new_or_changed_diagnostics_are_retained_for_this_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'source'; source.mkdir()
            stale = source / 'appium-ios-old.png'; stale.write_bytes(b'previous run')
            overwritten = source / 'appium-ios.log'; overwritten.write_bytes(b'old')
            other_platform = source / 'appium-android.log'; other_platform.write_bytes(b'other platform')
            before = published.diagnostic_snapshot(source, 'ios')
            overwritten.write_bytes(b'current run diagnostics')
            fresh = source / 'appium-ios-failure.xml'; fresh.write_text('<current/>')
            target = root / 'captured'
            published.copy_diagnostics(source, target, 'ios', before)
            self.assertEqual({path.name for path in target.iterdir()}, {overwritten.name, fresh.name})
            self.assertEqual((target / overwritten.name).read_bytes(), b'current run diagnostics')
            self.assertEqual(stale.read_bytes(), b'previous run')

    def test_failed_acceptance_uses_pinned_rust_and_cleans_only_its_owned_fixtures(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / 'VERSION').write_text('0.0.10\n')
            (root / 'rust-toolchain.toml').write_text('[toolchain]\nchannel = "1.100.1"\n')
            compiler = root / 'rustc'; compiler.touch()
            state = root / 'owned'; unrelated = root / 'personal'; unrelated.mkdir()
            (unrelated / 'keep.txt').write_text('personal data')
            args = SimpleNamespace(state=state, candidate=root / 'candidate.apk', platform='android',
                                   port=7145, emulator_port=5566, commit='a' * 40, sha256='b' * 64)
            commands = []
            def execute(command, **kwargs):
                commands.append(command)
                if str(root / 'scripts/mobile/backend.py') in command:
                    backend = state / 'backend'; backend.mkdir()
                    (backend / 'owner.json').write_text('{}')
                    (backend / 'backend.env').write_text('export ZENBEEL_MOBILE_URL=http://127.0.0.1:7145\n'
                                                       f'export ZENBEEL_MOBILE_STATE={backend}\n')
                if str(root / 'scripts/mobile/device.py') in command:
                    device = state / 'device'; device.mkdir()
                    (device / 'device.json').write_text(json.dumps({'platform': 'android', 'device': 'emulator-5566', 'adb': '/sdk/adb'}))
            def failed_acceptance(*_args):
                logs = root / 'artifacts/mobile'; logs.mkdir(parents=True)
                (logs / 'appium-android-suite.log').write_text('acceptance failure evidence')
                raise RuntimeError('acceptance failed')
            def failed_cleanup(*_args):
                self.assertEqual((state / 'diagnostics/appium-android-suite.log').read_text(), 'acceptance failure evidence')
                raise RuntimeError('device cleanup failed')
            with patch.object(published, 'ROOT', root), patch.object(published, 'preflight'), \
                    patch.object(published, 'validate_candidate'), patch.object(published, 'prepare', return_value=root / 'baseline.apk'), \
                    patch.object(published.subprocess, 'run', side_effect=execute), \
                    patch.object(published.subprocess, 'check_output', return_value=str(compiler) + '\n'), \
                    patch.object(published.appium_runner, 'run_suite', side_effect=failed_acceptance), \
                    patch.object(published.cleanup, 'stop_fixtures', side_effect=failed_cleanup) as stop_fixtures:
                with self.assertRaisesRegex(RuntimeError, 'acceptance failed'): published.verify(args)
            self.assertEqual(commands[0][:4], ['rustup', 'run', '1.100.1', 'cargo'])
            stop_fixtures.assert_called_once_with(state / 'device', state / 'backend', state / 'diagnostics/cleanup')
            self.assertTrue((state / 'diagnostics').is_dir())
            self.assertEqual((unrelated / 'keep.txt').read_text(), 'personal data')
            self.assertFalse((state / 'report.json').exists())

    def test_preflight_rejects_existing_state_and_occupied_ports_before_any_build_or_install(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(published, 'port_available', return_value=True), self.assertRaises(ValueError):
                published.preflight(root, 7143, 'ios', 5560)
            with patch.object(published, 'port_available', return_value=False), self.assertRaises(ValueError):
                published.preflight(root / 'new', 7143, 'ios', 5560)
            for port in [0, 65536, 7140]:
                with self.subTest(port=port), self.assertRaises(ValueError):
                    published.preflight(root / 'new', port, 'ios', 5560)
            self.assertFalse((root / 'new').exists())

    def test_android_preflight_checks_the_requested_emulator_is_unoccupied(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(published, 'port_available', return_value=True), \
                patch.object(published.device, 'available_android_serial', side_effect=SystemExit('occupied')) as check:
            with self.assertRaises(SystemExit): published.preflight(Path(directory) / 'new', 7145, 'android', 5566)
            self.assertEqual(check.call_args.args[1], 5566)

    def test_candidate_requires_checksum_provenance_and_the_published_android_certificate(self):
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory) / 'candidate.apk'; candidate.write_bytes(b'APK fixture')
            with patch.object(published, 'verify_baseline') as verify, patch.object(published, 'verify_candidate_version') as version, \
                    patch.object(published, 'verify_published_certificate') as certificate:
                published.validate_candidate(candidate, 'android', 'b' * 64, 'a' * 40, 'v0.0.10')
                verify.assert_called_once_with(candidate, 'android', 'b' * 64, 'a' * 40, 'v0.0.10')
                version.assert_called_once_with(candidate, 'android', 'v0.0.10')
                certificate.assert_called_once_with(candidate)
            with patch.object(published, 'verify_baseline', side_effect=ValueError('checksum mismatch')), \
                    patch.object(published, 'verify_published_certificate') as certificate:
                with self.assertRaises(ValueError): published.validate_candidate(candidate, 'android', 'b' * 64, 'a' * 40, 'v0.0.10')
                certificate.assert_not_called()

    def test_android_candidate_manifest_must_match_the_app_and_release_counter(self):
        good = "package: name='org.zenbeel.app' versionCode='10' versionName='0.0.10' platformBuildVersionName='15'\n"
        with patch.object(published, 'sdk_tools', return_value=Path('/sdk')):
            with patch.object(published, 'run', return_value=good.encode()):
                published.verify_candidate_version(Path('candidate.apk'), 'android', 'v0.0.10')
            for invalid in [good.replace("'10'", "'9'"), good.replace('0.0.10', '0.0.9'),
                            good.replace('org.zenbeel.app', 'org.other.app'), '']:
                with self.subTest(invalid=invalid), patch.object(published, 'run', return_value=invalid.encode()):
                    with self.assertRaises(ValueError): published.verify_candidate_version(Path('candidate.apk'), 'android', 'v0.0.10')

    def test_ios_candidate_manifest_must_match_the_app_and_release_counter(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candidate.tar.gz'
            good = {'CFBundleIdentifier': 'org.zenbeel.app', 'CFBundleShortVersionString': '0.0.10', 'CFBundleVersion': '10'}
            for info in [good, dict(good, CFBundleVersion='9'), dict(good, CFBundleShortVersionString='0.0.9'),
                         dict(good, CFBundleIdentifier='org.other.app')]:
                data = plistlib.dumps(info, fmt=plistlib.FMT_BINARY)
                with tarfile.open(path, 'w:gz') as archive:
                    entry = tarfile.TarInfo('zenbeel-v0.0.10-ios-simulator/Zenbeel.app/Info.plist'); entry.size = len(data)
                    archive.addfile(entry, io.BytesIO(data))
                with self.subTest(info=info):
                    if info == good: published.verify_candidate_version(path, 'ios', 'v0.0.10')
                    else:
                        with self.assertRaises(ValueError): published.verify_candidate_version(path, 'ios', 'v0.0.10')

    def test_backend_environment_is_parsed_without_executing_shell_text(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory).resolve(); secret = 'test-only-password'
            (state / 'backend.env').write_text("export ZENBEEL_MOBILE_URL=http://127.0.0.1:7145\n"
                                              "export ZENBEEL_MOBILE_STATE='" + str(state) + "'\n"
                                              'export ZENBEEL_TEST_DATABASE_URL=' + secret + '\n')
            result = published.fixture_environment(state)
            self.assertEqual(result, {'ZENBEEL_MOBILE_URL': 'http://127.0.0.1:7145', 'ZENBEEL_MOBILE_STATE': str(state)})
            for invalid in ['export ZENBEEL_MOBILE_URL=$(touch /tmp/never-execute)\n',
                            'export ZENBEEL_MOBILE_URL=http://example.org:7145\n',
                            'export ZENBEEL_MOBILE_URL=http://127.0.0.1:7140\n']:
                (state / 'backend.env').write_text(invalid)
                with self.subTest(invalid=invalid), self.assertRaises(ValueError): published.fixture_environment(state)

    def test_report_requires_passed_evidence_from_the_current_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'evidence.json'
            candidate = {'version': 'v0.0.10', 'commit': 'a' * 40, 'sha256': 'b' * 64, 'kind': 'release'}
            records = {'queue-a/pending.enc': 'c' * 64, 'queue-b/pending.enc': 'd' * 64}
            attempt = {'key': 'first', 'digest': 'e' * 64, 'receipt': {'id': 'original'}}
            valid = {'outcome': 'passed', 'platform': 'ios', 'candidate': candidate,
                     'records_before': records, 'records_after_install': records, 'records_after_reattach': records,
                     'attempts_before_resume': 1, 'attempts': [attempt, attempt, dict(attempt, key='second')],
                     'download_sha256': {'first.txt': 'a' * 64, 'second.txt': 'b' * 64}, 'pending_records': 0}
            path.write_text(json.dumps(valid))
            self.assertEqual(published.read_report(path, 'ios', candidate), valid)
            for field, value in [('outcome', 'failed'), ('platform', 'android'), ('candidate', {}),
                                 ('records_before', {}), ('pending_records', 1), ('records_after_install', {}),
                                 ('records_after_reattach', {}), ('attempts_before_resume', 2),
                                 ('attempts', [attempt]), ('attempts', [attempt, dict(attempt, digest='f' * 64), attempt]),
                                 ('attempts', [attempt] * 3), ('download_sha256', {})]:
                path.write_text(json.dumps(dict(valid, **{field: value})))
                with self.subTest(field=field), self.assertRaises(ValueError): published.read_report(path, 'ios', candidate)


if __name__ == '__main__': unittest.main()
