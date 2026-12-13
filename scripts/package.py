#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Package one tested target with installation IaC and third-party notices."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--target', required=True)
parser.add_argument('--output', type=Path, default=Path('artifacts/release'))
args = parser.parse_args()
version = Path('VERSION').read_text().strip()
args.output.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary) / f'zenbeel-v{version}-{args.target}'; root.mkdir()
    (root / 'bin').mkdir()
    binary = Path('target') / args.target / 'release/zenbeel-server'
    shutil.copy2(binary, root / 'bin/zenbeel-server')
    for name in ['scripts', 'deploy', 'docs']:
        shutil.copytree(name, root / name, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name in ['VERSION', 'LICENSE', 'LICENSE-MIT', 'LICENSE-APACHE', 'THIRD_PARTY_NOTICES.md', 'README.md', 'CHANGELOG.md']:
        shutil.copy2(name, root / name)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    (root / 'SOURCE_COMMIT').write_text(commit + '\n')
    metadata = json.loads(subprocess.check_output(['cargo', 'metadata', '--locked', '--format-version', '1']))
    licenses = root / 'licenses'; licenses.mkdir()
    inventory = []
    for package in metadata['packages']:
        if not package['source']: continue
        source = Path(package['manifest_path']).parent
        destination = licenses / f'{package["name"]}-{package["version"]}'; destination.mkdir()
        found = []
        for path in source.rglob('*'):
            if path.is_file() and path.name.upper().startswith(('LICENSE', 'LICENCE', 'COPYING', 'NOTICE')) and path.stat().st_size < 512000:
                relative = path.relative_to(source)
                (destination / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination / relative); found.append(str(relative))
        inventory.append({'name': package['name'], 'version': package['version'], 'license': package['license'], 'repository': package['repository'], 'files': found})
    shutil.copy2('crates/zenbeel-web-ui/assets/vendor/htmx.LICENSE', licenses / 'htmx-4.0.2-LICENSE')
    (licenses / 'inventory.json').write_text(json.dumps(inventory, indent=2) + '\n')
    with tarfile.open(args.output / f'{root.name}.tar.gz', 'w:gz') as archive: archive.add(root, arcname=root.name)
    if 'linux' in args.target:
        staging = Path('artifacts/container')
        if staging.exists(): shutil.rmtree(staging)
        shutil.copytree(root, staging)
print(f'Packaged v{version} for {args.target}')
