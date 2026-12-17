# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

spec = importlib.util.spec_from_file_location('release_artifacts', Path(__file__).resolve().parents[1] / 'scripts/release_artifacts.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

class ReleaseArtifactsTests(unittest.TestCase):
    def upgrade_report(self, platform, digest, commit):
        records = {'queue-one/pending.enc': 'a' * 64, 'queue-two/pending.enc': 'b' * 64}
        attempt = {'key': 'first', 'digest': 'c' * 64, 'receipt': {'id': 'one'}}
        return {'outcome': 'passed', 'platform': platform,
                'candidate': {'version': 'v0.0.10', 'sha256': digest, 'commit': commit, 'kind': 'release'},
                'records_before': records, 'records_after_install': records, 'records_after_reattach': records,
                'attempts_before_resume': 1, 'attempts': [attempt, attempt, dict(attempt, key='second', receipt={'id': 'two'})],
                'download_sha256': {'first.txt': 'd' * 64, 'second.txt': 'e' * 64}, 'pending_records': 0}

    def test_publication_requires_both_upgrade_reports_for_the_exact_release_bytes_and_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); artifacts = root / 'artifacts'; artifacts.mkdir()
            evidence = root / 'evidence'; commit = 'f' * 40
            for platform, suffix in [('ios', 'ios-simulator.tar.gz'), ('android', 'android-debug.apk')]:
                data = ('tested ' + platform).encode()
                (artifacts / ('zenbeel-v0.0.10-' + suffix)).write_bytes(data)
                report = evidence / ('release-upgrade-' + platform) / 'report.json'
                report.parent.mkdir(parents=True)
                report.write_text(json.dumps(self.upgrade_report(platform, hashlib.sha256(data).hexdigest(), commit)))
            release.verify_upgrade_reports(artifacts, 'v0.0.10', commit, evidence)
            android = evidence / 'release-upgrade-android/report.json'
            original = android.read_text()
            android.unlink()
            with self.assertRaises((ValueError, FileNotFoundError)): release.verify_upgrade_reports(artifacts, 'v0.0.10', commit, evidence)
            android.write_text(original)
            with self.assertRaises(ValueError): release.verify_upgrade_reports(artifacts, 'v0.0.10', 'e' * 40, evidence)
            (artifacts / 'zenbeel-v0.0.10-android-debug.apk').write_bytes(b'changed after acceptance')
            with self.assertRaises(ValueError): release.verify_upgrade_reports(artifacts, 'v0.0.10', commit, evidence)

    def test_failed_upgrade_evidence_blocks_tag_and_release_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path.cwd()
            try:
                os.chdir(directory); Path('VERSION').write_text('0.0.10\n')
                with patch.dict(os.environ, {'TESTED_COMMIT': 'f' * 40}), \
                        patch('subprocess.check_output', return_value='f' * 40 + '\n'), \
                        patch('subprocess.run', return_value=subprocess.CompletedProcess(['gh'], 1, '', '')) as command, \
                        patch('release_artifacts.verify_upgrade_reports', side_effect=ValueError('upgrade evidence failed')):
                    with self.assertRaisesRegex(ValueError, 'upgrade evidence failed'):
                        runpy.run_path(str(ROOT / 'scripts/publish_release.py'), run_name='__main__')
                self.assertEqual(len(command.call_args_list), 1)
                self.assertEqual(command.call_args.args[0][:3], ['gh', 'release', 'view'])
            finally: os.chdir(original)

    def test_native_app_release_requires_both_mobile_downloads(self):
        version = 'v0.0.2'
        names = {f'zenbeel-{version}-{t}.tar.gz' for t in release.TARGETS} | {
            f'zenbeel-container-{version}-amd64.tar.gz', f'zenbeel-container-{version}-arm64.tar.gz', 'install.sh',
            f'zenbeel-{version}-android-debug.apk', f'zenbeel-{version}-ios-simulator.tar.gz'}
        release.validate_names(names, version)
        for suffix in ['android-debug.apk', 'ios-simulator.tar.gz']:
            with self.assertRaises(ValueError): release.validate_names(names - {f'zenbeel-{version}-{suffix}'}, version)
    def test_missing_or_extra_platform_cannot_publish(self):
        targets = ['x86_64-apple-darwin', 'aarch64-apple-darwin', 'x86_64-unknown-linux-musl', 'aarch64-unknown-linux-musl']
        names = {f'zenbeel-v0.0.1-{t}.tar.gz' for t in targets} | {'zenbeel-container-v0.0.1-amd64.tar.gz', 'zenbeel-container-v0.0.1-arm64.tar.gz', 'install.sh'}
        release.validate_names(names, 'v0.0.1')
        for name in names:
            with self.assertRaises(ValueError): release.validate_names(names - {name}, 'v0.0.1')
        with self.assertRaises(ValueError): release.validate_names(names | {'surprise'}, 'v0.0.1')
    def test_manifest_detects_tampered_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'one').write_bytes(b'original')
            release.write_checksums(root, ['one'])
            release.verify_checksums(root)
            (root / 'one').write_bytes(b'tampered')
            with self.assertRaises(ValueError): release.verify_checksums(root)

if __name__ == '__main__': unittest.main()
