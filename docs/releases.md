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

## Current automation

The `Release readiness` workflow can be run manually against `main` with a
candidate tag. It checks the counter and repository foundation. It has read-only
permissions and does not build binaries, deploy services, create tags, or publish
releases. CI runs automatically on PRs and after merges.

There is no released application yet. Changes remain under `Unreleased` in
[CHANGELOG.md](../CHANGELOG.md), and no tag is reserved by this bootstrap.

## Future publication requirements

When application implementation is ready, publication must:

1. Start from a reviewed PR merged into protected `main` with every required
   unit, integration, and end-to-end test passing.
2. Use the next counter consistently across workspace/native package metadata,
   the changelog, release notes, and the annotated Git tag.
3. Publish only the exact commit whose CI and artifact checks passed.
4. Package complete license texts, dependency notices, and checksums with the artifacts.
5. Serialize publication to prevent two runs consuming the same counter.
6. Retry idempotently and never move or overwrite a published tag or artifact.

Any version or changelog update must itself go through a PR. Release automation
must not bypass branch protection or push version commits directly to `main`.
Build, signing, package distribution, and deployment jobs will be implemented
when their real targets and test environments exist.
