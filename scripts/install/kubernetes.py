#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Generate and apply the complete single-node Kubernetes installation."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import urllib.request
from config import settings, kubernetes
from manage import command

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.home() / '.local/share/zenbeel-k8s')
    parser.add_argument('--image', default='zenbeel:v' + (Path(__file__).resolve().parents[2] / 'VERSION').read_text().strip())
    parser.add_argument('--archive', type=Path, help='Release container tar.gz to load into the isolated kind cluster')
    parser.add_argument('--existing-cluster', action='store_true', help='Use the current kubectl context; image must be accessible to that cluster')
    parser.add_argument('--render-only', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve(); root.mkdir(parents=True, exist_ok=True, mode=0o700)
    config = settings(root / 'settings.json')
    manifest = root / 'resources.json'
    manifest.write_text(json.dumps(kubernetes(config, args.image), indent=2) + '\n'); manifest.chmod(0o600)
    if args.render_only:
        print(manifest); return
    env = os.environ.copy()
    if not args.existing_cluster:
        if not shutil.which('docker'): raise RuntimeError('Install Docker Engine or Colima before creating a Kubernetes cluster')
        binary_dir = root / 'bin'; binary_dir.mkdir(exist_ok=True)
        arch = 'arm64' if platform.machine() in ['arm64', 'aarch64'] else 'amd64'
        system = platform.system().lower()
        # Tools are pinned; release binaries are verified against upstream SHA256 files.
        import hashlib
        for name, url, checksum_url in [
            ('kind', f'https://kind.sigs.k8s.io/dl/v0.31.0/kind-{system}-{arch}', f'https://kind.sigs.k8s.io/dl/v0.31.0/kind-{system}-{arch}.sha256sum'),
            ('kubectl', f'https://dl.k8s.io/release/v1.35.0/bin/{system}/{arch}/kubectl', f'https://dl.k8s.io/release/v1.35.0/bin/{system}/{arch}/kubectl.sha256')]:
            if not shutil.which(name):
                content = urllib.request.urlopen(url).read()
                checksum = urllib.request.urlopen(checksum_url).read().decode().split()[0]
                if hashlib.sha256(content).hexdigest() != checksum: raise RuntimeError(f'{name} checksum mismatch')
                path = binary_dir / name; path.write_bytes(content); path.chmod(0o755)
        env['PATH'] = str(binary_dir) + os.pathsep + env['PATH']
        env['KUBECONFIG'] = str(root / 'kubeconfig')
        clusters = subprocess.check_output(['kind', 'get', 'clusters'], env=env, text=True).splitlines()
        if 'zenbeel' not in clusters: command(['kind', 'create', 'cluster', '--name', 'zenbeel', '--image', 'kindest/node:v1.35.0', '--kubeconfig', root / 'kubeconfig', '--wait', '180s'], env=env)
        else: command(['kind', 'export', 'kubeconfig', '--name', 'zenbeel', '--kubeconfig', root / 'kubeconfig'], env=env)
        if args.archive:
            import gzip
            import tempfile
            with tempfile.TemporaryDirectory() as temporary:
                archive = Path(temporary) / 'image.tar'
                with gzip.open(args.archive, 'rb') as source, archive.open('wb') as output: shutil.copyfileobj(source, output)
                command(['kind', 'load', 'image-archive', archive, '--name', 'zenbeel'], env=env)
        else: command(['kind', 'load', 'docker-image', args.image, '--name', 'zenbeel'], env=env)
    command(['kubectl', 'apply', '-f', manifest], env=env)
    for deployment in ['postgres', 'clickstack', 'zenbeel']:
        command(['kubectl', '-n', 'zenbeel', 'rollout', 'status', 'deployment/' + deployment, '--timeout=600s'], env=env)
    print('Zenbeel is ready. Keep this process running and open http://127.0.0.1:7140')
    command(['kubectl', '-n', 'zenbeel', 'port-forward', '--address', '127.0.0.1', 'service/zenbeel', '7140:7140'], env=env)

if __name__ == '__main__': main()
