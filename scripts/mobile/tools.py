#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Install pinned device-test tools outside the checkout and outside global defaults."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import shlex
import subprocess
import tarfile
import tempfile
import zipfile

NODE = '24.15.0'
NODE_HASHES = {
    'darwin-x64': 'ffd5ee293467927f3ee731a553eb88fd1f48cf74eebc2d74a6babe4af228673b',
    'darwin-arm64': '372331b969779ab5d15b949884fc6eaf88d5afe87bde8ba881d6400b9100ffc4',
    'linux-x64': '44836872d9aec49f1e6b52a9a922872db9a2b02d235a616a5681b6a85fec8d89',
    'linux-arm64': '73afc234d558c24919875f51c2d1ea002a2ada4ea6f83601a383869fefa64eed',
}
MAESTRO = '2.13.0'
MAESTRO_HASH = 'ccc536679ed35e3a84b7e9e5c364f2371204c291fb331fec8c00e3e496dda5ff'
APPIUM = '4.1.0'
DRIVERS = {'ios': ('xcuitest', '13.9.8'), 'android': ('uiautomator2', '10.8.5')}

def node_target(system, machine):
    systems = {'Darwin': 'darwin', 'Linux': 'linux'}
    machines = {'x86_64': 'x64', 'amd64': 'x64', 'aarch64': 'arm64', 'arm64': 'arm64'}
    if system not in systems or machine not in machines: raise ValueError('Unsupported tooling platform')
    return systems[system] + '-' + machines[machine]

def verify(path, expected):
    with path.open('rb') as source: actual = hashlib.file_digest(source, 'sha256').hexdigest()
    if actual != expected: raise ValueError(f'Checksum mismatch: {path.name}')

def download(url, path, expected):
    if not path.exists():
        partial = path.with_suffix(path.suffix + '.partial')
        subprocess.run(['curl', '--fail', '--location', '--retry', '3', '--silent', '--show-error', url, '--output', str(partial)], check=True)
        verify(partial, expected); partial.replace(path)
    verify(path, expected)

def unzip(path, destination):
    destination = destination.resolve()
    with zipfile.ZipFile(path) as archive:
        for item in archive.infolist():
            target = (destination / item.filename).resolve()
            if not target.is_relative_to(destination): raise ValueError('Unsafe zip path')
        archive.extractall(destination)
        for item in archive.infolist():
            target = destination / item.filename
            if target.is_file() and (item.external_attr >> 16) & 0o111: target.chmod(0o755)

def provision(root, target_platform):
    root = root.resolve(); root.mkdir(parents=True, exist_ok=True)
    checkout = Path(__file__).resolve().parents[2]
    if root.is_relative_to(checkout): raise ValueError('Automation tooling must live outside the repository')
    node_platform = node_target(platform.system(), platform.machine())
    node_name = f'node-v{NODE}-{node_platform}'
    node_archive = root / (node_name + '.tar.gz')
    download(f'https://nodejs.org/dist/v{NODE}/{node_archive.name}', node_archive, NODE_HASHES[node_platform])
    if not (root / node_name / 'bin/node').exists():
        with tarfile.open(node_archive) as archive: archive.extractall(root, filter='data')
    maestro_archive = root / f'maestro-{MAESTRO}.zip'
    download(f'https://github.com/mobile-dev-inc/Maestro/releases/download/cli-{MAESTRO}/maestro.zip', maestro_archive, MAESTRO_HASH)
    maestro_root = root / f'maestro-{MAESTRO}'
    if not (maestro_root / 'maestro/bin/maestro').exists(): unzip(maestro_archive, maestro_root)
    appium_root = root / f'appium-{APPIUM}'
    node_bin = root / node_name / 'bin'
    env = dict(os.environ, PATH=str(node_bin) + os.pathsep + os.environ['PATH'], APPIUM_HOME=str(root / f'appium-home-{APPIUM}'))
    appium = appium_root / 'node_modules/.bin/appium'
    if not appium.exists():
        subprocess.run(['npm', 'install', '--prefix', str(appium_root), '--no-audit', '--no-fund', '--save-exact', f'appium@{APPIUM}'], env=env, check=True)
    driver, version = DRIVERS[target_platform]
    marker = root / f'{driver}-{version}.installed'
    if not marker.exists():
        subprocess.run([str(appium), 'driver', 'install', f'{driver}@{version}'], env=env, check=True)
        marker.write_text(version)
    values = {
        'ZENBEEL_MAESTRO': str(maestro_root / 'maestro/bin/maestro'),
        'ZENBEEL_APPIUM': str(appium),
        'APPIUM_HOME': env['APPIUM_HOME'],
        'ZENBEEL_NODE_BIN': str(node_bin),
    }
    output = root / f'{target_platform}.env'
    output.write_text(''.join(f'export {key}={shlex.quote(value)}\n' for key, value in values.items()) + 'export PATH="$ZENBEEL_NODE_BIN:$PATH"\n')
    print(f'Tool environment: {output}', flush=True)
    return output

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=DRIVERS)
    parser.add_argument('--root', type=Path, default=Path(tempfile.gettempdir()) / 'zenbeel-mobile-tools')
    args = parser.parse_args()
    provision(args.root, args.platform)
