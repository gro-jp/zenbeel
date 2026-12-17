#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Prepare pinned released binaries for in-place native upgrade acceptance."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tarfile
import urllib.request

from signing import CONFIG, payload_inventory, run, sdk_tools, validate_config, verify_certificate, verify_payload

ROOT = Path(__file__).resolve().parents[2]
BASELINES = {
    'v0.0.7': {
        'commit': '9be08bbcaa2ee70e3b63509db85e909d75ca4d31',
        'android': '168c72f189eccc71dbb1302b8c718299387fbbb383bb18f237a96ca4e6af56a8',
        'ios': '68d85f1f3caa4ca52f64a7f267bd613cfa9737d825cacfde6c08b79e4269dfbd',
    },
    'v0.0.9': {
        'commit': '7eb14df5de7c34b3c887ff002b5edff72b096c8f',
        'android': '08e274ee5ce2a5779a3a2f694d6ef426bf59303e7ff7a6cfcb605e42e31a46a6',
        'ios': 'f22f37692b8548718351012067ba78106e05f48827c8cd76894346dfdcaf6883',
    },
}
CURRENT = {
    'android': ROOT / 'apps/android/app/build/outputs/apk/debug/app-debug.apk',
    'ios': ROOT / 'artifacts/ios/Build/Products/Debug-iphonesimulator/Zenbeel.app',
}
LIMIT = 256 * 1024 * 1024


def baseline(platform, version):
    if platform not in CURRENT or version not in BASELINES:
        raise ValueError('Choose a pinned platform and release baseline')
    suffix = 'android-debug.apk' if platform == 'android' else 'ios-simulator.tar.gz'
    return {'filename': f'zenbeel-{version}-{suffix}', 'digest': BASELINES[version][platform],
            'commit': BASELINES[version]['commit']}


def preserving_capabilities(capabilities):
    """Attaching a driver must never reset the app's retained uploads or keys."""
    result = dict(capabilities)
    for name, value in [('appium:noReset', True), ('appium:fullReset', False)]:
        if name in result and result[name] is not value:
            raise ValueError('Upgrade acceptance requires preserving app data')
        result[name] = value
    return result


def relative_records(records, root):
    """Compare journal identities even when iOS relocates its data container."""
    root = PurePosixPath(root)
    if '..' in root.parts: raise ValueError('Invalid journal root')
    result = {}
    for name, encrypted in records.items():
        path = PurePosixPath(name)
        if '..' in path.parts: raise ValueError('Invalid journal record path')
        relative = path.relative_to(root).as_posix()
        if relative == '.' or relative in result: raise ValueError('Invalid or duplicate journal identity')
        result[relative] = encrypted
    return result


def record_fingerprints(records):
    """Reports contain relative identities and digests, never encrypted bodies."""
    return {name: hashlib.sha256(value).hexdigest() for name, value in records.items()}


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


def verify_baseline(path, platform, digest, commit, version='v0.0.7'):
    if (platform not in CURRENT or not re.fullmatch('[0-9a-f]{64}', digest)
            or not re.fullmatch('[0-9a-f]{40}', commit)
            or not re.fullmatch(r'v(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)', version)):
        raise ValueError('A pinned native baseline is required')
    if path.stat().st_size > LIMIT: raise ValueError('Oversized native baseline')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest: raise ValueError('Native baseline checksum mismatch')
    if platform == 'android':
        payload_inventory(path, commit)
    else:
        prefix = f'zenbeel-{version}-ios-simulator'
        with tarfile.open(path) as archive:
            members = archive.getmembers()
            if len(members) > 10000 or sum(member.size for member in members) > LIMIT:
                raise ValueError('Native baseline expansion exceeds the bound')
            names = [member.name.rstrip('/') for member in members]
            if len(names) != len(set(names)): raise ValueError('Duplicate baseline members')
            for member in members:
                name = PurePosixPath(member.name)
                if (not name.parts or name.is_absolute() or '..' in name.parts or name.parts[0] != prefix
                        or not (member.isfile() or member.isdir())):
                    raise ValueError('Unsafe native baseline member')
            source = archive.getmember(prefix + '/SOURCE_COMMIT')
            binary = archive.getmember(prefix + '/Zenbeel.app/Zenbeel')
            if not source.isfile() or not binary.isfile() or archive.extractfile(source).read().decode().strip() != commit:
                raise ValueError('Native baseline source mismatch')


def verify_published_certificate(path):
    config = validate_config(json.loads(CONFIG.read_text()))
    tools = sdk_tools()
    verify_certificate(run([tools / 'apksigner', 'verify', '--verbose', '--print-certs', path]).decode(),
                       config['certificate_sha256'])
    run([tools / 'zipalign', '-c', '4', path])


def prepare(platform, version='v0.0.7', *, published=False):
    pinned = baseline(platform, version)
    if published and version != 'v0.0.9':
        raise ValueError('Published upgrade acceptance requires the stable-signed v0.0.9 baseline')
    directory = ROOT / 'artifacts/mobile-upgrade'; directory.mkdir(parents=True, exist_ok=True)
    filename, digest, commit = pinned['filename'], pinned['digest'], pinned['commit']
    archive = directory / filename
    if not archive.exists():
        temporary = directory / (filename + '.download')
        try:
            with urllib.request.urlopen(f'https://github.com/gro-jp/zenbeel/releases/download/{version}/' + filename, timeout=60) as response, temporary.open('wb') as target:
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > LIMIT: raise ValueError('Oversized native baseline download')
                    target.write(chunk)
            verify_baseline(temporary, platform, digest, commit, version)
            temporary.replace(archive)
        finally: temporary.unlink(missing_ok=True)
    verify_baseline(archive, platform, digest, commit, version)
    if platform == 'ios':
        with tarfile.open(archive) as bundle: bundle.extractall(directory, filter='data')
        result = directory / f'zenbeel-{version}-ios-simulator/Zenbeel.app'
    elif published:
        verify_published_certificate(archive)
        result = archive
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
        result = directory / f'android-upgrade-baseline-{version}.apk'
        run([tools / 'apksigner', 'sign', '--ks', keystore,
             '--ks-key-alias', 'androiddebugkey', '--ks-pass', 'env:ZENBEEL_TEST_KEY_PASS',
             '--key-pass', 'env:ZENBEEL_TEST_KEY_PASS', '--min-sdk-version', '26',
             '--v1-signing-enabled', 'false', '--v2-signing-enabled', 'true', '--v3-signing-enabled', 'true',
             '--v4-signing-enabled', 'false', '--out', result, archive], env=environment)
        verify_payload(archive, result, commit)
        verify_certificate(run([tools / 'apksigner', 'verify', '--verbose', '--print-certs', result]).decode(), certificates[0])
        run([tools / 'zipalign', '-c', '4', result])
    print(f'{platform}: pinned {version} upgrade baseline verified.', flush=True)
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=CURRENT)
    parser.add_argument('--version', choices=BASELINES, default='v0.0.7')
    args = parser.parse_args()
    prepare(args.platform, args.version)
