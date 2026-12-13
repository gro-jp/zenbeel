# SPDX-License-Identifier: MIT OR Apache-2.0
"""Exercise the shipped binary and graceful service shutdown over real sockets."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request

class ProcessTests(unittest.TestCase):
    def test_cli_health_and_sigterm(self):
        binary = Path(os.environ.get('ZENBEEL_BINARY', 'target/debug/zenbeel-server')).resolve()
        self.assertEqual(subprocess.check_output([binary, '--version'], text=True).strip(), 'zenbeel-server ' + Path('VERSION').read_text().strip())
        self.assertNotEqual(subprocess.run([binary, '--unknown'], capture_output=True).returncode, 0)
        with tempfile.TemporaryDirectory() as root, socket.socket() as listener:
            listener.bind(('127.0.0.1', 0)); port = listener.getsockname()[1]; listener.close()
            env = dict(os.environ, ZENBEEL_PORT=str(port), ZENBEEL_DATA_DIR=root)
            with open(Path(root) / 'server.log', 'w') as log:
                process = subprocess.Popen([binary], env=env, stdout=log, stderr=log)
                try:
                    for _ in range(120):
                        if process.poll() is not None: self.fail((Path(root) / 'server.log').read_text())
                        try:
                            with urllib.request.urlopen(f'http://127.0.0.1:{port}/readyz', timeout=1) as response:
                                self.assertEqual(response.status, 200)
                            break
                        except (urllib.error.URLError, TimeoutError): time.sleep(0.25)
                    else: self.fail('Server never became ready')
                    self.assertEqual(subprocess.run([binary, '--healthcheck'], env=env, capture_output=True).returncode, 0)
                    process.send_signal(signal.SIGTERM)
                    self.assertEqual(process.wait(timeout=20), 0, 'SIGTERM must flush telemetry and exit cleanly')
                finally:
                    if process.poll() is None: process.kill(); process.wait()

if __name__ == '__main__': unittest.main()
