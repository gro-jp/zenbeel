# SPDX-License-Identifier: MIT OR Apache-2.0
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

spec = importlib.util.spec_from_file_location('trace_links', Path(__file__).resolve().parents[1] / 'scripts/mobile/trace_links.py')
links = importlib.util.module_from_spec(spec)
spec.loader.exec_module(links)

class MobileTraceLinkTests(unittest.TestCase):
    def fixture(self, route='/files/{id}/preview', session='one-session'):
        trace, parent = bytes.fromhex('11' * 16), bytes.fromhex('22' * 8)
        span = SimpleNamespace(trace_id=trace, parent_span_id=parent, attributes=[
            SimpleNamespace(key=key, value=SimpleNamespace(string_value=value))
            for key, value in [('http.route', route), ('rum.sessionId', session)]])
        client = {'attributes': [{'key': key, 'value': {'stringValue': value}}
                                for key, value in [('http.route', route), ('rum.sessionId', session)]]}
        return span, {(trace.hex(), parent.hex()): client}

    def test_preview_needs_matching_client_parent_route_and_session(self):
        span, clients = self.fixture()
        self.assertEqual(links.correlated_routes([span], clients), {'/files/{id}/preview'})
        self.assertEqual(links.correlated_routes([span], {}), set())
        span.parent_span_id = bytes.fromhex('33' * 8)
        self.assertEqual(links.correlated_routes([span], clients), set())

    def test_missing_or_different_session_does_not_count(self):
        for value in ['', 'another-session']:
            span, clients = self.fixture()
            span.attributes[1].value.string_value = value
            self.assertEqual(links.correlated_routes([span], clients), set())

    def test_another_operation_cannot_supply_preview_evidence(self):
        span, clients = self.fixture('/api/v1/items')
        self.assertEqual(links.correlated_routes([span], clients), {'/api/v1/items'})
        span.attributes[0].value.string_value = '/files/{id}/preview'
        self.assertEqual(links.correlated_routes([span], clients), set())

if __name__ == '__main__': unittest.main()
