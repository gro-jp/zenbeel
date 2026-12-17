#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Run the shared queue-upgrade scenario against verified published artifacts."""
import argparse
import json
from pathlib import Path
import unittest

from library import NativeLibraryTests, PLATFORM, require_passing_unittest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--metadata', type=Path, required=True)
    args = parser.parse_args()

    class PublishedUpgradeTests(NativeLibraryTests):
        current_preview = {PLATFORM: args.candidate}
        candidate = json.loads(args.metadata.read_text())
        queue_upgrade_baseline = args.baseline

        @classmethod
        def setUpClass(cls): cls.start_session()

    suite = unittest.TestSuite([PublishedUpgradeTests('test_v009_queue_survives_upgrade_and_a_new_driver_session')])
    require_passing_unittest(unittest.TextTestRunner(verbosity=2).run(suite))


if __name__ == '__main__': main()
