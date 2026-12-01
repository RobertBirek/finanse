"""Restart the ARQ process after code edits, draining active jobs first."""
from __future__ import annotations

import logging
import os
import select
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, cast


def run_worker(ready_fd: int) -> None:
    from app.worker import WorkerSettings
    from arq import run_worker

    logging.basicConfig(level=logging.INFO)
    job_completion_wait = int(max(
        [WorkerSettings.job_timeout]
        + [getattr(f, 'timeout_s', None) or 0 for f in WorkerSettings.functions]
    )) + 60
    # Compose gives the supervisor 30 minutes to drain before forced kill.
    if job_completion_wait > 1740:
        raise SystemExit('worker timeout exceeds safe container shutdown period')

    async def ready(ctx: dict[str, Any]) -> None:
        original_startup = getattr(WorkerSettings, 'on_startup', None)
        if original_startup is not None:
            await original_startup(ctx)
        os.write(ready_fd, b'1')
        os.close(ready_fd)

    run_worker(cast(Any, WorkerSettings), job_completion_wait=job_completion_wait, on_startup=ready)


def start_worker(stopping: threading.Event) -> subprocess.Popen[bytes]:
    read_fd, write_fd = os.pipe()
    try:
        child = subprocess.Popen(
            [sys.executable, __file__, '--child', str(write_fd)],
            env=os.environ.copy(), pass_fds=(write_fd,),
        )
    except BaseException:
        os.close(read_fd)
        raise
    finally:
        os.close(write_fd)
    try:
        while not stopping.is_set():
            readable, _, _ = select.select([read_fd], [], [], 1)
            if readable:
                if os.read(read_fd, 1) == b'1':
                    return child
                raise RuntimeError(f'worker exited before it was ready: {child.poll()}')
            if child.poll() is not None:
                raise RuntimeError(f'worker exited before it was ready: {child.returncode}')
        # Startup has not completed; the worker has not started processing jobs.
        child.terminate()
        child.wait()
        raise SystemExit(0)
    finally:
        os.close(read_fd)


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == '--child':
        run_worker(int(sys.argv[2]))
        return
    if sys.argv[1:]:
        raise SystemExit('usage: worker.py')
    from watchfiles import watch

    stopping = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda _sig, _frame: stopping.set())
    app = Path('/app/app')
    # Advance the generator once so the watcher is installed before startup;
    # changes arriving during startup are then queued rather than missed.
    watcher = watch(app, stop_event=stopping, yield_on_timeout=True, rust_timeout=1000)
    try:
        next(watcher)
    except StopIteration:
        return
    child = start_worker(stopping)
    try:
        for changes in watcher:
            if child.poll() is not None:
                raise SystemExit(f'worker exited unexpectedly: {child.returncode}')
            if changes and not stopping.is_set():
                print('Source changed; draining the worker before restart.', flush=True)
                child.send_signal(signal.SIGTERM)
                code = child.wait()
                if code != 0:
                    raise SystemExit(f'worker drain failed: {code}')
                if not stopping.is_set():
                    child = start_worker(stopping)
    finally:
        if child.poll() is None:
            child.send_signal(signal.SIGTERM)
            child.wait()


if __name__ == '__main__':
    main()
