#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Validate the repository foundation without installing application dependencies."""

import json
from pathlib import Path
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
LICENSE = "MIT OR Apache-2.0"
REQUIRED = (
    "README.md", "LICENSE", "LICENSE-MIT", "LICENSE-APACHE", "COPYRIGHT",
    "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md", "SUPPORT.md",
    "CHANGELOG.md", "AGENTS.md", "TRADEMARK.md", ".gitignore", ".gitattributes",
    ".editorconfig", "deny.toml", "docs/ci.md", "docs/releases.md",
    ".github/CODEOWNERS", ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/workflows/ci.yml", ".github/workflows/release-readiness.yml",
)


def main() -> int:
    errors = []
    for name in REQUIRED:
        path = ROOT / name
        if not path.is_file() or not path.stat().st_size:
            errors.append(f"Missing or empty required file: {name}")

    files = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
    ).decode().split("\0")
    manifests = {}
    for name in sorted(set(filter(None, files))):
        path = ROOT / name
        if not path.is_file():
            continue
        if path.name in {"package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml"} or "node_modules" in path.parts:
            errors.append(f"Node application/build files are forbidden: {name}")
        if path.name == ".DS_Store" or "__pycache__" in path.parts:
            errors.append(f"Generated local state must not be tracked: {name}")
        try:
            if path.suffix == ".json":
                json.loads(path.read_text())
            elif path.suffix == ".toml":
                data = tomllib.loads(path.read_text())
                if path.name == "Cargo.toml":
                    manifests[name] = data
        except (ValueError, UnicodeError) as error:
            errors.append(f"{name}: {error}")

    root_manifest = manifests.get("Cargo.toml", {})
    workspace_license = root_manifest.get("workspace", {}).get("package", {}).get("license")
    if manifests and not root_manifest:
        errors.append("Crates require the root Cargo.toml workspace manifest")
    if "workspace" in root_manifest and workspace_license != LICENSE:
        errors.append(f"workspace.package.license must be {LICENSE!r}")
    for name, manifest in manifests.items():
        if "package" not in manifest:
            continue
        declared = manifest["package"].get("license")
        effective = workspace_license if declared == {"workspace": True} else declared
        if effective != LICENSE:
            errors.append(f"{name}: package license must be {LICENSE!r}")
    if manifests and not (ROOT / "Cargo.lock").is_file():
        errors.append("Commit Cargo.lock with the application workspace")

    for name in ("LICENSE", "README.md", "CONTRIBUTING.md"):
        if (ROOT / name).is_file() and LICENSE not in (ROOT / name).read_text():
            errors.append(f"{name}: missing explicit dual-license expression")
    if (ROOT / "LICENSE-APACHE").is_file():
        apache = (ROOT / "LICENSE-APACHE").read_text()
        for section in ("1. Definitions.", "9. Accepting Warranty or Additional Liability.", "END OF TERMS AND CONDITIONS"):
            if section not in apache:
                errors.append("LICENSE-APACHE must contain the complete Apache 2.0 text")
                break
    if (ROOT / "LICENSE-MIT").is_file():
        mit = (ROOT / "LICENSE-MIT").read_text()
        if "Permission is hereby granted, free of charge" not in mit or "THE SOFTWARE IS PROVIDED" not in mit:
            errors.append("LICENSE-MIT must contain the complete MIT text")

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(f"Repository checks passed ({len(manifests)} Cargo manifests).")
    if not manifests:
        print("No Cargo workspace yet; cargo-deny and Rust tests activate with implementation.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
