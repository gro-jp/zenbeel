# Security policy

## Project status

Zenbeel currently contains specifications, configuration, and repository
automation. No application release is available or supported for production.
The architecture's security requirements are design goals until implemented and
tested. A supported-version table will be added with the first release.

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
