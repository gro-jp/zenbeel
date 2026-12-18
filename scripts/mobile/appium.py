#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Run the native Python suite against a loopback-only Appium server."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

from processes import cancellation, owned_process, phase, run_phase

def appium_command(root, env):
    platform = env['ZENBEEL_MOBILE_PLATFORM']
    driver = {'ios': 'xcuitest', 'android': 'uiautomator2'}[platform]
    command = [env['ZENBEEL_APPIUM'], '--address', '127.0.0.1', '--port', env.get('ZENBEEL_APPIUM_PORT', '4723'),
               '--use-drivers', driver, '--log-timestamp', '--log-no-colors']
    if platform == 'ios':
        project = Path(env['APPIUM_HOME']) / 'node_modules/appium-xcuitest-driver/node_modules/appium-webdriveragent/WebDriverAgent.xcodeproj'
        if not project.is_dir(): raise RuntimeError('Installed WebDriverAgent project is missing')
        derived = root / 'artifacts/appium-ios-build'
        log_path = root / 'artifacts/mobile/appium-ios-build.log'
        log_path.parent.mkdir(parents=True, exist_ok=True)
        print('Building WebDriverAgent before Appium session creation; log: ' + str(log_path), flush=True)
        run_phase(['xcodebuild', 'build-for-testing', '-project', str(project), '-scheme', 'WebDriverAgentRunner',
                   '-destination', 'platform=iOS Simulator,id=' + env['ZENBEEL_DEVICE'],
                   '-derivedDataPath', str(derived), 'GCC_TREAT_WARNINGS_AS_ERRORS=0', 'COMPILER_INDEX_STORE_ENABLE=NO'],
                  log_path, name='WebDriverAgent build', env=env, cwd=root, check=True, timeout=1200)
        products = derived / 'Build/Products'
        runner = products / 'Debug-iphonesimulator/WebDriverAgentRunner-Runner.app'
        if not runner.is_dir() or not any(products.glob('WebDriverAgentRunner_iphonesimulator*.xctestrun')):
            raise RuntimeError('WebDriverAgent build products are incomplete')
        command.extend(['--default-capabilities', json.dumps({'appium:usePrebuiltWDA': True, 'appium:derivedDataPath': str(derived)})])
        print('WebDriverAgent build complete; Appium will launch the built runner without rebuilding.', flush=True)
    else:
        # A fresh emulator can still be compiling packages after boot_completed.
        # Use the same bound as preview installation for the automation APKs.
        command.extend(['--default-capabilities', json.dumps({'appium:uiautomator2ServerInstallTimeout': 180000})])
    return command


def capture_failure(root, env):
    """Best-effort screenshot of the selected fixture, never a desktop or phone."""
    platform = env['ZENBEEL_MOBILE_PLATFORM']
    diagnostics = root / 'artifacts/mobile'
    diagnostics.mkdir(parents=True, exist_ok=True)
    image = diagnostics / f'appium-{platform}-failure.png'
    record = {'platform': platform, 'status': 'unavailable'}
    try:
        identifier = env.get('ZENBEEL_DEVICE', '')
        log = diagnostics / f'appium-{platform}-capture.log'
        if platform == 'ios':
            uuid.UUID(identifier)
            run_phase(['xcrun', 'simctl', 'io', identifier, 'screenshot', str(image)],
                      log, name='failure screenshot', timeout=15, env=env)
        elif platform == 'android':
            if not re.fullmatch(r'emulator-[0-9]+', identifier): raise ValueError('No owned emulator')
            port = int(identifier.split('-')[1])
            if not 5554 <= port <= 5682 or port % 2: raise ValueError('Invalid emulator port')
            adb = Path(env['ANDROID_HOME']) / 'platform-tools/adb'
            with image.open('wb') as target:
                run_phase([str(adb), '-s', identifier, 'exec-out', 'screencap', '-p'],
                          log, name='failure screenshot', timeout=15, env=env, stdout=target)
        else: raise ValueError('Unknown platform')
        with image.open('rb') as source:
            if source.read(8) != b'\x89PNG\r\n\x1a\n': raise ValueError('Incomplete screenshot')
        record['status'] = 'captured'
    except BaseException as error:
        record['error'] = type(error).__name__
        image.unlink(missing_ok=True)
    (diagnostics / f'appium-{platform}-capture.json').write_text(json.dumps(record, indent=2) + '\n')


def run_suite(root, env, suite, *, suite_timeout=3600, startup_timeout=60, grace=5):
    diagnostics = root / 'artifacts/mobile'
    diagnostics.mkdir(parents=True, exist_ok=True)
    port = env.get('ZENBEEL_APPIUM_PORT', '4723')
    with socket.socket() as probe: probe.bind(('127.0.0.1', int(port)))
    prefix = 'appium-' + env['ZENBEEL_MOBILE_PLATFORM']
    server = None
    with cancellation():
        try:
            command = appium_command(root, env)
            # Never attach tests to an Appium server owned by another local session.
            with socket.socket() as probe: probe.bind(('127.0.0.1', int(port)))
            with (diagnostics / (prefix + '.log')).open('w') as log, owned_process(
                    command, env=env, stdout=log, stderr=log, grace=grace) as server:
                with phase(diagnostics / (prefix + '-startup.log'), 'Appium startup', startup_timeout):
                    deadline = time.monotonic() + startup_timeout
                    while time.monotonic() < deadline:
                        if server.poll() is not None: raise RuntimeError('Appium exited during startup')
                        try:
                            with urllib.request.urlopen('http://127.0.0.1:' + port + '/status',
                                                        timeout=min(1, max(.01, deadline-time.monotonic()))) as response:
                                if response.status == 200: break
                        except OSError: time.sleep(min(.5, max(0, deadline-time.monotonic())))
                    else: raise subprocess.TimeoutExpired(command, startup_timeout)
                suite_log = diagnostics / (prefix + '-suite.log')
                try:
                    run_phase(suite, suite_log, name='Appium acceptance', env=env, cwd=root,
                              timeout=suite_timeout, grace=grace)
                finally:
                    if suite_log.exists():
                        print('\n'.join(suite_log.read_text(errors='replace').splitlines()[-25:]), flush=True)
        except BaseException:
            try: capture_failure(root, env)
            except BaseException:
                print('Unable to retain failure screenshot; preserving the original test failure.', file=sys.stderr)
            raise
        finally:
            if server is not None:
                record = {'pid': server.pid, 'cleanup_complete': server.cleanup_complete}
                if hasattr(server, 'cleanup_error'): record['cleanup_error'] = server.cleanup_error
                (diagnostics / (prefix + '-server-cleanup.json')).write_text(json.dumps(record, indent=2) + '\n')


def main():
    root = Path(__file__).resolve().parents[2]
    run_suite(root, os.environ, [sys.executable, str(root / 'tests/e2e/appium/library.py'), *sys.argv[1:]])


if __name__ == '__main__': main()
