#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Own an isolated real Rust/PostgreSQL workspace for mobile acceptance tests."""
import argparse
import base64
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[2]

def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)

def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); return sock.getsockname()[1]

def use_native_postgres():
    requested = os.environ.get('ZENBEEL_NATIVE_POSTGRES') == '1'
    if requested and platform.system() != 'Darwin':
        raise ValueError('The Homebrew PostgreSQL fixture requires macOS')
    return platform.system() == 'Darwin' and (requested or os.environ.get('GITHUB_ACTIONS') == 'true')

def native_postgres_binary():
    configured = os.environ.get('ZENBEEL_POSTGRES_BIN')
    if configured:
        binary = Path(configured)
    else:
        prefix = subprocess.check_output(['brew', '--prefix', 'postgresql@17'], text=True).strip()
        binary = Path(prefix) / 'bin'
        if not (binary / 'initdb').is_file(): run('brew', 'install', 'postgresql@17')
    if not all((binary / name).is_file() for name in ['postgres', 'initdb', 'pg_ctl', 'createdb']):
        raise ValueError('Missing PostgreSQL fixture tools')
    version = subprocess.check_output([str(binary / 'postgres'), '--version'], text=True, timeout=15)
    if not version.startswith('postgres (PostgreSQL) 17.'):
        raise ValueError('The mobile fixture requires PostgreSQL 17')
    return binary

def collector(state, port):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
            if self.headers.get('Content-Encoding') == 'gzip': body = gzip.decompress(body)
            record = {'path': self.path, 'type': self.headers.get('Content-Type', ''), 'body': base64.b64encode(body).decode()}
            with (state / 'otlp.jsonl').open('a') as output: output.write(json.dumps(record) + '\n')
            self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers(); self.wfile.write(b'{}')
        def log_message(self, *_): pass
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()

def start(state, port):
    state = state.resolve(); state.mkdir(parents=True, exist_ok=True, mode=0o700)
    metadata = state / 'owner.json'
    if metadata.exists(): raise SystemExit('This fixture already has an owner; stop it before starting a new workspace.')
    database = 'zb_mobile_' + uuid.uuid4().hex
    owner = {'database': database, 'pids': [], 'state': str(state)}
    native_postgres = use_native_postgres()
    if native_postgres:
        binary = native_postgres_binary()
        data = state / 'postgres'
        run(str(binary / 'initdb'), '-D', str(data), '-U', 'zenbeel', '--auth=trust', '--no-locale', '--encoding=UTF8', stdout=subprocess.DEVNULL)
        pg_port = free_port()
        run(str(binary / 'pg_ctl'), '-D', str(data), '-l', str(state / 'postgres.log'), '-o', f'-h 127.0.0.1 -p {pg_port} -k {state}', '-w', 'start')
        run(str(binary / 'createdb'), '-h', '127.0.0.1', '-p', str(pg_port), '-U', 'zenbeel', database)
        owner['postgres'] = str(binary / 'pg_ctl')
        owner['postgres_port'] = pg_port
        database_url = f'postgres://zenbeel@127.0.0.1:{pg_port}/{database}'
    else:
        run('docker', 'compose', '-f', str(ROOT / 'deploy/compose.yaml'), 'up', '-d', '--wait', '--wait-timeout', '300')
        run('docker', 'exec', 'zenbeel-postgres', 'psql', '-U', 'zenbeel', '-d', 'zenbeel', '-c', f'CREATE DATABASE {database}', stdout=subprocess.DEVNULL)
        database_url = f'postgres://zenbeel:zenbeel_dev_pw@127.0.0.1:5432/{database}'
        owner['docker'] = True
    # A recording OTLP receiver works on macOS runners without Docker. Linux also
    # tests ClickStack ingestion in the Rust/HARM and deployment acceptance lanes.
    otlp_port = free_port()
    owner['otlp_port'] = otlp_port
    with (state / 'collector.log').open('a') as log:
        process = subprocess.Popen([sys.executable, __file__, 'collector', '--state', str(state), '--port', str(otlp_port)], stdout=log, stderr=log, start_new_session=True)
    owner['pids'].append(process.pid)
    env = dict(os.environ, DATABASE_URL=database_url, ZENBEEL_DATA_DIR=str(state / 'library'), ZENBEEL_PORT=str(port), OTEL_EXPORTER_OTLP_HTTP_ENDPOINT=f'http://127.0.0.1:{otlp_port}')
    with (state / 'server.log').open('a') as log:
        process = subprocess.Popen([str(ROOT / 'target/debug/zenbeel-server')], env=env, stdout=log, stderr=log, start_new_session=True)
    owner['pids'].append(process.pid)
    metadata.write_text(json.dumps(owner)); metadata.chmod(0o600)
    base = f'http://127.0.0.1:{port}'
    environment = state / 'backend.env'
    environment.write_text(f'export ZENBEEL_MOBILE_URL={shlex.quote(base)}\nexport ZENBEEL_MOBILE_STATE={shlex.quote(str(state))}\nexport ZENBEEL_TEST_DATABASE_URL={shlex.quote(database_url)}\nexport ZENBEEL_TEST_OTLP_ENDPOINT=http://127.0.0.1:{otlp_port}\n')
    environment.chmod(0o600)
    for _ in range(120):
        if process.poll() is not None: raise SystemExit('Mobile fixture server exited; inspect server.log')
        try:
            with urllib.request.urlopen(base + '/readyz', timeout=1) as response:
                if response.status == 200: print(f'Mobile fixture ready: {base}'); return
        except OSError: pass
        time.sleep(.5)
    raise SystemExit('Mobile fixture did not become ready')

def stop(state):
    path = state / 'owner.json'
    if not path.exists(): return
    owner = json.loads(path.read_text())
    for pid in reversed(owner['pids']):
        try: os.kill(pid, signal.SIGTERM)
        except ProcessLookupError: pass
    time.sleep(2)
    if owner.get('docker'):
        run('docker', 'exec', 'zenbeel-postgres', 'psql', '-U', 'zenbeel', '-d', 'zenbeel', '-c', f"DROP DATABASE {owner['database']} WITH (FORCE)", stdout=subprocess.DEVNULL)
    if owner.get('postgres'):
        run(owner['postgres'], '-D', str(state / 'postgres'), '-m', 'fast', '-w', 'stop')
    path.unlink()

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['start', 'stop', 'collector'])
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--port', type=int, default=7143)
    args = parser.parse_args()
    if args.command == 'collector': collector(args.state, args.port)
    elif args.command == 'start': start(args.state, args.port)
    else: stop(args.state)
