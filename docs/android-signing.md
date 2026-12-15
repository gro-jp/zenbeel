<!-- SPDX-License-Identifier: MIT OR Apache-2.0 -->
# Android preview signing

Published previews from v0.0.8 use one repository-specific RSA certificate. Its
SHA-256 fingerprint is pinned in
[`deploy/mobile/android-signing.json`](../deploy/mobile/android-signing.json):

```text
613fa4ea9769d6e8daf945a7552ca625b8af94832a534cec19b1828441976ef3
```

Verify the release checksum and inspect the APK with Android build-tools 35.0.0:

```sh
apksigner verify --verbose --print-certs zenbeel-v0.0.8-android-debug.apk
adb -s SERIAL install -r zenbeel-v0.0.8-android-debug.apk
```

The verifier must report a valid v2 signature and the pinned single signer.
Subsequent previews signed with this key can replace the app while preserving
its data and Android Keystore keys. These packages remain development previews;
Play Store distribution and production signing are separate future work.

The v0.0.7 and earlier published APKs used disposable CI debug keys. A certificate
mismatch can prevent their first update. Finish pending uploads in the old app
before choosing to uninstall it. Uninstalling or clearing data removes local
copies and keys; an unsent file cannot be recovered from its ciphertext alone.
The release installer never uninstalls a mobile app automatically.

## Release workflow

PR and main CI build, test and package the APK with a disposable debug key. The
successful protected-main run triggers `Release`, which retrieves that exact
artifact and signs it using `ZENBEEL_ANDROID_PREVIEW_KEY`. This secret belongs
only to `gro-jp/zenbeel`; it is absent from PR jobs.

The signing script checks source provenance, APK alignment, the pinned
certificate and every ZIP entry before publication. Only APK v2/v3 signatures
outside the ZIP payload change. Code, assets, provenance and license notices
remain identical to the tested package. RSA signing is deterministic so retrying
a draft produces the same APK checksum. The publisher then checks all assets and
creates the release checksum file.

Appium's upgrade test downloads checksum-pinned v0.0.7 binaries. For Android it
signs the old payload with the current disposable test key, installs it, creates
a retained request, and updates in place. It checks unchanged ciphertext,
explicit recovery and the original server receipt. This tests data migration;
it does not claim compatibility between the old published signing certificate
and the new repository certificate. iOS runs the corresponding simulator upgrade.

## Key custody and recovery

Initial setup is automated and idempotent:

```sh
python3 scripts/mobile/signing.py bootstrap --state .zenbeel/signing --github
```

The command selects the `gro-jp` token only for child commands. It never changes
global Git configuration or the active GitHub account. The private backup is
`.zenbeel/signing/android-preview-key.json`, mode `0600`, inside a mode `0700`
ignored directory. It contains the PKCS12 key and password. Keep an additional
encrypted backup under maintainer control; never commit it or attach it to CI
artifacts. The public fingerprint is the only signing material tracked in Git.

To restore another maintainer machine, restore this exact private file with its
permissions and rerun the command. Bootstrap verifies the key against the public
pin and refuses to generate a replacement when a pin already exists. It creates
the repository secret only when absent. A lost key requires an explicit signing
migration; generating a different key does not preserve update compatibility.
