# Security policy

## Project status

The supported release line is v0.0.1. It is an early, single-workspace application without authentication. Access must remain on localhost, an SSH tunnel, or private Kubernetes port forwarding until external Keycloak support is implemented.

Original file bytes are envelope-encrypted; filenames and metadata are stored in PostgreSQL. The master key is a private local file, so a host administrator or a compromised app process can decrypt the library. Back up the database, encrypted objects and master key together. v0.0.1 does not implement sharing, other privacy rings, metadata stripping or expiry policies because it exposes no sharing/export feature.

| Version | Security fixes |
| --- | --- |
| v0.0.1 | Supported |
| Unreleased development commits | Best effort |

## Report a vulnerability privately

Use [GitHub private vulnerability reporting](https://github.com/gro-jp/zenbeel/security/advisories/new).
Please do not disclose unpatched vulnerabilities or secrets in public issues,
discussions, or pull requests.

Include the affected commit/version, a concise description, impact, and steps
to reproduce using synthetic data. Useful context includes privacy rings,
share expiry behavior, encryption, access-control boundaries, and the affected
client. Remove credentials and personal information from logs and attachments.

The maintainer will investigate and coordinate disclosure with you. This is a
volunteer project with no guaranteed response SLA or paid bounty program.
If the private reporting form is unavailable, request a private contact channel
from [@gro-jp](https://github.com/gro-jp) without disclosing vulnerability details.

## Development practices

- Follow the RLS, encryption, share-expiry, and telemetry rules in [AGENTS.md](AGENTS.md).
- Use local-only development credentials and synthetic fixtures.
- Never attach real personal files, tokens, signing keys, or raw sensitive telemetry.
- Changes to security boundaries require negative and boundary tests.
