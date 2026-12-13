# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('release_artifacts', Path(__file__).resolve().parents[1] / 'scripts/release_artifacts.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

class ReleaseArtifactsTests(unittest.TestCase):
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
