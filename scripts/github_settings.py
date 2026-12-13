#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Apply versioned GitHub settings using gro-jp without changing gh's active account."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tomllib

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--check-files', action='store_true')
args = parser.parse_args()
config = json.loads(Path('deploy/github/repository.json').read_text())
assert config['repository'] == 'gro-jp/zenbeel'
assert config['main_protection']['enforce_admins'] is True
assert config['main_protection']['required_status_checks']['contexts'] == ['Merge gate']
assert config['main_protection']['allow_force_pushes'] is False
assert config['settings']['delete_branch_on_merge'] is True
version = Path('VERSION').read_text().strip()
assert tomllib.loads(Path('Cargo.toml').read_text())['workspace']['package']['version'] == version
assert Path(f'docs/releases/v{version}.md').is_file()
if args.check_files:
    print('Version and GitHub IaC configuration are consistent.'); raise SystemExit(0)
env = os.environ.copy(); env.pop('GH_TOKEN', None); env.pop('GITHUB_TOKEN', None)
token = subprocess.check_output(['gh', 'auth', 'token', '--hostname', 'github.com', '--user', 'gro-jp'], env=env, text=True).strip()
env['GH_TOKEN'] = token
identity = subprocess.check_output(['gh', 'api', 'user', '--jq', '.login'], env=env, text=True).strip()
if identity != 'gro-jp': raise SystemExit('Personal account identity mismatch')
def apply(method, endpoint, payload):
    subprocess.run(['gh', 'api', '--method', method, endpoint, '--input', '-', '--silent'], input=json.dumps(payload), text=True, env=env, check=True)
base = 'repos/' + config['repository']
apply('PATCH', base, config['settings'])
apply('PUT', base + '/topics', {'names': config['topics']})
apply('PUT', base + '/branches/main/protection', config['main_protection'])
apply('PUT', base + '/actions/permissions/workflow', config['workflow_permissions'])
print('Applied gro-jp/zenbeel settings; global Git and gh account settings were not changed.')
