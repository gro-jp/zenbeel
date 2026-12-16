# SPDX-License-Identifier: MIT OR Apache-2.0
"""Loopback acceptance proxy: lose one committed response or its following refresh."""
from copy import deepcopy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_): return None


class UploadFaultServer:
    def __init__(self, upstream, fault='response'):
        target = urllib.parse.urlsplit(upstream)
        if (target.scheme != 'http' or target.hostname not in {'127.0.0.1', 'localhost', '::1'}
                or target.username is not None or target.password is not None
                or target.path not in {'', '/'} or target.query or target.fragment
                or (target.port is not None and not 1 <= target.port <= 65535)):
            raise ValueError('Acceptance faults require an owned loopback workspace')
        if fault not in {'response', 'refresh', 'response_pause'}: raise ValueError('Unknown acceptance fault')
        self.upstream = upstream.rstrip('/')
        self.fault = fault
        self.uploads = []
        self.events = []
        self.started = time.monotonic()
        self.injected = False
        self.lock = threading.Lock()
        self.library_connected = threading.Event()
        self.committed = threading.Event()
        self.release_response = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def respond(self, status, body, content_type='application/json'):
                self.send_response(status)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Connection', 'close')
                self.end_headers(); self.wfile.write(body)
                self.close_connection = True
                owner.record(self.command, urllib.parse.urlsplit(self.path).path, 'response_sent', status)

            def forward(self):
                if not self.path.startswith('/') or self.path.startswith('//'):
                    self.respond(400, b'{}'); return
                path = urllib.parse.urlsplit(self.path).path
                owner.record(self.command, path, 'received')
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 <= size <= 26 * 1024 * 1024:
                    self.respond(413, b'{}'); return
                body = self.rfile.read(size)
                if len(body) != size: self.respond(400, b'{}'); return
                with owner.lock:
                    fail_refresh = (owner.fault == 'refresh' and not owner.injected
                                    and any(attempt['receipt'] for attempt in owner.uploads)
                                    and self.command == 'GET' and path == '/api/v1/items')
                    if fail_refresh: owner.injected = True
                if fail_refresh:
                    self.respond(503, b'{"error":"The library refresh is temporarily unavailable."}'); return
                # Preserve CSRF, Origin/fetch metadata and trace headers. Only
                # the upstream Host and transport framing belong to this proxy.
                headers = {key: value for key, value in self.headers.items()
                           if key.lower() not in {'host', 'connection', 'content-length', 'transfer-encoding', 'accept-encoding'}}
                request = urllib.request.Request(owner.upstream + self.path, data=body if self.command == 'POST' else None,
                                                 headers=headers, method=self.command)
                try:
                    response = urllib.request.build_opener(NoRedirects()).open(request, timeout=30)
                except urllib.error.HTTPError as error: response = error
                except OSError:
                    self.respond(502, b'{"error":"The test workspace is unavailable."}'); return
                with response:
                    result = response.read(); status = response.status
                    content_type = response.headers.get('Content-Type', 'application/json')
                owner.record(self.command, path, 'upstream_complete', status)
                if self.command == 'GET' and path == '/api/v1/items' and status == 200:
                    owner.library_connected.set()
                lost = False
                pause = False
                if self.command == 'POST' and path == '/api/v1/files':
                    receipt = json.loads(result) if status == 200 else None
                    with owner.lock:
                        owner.uploads.append({'key': self.headers.get('Idempotency-Key'),
                                              'digest': hashlib.sha256(body).hexdigest(), 'receipt': receipt})
                        lost = receipt is not None and owner.fault == 'response' and not owner.injected
                        pause = receipt is not None and owner.fault == 'response_pause' and not owner.injected
                        if lost or pause: owner.injected = True
                        if receipt is not None: owner.committed.set()
                if pause and not owner.release_response.wait(25):
                    self.respond(504, b'{"error":"The acceptance response barrier timed out."}'); return
                if lost:
                    self.respond(504, b'{"error":"The upload response was interrupted. Choose Retry to check its result."}')
                else: self.respond(status, result, content_type)

            do_GET = forward
            do_POST = forward
            def log_message(self, *_): pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_port
        self.address = f'http://127.0.0.1:{self.port}'
        self.worker = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .05}, daemon=True)

    def record(self, method, path, phase, status=None):
        with self.lock:
            self.events.append({'seconds': round(time.monotonic() - self.started, 6),
                                'method': method, 'path': path, 'phase': phase, 'status': status})

    def snapshot(self):
        # Synthetic receipt metadata and timings only: never headers or bodies.
        with self.lock:
            return deepcopy({'address': self.address, 'fault': self.fault,
                             'library_connected': self.library_connected.is_set(),
                             'injected': self.injected, 'uploads': self.uploads, 'events': self.events})

    def __enter__(self):
        self.worker.start(); return self

    def __exit__(self, *_):
        self.release_response.set()
        self.server.shutdown(); self.server.server_close(); self.worker.join(timeout=5)
