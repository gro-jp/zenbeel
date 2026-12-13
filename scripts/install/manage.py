#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Start an installed Zenbeel stack without shell-sourcing secrets."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from config import environment, settings

def command(args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, **kwargs)

def docker_env(root):
    env = os.environ.copy()
    if platform.system() == 'Darwin':
        colima = shutil.which('colima')
        if not colima: raise RuntimeError('Colima is required; run install.py')
        if subprocess.run([colima, 'status', '--profile', 'zenbeel'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            command([colima, 'start', '--profile', 'zenbeel', '--activate=false', '--cpu', '2', '--memory', '6', '--disk', '40'])
        # Explicit context for this child only: never switch the user's default context.
        env.pop('DOCKER_HOST', None)
        env['DOCKER_CONTEXT'] = 'colima-zenbeel'
    return env

def compose(root, prefix, *args):
    config = settings(root / 'settings.json')
    env = docker_env(root)
    env.update({'POSTGRES_PASSWORD': config['postgres_password'], 'ZENBEEL_DB_PASSWORD': config['app_password'], 'ZENBEEL_OTLP_KEY': config['otlp_key'],
                'ZENBEEL_PG_PORT': str(config['postgres_port']), 'ZENBEEL_OTLP_PORT': str(config['otlp_port']), 'ZENBEEL_CLICKSTACK_PORT': str(config['clickstack_port']), 'ZENBEEL_HTTP_PORT': str(config['port']),
                'ZENBEEL_IMAGE': 'zenbeel:v' + (prefix / 'VERSION').read_text().strip()})
    binary = [shutil.which('docker-compose')] if shutil.which('docker-compose') else ['docker', 'compose']
    command([*binary, '--project-name', config.get('project', 'zenbeel'), '--file', prefix / 'deploy/install/compose.yaml', *args], env=env)

def serve(root, prefix):
    env = os.environ.copy()
    env.update(environment(settings(root / 'settings.json'), root / 'library'))
    os.umask(0o077)
    executable = prefix / 'bin/zenbeel-server'
    os.execve(executable, [str(executable)], env)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['infra-up', 'infra-down', 'serve', 'native', 'docker-up', 'docker-down'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--prefix', type=Path, required=True)
    args = parser.parse_args()
    if args.command in ['infra-up', 'native']:
        compose(args.root, args.prefix, 'up', '-d', '--wait', '--wait-timeout', '300', 'postgres', 'clickstack')
    elif args.command == 'infra-down': compose(args.root, args.prefix, 'stop', 'postgres', 'clickstack')
    elif args.command == 'docker-up': compose(args.root, args.prefix, '--profile', 'app', 'up', '-d', '--wait', '--wait-timeout', '300')
    elif args.command == 'docker-down': compose(args.root, args.prefix, '--profile', 'app', 'stop')
    if args.command in ['serve', 'native']: serve(args.root, args.prefix)

if __name__ == '__main__': main()
