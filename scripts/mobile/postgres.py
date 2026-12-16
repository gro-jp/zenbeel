#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Build a pinned PostgreSQL fixture outside the checkout, without Homebrew changes."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

# Official source and checksum: https://ftp.postgresql.org/pub/source/v17.12/
# PostgreSQL License: https://www.postgresql.org/about/licence/
VERSION = '17.12'
SHA256 = '9cf136a703d8ee2f83465c43be4e9e8e7930c82b0bfba13be7e2537be769ac55'
TOOLS = ['postgres', 'initdb', 'pg_ctl', 'createdb', 'psql']


def verify_source(archive):
    with archive.open('rb') as source:
        if hashlib.file_digest(source, 'sha256').hexdigest() != SHA256:
            raise ValueError('PostgreSQL source checksum mismatch')


def verify_installation(prefix):
    if not all((prefix / 'bin' / tool).is_file() for tool in TOOLS):
        raise ValueError('Incomplete PostgreSQL fixture installation')
    license_file = prefix / 'COPYRIGHT'
    if not license_file.is_file() or 'Permission to use, copy, modify, and distribute' not in license_file.read_text():
        raise ValueError('PostgreSQL license must be preserved')
    version = subprocess.check_output([str(prefix / 'bin/postgres'), '--version'], text=True, timeout=15).strip()
    if version != 'postgres (PostgreSQL) ' + VERSION:
        raise ValueError('Unexpected PostgreSQL fixture version')
    return prefix / 'bin'


def provision(root):
    root = root.resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError('PostgreSQL fixture tooling must live outside the checkout')
    root.mkdir(parents=True, exist_ok=True)
    prefix = root / ('postgresql-' + VERSION)
    if prefix.exists(): return verify_installation(prefix)
    archive = root / ('postgresql-' + VERSION + '.tar.bz2')
    if not archive.exists():
        partial = archive.with_suffix('.partial')
        subprocess.run(['curl', '--fail', '--location', '--retry', '3', '--max-time', '180', '--silent', '--show-error',
                        f'https://ftp.postgresql.org/pub/source/v{VERSION}/{archive.name}', '--output', str(partial)], check=True)
        verify_source(partial)
        partial.replace(archive)
    verify_source(archive)
    with tempfile.TemporaryDirectory(prefix='build-', dir=root) as temporary:
        with tarfile.open(archive) as source: source.extractall(temporary, filter='data')
        source = Path(temporary) / ('postgresql-' + VERSION)
        # This loopback-only fixture uses libc locales and trust authentication.
        # Avoid optional ICU, Readline, SSL and compression dependency builds.
        subprocess.run([str(source / 'configure'), '--prefix=' + str(prefix), '--without-icu', '--without-readline', '--without-zlib'], cwd=source, check=True, timeout=180)
        subprocess.run(['make', '-j', str(min(os.cpu_count() or 2, 4))], cwd=source, check=True, timeout=900)
        subprocess.run(['make', 'install'], cwd=source, check=True, timeout=180)
        shutil.copyfile(source / 'COPYRIGHT', prefix / 'COPYRIGHT')
    return verify_installation(prefix)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    binary = provision(args.root)
    if os.environ.get('GITHUB_ENV'):
        with Path(os.environ['GITHUB_ENV']).open('a') as environment:
            environment.write('ZENBEEL_POSTGRES_BIN=' + str(binary) + '\n')
    print('Pinned PostgreSQL fixture tools: ' + str(binary), flush=True)
