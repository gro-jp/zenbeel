#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Run the native Python suite against a loopback-only Appium server."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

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
        with log_path.open('w') as log:
            subprocess.run(['xcodebuild', 'build-for-testing', '-project', str(project), '-scheme', 'WebDriverAgentRunner',
                            '-destination', 'platform=iOS Simulator,id=' + env['ZENBEEL_DEVICE'],
                            '-derivedDataPath', str(derived), 'GCC_TREAT_WARNINGS_AS_ERRORS=0', 'COMPILER_INDEX_STORE_ENABLE=NO'],
                           env=env, check=True, timeout=1200, stdout=log, stderr=subprocess.STDOUT)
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


def run_suite(root, env, suite):
    diagnostics = root / 'artifacts/mobile'
    diagnostics.mkdir(parents=True, exist_ok=True)
    port = env.get('ZENBEEL_APPIUM_PORT', '4723')
    with socket.socket() as probe: probe.bind(('127.0.0.1', int(port)))
    command = appium_command(root, env)
    # Never attach tests to an Appium server owned by another local session.
    with socket.socket() as probe: probe.bind(('127.0.0.1', int(port)))
    with (diagnostics / ('appium-' + env['ZENBEEL_MOBILE_PLATFORM'] + '.log')).open('w') as log:
        server = subprocess.Popen(command, env=env, stdout=log, stderr=log)
        try:
            for _ in range(120):
                if server.poll() is not None: raise RuntimeError('Appium exited during startup')
                try:
                    with urllib.request.urlopen('http://127.0.0.1:' + port + '/status', timeout=1) as response:
                        if response.status == 200: break
                except OSError: time.sleep(.5)
            else: raise RuntimeError('Appium did not become ready')
            subprocess.run(suite, env=env, cwd=root, check=True)
        finally:
            server.terminate()
            try: server.wait(timeout=30)
            except subprocess.TimeoutExpired: server.kill(); server.wait()


def main():
    root = Path(__file__).resolve().parents[2]
    run_suite(root, os.environ, [sys.executable, str(root / 'tests/e2e/appium/library.py'), *sys.argv[1:]])


if __name__ == '__main__': main()
