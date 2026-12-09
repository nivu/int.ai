"""The worker wrapper restarts a worker that stops answering broker pings."""

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

_WRAPPER = Path(__file__).resolve().parents[1] / "start_worker_with_cron.py"


def _load_wrapper():
    spec = importlib.util.spec_from_file_location("start_worker_with_cron", _WRAPPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _manager(module, responds):
    manager = module.CeleryWorkerManager()
    manager.worker_process = MagicMock()  # a running worker
    manager.worker_responds = MagicMock(side_effect=responds)
    manager.restart_worker = MagicMock()
    return manager


def test_restarts_only_after_consecutive_misses():
    module = _load_wrapper()
    manager = _manager(module, [False, False])

    manager.check_liveness()
    manager.restart_worker.assert_not_called()
    assert manager.liveness_failures == 1

    manager.check_liveness()
    manager.restart_worker.assert_called_once()


def test_one_answer_resets_the_miss_counter():
    module = _load_wrapper()
    manager = _manager(module, [False, True, False])

    manager.check_liveness()
    manager.check_liveness()
    assert manager.liveness_failures == 0

    manager.check_liveness()
    assert manager.liveness_failures == 1
    manager.restart_worker.assert_not_called()


def test_no_probe_without_a_worker_process():
    module = _load_wrapper()
    manager = _manager(module, [False])
    manager.worker_process = None

    manager.check_liveness()
    manager.worker_responds.assert_not_called()
    manager.restart_worker.assert_not_called()


def test_probe_uses_celery_inspect_ping_exit_code(monkeypatch):
    module = _load_wrapper()
    manager = module.CeleryWorkerManager()
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return MagicMock(returncode=69)

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    assert manager.worker_responds() is False
    assert calls[0][1:5] == ["-A", "app.worker", "inspect", "ping"]
