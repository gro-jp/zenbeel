#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Run the native Python suite against a loopback-only Appium server."""
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

root = Path(__file__).resolve().parents[2]
diagnostics = root / 'artifacts/mobile'
diagnostics.mkdir(parents=True, exist_ok=True)
port = os.environ.get('ZENBEEL_APPIUM_PORT', '4723')
driver = {'ios': 'xcuitest', 'android': 'uiautomator2'}[os.environ['ZENBEEL_MOBILE_PLATFORM']]
with (diagnostics / ('appium-' + os.environ['ZENBEEL_MOBILE_PLATFORM'] + '.log')).open('w') as log:
    server = subprocess.Popen([os.environ['ZENBEEL_APPIUM'], '--address', '127.0.0.1', '--port', port, '--use-drivers', driver, '--log-timestamp', '--log-no-colors'], stdout=log, stderr=log)
    try:
        for _ in range(120):
            if server.poll() is not None: raise RuntimeError('Appium exited during startup')
            try:
                with urllib.request.urlopen('http://127.0.0.1:' + port + '/status', timeout=1) as response:
                    if response.status == 200: break
            except OSError: time.sleep(.5)
        else: raise RuntimeError('Appium did not become ready')
        subprocess.run([sys.executable, str(root / 'tests/e2e/appium/library.py'), *sys.argv[1:]], check=True)
    finally:
        server.terminate()
        try: server.wait(timeout=30)
        except subprocess.TimeoutExpired: server.kill(); server.wait()
