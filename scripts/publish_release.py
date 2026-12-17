#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Publish only complete artifacts from a successful protected-main CI run."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import zipfile
from release_artifacts import validate_names, write_checksums, verify_checksums, verify_upgrade_reports
from release_version import next_version

def gh(*args, check=True, **kwargs):
    return subprocess.run(['gh', *args], check=check, text=True, capture_output=True, **kwargs)

root = Path('artifacts/publish')
version = 'v' + Path('VERSION').read_text().strip()
sha = os.environ['TESTED_COMMIT']
if subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip() != sha: raise SystemExit('Checkout does not match tested commit')
existing = gh('release', 'view', version, '--json', 'isDraft,tagName', check=False)
if existing.returncode == 0 and not json.loads(existing.stdout)['isDraft']:
    tag_sha = subprocess.check_output(['git', 'rev-list', '-n', '1', version], text=True).strip()
    if tag_sha != sha: raise SystemExit('Published counter belongs to a different commit')
    print(f'{version} is already published; no artifacts were changed.'); raise SystemExit(0)
verify_upgrade_reports(root, version, sha, Path('artifacts/upgrade-evidence'))
for archive in root.glob('zenbeel-v*.tar.gz'):
    with tarfile.open(archive) as bundle:
        commits = [m for m in bundle.getmembers() if m.name.endswith('/SOURCE_COMMIT')]
        if len(commits) != 1 or bundle.extractfile(commits[0]).read().decode().strip() != sha: raise SystemExit(f'Provenance mismatch: {archive.name}')
for apk in root.glob('*.apk'):
    with zipfile.ZipFile(apk) as bundle:
        if bundle.read('assets/SOURCE_COMMIT').decode().strip() != sha: raise SystemExit(f'Provenance mismatch: {apk.name}')
shutil.copy2('install.sh', root / 'install.sh')
names = {p.name for p in root.iterdir()}
validate_names(names, version)
(root / 'SOURCE_COMMIT').write_text(sha + '\n')
write_checksums(root, names | {'SOURCE_COMMIT'}); verify_checksums(root)
tags = subprocess.check_output(['git', 'tag', '--list'], text=True).splitlines()
if version not in tags:
    if next_version(tags) != version: raise SystemExit('Release counter is not the next sequential value')
    tag = json.loads(gh('api', '--method', 'POST', 'repos/gro-jp/zenbeel/git/tags', '--input', '-', input=json.dumps({'tag': version, 'message': f'Zenbeel {version}', 'object': sha, 'type': 'commit'})).stdout)
    gh('api', '--method', 'POST', 'repos/gro-jp/zenbeel/git/refs', '--input', '-', input=json.dumps({'ref': 'refs/tags/' + version, 'sha': tag['sha']}))
else:
    if subprocess.check_output(['git', 'rev-list', '-n', '1', version], text=True).strip() != sha: raise SystemExit('Existing tag points elsewhere')
if existing.returncode != 0:
    gh('release', 'create', version, '--draft', '--verify-tag', '--title', f'Zenbeel {version}', '--notes-file', f'docs/releases/{version}.md')
# Drafts may be retried; already-uploaded bytes must match before continuing.
assets = json.loads(gh('release', 'view', version, '--json', 'assets').stdout)['assets']
for path in sorted(root.iterdir()):
    previous = next((a for a in assets if a['name'] == path.name), None)
    if previous:
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            gh('release', 'download', version, '--pattern', path.name, '--dir', temporary)
            if (Path(temporary) / path.name).read_bytes() != path.read_bytes(): raise SystemExit(f'Draft asset differs: {path.name}')
    else: gh('release', 'upload', version, str(path))
gh('release', 'edit', version, '--draft=false', '--latest')
print(f'Published https://github.com/gro-jp/zenbeel/releases/tag/{version}')
