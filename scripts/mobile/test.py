#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Native test entrypoints: every selected suite must discover real tests."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)

def command(args, log, cwd=ROOT, env=None):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('w') as output:
        result = subprocess.run(args, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT, text=True)
    text = log.read_text(errors='replace')
    print('\n'.join(text.splitlines()[-25:]))
    if result.returncode: raise SystemExit(result.returncode)
    return text

def require_xml(directory):
    reports = list(directory.glob('TEST-*.xml'))
    if not reports: raise SystemExit('No JUnit reports were produced')
    total = 0
    for report in reports:
        root = ET.parse(report).getroot()
        total += int(root.attrib['tests'])
        if any(int(root.attrib.get(field, 0)) for field in ['failures', 'errors', 'skipped']): raise SystemExit('A required native test failed or was skipped')
    if total == 0: raise SystemExit('No tests were discovered')
    print(f'Validated {total} passing native tests.')

def validate_native_output(platform, text):
    if platform == 'android':
        passed = re.search(r'OK \([1-9][0-9]* tests?\)', text)
        rejected = 'FAILURES' in text or re.search(r'INSTRUMENTATION_STATUS_CODE: -(?:2|3|4)', text)
    else:
        passed = re.search(r'Executed [1-9][0-9]* tests?', text)
        rejected = re.search(r"Test Case '[^\n]+' (?:skipped|failed)|with [1-9][0-9]* tests? skipped|with [1-9][0-9]* failures", text)
    if not passed or rejected: raise SystemExit('Native tests failed, were skipped, or discovered zero cases')

def suite(name):
    log = ROOT / 'artifacts/mobile' / (name + '.log')
    device = os.environ.get('ZENBEEL_DEVICE')
    if name in ['ios-unit', 'ios-integration']:
        selected = 'ClientTests|PNGPrivacyTests' if name == 'ios-unit' else 'LibraryIntegrationTests'
        text = command(['swift', 'test', '--package-path', 'apps/ios/ZenbeelKit', '--filter', selected], log)
        if not re.search(r'Test run with [1-9][0-9]* tests?', text): raise SystemExit('No Swift tests were discovered')
    elif name in ['android-unit', 'android-integration']:
        task = 'test' if name == 'android-unit' else 'integrationTest'
        command(['./gradlew', '--no-daemon', ':core:' + task], log, ROOT / 'apps/android')
        require_xml(ROOT / 'apps/android/core/build/test-results' / task)
    elif name == 'ios-e2e':
        if not device: raise SystemExit('ZENBEEL_DEVICE is required')
        env = dict(os.environ, TEST_RUNNER_ZENBEEL_MOBILE_URL=os.environ['ZENBEEL_MOBILE_URL'])
        text = command(['xcodebuild', '-project', 'apps/ios/Zenbeel.xcodeproj', '-scheme', 'Zenbeel', '-destination', f'platform=iOS Simulator,id={device}', '-derivedDataPath', 'artifacts/ios', '-parallel-testing-enabled', 'NO', 'CODE_SIGN_IDENTITY=-', 'test-without-building'], log, env=env)
        validate_native_output('ios', text)
    elif name == 'android-e2e':
        if not device: raise SystemExit('ZENBEEL_DEVICE is required')
        adb = str(Path(os.environ['ANDROID_HOME']) / 'platform-tools/adb')
        for path in ['app/build/outputs/apk/debug/app-debug.apk', 'app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk']:
            subprocess.run([adb, '-s', device, 'install', '--no-streaming', '-r', str(ROOT / 'apps/android' / path)], check=True)
        text = command([adb, '-s', device, 'shell', 'am', 'instrument', '-w', '-r', 'org.zenbeel.app.test/androidx.test.runner.AndroidJUnitRunner'], log)
        validate_native_output('android', text)
    elif name.startswith('maestro-'):
        platform = name.split('-')[1]
        address = os.environ['ZENBEEL_MOBILE_URL'] if platform == 'ios' else 'http://127.0.0.1:7140'
        env = dict(os.environ, MAESTRO_CLI_NO_ANALYTICS='1', MAESTRO_DRIVER_STARTUP_TIMEOUT='180000')
        command([os.environ['ZENBEEL_MAESTRO'], '--device', device, 'test', '--debug-output', str(log.parent / (name + '-debug')), '--format', 'junit', '--output', str(log.with_suffix('.xml')), '-e', 'NOTE_NAME=Maestro-' + uuid.uuid4().hex[:8] + '.txt', '-e', 'WORKSPACE_URL=' + address, 'tests/e2e/maestro/library.yaml'], log, env=env)
        report = ET.parse(log.with_suffix('.xml')).getroot()
        suites = [report] if report.tag == 'testsuite' else list(report.iter('testsuite'))
        if sum(int(s.attrib.get('tests', 0)) for s in suites) == 0 or any(int(s.attrib.get('skipped', 0)) for s in suites): raise SystemExit('Maestro skipped a flow or discovered zero tests')
    elif name.startswith('appium-'):
        subprocess.run([sys.executable, str(ROOT / 'scripts/mobile/appium.py')], check=True)
    else: raise SystemExit('Unknown native suite: ' + name)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('suite')
    suite(parser.parse_args().suite)
