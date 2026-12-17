# Release policy

## Sequential version counter

Tags use `vA.B.C`, where each component is an integer from 0 through 99 without
leading zeroes. The first release is `v0.0.1`. The counter advances by one:

```text
v0.0.1 → v0.0.2 → … → v0.0.99 → v0.1.0 → v0.1.1
v0.99.99 → v1.0.0
```

This is a base-100 counter, matching the sequential style used by kfk and
sysgraf. It is not a semantic-version compatibility promise. `v0.0.0` is the
initial counter value, not a published release. The sequence ends at
`v99.99.99`; exhaustion requires an explicit policy change. Prerelease suffixes
and build metadata are not part of this tag format.

Fetch all tags before calculating the next version:

```sh
git fetch origin --tags
python3 scripts/release_version.py
python3 scripts/release_version.py --check v0.0.1
```

The helper uses the highest numeric release tag, ignores unrelated tags, and
rejects malformed numeric release tags. It only prints/checks the next counter;
it never changes files, creates a tag, or publishes a release.

## Publication

Update `VERSION`, the workspace and native application versions, `CHANGELOG.md` and `docs/releases/vA.B.C.md` in a PR. `CI` builds and verifies all target archives and container images on every PR and merge. A successful protected-main CI push triggers `Release`, which downloads artifacts from that run, signs the tested Android payload, and verifies upgrades with both mobile release artifacts. It validates source provenance and matching upgrade evidence before creating the annotated tag and draft release. Only a complete, verified draft is published.

The first release is v0.0.1. Subsequent counters are allocated with `scripts/release_version.py`; never skip or reuse a published counter. The pipeline serializes publication and tolerates retries without overwriting published tags or assets. Release artifacts include complete project/dependency licenses, SHA-256 checksums and the tested source SHA. Signing/notarization is not configured in v0.0.1.

`Release readiness` remains a read-only manual preview of the next counter. All source/version changes go through PRs; administrators and release automation have no direct-push bypass to main.

Starting with v0.0.2, the complete release set also requires the tested Android development APK and universal Intel/Apple Silicon iOS simulator bundle. APK provenance is embedded in `assets/SOURCE_COMMIT`; the iOS archive includes `SOURCE_COMMIT`. Mobile preview distribution and signing limits are described in [the mobile guide](mobile.md).

Starting with v0.0.8, Release signs the tested Android APK using the repository-scoped preview key. It verifies the pinned certificate, every ZIP entry and source provenance before checksumming. Signing is deterministic and does not rebuild the app. PR CI uses disposable debug signing and never receives this key. See [Android signing and upgrades](android-signing.md).

Starting with v0.0.10, signing produces a `release-candidate` workflow artifact.
Separate Android and iOS jobs run the [upgrade verifier](native-upgrades.md) on
these unchanged files using disposable native devices and real OS key stores.
Only the signing job receives the Android key. Both jobs must pass before
publication; the publisher also verifies each report against the candidate's
SHA-256, version and source commit. Missing, stale or incomplete evidence blocks
tag creation. Reports and diagnostics remain in `release-upgrade-android` and
`release-upgrade-ios` Actions artifacts for 30 days. Main CI's required license,
test, telemetry and deployment gates remain prerequisites for this workflow.
