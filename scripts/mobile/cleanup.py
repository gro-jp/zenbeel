#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Stop both owned fixtures, even if the device fails to shut down."""
import argparse
from pathlib import Path
import shutil
import sys

from processes import Cancelled, run_phase


def stop_fixtures(device, backend, diagnostics):
    failures = []
    cancelled = None
    for label, state, timeout in [('device', device, 150), ('backend', backend, 90)]:
        try:
            run_phase([sys.executable, str(Path(__file__).with_name(label + '.py')), 'stop', '--state', str(state)],
                      diagnostics / (label + '-cleanup.log'), name=label + ' cleanup', timeout=timeout,
                      # Let device.py finish its own nested command cleanup first.
                      grace=15 if label == 'device' else 5)
        except (Exception, SystemExit) as error:
            failures.append(label)
            if isinstance(error, Cancelled): cancelled = error
        finally:
            if label == 'device':
                try:
                    retained = diagnostics / 'device'
                    retained.mkdir(parents=True, exist_ok=True)
                    for name in ['device.json', 'shutdown.log', 'shutdown.phase.json', 'delete.log', 'delete.phase.json']:
                        source = state / name
                        if source.is_file(): shutil.copy2(source, retained / name)
                except OSError:
                    failures.append('device diagnostics')
    if cancelled is not None: raise cancelled
    if failures: raise RuntimeError('Owned fixture cleanup failed: ' + ', '.join(failures))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', type=Path, required=True)
    parser.add_argument('--backend', type=Path, required=True)
    parser.add_argument('--diagnostics', type=Path, required=True)
    args = parser.parse_args()
    stop_fixtures(args.device, args.backend, args.diagnostics)
