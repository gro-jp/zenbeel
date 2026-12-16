# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('mobile_backend', Path(__file__).resolve().parents[1] / 'scripts/mobile/backend.py')
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)


class MobileBackendTests(unittest.TestCase):
    def test_explicit_postgres_tools_do_not_install_or_change_homebrew(self):
        with patch.dict(os.environ, {'ZENBEEL_POSTGRES_BIN': '/owned/postgres/bin'}), patch.object(backend.subprocess, 'check_output', return_value='postgres (PostgreSQL) 17.12\n') as command, patch.object(backend.Path, 'is_file', return_value=True):
            self.assertEqual(backend.native_postgres_binary(), Path('/owned/postgres/bin'))
            self.assertEqual(command.call_count, 1)
            self.assertEqual(str(command.call_args.args[0][0]), '/owned/postgres/bin/postgres')

    def test_explicit_missing_or_wrong_major_database_fails_without_fallback(self):
        with patch.dict(os.environ, {'ZENBEEL_POSTGRES_BIN': '/owned/postgres/bin'}), patch.object(backend.Path, 'is_file', return_value=False):
            with self.assertRaises(ValueError): backend.native_postgres_binary()
        with patch.dict(os.environ, {'ZENBEEL_POSTGRES_BIN': '/owned/postgres/bin'}), patch.object(backend.Path, 'is_file', return_value=True), patch.object(backend.subprocess, 'check_output', return_value='postgres (PostgreSQL) 16.0\n'):
            with self.assertRaises(ValueError): backend.native_postgres_binary()

    def test_macos_can_own_a_separate_postgres_without_changing_shared_services(self):
        for system, ci, local, expected in [
            ('Darwin', '', '', False), ('Darwin', 'true', '', True),
            ('Darwin', '', '1', True), ('Linux', 'true', '', False),
        ]:
            with patch.object(backend.platform, 'system', return_value=system), patch.dict(os.environ, {'GITHUB_ACTIONS': ci, 'ZENBEEL_NATIVE_POSTGRES': local}):
                self.assertEqual(backend.use_native_postgres(), expected)
        with patch.object(backend.platform, 'system', return_value='Linux'), patch.dict(os.environ, {'ZENBEEL_NATIVE_POSTGRES': '1'}):
            with self.assertRaises(ValueError): backend.use_native_postgres()


if __name__ == '__main__': unittest.main()
