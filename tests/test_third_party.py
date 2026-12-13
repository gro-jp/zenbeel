# SPDX-License-Identifier: MIT OR Apache-2.0
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
class ThirdPartyTests(unittest.TestCase):
    def test_omitted_upstream_notices_are_vendored_and_verifiable(self):
        sources = json.loads((ROOT / 'third_party/licenses/sources.json').read_text())
        expected = {'crc-catalog@2.5.0', 'maud@0.27.0', 'maud_macros@0.27.0', 'opentelemetry@0.31.0', 'opentelemetry-appender-tracing@0.31.1', 'opentelemetry-http@0.31.0', 'opentelemetry-otlp@0.31.1', 'opentelemetry-proto@0.31.0', 'opentelemetry_sdk@0.31.0', 'tonic-prost@0.14.10'}
        self.assertEqual(set(sources), expected)
        for entry in sources.values():
            self.assertIn(entry['selected_license'], ['MIT', 'Apache-2.0'])
            self.assertTrue(entry['files'])
            for source in entry['files']:
                data = (ROOT / 'third_party/licenses' / source['file']).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), source['sha256'])
                self.assertGreater(len(data), 900)
                self.assertIn(entry['commit'], source['url'])

if __name__ == '__main__': unittest.main()
