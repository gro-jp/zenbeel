# SPDX-License-Identifier: MIT OR Apache-2.0
"""Run the actual bootstrap with synthetic release bytes and no host installation."""
import hashlib
import io
from pathlib import Path
import sys
import tarfile
import unittest
from unittest.mock import patch
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PYTHON = (ROOT / 'install.sh').read_text().split("python3 - \"$@\" <<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
NAME = 'zenbeel-v0.0.1-x86_64-unknown-linux-musl.tar.gz'

def archive(name):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as bundle:
        member = tarfile.TarInfo(name); payload = b'# test fixture\n'
        member.size = len(payload); bundle.addfile(member, io.BytesIO(payload))
    return buffer.getvalue()

class BootstrapTests(unittest.TestCase):
    def execute(self, data, checksum=None, old_python=False):
        digest = checksum or hashlib.sha256(data).hexdigest()
        def fetch(url):
            return io.BytesIO((digest + '  ' + NAME + '\n').encode() if url.endswith('SHA256SUMS') else data)
        original = tarfile.TarFile.extractall
        def python311_extractall(bundle, path='.', members=None, *, numeric_owner=False):
            # Python 3.11.0 has no extraction-filter keyword.
            return original(bundle, path, members, numeric_owner=numeric_owner, filter='data')
        with patch.object(sys, 'argv', ['install.sh']), patch('platform.system', return_value='Linux'), patch('platform.machine', return_value='x86_64'), patch('urllib.request.urlopen', side_effect=fetch), patch('subprocess.run') as install, patch.dict('os.environ', {'ZENBEEL_VERSION': 'v0.0.1'}):
            if old_python:
                with patch.object(sys, 'version_info', (3, 11, 0)), patch.object(tarfile.TarFile, 'extractall', python311_extractall):
                    exec(compile(PYTHON, 'install.sh', 'exec'), {'__name__': '__main__'})
            else: exec(compile(PYTHON, 'install.sh', 'exec'), {'__name__': '__main__'})
            return install

    def test_verified_bundle_installs_from_resolved_temporary_directory(self):
        data = archive(NAME.removesuffix('.tar.gz') + '/scripts/install/install.py')
        self.assertEqual(self.execute(data).call_count, 1)

    def test_verified_bundle_installs_on_python_311(self):
        data = archive(NAME.removesuffix('.tar.gz') + '/scripts/install/install.py')
        install = self.execute(data, old_python=True)
        self.assertEqual(install.call_count, 1)
        self.assertIn('--mode', install.call_args.args[0])

    def test_tampered_archive_is_never_extracted_or_installed(self):
        with self.assertRaisesRegex(SystemExit, 'Checksum verification failed'):
            self.execute(archive('anything'), '0' * 64)

    def test_traversal_archive_is_never_installed(self):
        with self.assertRaisesRegex(SystemExit, 'Unsafe archive member'):
            self.execute(archive('../escape'))

if __name__ == '__main__': unittest.main()
