# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('mobile_licenses', Path(__file__).resolve().parents[1] / 'scripts/mobile/licenses.py')
licenses = importlib.util.module_from_spec(spec)
spec.loader.exec_module(licenses)

class MobileLicenseTests(unittest.TestCase):
    def pom(self, name, url=''):
        return f'<project xmlns="http://maven.apache.org/POM/4.0.0"><licenses><license><name>{name}</name><url>{url}</url></license></licenses></project>'.encode()

    def test_known_permissive_runtime_license(self):
        self.assertEqual(licenses.license_from_pom(self.pom('The Apache Software License, Version 2.0', 'https://www.apache.org/licenses/LICENSE-2.0.txt')), 'Apache-2.0')
        self.assertEqual(licenses.license_from_pom(self.pom('MIT License')), 'MIT')

    def test_parent_license_is_resolved_and_cycles_fail_closed(self):
        child = b'<project><parent><groupId>example</groupId><artifactId>parent</artifactId><version>1</version></parent></project>'
        self.assertEqual(licenses.resolve_license(child, lambda coordinate: self.pom('Apache License 2.0')), 'Apache-2.0')
        with self.assertRaises(ValueError): licenses.resolve_license(child, lambda coordinate: child)
        with self.assertRaises(ValueError): licenses.resolve_license(child, lambda coordinate: self.pom('AGPL'))

    def test_unknown_and_restricted_licenses_fail_closed(self):
        for name in ['GPL-3.0', 'LGPL-2.1', 'AGPL', 'SSPL', 'BUSL-1.1', 'Proprietary', 'Custom terms', '']:
            with self.assertRaises(ValueError): licenses.license_from_pom(self.pom(name))
        with self.assertRaises(ValueError): licenses.license_from_pom(b'<project/>')

if __name__ == '__main__': unittest.main()
