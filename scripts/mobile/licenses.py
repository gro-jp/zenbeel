#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Fail closed on Android runtime licenses; retain all supplied license/NOTICE files."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[2]

def license_from_pom(data):
    document = ET.fromstring(data)
    for element in document.iter(): element.tag = element.tag.rsplit('}', 1)[-1]
    entries = [(node.findtext('name', ''), node.findtext('url', '')) for node in document.findall('./licenses/license')]
    if not entries: raise ValueError('Runtime dependency has no declared license')
    for name, url in entries:
        if re.search(r'\b(a?gpl|lgpl|sspl|busl|bsl|proprietary)\b', name.lower()): raise ValueError('Restricted runtime dependency license: ' + name)
    for name, url in entries:
        normalized = re.sub(r'[^a-z0-9]', '', name.lower())
        if 'apache' in normalized and ('20' in normalized or 'apache.org/licenses/LICENSE-2.0' in url): return 'Apache-2.0'
        if normalized in {'mit', 'mitlicense', 'themitlicense'}: return 'MIT'
        if normalized in {'bsd2clause', 'bsd2clauselicense', 'bsd2clausesimplifiedlicense'}: return 'BSD-2-Clause'
        if normalized in {'bsd3clause', 'bsd3clauselicense', 'bsd3clauseneworrevisedlicense'}: return 'BSD-3-Clause'
        if normalized in {'isc', 'isclicense'}: return 'ISC'
    raise ValueError('Unreviewed runtime dependency license: ' + repr(entries))

def resolve_license(data, fetch, visited=()):
    document = ET.fromstring(data)
    for element in document.iter(): element.tag = element.tag.rsplit('}', 1)[-1]
    if document.findall('./licenses/license'): return license_from_pom(data)
    parent = document.find('parent')
    if parent is None: return license_from_pom(data)
    coordinate = ':'.join(parent.findtext(field, '') for field in ['groupId', 'artifactId', 'version'])
    if coordinate in visited or len(visited) >= 10: raise ValueError('Cyclic or excessive POM license inheritance')
    return resolve_license(fetch(coordinate), fetch, (*visited, coordinate))

def fetch_pom(coordinate):
    group, name, version = coordinate.split(':')
    if not all(re.fullmatch(r'[A-Za-z0-9_.-]+', part) for part in [group, name, version]):
        raise ValueError('Invalid Maven coordinate: ' + coordinate)
    gradle_home = Path(os.environ.get('GRADLE_USER_HOME', str(Path.home() / '.gradle')))
    cached = list((gradle_home / 'caches/modules-2/files-2.1' / group / name / version).glob(f'*/{name}-{version}.pom'))
    if cached: return cached[0].read_bytes()
    repository = 'https://dl.google.com/dl/android/maven2/' if group.startswith(('androidx.', 'com.android.')) else 'https://maven-central.storage-download.googleapis.com/maven2/'
    url = repository + group.replace('.', '/') + f'/{name}/{version}/{name}-{version}.pom'
    context = ssl.create_default_context(cafile='/etc/ssl/cert.pem') if Path('/etc/ssl/cert.pem').exists() else ssl.create_default_context()
    with urllib.request.urlopen(url, context=context, timeout=30) as response: return response.read()

def notices(archive):
    found = {}
    with zipfile.ZipFile(archive) as package:
        for name in package.namelist():
            leaf = Path(name).name.upper()
            if not name.endswith('/') and leaf.startswith(('LICENSE', 'NOTICE', 'COPYRIGHT')):
                found[name] = package.read(name)
        if 'classes.jar' in package.namelist():
            found.update({'classes.jar/' + name: data for name, data in notices(io.BytesIO(package.read('classes.jar'))).items()})
    return found

def inventory():
    entries = json.loads((ROOT / 'apps/android/app/build/reports/runtime-dependencies.json').read_text())
    if not entries: raise ValueError('No Android runtime dependencies were resolved')
    records, assets = [], {}
    for entry in sorted(entries, key=lambda item: item['coordinate']):
        archive = Path(entry['file'])
        try: license_id = resolve_license(fetch_pom(entry['coordinate']), fetch_pom)
        except ValueError as error: raise ValueError(entry['coordinate'] + ': ' + str(error)) from error
        supplied = notices(archive)
        if not supplied:
            if license_id != 'Apache-2.0': raise ValueError('Missing upstream license notice: ' + entry['coordinate'])
            supplied = {'LICENSE-APACHE': (ROOT / 'LICENSE-APACHE').read_bytes()}
        directory = entry['coordinate'].replace(':', '--')
        files = []
        for index, (name_in_archive, data) in enumerate(sorted(supplied.items())):
            relative = directory + '/' + str(index) + '-' + Path(name_in_archive).name
            assets[relative] = data
            files.append({'file': relative, 'sha256': hashlib.sha256(data).hexdigest()})
        records.append({'coordinate': entry['coordinate'], 'license': license_id, 'notices': files})
    return records, assets

def verify_apk_notices(package, resources):
    expected = (resources / 'inventory.json').read_bytes()
    try:
        if package.read('assets/third-party/inventory.json') != expected:
            raise ValueError('The APK dependency inventory differs from the reviewed source')
        for record in json.loads(expected):
            for notice in record['notices']:
                content = package.read('assets/third-party/' + notice['file'])
                if hashlib.sha256(content).hexdigest() != notice['sha256']:
                    raise ValueError('The APK contains an altered dependency notice: ' + notice['file'])
    except KeyError as error:
        raise ValueError('The APK is missing a required dependency notice') from error

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    records, assets = inventory()
    directory = ROOT / 'apps/android/app/src/main/assets/third-party'
    manifest = directory / 'inventory.json'
    expected = json.dumps(records, indent=2) + '\n'
    if args.check:
        if not manifest.exists() or manifest.read_text() != expected: raise SystemExit('Android license inventory is stale; run scripts/mobile/licenses.py')
        for path, content in assets.items():
            if not (directory / path).exists() or (directory / path).read_bytes() != content: raise SystemExit('Missing or altered Android dependency notice: ' + path)
    else:
        if directory.exists(): shutil.rmtree(directory)
        directory.mkdir(parents=True)
        manifest.write_text(expected)
        for path, content in assets.items():
            target = directory / path; target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(content)
    print(f'Android license gate passed: {len(records)} runtime dependencies with preserved notices.')

if __name__ == '__main__': main()
