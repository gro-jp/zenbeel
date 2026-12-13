# SPDX-License-Identifier: MIT OR Apache-2.0
"""Check the release counter's boundaries and rejection rules."""

import unittest

from scripts.release_version import next_version, parse_version


class ReleaseVersionTests(unittest.TestCase):
    def test_first_release(self):
        self.assertEqual(next_version([]), "v0.0.1")

    def test_patch_increments(self):
        self.assertEqual(next_version(["v0.0.1"]), "v0.0.2")
        self.assertEqual(next_version(["v0.0.98"]), "v0.0.99")

    def test_minor_rollover(self):
        self.assertEqual(next_version(["v0.0.99"]), "v0.1.0")
        self.assertEqual(next_version(["v0.98.99"]), "v0.99.0")

    def test_major_rollover(self):
        self.assertEqual(next_version(["v0.99.99"]), "v1.0.0")
        self.assertEqual(next_version(["v98.99.99"]), "v99.0.0")

    def test_sorts_numerically_and_ignores_unrelated_tags(self):
        tags = ["snapshot", "v0.0.9", "v0.0.10", "docs-preview", "v0.0.2"]
        self.assertEqual(next_version(tags), "v0.0.11")

    def test_accepts_limits(self):
        self.assertEqual(parse_version("v0.0.0"), (0, 0, 0))
        self.assertEqual(parse_version("v0.0.1"), (0, 0, 1))
        self.assertEqual(parse_version("v0.1.0"), (0, 1, 0))
        self.assertEqual(parse_version("v99.99.99"), (99, 99, 99))

    def test_rejects_invalid_versions(self):
        for tag in (
            "v100.0.1", "v0.100.1", "v0.0.100",
            "v00.0.1", "v0.00.1", "v0.0.01", "v-1.0.1", "0.0.1",
            "v0.0.1-rc.1", "v0.0.1+build", "v0.0.1\n", " v0.0.1",
            "v０.0.1", "v0.1", "",
        ):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                parse_version(tag)

    def test_invalid_release_tags_are_not_silently_skipped(self):
        for tag in ("v0.0.01", "v0.0.100", "v0.0.1-rc.1"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                next_version(["v0.0.1", tag])

    def test_sequence_exhaustion(self):
        with self.assertRaisesRegex(ValueError, "exhausted"):
            next_version(["v99.99.99"])


if __name__ == "__main__":
    unittest.main()
