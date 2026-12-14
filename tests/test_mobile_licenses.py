# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
import hashlib
import json
import zipfile
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('mobile_licenses', Path(__file__).resolve().parents[1] / 'scripts/mobile/licenses.py')
licenses = importlib.util.module_from_spec(spec)
spec.loader.exec_module(licenses)

class MobileLicenseTests(unittest.TestCase):
    def pom(self, name, url=''):
        return f'<project xmlns="http://maven.apache.org/POM/4.0.0"><licenses><license><name>{name}</name><url>{url}</url></license></licenses></project>'.encode()

    def test_known_permissive_runtime_license(self):
        self.assertEqual(licenses.license_from_pom(self.pom('The Apache Software License, Version 2.0', 'https://www.apache.org/licenses/LICENSE-2.0.txt')), 'Apache-2.0')
        self.assertEqual(licenses.license_from_pom(self.pom('MIT License')), 'MIT')

    def test_license_check_uses_the_selected_gradle_cache_without_network(self):
        with tempfile.TemporaryDirectory() as directory:
            pom = Path(directory) / 'caches/modules-2/files-2.1/org.example/library/1.0/hash/library-1.0.pom'
            pom.parent.mkdir(parents=True)
            pom.write_bytes(self.pom('MIT License'))
            with patch.dict(os.environ, {'GRADLE_USER_HOME': directory}), patch.object(licenses.urllib.request, 'urlopen', side_effect=AssertionError('Cached metadata must not require the network')):
                self.assertEqual(licenses.license_from_pom(licenses.fetch_pom('org.example:library:1.0')), 'MIT')

    def test_parent_license_is_resolved_and_cycles_fail_closed(self):
        child = b'<project><parent><groupId>example</groupId><artifactId>parent</artifactId><version>1</version></parent></project>'
        self.assertEqual(licenses.resolve_license(child, lambda coordinate: self.pom('Apache License 2.0')), 'Apache-2.0')
        with self.assertRaises(ValueError): licenses.resolve_license(child, lambda coordinate: child)
        with self.assertRaises(ValueError): licenses.resolve_license(child, lambda coordinate: self.pom('AGPL'))

    def test_unknown_and_restricted_licenses_fail_closed(self):
        for name in ['GPL-3.0', 'LGPL-2.1', 'AGPL', 'SSPL', 'BUSL-1.1', 'Proprietary', 'Custom terms', '']:
            with self.assertRaises(ValueError): licenses.license_from_pom(self.pom(name))
        with self.assertRaises(ValueError): licenses.license_from_pom(b'<project/>')

    def test_distributed_apk_must_contain_its_reviewed_inventory_and_notices(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); resources = root / 'notices'; resources.mkdir()
            notice = b'MIT License\nCopyright upstream\nPreserved permission notice.'
            inventory = json.dumps([{'coordinate': 'example:library:1', 'license': 'MIT', 'notices': [
                {'file': 'example/LICENSE', 'sha256': hashlib.sha256(notice).hexdigest()}]}]).encode()
            (resources / 'inventory.json').write_bytes(inventory)
            for include in [False, True]:
                package = root / 'app.apk'
                with zipfile.ZipFile(package, 'w') as apk:
                    apk.writestr('assets/third-party/inventory.json', inventory)
                    if include: apk.writestr('assets/third-party/example/LICENSE', notice)
                with zipfile.ZipFile(package) as apk:
                    if include: licenses.verify_apk_notices(apk, resources)
                    else:
                        with self.assertRaises(ValueError): licenses.verify_apk_notices(apk, resources)

if __name__ == '__main__': unittest.main()
