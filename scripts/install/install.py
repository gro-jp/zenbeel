#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Install a downloaded release and its managed dependencies/services."""
import argparse
import json
import os
from pathlib import Path
import platform
import pwd
import shutil
import subprocess
import sys
import urllib.request
from config import settings, systemd, launchd, kubernetes
from manage import command, compose, docker_env

def dependencies():
    if platform.system() == 'Darwin':
        if os.geteuid() == 0: raise RuntimeError('Run the macOS installer as your normal user, without sudo')
        if not shutil.which('brew'):
            installer = urllib.request.urlopen('https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh').read()
            command(['/bin/bash'], input=installer, env=dict(os.environ, NONINTERACTIVE='1'))
        brew = shutil.which('brew') or ('/opt/homebrew/bin/brew' if platform.machine() == 'arm64' else '/usr/local/bin/brew')
        command([brew, 'install', 'colima', 'docker', 'docker-compose', 'python@3.14'])
        python_prefix = subprocess.check_output([brew, '--prefix', 'python@3.14'], text=True).strip()
        os.environ['PATH'] = python_prefix + '/libexec/bin:' + str(Path(brew).parent) + ':' + os.environ['PATH']
    else:
        if os.geteuid() != 0: raise RuntimeError('Run the Linux installer with sudo')
        if not shutil.which('systemctl'): raise RuntimeError('Native Linux installation requires systemd; use Docker on other Linux systems')
        if not shutil.which('docker'):
            script = urllib.request.urlopen('https://get.docker.com').read()
            command(['/bin/sh'], input=script)
        command(['systemctl', 'enable', '--now', 'docker'])
        command(['docker', 'compose', 'version'])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['native', 'docker'], default='native')
    parser.add_argument('--port', type=int, default=7140)
    parser.add_argument('--skip-dependencies', action='store_true', help='For provisioned hosts and CI')
    parser.add_argument('--root', type=Path)
    parser.add_argument('--prefix', type=Path)
    args = parser.parse_args()
    mac = platform.system() == 'Darwin'
    if not args.skip_dependencies: dependencies()
    source = Path(__file__).resolve().parents[2]
    prefix = args.prefix or (Path.home() / 'Library/Application Support/Zenbeel/app' if mac else Path('/opt/zenbeel'))
    root = args.root or (Path.home() / 'Library/Application Support/Zenbeel/state' if mac else Path('/var/lib/zenbeel'))
    prefix = prefix.resolve(); root = root.resolve()
    if source != prefix:
        prefix.mkdir(parents=True, exist_ok=True)
        for name in ['bin', 'scripts', 'deploy', 'docs', 'licenses']:
            if (source / name).exists(): shutil.copytree(source / name, prefix / name, dirs_exist_ok=True)
        for name in ['VERSION', 'LICENSE', 'LICENSE-MIT', 'LICENSE-APACHE', 'THIRD_PARTY_NOTICES.md', 'README.md']:
            shutil.copy2(source / name, prefix / name)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    config = settings(root / 'settings.json', args.port)
    if args.mode == 'docker':
        archive = next(source.glob('zenbeel-container-*.tar.gz'), None)
        if archive:
            command(['docker', 'load', '-i', archive], env=docker_env(root))
        else:
            command(['docker', 'build', '--tag', 'zenbeel:v' + (prefix / 'VERSION').read_text().strip(), '--file', prefix / 'deploy/install/Dockerfile', prefix], env=docker_env(root))
        compose(root, prefix, '--profile', 'app', 'up', '-d', '--wait', '--wait-timeout', '300')
    elif mac:
        agents = Path.home() / 'Library/LaunchAgents'; agents.mkdir(parents=True, exist_ok=True)
        plist = agents / 'org.zenbeel.server.plist'
        python = shutil.which('python3') or sys.executable
        plist.write_bytes(launchd(str(prefix), str(root), python))
        domain = f'gui/{os.getuid()}'
        subprocess.run(['launchctl', 'bootout', domain, str(plist)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        command(['launchctl', 'bootstrap', domain, plist])
    else:
        if os.geteuid() != 0: raise RuntimeError('Native Linux installation requires sudo')
        try: account = pwd.getpwnam('zenbeel')
        except KeyError:
            command(['useradd', '--system', '--user-group', '--home-dir', root, '--shell', '/usr/sbin/nologin', 'zenbeel'])
            account = pwd.getpwnam('zenbeel')
        for path in [root, root / 'settings.json']:
            os.chown(path, account.pw_uid, account.pw_gid)
        python = shutil.which('python3')
        units = Path('/etc/systemd/system')
        (units / 'zenbeel.service').write_text(systemd(str(prefix), str(root), python))
        (units / 'zenbeel-infra.service').write_text(f'''# SPDX-License-Identifier: MIT OR Apache-2.0
[Unit]
Description=Zenbeel PostgreSQL and ClickStack
Requires=docker.service
After=docker.service network-online.target
[Service]
Type=oneshot
RemainAfterExit=true
ExecStart="{python}" "{prefix}/scripts/install/manage.py" infra-up --root "{root}" --prefix "{prefix}"
ExecStop="{python}" "{prefix}/scripts/install/manage.py" infra-down --root "{root}" --prefix "{prefix}"
TimeoutStartSec=600
[Install]
WantedBy=multi-user.target
''')
        command(['systemctl', 'daemon-reload'])
        command(['systemctl', 'enable', 'zenbeel-infra.service', 'zenbeel.service'])
        command(['systemctl', 'restart', 'zenbeel.service'])
    print(f'Zenbeel installed. Open http://127.0.0.1:{config["port"]}')
    print(f'Settings and encryption key directory: {root}')
    print(f'ClickStack UI: http://127.0.0.1:{config["clickstack_port"]}')

if __name__ == '__main__': main()
