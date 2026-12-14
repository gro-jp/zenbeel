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
