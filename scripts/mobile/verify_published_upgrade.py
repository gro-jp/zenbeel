#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Verify a v0.0.9 -> current release-artifact upgrade with owned fixtures."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tarfile
import tomllib
import urllib.parse

import appium as appium_runner
import backend
import cleanup
import device
from upgrade import prepare, verify_baseline, verify_published_certificate
from signing import run, sdk_tools
from upgrade_evidence import read_report

ROOT = Path(__file__).resolve().parents[2]


def port_available(port):
    try:
        with socket.socket() as probe: probe.bind(('127.0.0.1', port))
    except OSError: return False
    return True


def preflight(state, port, platform, emulator_port):
    if state.exists(): raise ValueError('Use a new state directory; existing fixtures are never reset')
    if not 1 <= port <= 65535 or port == 7140 or not port_available(port):
        raise ValueError('Choose an unused loopback port other than the normal workspace port 7140')
    if platform == 'android':
        sdk = Path(os.environ.get('ANDROID_HOME', str(Path.home() / 'Library/Android/sdk')))
        device.available_android_serial(str(sdk / 'platform-tools/adb'), emulator_port)
    elif platform != 'ios': raise ValueError('Unknown native platform')


def validate_candidate(path, platform, digest, commit, version):
    verify_baseline(path, platform, digest, commit, version)
    verify_candidate_version(path, platform, version)
    if platform == 'android': verify_published_certificate(path)


def verify_candidate_version(path, platform, version):
    expected = version.removeprefix('v')
    major, minor, patch = map(int, expected.split('.'))
    counter = str(major * 10000 + minor * 100 + patch)
    if platform == 'android':
        badging = run([sdk_tools() / 'aapt', 'dump', 'badging', path]).decode()
        package = re.findall(r"^package: name='([^']+)' versionCode='([0-9]+)' versionName='([^']+)'", badging, re.MULTILINE)
        identity = package[0] if len(package) == 1 else None
    else:
        with tarfile.open(path) as archive:
            member = archive.getmember(f'zenbeel-{version}-ios-simulator/Zenbeel.app/Info.plist')
            if not member.isfile() or member.size > 64 * 1024: raise ValueError('Invalid candidate app metadata')
            info = plistlib.loads(archive.extractfile(member).read())
        identity = (info.get('CFBundleIdentifier'), info.get('CFBundleVersion'), info.get('CFBundleShortVersionString'))
    if identity != ('org.zenbeel.app', counter, expected):
        raise ValueError('Candidate application identity or version differs from the selected release')


def fixture_environment(state):
    result = {}
    for line in (state / 'backend.env').read_text().splitlines():
        words = shlex.split(line)
        if len(words) != 2 or words[0] != 'export': raise ValueError('Malformed fixture environment')
        name, separator, value = words[1].partition('=')
        if not separator: raise ValueError('Malformed fixture assignment')
        if name in {'ZENBEEL_MOBILE_URL', 'ZENBEEL_MOBILE_STATE'}:
            if name in result: raise ValueError('Duplicate fixture assignment')
            result[name] = value
    url = urllib.parse.urlsplit(result.get('ZENBEEL_MOBILE_URL', ''))
    if (url.scheme != 'http' or url.hostname != '127.0.0.1' or url.username is not None
            or url.password is not None or url.path or url.query or url.fragment
            or url.port in {None, 7140} or result.get('ZENBEEL_MOBILE_STATE') != str(state.resolve())):
        raise ValueError('Expected the newly owned loopback fixture')
    return result


def diagnostic_snapshot(directory, platform):
    result = {}
    for path in directory.glob(f'appium-{platform}*'):
        if path.is_file():
            stat = path.stat()
            result[path] = (stat.st_mtime_ns, stat.st_size)
    return result


def copy_diagnostics(source, target, platform, before):
    target.mkdir(exist_ok=True)
    for path, stamp in diagnostic_snapshot(source, platform).items():
        if before.get(path) != stamp: shutil.copy2(path, target / path.name)


def build_environment(root, environment):
    toolchain = tomllib.loads((root / 'rust-toolchain.toml').read_text())['toolchain']['channel']
    compiler = Path(subprocess.check_output(['rustup', 'which', '--toolchain', toolchain, 'rustc'],
                                            cwd=root, env=environment, text=True).strip())
    if not compiler.is_absolute() or not compiler.is_file(): raise ValueError('The pinned Rust compiler is unavailable')
    build_env = dict(environment, RUSTC=str(compiler),
                     PATH=str(compiler.parent) + os.pathsep + (environment.get('PATH') or os.defpath))
    return toolchain, build_env


def verify(args):
    state = args.state.resolve()
    version = 'v' + (ROOT / 'VERSION').read_text().strip()
    candidate_archive = args.candidate.resolve()
    preflight(state, args.port, args.platform, args.emulator_port)
    validate_candidate(candidate_archive, args.platform, args.sha256, args.commit, version)
    baseline_app = prepare(args.platform, 'v0.0.9', published=True)
    state.mkdir(parents=True, mode=0o700)
    candidate = {'version': version, 'commit': args.commit, 'sha256': args.sha256, 'kind': 'release'}
    (state / 'candidate.json').write_text(json.dumps(candidate, indent=2) + '\n')
    if args.platform == 'ios':
        with tarfile.open(candidate_archive) as archive: archive.extractall(state / 'candidate', filter='data')
        candidate_app = state / 'candidate' / f'zenbeel-{version}-ios-simulator/Zenbeel.app'
    else: candidate_app = candidate_archive
    env = dict(os.environ, ZENBEEL_MOBILE_PLATFORM=args.platform, ZENBEEL_EMULATOR_PORT=str(args.emulator_port))
    for name in ['GH_TOKEN', 'GITHUB_TOKEN', 'ZENBEEL_ANDROID_PREVIEW_KEY']: env.pop(name, None)
    if sys.platform == 'darwin': env['ZENBEEL_NATIVE_POSTGRES'] = '1'
    backend_state, device_state = state / 'backend', state / 'device'
    report_path = state / 'acceptance.json'
    env['ZENBEEL_UPGRADE_REPORT'] = str(report_path)
    diagnostics_source = ROOT / 'artifacts/mobile'
    previous_diagnostics = diagnostic_snapshot(diagnostics_source, args.platform)
    try:
        toolchain, build_env = build_environment(ROOT, env)
        subprocess.run(['rustup', 'run', toolchain, 'cargo', 'build', '--locked', '-p', 'zenbeel-server'],
                       cwd=ROOT, env=build_env, check=True, timeout=1800)
        subprocess.run([sys.executable, str(ROOT / 'scripts/mobile/backend.py'), 'start', '--state', str(backend_state),
                        '--port', str(args.port)], cwd=ROOT, env=env, check=True, timeout=1200)
        env.update(fixture_environment(backend_state))
        subprocess.run([sys.executable, str(ROOT / 'scripts/mobile/device.py'), 'start', '--platform', args.platform,
                        '--state', str(device_state)], cwd=ROOT, env=env, check=True, timeout=1500)
        owner = json.loads((device_state / 'device.json').read_text())
        if owner['platform'] != args.platform: raise ValueError('Fixture platform mismatch')
        env['ZENBEEL_DEVICE'] = owner['device']
        env['ZENBEEL_APPIUM_PORT'] = str(backend.free_port())
        if args.platform == 'android':
            subprocess.run([owner['adb'], '-s', owner['device'], 'reverse', 'tcp:7140', f'tcp:{args.port}'], check=True, timeout=30)
            install = [owner['adb'], '-s', owner['device'], 'install', '--no-streaming', str(baseline_app)]
        else: install = ['xcrun', 'simctl', 'install', owner['device'], str(baseline_app)]
        subprocess.run(install, check=True, timeout=180)
        appium_runner.run_suite(ROOT, env, [sys.executable, str(ROOT / 'tests/e2e/appium/published_upgrade.py'),
                                          '--candidate', str(candidate_app), '--baseline', str(baseline_app),
                                          '--metadata', str(state / 'candidate.json')])
        report = read_report(report_path, args.platform, candidate)
        (state / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            copy_diagnostics(diagnostics_source, state / 'diagnostics', args.platform, previous_diagnostics)
        finally:
            try:
                cleanup.stop_fixtures(device_state, backend_state, state / 'diagnostics/cleanup')
            except (Exception, SystemExit):
                if not failed: raise
                print('Owned fixture cleanup also failed; see retained cleanup diagnostics.', file=sys.stderr)
    print(f'Release artifact {args.platform} upgrade verified; evidence: {state / "report.json"}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--platform', choices=['ios', 'android'], required=True)
    parser.add_argument('--candidate', type=Path, required=True, help='Downloaded current APK or iOS tar.gz')
    parser.add_argument('--sha256', required=True, help='Candidate digest from the published SHA256SUMS')
    parser.add_argument('--commit', required=True, help='Published SOURCE_COMMIT')
    parser.add_argument('--state', type=Path, required=True, help='New directory for owned fixtures and evidence')
    parser.add_argument('--port', type=int, default=7143)
    parser.add_argument('--emulator-port', type=int, default=5560)
    verify(parser.parse_args())


if __name__ == '__main__': main()
