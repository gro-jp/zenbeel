# SPDX-License-Identifier: MIT OR Apache-2.0
"""A cleanup failure must not prevent GitHub from retaining native evidence."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class NativeDiagnosticOrderingTests(unittest.TestCase):
    def test_release_upgrade_evidence_precedes_final_cleanup(self):
        job = (ROOT / '.github/workflows/release.yml').read_text().split('\n  native-upgrade:', 1)[1].split('\n  publish:', 1)[0]
        evidence = job.index('name: Retain native upgrade evidence and diagnostics')
        cleanup = job.index('name: Stop owned upgrade fixtures')
        self.assertLess(evidence, cleanup)
        self.assertIn('if: always()', job[evidence:cleanup])
        self.assertIn('scripts/mobile/cleanup.py', job[cleanup:])
        self.assertIn('name: upgrade-cleanup-', job[cleanup:])

    def test_each_native_lane_uploads_evidence_before_owned_cleanup(self):
        text = (ROOT / '.github/workflows/ci.yml').read_text()
        for platform, following in [('android', 'ios'), ('ios', 'playwright')]:
            with self.subTest(platform=platform):
                job = text.split(f'\n  {platform}:', 1)[1].split(f'\n  {following}:', 1)[0]
                evidence = job.index('name: native-test-results-' + platform)
                cleanup = job.index('name: Stop owned device and test services')
                self.assertLess(evidence, cleanup)
                step = job[:evidence].rsplit('      - ', 1)[1]
                self.assertIn('if: always()', step)
                self.assertIn('uses: actions/upload-artifact@', step)
                self.assertIn('scripts/mobile/cleanup.py', job[cleanup:])
                self.assertIn('name: native-cleanup-' + platform, job[cleanup:])


if __name__ == '__main__': unittest.main()
