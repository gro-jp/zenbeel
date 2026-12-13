#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Compute the next base-100 release counter without changing Git or files."""

import argparse
import re
import subprocess


def parse_version(tag: str) -> tuple[int, int, int]:
    """Accept canonical vA.B.C counters with each component in 0..99."""
    component = r"(0|[1-9][0-9]?)"
    match = re.fullmatch(rf"v{component}\.{component}\.{component}", tag)
    if not match:
        raise ValueError(f"Invalid release counter: {tag!r}")
    return tuple(map(int, match.groups()))


def next_version(tags: list[str]) -> str:
    counters = [0]
    for tag in tags:
        if not re.match(r"v[0-9]", tag):
            continue
        major, minor, patch = parse_version(tag)
        counters.append(major * 10000 + minor * 100 + patch)
    value = max(counters) + 1
    if value > 999999:
        raise ValueError("Release sequence exhausted at v99.99.99")
    return f"v{value // 10000}.{value // 100 % 100}.{value % 100}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", metavar="TAG", help="require TAG to be the next release")
    args = parser.parse_args()
    try:
        tags = subprocess.check_output(["git", "tag", "--list"], text=True).splitlines()
        expected = next_version(tags)
        if args.check is not None:
            parse_version(args.check)
            if args.check != expected:
                raise ValueError(f"Expected {expected}; received {args.check}")
    except (ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
    print(expected)


if __name__ == "__main__":
    main()
