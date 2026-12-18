#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Provision only Zenbeel-owned simulators/emulators and record their identities."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import time
import uuid

from processes import run_phase

def output(*args, **kwargs): return subprocess.check_output(args, text=True, **kwargs).strip()
def run(*args, **kwargs): return subprocess.run(args, check=True, **kwargs)

def install_android_packages(sdk, image):
    """Retry a recognized corrupt SDK download within the original 15-minute budget."""
    command = [str(sdk / 'cmdline-tools/latest/bin/sdkmanager'), 'platform-tools',
               'emulator', 'platforms;android-35', 'build-tools;35.0.0', image]
    deadline = time.monotonic() + 900
    for attempt in range(1, 4):
        remaining = deadline - time.monotonic()
        if remaining <= 0: raise subprocess.TimeoutExpired(command, 900)
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=remaining)
        print(result.stdout, flush=True)
        if result.returncode == 0: return
        if attempt == 3 or 'Error on ZipFile unknown archive' not in result.stdout:
            result.check_returncode()
        print(f'SDK archive download failed; retrying installation ({attempt + 1}/3).', flush=True)
        time.sleep(5)

def available_android_serial(adb, port=5560):
    if not 5554 <= port <= 5682 or port % 2:
        raise SystemExit('Emulator console ports must be even numbers from 5554 through 5682.')
    device = f'emulator-{port}'
    if any(line.split()[0] == device for line in output(adb, 'devices').splitlines() if line.strip()):
        raise SystemExit(f'Emulator port {port} is already occupied; its device is not owned by this run.')
    return device

def start(state, target):
    state = state.resolve(); state.mkdir(parents=True, exist_ok=True)
    owner = state / 'device.json'
    if owner.exists(): raise SystemExit('Stop the owned device before creating another.')
    env = dict(os.environ)
    if target == 'ios':
        runtimes = json.loads(output('xcrun', 'simctl', 'list', 'runtimes', '--json'))['runtimes']
        available = [r for r in runtimes if r.get('isAvailable') and r['identifier'].startswith('com.apple.CoreSimulator.SimRuntime.iOS-')]
        if not available: raise SystemExit('An installed iOS simulator runtime is required')
        runtime = next((r for r in available if r['version'] == '18.5'), available[-1])
        device = output('xcrun', 'simctl', 'create', 'Zenbeel-CI', 'com.apple.CoreSimulator.SimDeviceType.iPhone-16', runtime['identifier'])
        owner.write_text(json.dumps({'platform': target, 'device': device}))
        run('xcrun', 'simctl', 'bootstatus', device, '-b', timeout=300)
        run('xcrun', 'simctl', 'status_bar', device, 'override', '--time', '9:41', '--batteryState', 'charged', '--batteryLevel', '100')
    else:
        sdk = Path(os.environ.get('ANDROID_HOME', str(Path.home() / 'Library/Android/sdk')))
        if not (sdk / 'cmdline-tools/latest/bin/sdkmanager').exists(): raise SystemExit('Android command-line tools are required')
        adb = str(sdk / 'platform-tools/adb')
        abi = 'arm64-v8a' if platform.system() == 'Darwin' and platform.machine() == 'arm64' else 'x86_64'
        image = 'system-images;android-35;default;' + abi
        install_android_packages(sdk, image)
        port = int(os.environ.get('ZENBEEL_EMULATOR_PORT', '5560'))
        device = available_android_serial(adb, port)
        avd = state / 'avd'; avd.mkdir(exist_ok=True)
        env['ANDROID_AVD_HOME'] = str(avd)
        run(str(sdk / 'cmdline-tools/latest/bin/avdmanager'), 'create', 'avd', '--force', '--name', 'Zenbeel_CI', '--package', image, '--device', 'pixel_7', input='no\n', text=True, env=env)
        with (state / 'emulator.log').open('w') as log:
            process = subprocess.Popen([str(sdk / 'emulator/emulator'), '-avd', 'Zenbeel_CI', '-port', str(port), '-no-window', '-no-audio', '-no-snapshot', '-no-boot-anim', '-gpu', 'swiftshader', '-feature', '-Vulkan', '-cores', '2', '-memory', '2048', '-camera-back', 'emulated', '-camera-front', 'emulated'], env=env, stdout=log, stderr=log, start_new_session=True)
        owner.write_text(json.dumps({'platform': target, 'device': device, 'pid': process.pid, 'adb': str(sdk / 'platform-tools/adb')}))
        for _ in range(180):
            if process.poll() is not None: raise SystemExit('Android emulator exited; inspect emulator.log')
            booted = subprocess.run([adb, '-s', device, 'shell', 'getprop', 'sys.boot_completed'], capture_output=True, text=True).stdout.strip()
            if booted == '1': break
            time.sleep(2)
        else: raise SystemExit('Android emulator did not boot')
        run(adb, '-s', device, 'reverse', 'tcp:7140', 'tcp:7143')
        for animation in ['window_animation_scale', 'transition_animation_scale', 'animator_duration_scale']:
            run(adb, '-s', device, 'shell', 'settings', 'put', 'global', animation, '0')
    (state / 'device.env').write_text(f'export ZENBEEL_DEVICE={shlex.quote(device)}\nexport ZENBEEL_MOBILE_PLATFORM={target}\n')
    print('Native device ready: ' + device, flush=True)

def stop(state):
    path = state / 'device.json'
    if not path.exists(): return
    owner = json.loads(path.read_text())
    if owner['platform'] == 'ios':
        try: uuid.UUID(owner['device'])
        except (ValueError, TypeError, AttributeError): raise ValueError('Expected an owned simulator UUID') from None
        run_phase(['xcrun', 'simctl', 'shutdown', owner['device']], state / 'shutdown.log',
                  name='simulator shutdown', timeout=60, check=False)
        run_phase(['xcrun', 'simctl', 'delete', owner['device']], state / 'delete.log',
                  name='simulator deletion', timeout=60)
    elif owner['platform'] == 'android':
        if not re.fullmatch(r'emulator-[0-9]+', owner['device']):
            raise ValueError('Expected an owned emulator serial')
        port = int(owner['device'].split('-')[1])
        if not 5554 <= port <= 5682 or port % 2: raise ValueError('Invalid owned emulator port')
        run_phase([owner['adb'], '-s', owner['device'], 'emu', 'kill'], state / 'shutdown.log',
                  name='emulator shutdown', timeout=60)
    else: raise ValueError('Unknown owned device platform')
    path.unlink()

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['start', 'stop'])
    parser.add_argument('--platform', choices=['ios', 'android'])
    parser.add_argument('--state', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'start': start(args.state, args.platform)
    else: stop(args.state)
