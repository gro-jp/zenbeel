# SPDX-License-Identifier: MIT OR Apache-2.0
import copy
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
import json
import shutil

spec = importlib.util.spec_from_file_location('ios_licenses', Path(__file__).resolve().parents[1] / 'scripts/mobile/ios_licenses.py')
licenses = importlib.util.module_from_spec(spec)
spec.loader.exec_module(licenses)


class IOSLicenseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.checkout = self.root / 'checkout'; self.resources = self.root / 'notices'
        self.checkout.mkdir(); self.resources.mkdir()
        self.revision = '1' * 40
        self.url = 'https://github.com/jedisct1/swift-sodium.git'
        self.binary = 'Clibsodium.xcframework/ios-arm64_x86_64-simulator/libsodium.a'
        binary = self.checkout / self.binary; binary.parent.mkdir(parents=True); binary.write_bytes(b'reviewed binary')
        notice = b'ISC License\nCopyright upstream\nPermission notice retained.'
        (self.checkout / 'LICENSE').write_bytes(notice)
        (self.resources / 'swift-sodium-LICENSE.txt').write_bytes(notice)
        self.inventory = {
            'source': {'url': self.url, 'revision': self.revision, 'license': 'ISC'},
            'binaries': {self.binary: hashlib.sha256(binary.read_bytes()).hexdigest()},
            'notices': [{'file': 'swift-sodium-LICENSE.txt', 'license': 'ISC', 'sha256': hashlib.sha256(notice).hexdigest(), 'checkout_path': 'LICENSE'}],
        }
        self.resolved = {'pins': [{'identity': 'swift-sodium', 'kind': 'remoteSourceControl', 'location': self.url, 'state': {'revision': self.revision}}]}

    def check(self, inventory=None, resolved=None, revision=None):
        licenses.verify_inventory(inventory or self.inventory, resolved or self.resolved,
                                  self.checkout, self.resources, revision or self.revision)

    def test_pinned_source_binary_and_preserved_notice_are_required(self):
        self.check()
        (self.checkout / self.binary).write_bytes(b'changed binary')
        with self.assertRaises(ValueError): self.check()

    def test_missing_extra_or_changed_dependencies_fail_closed(self):
        for mutation in ['missing', 'extra', 'revision', 'url']:
            resolved = copy.deepcopy(self.resolved)
            if mutation == 'missing': resolved['pins'] = []
            elif mutation == 'extra': resolved['pins'].append({'identity': 'unreviewed'})
            elif mutation == 'revision': resolved['pins'][0]['state']['revision'] = '2' * 40
            else: resolved['pins'][0]['location'] = 'https://example.org/fork.git'
            with self.assertRaises(ValueError, msg=mutation): self.check(resolved=resolved)
        with self.assertRaises(ValueError): self.check(revision='2' * 40)

    def test_unknown_licenses_missing_notices_and_altered_upstream_notices_are_rejected(self):
        for license_id in ['GPL-3.0', 'BUSL-1.1', 'Proprietary', 'Custom']:
            inventory = copy.deepcopy(self.inventory); inventory['source']['license'] = license_id
            with self.assertRaises(ValueError): self.check(inventory=inventory)
        (self.resources / 'swift-sodium-LICENSE.txt').unlink()
        with self.assertRaises(ValueError): self.check()
        (self.resources / 'swift-sodium-LICENSE.txt').write_bytes((self.checkout / 'LICENSE').read_bytes())
        (self.checkout / 'LICENSE').write_bytes(b'Changed license conditions')
        with self.assertRaises(ValueError): self.check()

    def test_uninventoried_binaries_and_path_escapes_are_rejected(self):
        extra = self.checkout / 'Clibsodium.xcframework/extra/libsodium.a'; extra.parent.mkdir(); extra.write_bytes(b'extra')
        with self.assertRaises(ValueError): self.check()
        extra.unlink()
        for path in ['../LICENSE', '/tmp/LICENSE']:
            inventory = copy.deepcopy(self.inventory); inventory['notices'][0]['file'] = path
            with self.assertRaises(ValueError): self.check(inventory=inventory)

    def test_distributed_app_must_contain_the_reviewed_inventory_and_notices(self):
        (self.resources / 'inventory.json').write_text(json.dumps(self.inventory))
        bundle = self.root / 'Zenbeel.app'; bundle.mkdir()
        with self.assertRaises(ValueError): licenses.verify_bundle(bundle, self.resources)
        shutil.copytree(self.resources, bundle / 'ThirdParty')
        licenses.verify_bundle(bundle, self.resources)
        (bundle / 'ThirdParty/swift-sodium-LICENSE.txt').unlink()
        with self.assertRaises(ValueError): licenses.verify_bundle(bundle, self.resources)


if __name__ == '__main__': unittest.main()
