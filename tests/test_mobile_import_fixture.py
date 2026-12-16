# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('import_fixture', Path(__file__).resolve().parents[1] / 'scripts/mobile/import_fixture.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ImportFixtureTests(unittest.TestCase):
    def test_provider_storage_must_belong_to_the_selected_simulator(self):
        device = '6BAB81B0-1CAB-4535-B17E-B3AC4343D83E'
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            base = home / 'Library/Developer/CoreSimulator/Devices' / device / 'data/Containers/Shared/AppGroup'
            group = base / 'provider'; group.mkdir(parents=True)
            listing = 'group.com.apple.DocumentManager\t/ignored\ngroup.com.apple.FileProvider.LocalStorage\t' + str(group)
            self.assertEqual(module.ios_storage(listing, device, home), group.resolve() / 'File Provider Storage')
            for invalid in ['', 'group.com.apple.FileProvider.LocalStorage\t/tmp/outside', listing + '\n' + listing, listing.replace(device, 'different-device')]:
                with self.assertRaises(ValueError): module.ios_storage(invalid, device, home)
            (base / 'link').symlink_to(home, target_is_directory=True)
            with self.assertRaises(ValueError): module.ios_storage('group.com.apple.FileProvider.LocalStorage\t' + str(base / 'link'), device, home)

    def test_fixture_names_are_bounded_and_never_contain_shell_or_path_syntax(self):
        for marker in ['../outside', 'a;id', 'a\nb', 'a b', '', 'a' * 33]:
            with self.assertRaises(ValueError): module.fixture_content(marker, 3)
        for count in [0, 7, -1]:
            with self.assertRaises(ValueError): module.fixture_content('abcd1234', count)
        files = module.fixture_content('abcd1234', 3)
        self.assertEqual(len(files), 3)
        self.assertEqual(len(set(files.values())), 3)
        self.assertTrue(all(Path(name).name == name and name.endswith('.txt') for name in files))


if __name__ == '__main__': unittest.main()
