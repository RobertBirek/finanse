"""Tests for the live worker's job-draining configuration."""
import asyncio
import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'live_worker', Path(__file__).resolve().parents[3] / 'ops/live-production/worker.py'
)
assert spec and spec.loader
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class LiveWorkerTests(unittest.TestCase):
    def test_worker_settings_are_not_lost_and_longest_job_can_drain(self):
        calls = []
        settings = types.SimpleNamespace(job_timeout=100, functions=[types.SimpleNamespace(timeout_s=200)])
        arq = types.ModuleType('arq')
        arq.run_worker = lambda *a, **kw: calls.append((a, kw))
        app = types.ModuleType('app')
        app_worker = types.ModuleType('app.worker')
        app_worker.WorkerSettings = settings
        with patch.dict(sys.modules, {'arq': arq, 'app': app, 'app.worker': app_worker}):
            worker.run_worker(5)
        self.assertEqual(calls[0][0], (settings,))
        self.assertEqual(calls[0][1]['job_completion_wait'], 260)
        self.assertTrue(callable(calls[0][1]['on_startup']))

    def test_refuses_timeout_longer_than_container_drain_window(self):
        settings = types.SimpleNamespace(job_timeout=1800, functions=[])
        arq = types.ModuleType('arq')
        arq.run_worker = lambda *a, **kw: self.fail('must not start')
        app = types.ModuleType('app')
        app_worker = types.ModuleType('app.worker')
        app_worker.WorkerSettings = settings
        with (patch.dict(sys.modules, {'arq': arq, 'app': app, 'app.worker': app_worker}),
              self.assertRaisesRegex(SystemExit, 'safe container shutdown')):
            worker.run_worker(5)

    def test_readiness_is_sent_after_existing_startup(self):
        order = []

        async def original(ctx):
            order.append(ctx['marker'])

        settings = types.SimpleNamespace(job_timeout=1, functions=[], on_startup=original)
        arq = types.ModuleType('arq')
        arq.run_worker = lambda _settings, **kw: asyncio.run(kw['on_startup']({'marker': 'started'}))
        app = types.ModuleType('app')
        app_worker = types.ModuleType('app.worker')
        app_worker.WorkerSettings = settings
        read_fd, write_fd = os.pipe()
        try:
            with patch.dict(sys.modules, {'arq': arq, 'app': app, 'app.worker': app_worker}):
                worker.run_worker(write_fd)
            self.assertEqual(order, ['started'])
            self.assertEqual(os.read(read_fd, 1), b'1')
        finally:
            os.close(read_fd)


if __name__ == '__main__':
    unittest.main()
