#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Package tested mobile previews; physical iOS distribution needs Apple signing."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from ios_licenses import verify_bundle
from licenses import verify_apk_notices

root = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('platform', choices=['ios', 'android'])
args = parser.parse_args()
version = 'v' + (root / 'VERSION').read_text().strip()
commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
output = root / 'artifacts/mobile-release'; output.mkdir(parents=True, exist_ok=True)
if args.platform == 'android':
    source = root / 'apps/android/app/build/outputs/apk/debug/app-debug.apk'
    with zipfile.ZipFile(source) as apk:
        if apk.read('assets/SOURCE_COMMIT').decode().strip() != commit: raise SystemExit('APK provenance does not match the tested source')
        verify_apk_notices(apk, root / 'apps/android/app/src/main/assets/third-party')
    shutil.copy2(source, output / f'zenbeel-{version}-android-debug.apk')
else:
    source = root / 'artifacts/ios/Build/Products/Debug-iphonesimulator/Zenbeel.app'
    if not (source / 'Zenbeel').is_file(): raise SystemExit('Built simulator app is missing')
    verify_bundle(source, root / 'apps/ios/Zenbeel/ThirdParty')
    for binary in [source / 'Zenbeel', *source.glob('*.dylib')]:
        architectures = set(subprocess.check_output(['xcrun', 'lipo', '-archs', str(binary)], text=True).split())
        if architectures != {'arm64', 'x86_64'}: raise SystemExit('Simulator preview must support both Intel and Apple Silicon: ' + binary.name)
    with tempfile.TemporaryDirectory() as work:
        bundle = Path(work) / f'zenbeel-{version}-ios-simulator'; bundle.mkdir()
        shutil.copytree(source, bundle / 'Zenbeel.app', symlinks=True)
        for name in ['LICENSE', 'LICENSE-MIT', 'LICENSE-APACHE']:
            shutil.copy2(root / name, bundle / name)
        shutil.copy2(root / 'docs/mobile.md', bundle / 'README.md')
        (bundle / 'SOURCE_COMMIT').write_text(commit + '\n')
        with tarfile.open(output / (bundle.name + '.tar.gz'), 'w:gz') as archive: archive.add(bundle, arcname=bundle.name)
print(f'Packaged {args.platform} preview from {commit}.')
