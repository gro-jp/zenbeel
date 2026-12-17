#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Validate the complete release before publishing any artifacts."""
import argparse
import hashlib
from pathlib import Path
import re
from mobile.upgrade_evidence import read_report

TARGETS = ['x86_64-apple-darwin', 'aarch64-apple-darwin', 'x86_64-unknown-linux-musl', 'aarch64-unknown-linux-musl']

def verify_upgrade_reports(root, version, commit, evidence):
    if not re.fullmatch('[0-9a-f]{40}', commit): raise ValueError('Invalid candidate source commit')
    for platform, suffix in [('android', 'android-debug.apk'), ('ios', 'ios-simulator.tar.gz')]:
        with (root / f'zenbeel-{version}-{suffix}').open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        candidate = {'version': version, 'commit': commit, 'sha256': digest, 'kind': 'release'}
        read_report(evidence / f'release-upgrade-{platform}' / 'report.json', platform, candidate)

def validate_names(names, version):
    if not re.fullmatch(r'v(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)', version): raise ValueError('Invalid counter')
    expected = {f'zenbeel-{version}-{target}.tar.gz' for target in TARGETS} | {f'zenbeel-container-{version}-{arch}.tar.gz' for arch in ['amd64', 'arm64']} | {'install.sh'}
    if tuple(map(int, version[1:].split('.'))) >= (0, 0, 2):
        expected |= {f'zenbeel-{version}-android-debug.apk', f'zenbeel-{version}-ios-simulator.tar.gz'}
    if set(names) != expected: raise ValueError(f'Artifact mismatch: missing={expected-set(names)}, unexpected={set(names)-expected}')

def write_checksums(root, names):
    lines = []
    for name in sorted(names):
        with (root / name).open('rb') as file: digest = hashlib.file_digest(file, 'sha256').hexdigest()
        lines.append(f'{digest}  {name}\n')
    (root / 'SHA256SUMS').write_text(''.join(lines))

def verify_checksums(root):
    for line in (root / 'SHA256SUMS').read_text().splitlines():
        expected, name = line.split('  ', 1)
        if Path(name).name != name: raise ValueError('Unsafe artifact path')
        with (root / name).open('rb') as file: actual = hashlib.file_digest(file, 'sha256').hexdigest()
        if actual != expected: raise ValueError(f'Checksum mismatch: {name}')

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--version', required=True)
    args = parser.parse_args()
    names = {path.name for path in args.directory.iterdir() if path.is_file()} - {'SHA256SUMS', 'SOURCE_COMMIT'}
    validate_names(names, args.version)
    write_checksums(args.directory, names)
    verify_checksums(args.directory)
