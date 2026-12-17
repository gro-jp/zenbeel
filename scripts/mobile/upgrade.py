#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Prepare pinned v0.0.7 binaries for in-place native upgrade acceptance."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import tarfile
import urllib.request

from signing import payload_inventory, run, sdk_tools, verify_certificate, verify_payload

ROOT = Path(__file__).resolve().parents[2]
COMMIT = '9be08bbcaa2ee70e3b63509db85e909d75ca4d31'
BASELINES = {
    'android': ('zenbeel-v0.0.7-android-debug.apk', '168c72f189eccc71dbb1302b8c718299387fbbb383bb18f237a96ca4e6af56a8'),
    'ios': ('zenbeel-v0.0.7-ios-simulator.tar.gz', '68d85f1f3caa4ca52f64a7f267bd613cfa9737d825cacfde6c08b79e4269dfbd'),
}
CURRENT = {
    'android': ROOT / 'apps/android/app/build/outputs/apk/debug/app-debug.apk',
    'ios': ROOT / 'artifacts/ios/Build/Products/Debug-iphonesimulator/Zenbeel.app',
}
LIMIT = 256 * 1024 * 1024
PREFIX = 'zenbeel-v0.0.7-ios-simulator'


def ios_install_in_progress(message):
    """Recognize SpringBoard's explicit transient busy states for this app."""
    if not isinstance(message, str): return False
    installing = ('Error Domain=FBSOpenApplicationErrorDomain Code=6 '
                  '"Application "org.zenbeel.app" is installing or uninstalling, and cannot be launched."')
    launch = ('Error Domain=FBSOpenApplicationServiceErrorDomain Code=1 '
              '"The request to open "org.zenbeel.app" failed."')
    preflight = ('Error Domain=FBSOpenApplicationErrorDomain Code=6 "Application failed preflight checks" '
                 'UserInfo={BSErrorCodeDescription=Busy, NSLocalizedFailureReason=Application failed preflight checks}')
    return installing in message or (launch in message and preflight in message)


def debug_keystore_from_report(report, certificate):
    """Use the build's signer; SDK preference directories can differ by runner."""
    sections = re.split(r'(?m)^Variant: ', report)[1:]
    debug = [section for section in sections if section.splitlines()[0].strip() == 'debug']
    if len(debug) != 1 or not re.fullmatch('[0-9a-f]{64}', certificate):
        raise ValueError('One matching Gradle debug signing configuration is required')
    fields = {}
    for field in ['Config', 'Store', 'Alias', 'SHA-256']:
        values = re.findall(r'^' + field + r': (.+)$', debug[0], re.MULTILINE)
        if len(values) != 1: raise ValueError('Incomplete or ambiguous Gradle debug signing report')
        fields[field] = values[0].strip()
    path = Path(fields['Store'])
    if (fields['Config'] != 'debug' or fields['Alias'].lower() != 'androiddebugkey'
            or fields['SHA-256'].replace(':', '').lower() != certificate
            or not path.is_absolute() or not path.is_file()):
        raise ValueError('Gradle debug keystore is missing or does not match the tested APK')
    return path


def verify_baseline(path, platform, digest, commit):
    if platform not in BASELINES or not re.fullmatch('[0-9a-f]{64}', digest) or not re.fullmatch('[0-9a-f]{40}', commit):
        raise ValueError('A pinned native baseline is required')
    if path.stat().st_size > LIMIT: raise ValueError('Oversized native baseline')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest: raise ValueError('Native baseline checksum mismatch')
    if platform == 'android':
        payload_inventory(path, commit)
    else:
        with tarfile.open(path) as archive:
            members = archive.getmembers()
            if len(members) > 10000 or sum(member.size for member in members) > LIMIT:
                raise ValueError('Native baseline expansion exceeds the bound')
            names = [member.name.rstrip('/') for member in members]
            if len(names) != len(set(names)): raise ValueError('Duplicate baseline members')
            for member in members:
                name = PurePosixPath(member.name)
                if (name.is_absolute() or '..' in name.parts or name.parts[0] != PREFIX
                        or not (member.isfile() or member.isdir())):
                    raise ValueError('Unsafe native baseline member')
            source = archive.getmember(PREFIX + '/SOURCE_COMMIT')
            binary = archive.getmember(PREFIX + '/Zenbeel.app/Zenbeel')
            if not source.isfile() or not binary.isfile() or archive.extractfile(source).read().decode().strip() != commit:
                raise ValueError('Native baseline source mismatch')


def prepare(platform):
    directory = ROOT / 'artifacts/mobile-upgrade'; directory.mkdir(parents=True, exist_ok=True)
    filename, digest = BASELINES[platform]
    archive = directory / filename
    if not archive.exists():
        temporary = directory / (filename + '.download')
        try:
            with urllib.request.urlopen('https://github.com/gro-jp/zenbeel/releases/download/v0.0.7/' + filename, timeout=60) as response, temporary.open('wb') as target:
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > LIMIT: raise ValueError('Oversized native baseline download')
                    target.write(chunk)
            verify_baseline(temporary, platform, digest, COMMIT)
            temporary.replace(archive)
        finally: temporary.unlink(missing_ok=True)
    verify_baseline(archive, platform, digest, COMMIT)
    if platform == 'ios':
        with tarfile.open(archive) as bundle: bundle.extractall(directory, filter='data')
        result = directory / PREFIX / 'Zenbeel.app'
    else:
        tools = sdk_tools()
        output = run([tools / 'apksigner', 'verify', '--verbose', '--print-certs', CURRENT['android']]).decode()
        certificates = re.findall(r'^Signer #1 certificate SHA-256 digest: ([0-9a-f]{64})\s*$', output, re.MULTILINE)
        if len(certificates) != 1: raise ValueError('The tested APK must have one valid certificate')
        verify_certificate(output, certificates[0])
        # CI's disposable debug key lets old and current binaries be installed
        # over each other. Production preview secrets never enter PR tests.
        environment = dict(os.environ, ZENBEEL_TEST_KEY_PASS='android')
        for name in ['ZENBEEL_ANDROID_PREVIEW_KEY', 'GH_TOKEN', 'GITHUB_TOKEN']: environment.pop(name, None)
        project = ROOT / 'apps/android'
        report = run([project / 'gradlew', '--no-daemon', '--console', 'plain', '-p', project,
                      ':app:signingReport'], env=environment).decode()
        keystore = debug_keystore_from_report(report, certificates[0])
        result = directory / 'android-upgrade-baseline.apk'
        run([tools / 'apksigner', 'sign', '--ks', keystore,
             '--ks-key-alias', 'androiddebugkey', '--ks-pass', 'env:ZENBEEL_TEST_KEY_PASS',
             '--key-pass', 'env:ZENBEEL_TEST_KEY_PASS', '--min-sdk-version', '26',
             '--v1-signing-enabled', 'false', '--v2-signing-enabled', 'true', '--v3-signing-enabled', 'true',
             '--v4-signing-enabled', 'false', '--out', result, archive], env=environment)
        verify_payload(archive, result, COMMIT)
        verify_certificate(run([tools / 'apksigner', 'verify', '--verbose', '--print-certs', result]).decode(), certificates[0])
        run([tools / 'zipalign', '-c', '4', result])
    print(f'{platform}: pinned v0.0.7 upgrade baseline verified.', flush=True)
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=BASELINES)
    prepare(parser.parse_args().platform)
