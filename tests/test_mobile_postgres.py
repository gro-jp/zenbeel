# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('mobile_postgres', ROOT / 'scripts/mobile/postgres.py')
postgres = importlib.util.module_from_spec(spec)
spec.loader.exec_module(postgres)


class MobilePostgresTests(unittest.TestCase):
    def test_tampered_archive_is_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / 'postgres.tar.bz2'
            archive.write_bytes(b'not the pinned PostgreSQL source')
            with self.assertRaises(ValueError): postgres.verify_source(archive)

    def test_installation_requires_all_tools_license_and_exact_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary)
            (prefix / 'bin').mkdir()
            for name in ['postgres', 'initdb', 'pg_ctl', 'createdb', 'psql']:
                (prefix / 'bin' / name).touch()
            with patch.object(postgres.subprocess, 'check_output', return_value='postgres (PostgreSQL) 17.12\n'):
                with self.assertRaises(ValueError): postgres.verify_installation(prefix)
                (prefix / 'COPYRIGHT').write_text('PostgreSQL Database Management System\nPermission to use, copy, modify, and distribute')
                self.assertEqual(postgres.verify_installation(prefix), prefix / 'bin')
                (prefix / 'bin/pg_ctl').unlink()
                with self.assertRaises(ValueError): postgres.verify_installation(prefix)
                (prefix / 'bin/pg_ctl').touch()
            with patch.object(postgres.subprocess, 'check_output', return_value='postgres (PostgreSQL) 16.0\n'):
                with self.assertRaises(ValueError): postgres.verify_installation(prefix)

    def test_tooling_cannot_be_installed_inside_the_checkout(self):
        with self.assertRaises(ValueError): postgres.provision(ROOT / '.zenbeel/not-a-tool-install')


if __name__ == '__main__': unittest.main()
