#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Detect implemented components; absent applications have no runnable tests yet."""

from pathlib import PurePosixPath
import subprocess

paths = subprocess.check_output(
    ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"]
).decode().split("\0")


def source_under(prefix: str, suffixes: set[str], names: set[str]) -> bool:
    return any(
        name.startswith(prefix)
        and (PurePosixPath(name).suffix in suffixes or PurePosixPath(name).name in names)
        for name in paths
    )


components = {
    "rust": "Cargo.toml" in paths or source_under("crates/", {".rs"}, {"Cargo.toml"}),
    "harm": any(source_under(prefix, {".rs", ".js", ".css"}, {"Cargo.toml"}) for prefix in ("crates/zenbeel-web-ui/", "crates/zenbeel-server/")),
    "android": source_under("apps/android/", {".kt", ".kts"}, {"gradlew", "AndroidManifest.xml", "build.gradle"}),
    "ios": source_under("apps/ios/", {".swift", ".pbxproj"}, {"project.yml"}),
}
for component, active in components.items():
    print(f"{component}={str(active).lower()}")
