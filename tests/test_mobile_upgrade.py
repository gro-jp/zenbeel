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
