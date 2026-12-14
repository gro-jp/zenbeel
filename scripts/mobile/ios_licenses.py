#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Verify the reviewed Swift crypto source, bundled binaries and preserved ISC notices."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SOURCE = 'https://github.com/jedisct1/swift-sodium.git'


def checked_file(root, relative):
    path = PurePosixPath(relative)
    if path.is_absolute() or '..' in path.parts:
        raise ValueError('Dependency inventory paths must remain inside their source directory')
    file = root / str(path)
    if not file.is_file() or file.is_symlink() or not file.resolve().is_relative_to(root.resolve()):
        raise ValueError('Missing or unsafe dependency file: ' + relative)
    return file


def digest(path):
    with path.open('rb') as stream: return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify_inventory(inventory, resolved, checkout, resources, actual_revision):
    source = inventory['source']
    if source.get('license') != 'ISC' or source.get('url') != SOURCE:
        raise ValueError('Unreviewed Swift runtime source or license')
    revision = source.get('revision', '')
    if not re.fullmatch('[0-9a-f]{40}', revision) or actual_revision != revision:
        raise ValueError('Swift crypto checkout does not match the reviewed source')
    pins = resolved.get('pins', [])
    if len(pins) != 1:
        raise ValueError('Swift dependency inventory is missing or has unreviewed additions')
    pin = pins[0]
    if (pin.get('identity') != 'swift-sodium' or pin.get('kind') != 'remoteSourceControl'
            or pin.get('location') != SOURCE or pin.get('state', {}).get('revision') != revision):
        raise ValueError('Swift dependency lock does not match the reviewed source')
    binaries = inventory.get('binaries', {})
    actual_binaries = {path.relative_to(checkout).as_posix() for path in (checkout / 'Clibsodium.xcframework').rglob('*.a')}
    if not binaries or set(binaries) != actual_binaries:
        raise ValueError('Swift crypto binary inventory is missing or incomplete')
    for relative, expected in binaries.items():
        if digest(checked_file(checkout, relative)) != expected:
            raise ValueError('Swift crypto binary changed: ' + relative)
    notices = inventory.get('notices', [])
    if not notices or len({notice['file'] for notice in notices}) != len(notices):
        raise ValueError('Swift dependency notices are missing or duplicated')
    for notice in notices:
        if notice.get('license') != 'ISC': raise ValueError('Unreviewed bundled dependency license')
        file = checked_file(resources, notice['file'])
        if digest(file) != notice['sha256']: raise ValueError('Missing or altered dependency notice: ' + notice['file'])
        if notice.get('checkout_path'):
            if file.read_bytes() != checked_file(checkout, notice['checkout_path']).read_bytes():
                raise ValueError('Bundled license differs from its pinned upstream source')


def verify_bundle(bundle, resources):
    expected = checked_file(resources, 'inventory.json').read_bytes()
    distributed = bundle / 'ThirdParty'
    if checked_file(distributed, 'inventory.json').read_bytes() != expected:
        raise ValueError('The iOS app does not contain the reviewed dependency inventory')
    for notice in json.loads(expected)['notices']:
        if digest(checked_file(distributed, notice['file'])) != notice['sha256']:
            raise ValueError('The iOS app is missing an unchanged dependency notice: ' + notice['file'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, default=ROOT / 'apps/ios/ZenbeelKit/.build/checkouts/swift-sodium')
    parser.add_argument('--bundle', type=Path)
    args = parser.parse_args()
    resources = ROOT / 'apps/ios/Zenbeel/ThirdParty'
    inventory = json.loads((resources / 'inventory.json').read_text())
    revision = subprocess.check_output(['git', '-C', str(args.checkout), 'rev-parse', 'HEAD'], text=True).strip()
    if subprocess.check_output(['git', '-C', str(args.checkout), 'status', '--porcelain', '--untracked-files=no'], text=True).strip():
        raise SystemExit('Swift crypto checkout contains local modifications')
    # Xcode resolves the local package's transitive dependency without writing a
    # separate project lock. Verify its actual checkout as well as the package lock.
    lock = ROOT / 'apps/ios/ZenbeelKit/Package.resolved'
    verify_inventory(inventory, json.loads(lock.read_text()), args.checkout, resources, revision)
    package = (ROOT / 'apps/ios/ZenbeelKit/Package.swift').read_text()
    if f'revision: "{revision}"' not in package: raise SystemExit('Swift manifest must pin the reviewed crypto revision')
    if args.bundle: verify_bundle(args.bundle, resources)
    print(f'Swift license gate passed: pinned ISC source, {len(inventory["binaries"])} verified crypto binaries and preserved notices.')


if __name__ == '__main__': main()
