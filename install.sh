#!/usr/bin/env sh
# SPDX-License-Identifier: MIT OR Apache-2.0
set -eu
# This script is also attached to each release. No Git checkout or Rust toolchain is needed.
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
    case "$(uname -s)" in
        Darwin)
            if ! command -v brew >/dev/null 2>&1; then
                curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh -o /tmp/zenbeel-homebrew-install.sh
                NONINTERACTIVE=1 /bin/bash /tmp/zenbeel-homebrew-install.sh
            fi
            if [ -x /opt/homebrew/bin/brew ]; then export PATH="/opt/homebrew/bin:$PATH"; else export PATH="/usr/local/bin:$PATH"; fi
            brew install python@3.14
            export PATH="$(brew --prefix python@3.14)/libexec/bin:$PATH"
            ;;
        Linux)
            if command -v apt-get >/dev/null 2>&1; then sudo apt-get update && sudo apt-get install -y python3 ca-certificates;
            elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y python3 ca-certificates;
            else printf 'Install Python 3.11+ using your distribution package manager.\n' >&2; exit 1; fi
            ;;
        *) printf 'Supported systems: macOS and Linux.\n' >&2; exit 1 ;;
    esac
fi
# Python.org macOS installs may not have a private CA bundle; use the OS trust file.
if [ -z "${SSL_CERT_FILE:-}" ] && [ -r /etc/ssl/cert.pem ]; then export SSL_CERT_FILE=/etc/ssl/cert.pem; fi
python3 - "$@" <<'PY'
import argparse, hashlib, os, pathlib, platform, subprocess, sys, tarfile, tempfile, urllib.request
parser = argparse.ArgumentParser(description='Install Zenbeel with generated configuration and managed services')
parser.add_argument('--mode', choices=['native', 'docker', 'k8s'], default='native')
parser.add_argument('--port', type=int, default=7140)
args = parser.parse_args()
version = os.environ.get('ZENBEEL_VERSION', 'v0.0.10')
import re
if not re.fullmatch(r'v(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)', version): raise SystemExit('Invalid version')
system = platform.system()
arch = {'x86_64': 'x86_64', 'arm64': 'aarch64', 'aarch64': 'aarch64'}.get(platform.machine())
if not arch or system not in ['Darwin', 'Linux']: raise SystemExit('Supported: macOS/Linux on Intel x64 or ARM64')
suffix = 'apple-darwin' if system == 'Darwin' and args.mode == 'native' else 'unknown-linux-musl'
name = f'zenbeel-{version}-{arch}-{suffix}.tar.gz'
base = f'https://github.com/gro-jp/zenbeel/releases/download/{version}/'
with tempfile.TemporaryDirectory(prefix='zenbeel-install-') as temporary:
    root = pathlib.Path(temporary).resolve()
    checksums = dict(line.split('  ', 1)[::-1] for line in urllib.request.urlopen(base + 'SHA256SUMS').read().decode().splitlines())
    def download(name):
        path = root / name
        with urllib.request.urlopen(base + name) as source, path.open('wb') as output:
            import shutil; shutil.copyfileobj(source, output)
        with path.open('rb') as data: digest = hashlib.file_digest(data, 'sha256').hexdigest()
        if checksums.get(name) != digest: raise SystemExit('Checksum verification failed: ' + name)
        return path
    archive = download(name)
    with tarfile.open(archive) as bundle:
        # Explicit traversal/link rejection also supports Python 3.11 on older Linux hosts.
        for member in bundle.getmembers():
            destination = (root / member.name).resolve()
            if not destination.is_relative_to(root) or member.issym() or member.islnk() or not (member.isfile() or member.isdir()): raise SystemExit('Unsafe archive member')
        if sys.version_info >= (3, 12): bundle.extractall(root, filter='data')
        else: bundle.extractall(root)
    source = root / name.removesuffix('.tar.gz')
    if args.mode != 'native':
        container = download(f'zenbeel-container-{version}-{"amd64" if arch == "x86_64" else "arm64"}.tar.gz')
        container.rename(source / container.name)
    command = [sys.executable, str(source / 'scripts/install/install.py'), '--mode', args.mode if args.mode != 'k8s' else 'docker', '--port', str(args.port)]
    if args.mode == 'k8s':
        # Provision the runtime only; Kubernetes owns all application services.
        setup = 'import sys; sys.path.insert(0, sys.argv[1]); from install import dependencies; dependencies()'
        provision = [sys.executable, '-c', setup, str(source / 'scripts/install')]
        if system == 'Linux' and os.geteuid() != 0: provision.insert(0, 'sudo')
        subprocess.run(provision, check=True)
        if system == 'Darwin':
            subprocess.run([sys.executable, '-c', 'import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); from manage import docker_env; docker_env(Path.home())', str(source / 'scripts/install')], check=True)
            os.environ['DOCKER_CONTEXT'] = 'colima-zenbeel'
        command = [sys.executable, str(source / 'scripts/install/kubernetes.py'), '--archive', str(source / container.name)]
    if system == 'Linux' and os.geteuid() != 0: command.insert(0, 'sudo')
    subprocess.run(command, check=True)
PY
