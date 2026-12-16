#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Native test entrypoints: every selected suite must discover real tests."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)

def command(args, log, cwd=ROOT, env=None):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('w') as output:
        result = subprocess.run(args, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT, text=True)
    text = log.read_text(errors='replace')
    lines = text.splitlines()
    if result.returncode and len(lines) > 50:
        # Maestro puts its failed assertion before the update notice and driver
        # shutdown log. Keep that diagnostic visible in the CI job log.
        print('\n'.join(lines[:25]))
        print(f'Full output: {log.relative_to(ROOT)}')
    print('\n'.join(lines[-25:]))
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

def validate_maestro_report(log):
    report = ET.parse(log.with_suffix('.xml')).getroot()
    suites = [report] if report.tag == 'testsuite' else list(report.iter('testsuite'))
    if sum(int(s.attrib.get('tests', 0)) for s in suites) < 1 or any(
        int(s.attrib.get(field, 0)) for s in suites for field in ('failures', 'errors', 'skipped')
    ):
        raise SystemExit('Maestro failed, skipped a flow, or discovered zero tests')

def maestro_retry(platform, device, queued=False):
    sys.path.insert(0, str(ROOT / 'tests/e2e/support'))
    from upload_faults import UploadFaultServer
    base = os.environ['ZENBEEL_MOBILE_URL']
    direct = base if platform == 'ios' else 'http://127.0.0.1:7140'
    name = 'MaestroRetry-' + uuid.uuid4().hex[:10] + '.txt'
    second = 'Second-' + name
    flow = 'upload-queue' if queued else 'upload-retry'
    log = ROOT / 'artifacts/mobile' / ('maestro-' + flow + '-' + platform + '.log')
    env = dict(os.environ, MAESTRO_CLI_NO_ANALYTICS='1', MAESTRO_DRIVER_STARTUP_TIMEOUT='180000')
    with UploadFaultServer(base) as proxy:
        adb = str(Path(os.environ['ANDROID_HOME']) / 'platform-tools/adb') if platform == 'android' else None
        if adb: subprocess.run([adb, '-s', device, 'reverse', f'tcp:{proxy.port}', f'tcp:{proxy.port}'], check=True, capture_output=True)
        try:
            command([os.environ['ZENBEEL_MAESTRO'], '--device', device, 'test', '--debug-output', str(log.parent / (flow + '-' + platform + '-debug')),
                     '--format', 'junit', '--output', str(log.with_suffix('.xml')), '-e', 'NOTE_NAME=' + name,
                     '-e', 'FIRST_NAME=' + name, '-e', 'SECOND_NAME=' + second,
                     '-e', 'WORKSPACE_URL=' + proxy.address, '-e', 'DIRECT_URL=' + direct, 'tests/e2e/maestro/' + flow + '.yaml'], log, env=env)
            validate_maestro_report(log)
            assert proxy.injected and len(proxy.uploads) == (3 if queued else 2), 'Only explicit Retry or Resume may send retained files'
            keys = {attempt['key'] for attempt in proxy.uploads[:2]}
            assert len(keys) == 1 and None not in keys
            uuid.UUID(next(iter(keys)))
            assert len({attempt['digest'] for attempt in proxy.uploads[:2]}) == 1, 'Retry changed the retained upload'
            assert proxy.uploads[0]['receipt'] == proxy.uploads[1]['receipt'], 'Retry changed the saved item'
            with urllib.request.urlopen(base + '/api/v1/items?q=' + urllib.parse.quote(name), timeout=5) as response:
                items = [item for item in json.load(response)['items'] if item['name'] == name]
            assert len(items) == 1 and items[0]['id'] == proxy.uploads[0]['receipt']['id']
            with urllib.request.urlopen(base + '/files/' + items[0]['id'] + '/download', timeout=5) as response:
                original = b'First queued original.' if queued else b'Retained through a lost response.'
                downloaded = response.read()
                assert downloaded == original, f'Expected note {original!r}; got {downloaded[:80]!r} ({len(downloaded)} bytes)'
            if queued:
                assert proxy.uploads[2]['key'] != proxy.uploads[0]['key']
                with urllib.request.urlopen(base + '/api/v1/items?q=' + urllib.parse.quote(second), timeout=5) as response:
                    items = json.load(response)['items']
                assert len(items) == 1 and items[0]['id'] == proxy.uploads[2]['receipt']['id']
                with urllib.request.urlopen(base + '/files/' + items[0]['id'] + '/download', timeout=5) as response:
                    downloaded = response.read()
                    assert downloaded == b'Second queued original.', f'Expected second queued original; got {downloaded[:80]!r} ({len(downloaded)} bytes)'
            print(f'{platform}: {flow} verified distinct receipts and unchanged original bytes.')
        finally:
            log.with_suffix('.fault.json').write_text(json.dumps(proxy.snapshot(), indent=2))
            if adb: subprocess.run([adb, '-s', device, 'reverse', '--remove', f'tcp:{proxy.port}'], check=True, capture_output=True)

def maestro_import(platform, device):
    from import_fixture import DocumentFixtures
    marker = uuid.uuid4().hex[:10]
    base = os.environ['ZENBEEL_MOBILE_URL']
    address = base if platform == 'ios' else 'http://127.0.0.1:7140'
    log = ROOT / 'artifacts/mobile' / ('maestro-import-' + platform + '.log')
    env = dict(os.environ, MAESTRO_CLI_NO_ANALYTICS='1', MAESTRO_DRIVER_STARTUP_TIMEOUT='180000')
    with DocumentFixtures(platform, device, marker) as fixture:
        if platform == 'android':
            # DocumentsUI runs in another process and can survive a failed
            # picker flow. Start a fresh app task, as the Appium harness does.
            subprocess.run([*fixture.adb, 'shell', 'am', 'force-stop', 'org.zenbeel.app'], check=True, capture_output=True, timeout=30)
            subprocess.run([*fixture.adb, 'shell', 'am', 'start', '-W', '-f', '0x10008000', '-n', 'org.zenbeel.app/.MainActivity'], check=True, capture_output=True, timeout=60)
        names = list(fixture.files)
        values = {'WORKSPACE_URL': address, 'FIXTURE_FOLDER': fixture.folder_name}
        for index, prefix in enumerate(['FIRST', 'SECOND', 'THIRD']):
            values[prefix + '_NAME'] = names[index]
            values[prefix + '_STEM'] = names[index].removesuffix('.txt')
        args = [os.environ['ZENBEEL_MAESTRO'], '--device', device, 'test', '--debug-output', str(log.parent / ('maestro-import-' + platform + '-debug')),
                '--format', 'junit', '--output', str(log.with_suffix('.xml'))]
        for key, value in values.items(): args.extend(['-e', key + '=' + value])
        command([*args, 'tests/e2e/maestro/import-batch.yaml'], log, env=env)
        validate_maestro_report(log)
        with urllib.request.urlopen(base + '/api/v1/items?q=' + urllib.parse.quote(marker), timeout=5) as response:
            items = json.load(response)['items']
        assert len(items) == 1 and items[0]['name'] in fixture.files, 'Exactly one selected document must be saved'
        with urllib.request.urlopen(base + '/files/' + items[0]['id'] + '/download', timeout=5) as response:
            assert response.read() == fixture.files[items[0]['name']], 'The saved document must preserve its original bytes'
        print(f'{platform}: real multi-file picker, Skip, Save and Cancel remaining preserved exactly one original.')

def suite(name):
    log = ROOT / 'artifacts/mobile' / (name + '.log')
    device = os.environ.get('ZENBEEL_DEVICE')
    if name in ['ios-unit', 'ios-integration']:
        selection = ['--skip', 'LibraryIntegrationTests'] if name == 'ios-unit' else ['--filter', 'LibraryIntegrationTests']
        text = command(['swift', 'test', '--package-path', 'apps/ios/ZenbeelKit', *selection], log)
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
        platform = name.split('-')[-1]
        if name.startswith('maestro-import-'):
            maestro_import(platform, device)
            return
        if name.startswith('maestro-retry-'):
            maestro_retry(platform, device)
            return
        if name.startswith('maestro-queue-'):
            maestro_retry(platform, device, queued=True)
            return
        address = os.environ['ZENBEEL_MOBILE_URL'] if platform == 'ios' else 'http://127.0.0.1:7140'
        env = dict(os.environ, MAESTRO_CLI_NO_ANALYTICS='1', MAESTRO_DRIVER_STARTUP_TIMEOUT='180000')
        command([os.environ['ZENBEEL_MAESTRO'], '--device', device, 'test', '--debug-output', str(log.parent / (name + '-debug')), '--format', 'junit', '--output', str(log.with_suffix('.xml')), '-e', 'NOTE_NAME=Maestro-' + uuid.uuid4().hex[:8] + '.txt', '-e', 'WORKSPACE_URL=' + address, 'tests/e2e/maestro/library.yaml'], log, env=env)
        validate_maestro_report(log)
        maestro_retry(platform, device)
        maestro_retry(platform, device, queued=True)
        maestro_import(platform, device)
    elif name.startswith('appium-'):
        subprocess.run([sys.executable, str(ROOT / 'scripts/mobile/appium.py')], check=True)
    else: raise SystemExit('Unknown native suite: ' + name)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('suite')
    suite(parser.parse_args().suite)
