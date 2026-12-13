#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
set -euo pipefail

toolchain=$(python3 -c 'import tomllib; print(tomllib.load(open("mise.toml", "rb"))["tools"]["rust"]["version"])')
rustup toolchain install "$toolchain" --profile minimal --component rustfmt --component clippy
rustup override set "$toolchain"
