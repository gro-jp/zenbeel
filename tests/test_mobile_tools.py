# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import tempfile
import unittest
import zipfile

spec = importlib.util.spec_from_file_location('mobile_tools', Path(__file__).resolve().parents[1] / 'scripts/mobile/tools.py')
tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tools)

class MobileToolsTests(unittest.TestCase):
    def test_tampered_download_cannot_be_used(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'archive'
            path.write_bytes(b'tampered')
            with self.assertRaises(ValueError): tools.verify(path, '0' * 64)

    def test_zip_escape_is_rejected_before_extracting(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'bad.zip'
            with zipfile.ZipFile(path, 'w') as archive: archive.writestr('../outside', b'bad')
            with self.assertRaises(ValueError): tools.unzip(path, Path(work) / 'destination')
            self.assertFalse((Path(work) / 'outside').exists())

    def test_supported_tooling_targets_are_explicit(self):
        self.assertEqual(tools.node_target('Darwin', 'x86_64'), 'darwin-x64')
        self.assertEqual(tools.node_target('Darwin', 'arm64'), 'darwin-arm64')
        self.assertEqual(tools.node_target('Linux', 'x86_64'), 'linux-x64')
        with self.assertRaises(ValueError): tools.node_target('Windows', 'x86_64')

if __name__ == '__main__': unittest.main()
