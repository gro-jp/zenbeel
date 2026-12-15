# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import tempfile
import unittest
import warnings
import zipfile

spec = importlib.util.spec_from_file_location('android_signing', Path(__file__).resolve().parents[1] / 'scripts/mobile/signing.py')
signing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(signing)
COMMIT = 'a' * 40


class PreviewSigningTests(unittest.TestCase):
    def archive(self, path, *, content=b'bytecode', commit=COMMIT, signature=b'debug'):
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('classes.dex', content)
            archive.writestr('assets/SOURCE_COMMIT', commit + '\n')
            archive.writestr('assets/third-party/NOTICE', 'preserved license')
            archive.writestr('META-INF/KEY.RSA', signature)
            archive.writestr('META-INF/KEY.SF', signature)
            archive.writestr('META-INF/MANIFEST.MF', signature)

    def test_signing_keeps_every_zip_entry_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            first, second = [Path(directory) / name for name in ['before.apk', 'after.apk']]
            self.archive(first); self.archive(second)
            signing.verify_payload(first, second, COMMIT)
            self.archive(second, signature=b'changed v1 metadata')
            with self.assertRaises(ValueError): signing.verify_payload(first, second, COMMIT)
            self.archive(second, content=b'changed executable')
            with self.assertRaises(ValueError): signing.verify_payload(first, second, COMMIT)
            self.archive(second, commit='b' * 40)
            with self.assertRaises(ValueError): signing.verify_payload(first, second, COMMIT)

    def test_duplicate_zip_entries_and_unsafe_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'bad.apk'
            for name in ['classes.dex', '../outside', '/absolute']:
                with self.subTest(name=name):
                    self.archive(path)
                    with warnings.catch_warnings():
                        warnings.simplefilter('ignore', UserWarning)
                        with zipfile.ZipFile(path, 'a') as archive: archive.writestr(name, b'bad')
                    with self.assertRaises(ValueError): signing.payload_inventory(path, COMMIT)

    def test_notice_files_in_meta_inf_are_not_treated_as_signatures(self):
        with tempfile.TemporaryDirectory() as directory:
            first, second = [Path(directory) / name for name in ['before.apk', 'after.apk']]
            self.archive(first); self.archive(second)
            with zipfile.ZipFile(first, 'a') as archive: archive.writestr('META-INF/LICENSE', b'license text')
            with zipfile.ZipFile(second, 'a') as archive: archive.writestr('META-INF/LICENSE', b'changed license')
            with self.assertRaises(ValueError): signing.verify_payload(first, second, COMMIT)

    def test_certificate_must_match_the_pinned_single_signer(self):
        certificate = 'ab' * 32
        output = 'Verified using v2 scheme (APK Signature Scheme v2): true\nSigner #1 certificate SHA-256 digest: ' + certificate + '\n'
        signing.verify_certificate(output, certificate)
        with self.assertRaises(ValueError): signing.verify_certificate(output, 'cd' * 32)
        with self.assertRaises(ValueError): signing.verify_certificate(output + 'Signer #2 certificate SHA-256 digest: ' + certificate, certificate)
        with self.assertRaises(ValueError): signing.verify_certificate(output.replace(': true', ': false'), certificate)

    def test_signing_configuration_is_repo_scoped_and_strict(self):
        valid = {'format': 1, 'repository': 'gro-jp/zenbeel', 'key_alias': 'zenbeel-preview', 'certificate_sha256': 'ab' * 32}
        signing.validate_config(valid)
        for key, value in [('repository', 'work/repo'), ('certificate_sha256', 'bad'), ('key_alias', '../unexpected'), ('format', 99)]:
            with self.subTest(key=key), self.assertRaises(ValueError): signing.validate_config(dict(valid, **{key: value}))


if __name__ == '__main__': unittest.main()
