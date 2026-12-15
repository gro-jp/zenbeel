#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Sign tested Android previews with a pinned, repository-specific certificate."""
import argparse
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / 'deploy/mobile/android-signing.json'
SECRET = 'ZENBEEL_ANDROID_PREVIEW_KEY'
MAX_APK_BYTES = 256 * 1024 * 1024


def validate_config(config):
    if set(config) != {'format', 'repository', 'key_alias', 'certificate_sha256'} or type(config.get('format')) is not int or config['format'] != 1:
        raise ValueError('Unsupported signing configuration')
    if config['repository'] != 'gro-jp/zenbeel' or config['key_alias'] != 'zenbeel-preview':
        raise ValueError('Signing configuration must belong to gro-jp/zenbeel')
    if not isinstance(config['certificate_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', config['certificate_sha256']):
        raise ValueError('A pinned SHA-256 certificate fingerprint is required')
    return config


def payload_inventory(path, commit):
    if not re.fullmatch('[0-9a-f]{40}', commit) or path.stat().st_size > MAX_APK_BYTES:
        raise ValueError('Invalid source commit or oversized APK')
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > 10000 or sum(item.file_size for item in entries) > MAX_APK_BYTES:
            raise ValueError('APK contents exceed the preview bound')
        names = [item.filename for item in entries]
        if len(set(names)) != len(names): raise ValueError('Duplicate APK entries are forbidden')
        for name in names:
            parsed = PurePosixPath(name)
            if parsed.is_absolute() or '..' in parsed.parts or '\\' in name or '\0' in name:
                raise ValueError('Unsafe APK entry')
        if archive.read('assets/SOURCE_COMMIT').decode('ascii').strip() != commit:
            raise ValueError('APK provenance differs from the tested commit')
        # v2/v3 signatures live outside ZIP entries. Every ZIP payload, including
        # META-INF notices and manifests, must remain byte-for-byte identical.
        inventory = {}
        for item in entries:
            with archive.open(item) as stream:
                inventory[item.filename] = hashlib.file_digest(stream, 'sha256').hexdigest()
        return inventory


def verify_payload(before, after, commit):
    if payload_inventory(before, commit) != payload_inventory(after, commit):
        raise ValueError('Signing changed the tested APK payload')


def verify_certificate(output, expected):
    certificates = re.findall(r'^Signer #[0-9]+ certificate SHA-256 digest: ([0-9a-fA-F]{64})\s*$', output, re.MULTILINE)
    if len(certificates) != 1 or not hmac.compare_digest(certificates[0].lower(), expected):
        raise ValueError('APK certificate does not match the pinned single signer')
    if 'Verified using v2 scheme (APK Signature Scheme v2): true' not in output:
        raise ValueError('A verified APK v2 signature is required')


def run(args, *, env=None, data=None):
    result = subprocess.run([str(arg) for arg in args], env=env, input=data, capture_output=True, check=False)
    if result.returncode:
        # Never print a subprocess environment or key-tool diagnostic containing secrets.
        raise RuntimeError(Path(str(args[0])).name + ' failed; no signing secret was printed')
    return result.stdout


def sdk_tools():
    sdk = Path(os.environ.get('ANDROID_HOME', str(Path.home() / 'Library/Android/sdk')))
    root = sdk / 'build-tools/35.0.0'
    for name in ['apksigner', 'zipalign']:
        if not (root / name).is_file(): raise ValueError('Android build-tools 35.0.0 are required')
    return root


def read_secret(value):
    if len(value.encode()) > 45000: raise ValueError('Signing secret exceeds the bounded size')
    secret = json.loads(value)
    if set(secret) != {'keystore', 'password'} or not isinstance(secret['password'], str) or len(secret['password']) < 24:
        raise ValueError('Invalid signing secret')
    key = base64.b64decode(secret['keystore'], validate=True)
    if not key or len(key) > 32768: raise ValueError('Invalid signing keystore size')
    return secret, key


def sign_apk(source, destination, commit, *, config_path=CONFIG, secret_value=None):
    config = validate_config(json.loads(config_path.read_text()))
    secret, key = read_secret(secret_value if secret_value is not None else os.environ[SECRET])
    inventory = payload_inventory(source, commit)
    tools = sdk_tools()
    run([tools / 'zipalign', '-c', '4', source])
    environment = dict(os.environ)
    for name in [SECRET, 'GH_TOKEN', 'GITHUB_TOKEN']: environment.pop(name, None)
    environment['ZENBEEL_SIGNING_PASSWORD'] = secret['password']
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='zenbeel-apk-signing-', dir=destination.parent) as temporary:
        directory = Path(temporary); directory.chmod(0o700)
        keystore = directory / 'preview.p12'; keystore.write_bytes(key); keystore.chmod(0o600)
        signed = directory / 'signed.apk'
        run([tools / 'apksigner', 'sign', '--ks', keystore, '--ks-key-alias', config['key_alias'],
             '--ks-pass', 'env:ZENBEEL_SIGNING_PASSWORD', '--key-pass', 'env:ZENBEEL_SIGNING_PASSWORD',
             '--min-sdk-version', '26', '--v1-signing-enabled', 'false', '--v2-signing-enabled', 'true',
             '--v3-signing-enabled', 'true', '--v4-signing-enabled', 'false', '--out', signed, source], env=environment)
        output = run([tools / 'apksigner', 'verify', '--verbose', '--print-certs', signed], env=environment).decode()
        verify_certificate(output, config['certificate_sha256'])
        if payload_inventory(signed, commit) != inventory: raise ValueError('Signing changed the tested APK payload')
        run([tools / 'zipalign', '-c', '4', signed])
        os.replace(signed, destination)
    with destination.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return {'source_commit': commit, 'certificate_sha256': config['certificate_sha256'], 'payload_entries': len(inventory),
            'apk_sha256': digest}


def personal_environment():
    environment = dict(os.environ)
    environment.pop('GH_TOKEN', None); environment.pop('GITHUB_TOKEN', None)
    token = run(['gh', 'auth', 'token', '--hostname', 'github.com', '--user', 'gro-jp'], env=environment).decode().strip()
    environment['GH_TOKEN'] = token
    if run(['gh', 'api', 'user', '--jq', '.login'], env=environment).decode().strip() != 'gro-jp':
        raise ValueError('Personal GitHub identity mismatch')
    return environment


def bootstrap(state, *, upload=False, config_path=CONFIG):
    state = state.resolve()
    if state.is_relative_to(ROOT) and not state.is_relative_to(ROOT / '.zenbeel'):
        raise ValueError('Private signing material must live outside tracked source')
    state.mkdir(parents=True, exist_ok=True, mode=0o700); state.chmod(0o700)
    backup = state / 'android-preview-key.json'
    if backup.is_symlink(): raise ValueError('Refusing a symlink signing backup')
    keytool = Path(os.environ.get('JAVA_HOME', '/usr/local/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home')) / 'bin/keytool'
    if not keytool.is_file():
        found = shutil.which('keytool')
        if found is None: raise ValueError('JDK keytool is required')
        keytool = Path(found)
    if backup.exists():
        if backup.stat().st_mode & 0o077: raise ValueError('Signing backup permissions must be 0600')
        value = backup.read_text(); secret, key = read_secret(value)
    else:
        if config_path.exists(): raise ValueError('Restore the existing private key backup; refusing to replace a pinned signer')
        if upload:
            environment = personal_environment()
            listed = json.loads(run(['gh', 'secret', 'list', '--repo', 'gro-jp/zenbeel', '--json', 'name'], env=environment))
            if any(item['name'] == SECRET for item in listed): raise ValueError('Restore the existing key backup; refusing to replace the repository secret')
        password = secrets.token_urlsafe(36)
        environment = dict(os.environ, ZENBEEL_SIGNING_PASSWORD=password)
        with tempfile.TemporaryDirectory(prefix='generate-', dir=state) as temporary:
            keystore = Path(temporary) / 'preview.p12'
            run([keytool, '-genkeypair', '-keystore', keystore, '-storetype', 'PKCS12', '-alias', 'zenbeel-preview',
                 '-keyalg', 'RSA', '-keysize', '3072', '-sigalg', 'SHA256withRSA', '-validity', '10000',
                 '-dname', 'CN=Zenbeel Preview,OU=gro-jp,O=Zenbeel', '-storepass:env', 'ZENBEEL_SIGNING_PASSWORD',
                 '-keypass:env', 'ZENBEEL_SIGNING_PASSWORD', '-noprompt'], env=environment)
            key = keystore.read_bytes()
        secret = {'keystore': base64.b64encode(key).decode(), 'password': password}
        value = json.dumps(secret)
        descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w') as target:
            target.write(value); target.flush(); os.fsync(target.fileno())
    environment = dict(os.environ, ZENBEEL_SIGNING_PASSWORD=secret['password'])
    with tempfile.TemporaryDirectory(prefix='certificate-', dir=state) as temporary:
        keystore = Path(temporary) / 'preview.p12'; keystore.write_bytes(key); keystore.chmod(0o600)
        certificate = run([keytool, '-exportcert', '-keystore', keystore, '-alias', 'zenbeel-preview',
                           '-storepass:env', 'ZENBEEL_SIGNING_PASSWORD'], env=environment)
    config = {'format': 1, 'repository': 'gro-jp/zenbeel', 'key_alias': 'zenbeel-preview',
              'certificate_sha256': hashlib.sha256(certificate).hexdigest()}
    if config_path.exists():
        if validate_config(json.loads(config_path.read_text())) != config: raise ValueError('Local key differs from the pinned signer')
    else:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(json.dumps(config, indent=2) + '\n')
    if upload:
        environment = personal_environment()
        listed = json.loads(run(['gh', 'secret', 'list', '--repo', 'gro-jp/zenbeel', '--json', 'name'], env=environment))
        if not any(item['name'] == SECRET for item in listed):
            run(['gh', 'secret', 'set', SECRET, '--repo', 'gro-jp/zenbeel'], env=environment, data=value.encode())
    return {'certificate_sha256': config['certificate_sha256'], 'private_backup': str(backup), 'github_configured': upload}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    setup = commands.add_parser('bootstrap')
    setup.add_argument('--state', type=Path, required=True)
    setup.add_argument('--github', action='store_true')
    sign = commands.add_parser('sign')
    sign.add_argument('--source', type=Path, required=True)
    sign.add_argument('--output', type=Path, required=True)
    sign.add_argument('--commit', required=True)
    sign.add_argument('--secret-file', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == 'bootstrap': print(json.dumps(bootstrap(args.state, upload=args.github)))
    else:
        value = args.secret_file.read_text() if args.secret_file else None
        print(json.dumps(sign_apk(args.source, args.output, args.commit, secret_value=value)))


if __name__ == '__main__': main()
