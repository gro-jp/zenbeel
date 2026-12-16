# SPDX-License-Identifier: MIT OR Apache-2.0
"""The acceptance fault must lose a real successful response, not fake a save."""
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import unittest
import urllib.error
import urllib.request

spec = importlib.util.spec_from_file_location('upload_faults', Path(__file__).resolve().parent / 'e2e/support/upload_faults.py')
faults = importlib.util.module_from_spec(spec)
spec.loader.exec_module(faults)


class UploadFaultTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        calls = self.calls
        self.get_status = [200]
        get_status = self.get_status
        class Backend(BaseHTTPRequestHandler):
            def do_POST(self):
                calls.append((self.path, dict(self.headers), self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers()
                self.wfile.write(b'{"id":"saved-on-server"}')
            def do_GET(self):
                self.send_response(get_status[0]); self.end_headers(); self.wfile.write(b'{"items":[]}')
            def log_message(self, *_): pass
        self.backend = ThreadingHTTPServer(('127.0.0.1', 0), Backend)
        self.worker = threading.Thread(target=self.backend.serve_forever, daemon=True)
        self.worker.start()
        self.address = f'http://127.0.0.1:{self.backend.server_port}'

    def tearDown(self):
        self.backend.shutdown(); self.backend.server_close(); self.worker.join(timeout=5)

    def upload(self, proxy):
        request = urllib.request.Request(proxy.address + '/api/v1/files', data=b'original bytes', headers={
            'Idempotency-Key': 'same-request', 'x-zenbeel-csrf': 'token', 'traceparent': 'trace',
            'baggage': 'rum.sessionId=session', 'Origin': 'http://localhost:9999',
        })
        return urllib.request.urlopen(request, timeout=5)

    def test_success_is_committed_upstream_before_one_response_is_lost(self):
        with faults.UploadFaultServer(self.address) as proxy:
            with self.assertRaises(urllib.error.HTTPError) as failure: self.upload(proxy)
            self.assertEqual(failure.exception.code, 504)
            failure.exception.close()
            self.assertEqual(len(self.calls), 1)
            with self.upload(proxy) as response: self.assertEqual(json.load(response)['id'], 'saved-on-server')
            self.assertEqual(len(proxy.uploads), 2)
            self.assertEqual([attempt['key'] for attempt in proxy.uploads], ['same-request', 'same-request'])
            self.assertEqual([attempt['receipt']['id'] for attempt in proxy.uploads], ['saved-on-server', 'saved-on-server'])
            self.assertEqual([call[2] for call in self.calls], [b'original bytes', b'original bytes'])
            for _, headers, _ in self.calls:
                lowered = {key.lower(): value for key, value in headers.items()}
                self.assertEqual(lowered['origin'], 'http://localhost:9999')
                self.assertEqual(lowered['x-zenbeel-csrf'], 'token')
                self.assertEqual(lowered['traceparent'], 'trace')
                self.assertEqual(lowered['baggage'], 'rum.sessionId=session')

    def test_only_the_refresh_after_a_confirmed_save_fails(self):
        with faults.UploadFaultServer(self.address, fault='refresh') as proxy:
            with urllib.request.urlopen(proxy.address + '/api/v1/items', timeout=5) as response: self.assertEqual(response.status, 200)
            with self.upload(proxy) as response: self.assertEqual(response.status, 200)
            with self.assertRaises(urllib.error.HTTPError) as failure: urllib.request.urlopen(proxy.address + '/api/v1/items', timeout=5)
            self.assertEqual(failure.exception.code, 503)
            failure.exception.close()
            with urllib.request.urlopen(proxy.address + '/api/v1/items', timeout=5) as response: self.assertEqual(response.status, 200)
            self.assertEqual(len(self.calls), 1)

    def test_fault_snapshot_retains_timing_without_headers_or_original_bytes(self):
        with faults.UploadFaultServer(self.address) as proxy:
            with self.assertRaises(urllib.error.HTTPError) as failure: self.upload(proxy)
            failure.exception.read(); failure.exception.close()
            with self.upload(proxy) as response: response.read()
        evidence = proxy.snapshot()
        self.assertTrue(evidence['injected'])
        events = evidence['events']
        self.assertEqual([e['status'] for e in events if e['phase'] == 'upstream_complete'], [200, 200])
        self.assertEqual(sorted(e['status'] for e in events if e['phase'] == 'response_sent'), [200, 504])
        self.assertEqual([e['seconds'] for e in events], sorted(e['seconds'] for e in events))
        self.assertTrue(all(e['seconds'] >= 0 and e['method'] == 'POST' and e['path'] == '/api/v1/files' for e in events))
        self.assertNotIn('token', json.dumps(evidence))
        self.assertNotIn('original bytes', json.dumps(evidence))
        evidence['uploads'][0]['receipt']['id'] = 'changed snapshot'
        evidence['events'].clear()
        self.assertEqual(proxy.snapshot()['uploads'][0]['receipt']['id'], 'saved-on-server')
        self.assertTrue(proxy.snapshot()['events'])

    def test_successful_response_can_wait_for_a_device_storage_failure(self):
        with faults.UploadFaultServer(self.address, fault='response_pause') as proxy:
            def send():
                with self.upload(proxy) as response: return response.status, json.load(response)
            with ThreadPoolExecutor(max_workers=1) as pool:
                response = pool.submit(send)
                try:
                    self.assertTrue(proxy.committed.wait(2), 'Only a confirmed upstream receipt releases this barrier')
                    self.assertEqual(len(self.calls), 1)
                    self.assertFalse(response.done(), 'The app must still be waiting while storage becomes unwritable')
                    self.assertEqual(proxy.uploads[0]['receipt']['id'], 'saved-on-server')
                finally: proxy.release_response.set()
                self.assertEqual(response.result(timeout=5), (200, {'id': 'saved-on-server'}))
            self.assertTrue(proxy.injected)
            self.assertEqual(len(proxy.uploads), 1)

    def test_connection_requires_a_successful_library_read_through_the_proxy(self):
        with faults.UploadFaultServer(self.address) as proxy:
            self.assertFalse(proxy.library_connected.is_set())
            with urllib.request.urlopen(proxy.address + '/api/v1/session', timeout=5): pass
            self.assertFalse(proxy.library_connected.is_set(), 'A session request is not a loaded library')
            self.get_status[0] = 503
            with self.assertRaises(urllib.error.HTTPError) as failure:
                urllib.request.urlopen(proxy.address + '/api/v1/items', timeout=5)
            failure.exception.close()
            self.assertFalse(proxy.library_connected.is_set(), 'A failed read cannot confirm the workspace')
            self.get_status[0] = 200
            with urllib.request.urlopen(proxy.address + '/api/v1/items?q=connected', timeout=5): pass
            self.assertTrue(proxy.library_connected.is_set())
            self.assertEqual(proxy.uploads, [], 'Connection setup must not send a file')
            self.assertFalse(proxy.injected, 'Connection setup must leave the upload fault armed')

    def test_test_proxy_rejects_nonlocal_targets(self):
        for address in ['https://example.org', 'http://192.168.1.1', 'http://localhost:7143/path', 'http://user:secret@localhost:7143']:
            with self.assertRaises(ValueError): faults.UploadFaultServer(address)


if __name__ == '__main__': unittest.main()
