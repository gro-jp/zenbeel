# SPDX-License-Identifier: MIT OR Apache-2.0
"""Bounded, observable subprocesses; signal only groups created by this module."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import threading
import time


class Cancelled(SystemExit):
    def __init__(self, signum):
        self.signum = signum
        super().__init__(128 + signum)


@contextmanager
def cancellation():
    """Restore the caller's handlers, including when contexts are nested."""
    previous = {}
    if threading.current_thread() is threading.main_thread():
        def interrupt(signum, _frame): raise Cancelled(signum)
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, interrupt)
    try: yield
    finally:
        for signum, handler in previous.items(): signal.signal(signum, handler)


def group_exists(pid):
    try: os.killpg(pid, 0)
    except ProcessLookupError: return False
    # Darwin can report EPERM while a terminated group leader awaits reaping.
    # Treat it as present; poll/wait below reaps our child before the next probe.
    except PermissionError: return True
    return True


def signal_owned(process, signum):
    try: os.killpg(process.pid, signum)
    except ProcessLookupError: pass
    except PermissionError:
        # Darwin may race group termination with a permission check. Reap our
        # child, then accept only a demonstrably absent group; a live group's
        # permission failure must still fail cleanup.
        process.poll()
        if group_exists(process.pid): raise


def stop_owned(process, grace):
    """The PID is also the private group ID established by start_new_session."""
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, signal.SIG_IGN)
    try:
        process.poll()
        signal_owned(process, signal.SIGTERM)
        deadline = time.monotonic() + grace
        while True:
            process.poll()
            if not group_exists(process.pid): break
            if time.monotonic() >= deadline:
                signal_owned(process, signal.SIGKILL)
                break
            time.sleep(.02)
        process.wait(timeout=5)
        process.cleanup_complete = True
    finally:
        for signum, handler in previous.items(): signal.signal(signum, handler)


@contextmanager
def owned_process(args, *, grace=5, **kwargs):
    if not math.isfinite(grace) or grace <= 0: raise ValueError('A finite positive cleanup grace is required')
    process = None
    failed = False
    with cancellation():
        try:
            process = subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL, **kwargs)
            process.cleanup_complete = False
            yield process
        except BaseException:
            failed = True
            raise
        finally:
            if process is not None:
                try: stop_owned(process, grace)
                except Exception as error:
                    process.cleanup_error = type(error).__name__
                    if not failed: raise


@contextmanager
def phase(log, name, timeout):
    """Persist status without recording command arguments or environment values."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('A finite positive phase deadline is required')
    log = Path(log)
    log.parent.mkdir(parents=True, exist_ok=True)
    report_path = log.with_suffix('.phase.json')
    started = time.monotonic()
    report = {'phase': name, 'status': 'running', 'timeout_seconds': timeout,
              'started_at': datetime.now(timezone.utc).isoformat(), 'elapsed_seconds': 0}
    def save():
        temporary = report_path.with_suffix('.json.tmp')
        temporary.write_text(json.dumps(report, indent=2) + '\n')
        temporary.replace(report_path)
    save()
    print(f'{name}: started; deadline {timeout:g}s; diagnostics {report_path}', flush=True)
    try:
        yield report
    except Cancelled as error:
        report.update(status='cancelled', signal=error.signum)
        raise
    except subprocess.TimeoutExpired:
        report['status'] = 'timed_out'
        raise
    except BaseException as error:
        report.update(status='failed', error=type(error).__name__)
        if isinstance(error, subprocess.CalledProcessError): report['returncode'] = error.returncode
        raise
    else:
        report['status'] = 'passed' if not report.get('returncode') else 'failed'
    finally:
        report['elapsed_seconds'] = round(time.monotonic() - started, 3)
        save()
        print(f"{name}: {report['status']} after {report['elapsed_seconds']}s; diagnostics {report_path}", flush=True)


def run_phase(args, log, *, name, timeout, env=None, cwd=None, grace=5, heartbeat=30, check=True, stdout=None):
    if not math.isfinite(heartbeat) or heartbeat <= 0: raise ValueError('A positive heartbeat is required')
    process = None
    with phase(log, name, timeout) as report:
        try:
            with Path(log).open('wb') as output, owned_process(
                    args, grace=grace, cwd=cwd, env=env,
                    stdout=output if stdout is None else stdout, stderr=output) as process:
                report['pid'] = process.pid
                deadline = time.monotonic() + timeout
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0: raise subprocess.TimeoutExpired(args, timeout)
                    try:
                        returncode = process.wait(timeout=min(heartbeat, remaining))
                        break
                    except subprocess.TimeoutExpired:
                        if time.monotonic() >= deadline: raise subprocess.TimeoutExpired(args, timeout)
                        print(f'{name}: running; {round(max(0, deadline - time.monotonic()))}s remaining', flush=True)
                report['returncode'] = returncode
                if check and returncode: raise subprocess.CalledProcessError(returncode, args)
                return subprocess.CompletedProcess(args, returncode)
        finally:
            report['cleanup_complete'] = process is None or process.cleanup_complete
            if process is not None and hasattr(process, 'cleanup_error'):
                report['cleanup_error'] = process.cleanup_error
