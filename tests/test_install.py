# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
import json
from pathlib import Path
import plistlib
import stat
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('install_config', Path(__file__).resolve().parents[1] / 'scripts/install/config.py')
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)

class InstallTests(unittest.TestCase):
    def test_platform_matrix_and_unsupported(self):
        for system, machine, expected in [('Darwin', 'x86_64', 'x86_64-apple-darwin'), ('Darwin', 'arm64', 'aarch64-apple-darwin'), ('Linux', 'x86_64', 'x86_64-unknown-linux-musl'), ('Linux', 'aarch64', 'aarch64-unknown-linux-musl')]:
            self.assertEqual(config.target(system, machine), expected)
        with self.assertRaises(ValueError): config.target('Windows', 'amd64')
        with self.assertRaises(ValueError): config.target('Linux', 'i686')

    def test_upgrade_preserves_secrets_and_port_and_private_permissions(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'settings.json'
            first = config.settings(path, 7141)
            self.assertEqual(first, config.settings(path, 9999))
            self.assertEqual(first['port'], 7141)
            self.assertEqual(len({first[k] for k in ['postgres_password', 'app_password', 'otlp_key']}), 3)
            self.assertTrue(all(len(first[k]) >= 48 for k in ['postgres_password', 'app_password', 'otlp_key']))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            path.write_text('{broken')
            with self.assertRaises(ValueError): config.settings(path)

    def test_services_quote_paths_and_run_as_unprivileged_user(self):
        unit = config.systemd('/opt/zenbeel', '/var/lib/zenbeel', '/usr/bin/python3')
        self.assertIn('User=zenbeel', unit)
        self.assertIn('UMask=0077', unit)
        self.assertIn('Restart=on-failure', unit)
        self.assertIn('NoNewPrivileges=true', unit)
        with self.assertRaises(ValueError): config.systemd('/opt/evil\nExecStart=x', '/var/lib/zenbeel', '/usr/bin/python3')
        plist = plistlib.loads(config.launchd('/Users/Jane Doe/Zenbeel', '/Users/Jane Doe/Data', '/opt/homebrew/bin/python3'))
        self.assertEqual(plist['ProgramArguments'], ['/opt/homebrew/bin/python3', '/Users/Jane Doe/Zenbeel/scripts/install/manage.py', 'native', '--root', '/Users/Jane Doe/Data', '--prefix', '/Users/Jane Doe/Zenbeel'])
        self.assertEqual(plist['Umask'], 0o077)
        self.assertTrue(plist['RunAtLoad'])

    def test_environment_and_kubernetes_are_complete_and_private(self):
        with tempfile.TemporaryDirectory() as root:
            state = config.settings(Path(root) / 'settings.json')
            env = config.environment(state, Path(root))
            self.assertIn('127.0.0.1', env['DATABASE_URL'])
            self.assertEqual(env['ZENBEEL_PORT'], '7140')
            container = config.environment(state, Path('/data'), container=True)
            self.assertIn('@postgres:5432/', container['DATABASE_URL'])
            self.assertEqual(container['ZENBEEL_CONTAINER'], '1')
            objects = config.kubernetes(state, 'zenbeel:v0.0.1')['items']
            services = [obj for obj in objects if obj['kind'] == 'Service']
            self.assertEqual(len(services), 3)
            self.assertTrue(all(obj['spec'].get('type', 'ClusterIP') == 'ClusterIP' for obj in services))
            self.assertEqual(len([obj for obj in objects if obj['kind'] == 'PersistentVolumeClaim']), 3)
            self.assertTrue(any(obj['kind'] == 'NetworkPolicy' for obj in objects))
            app = next(obj for obj in objects if obj['kind'] == 'Deployment' and obj['metadata']['name'] == 'zenbeel')
            pod = app['spec']['template']['spec']
            self.assertTrue(pod['securityContext']['runAsNonRoot'])
            self.assertEqual(pod['securityContext'].get('fsGroupChangePolicy'), 'OnRootMismatch', 'Remounts must preserve the master key private file mode')
            self.assertEqual(pod['containers'][0]['readinessProbe']['exec']['command'], ['/usr/local/bin/zenbeel-server', '--healthcheck'])
            self.assertEqual(app['spec']['strategy']['type'], 'Recreate')
            self.assertNotIn('LoadBalancer', json.dumps(objects))

if __name__ == '__main__': unittest.main()
