from __future__ import annotations

import importlib.util
import json
from datetime import timedelta
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_CLI_PATH = _ROOT / "scripts" / "retry_ooh_outbox.py"
_COUNTS = {"scanned": 3, "success": 2, "failed": 1, "dead": 0}


class _FakeSession:
    def __init__(self):
        self.close_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()

    def close(self):
        self.close_calls += 1


def _load_cli():
    assert _CLI_PATH.is_file(), "缺少 scripts/retry_ooh_outbox.py"
    spec = importlib.util.spec_from_file_location("retry_ooh_outbox", _CLI_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def cli():
    return _load_cli()


def _patch_cli_dependencies(monkeypatch, cli):
    sessions = []
    calls = []

    def _session_factory():
        session = _FakeSession()
        sessions.append(session)
        return session

    def _retry(db, *, limit, force):
        calls.append({"db": db, "limit": limit, "force": force})
        return dict(_COUNTS)

    monkeypatch.setattr(cli, "SessionLocal", _session_factory)
    monkeypatch.setattr(cli, "retry_pending_outbox", _retry)
    return sessions, calls


def test_cli_requires_explicit_dsn_before_database_or_ooh(
    cli, monkeypatch, capsys
):
    monkeypatch.delenv("WCDM_DSN", raising=False)

    def _unexpected_call(*args, **kwargs):
        raise AssertionError("缺少 WCDM_DSN 时不得创建会话或调用 OOH")

    monkeypatch.setattr(cli, "SessionLocal", _unexpected_call)
    monkeypatch.setattr(cli, "retry_pending_outbox", _unexpected_call)

    assert cli.main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "WCDM_DSN" in captured.err


def test_cli_forwards_limit_and_force_and_prints_only_counts(
    cli, monkeypatch, capsys
):
    monkeypatch.setenv("WCDM_DSN", "postgresql://offline/test")
    sessions, calls = _patch_cli_dependencies(monkeypatch, cli)

    exit_code = cli.main(["--limit", "17", "--force"])

    assert exit_code == 0
    assert len(sessions) == 1
    assert sessions[0].close_calls == 1
    assert calls == [
        {"db": sessions[0], "limit": 17, "force": True},
    ]
    captured = capsys.readouterr()
    assert json.loads(captured.out) == _COUNTS
    assert captured.err == ""


@pytest.mark.parametrize("limit", ["0", "501", "-1", "not-a-number"])
def test_cli_rejects_invalid_limits(cli, monkeypatch, limit):
    monkeypatch.setenv("WCDM_DSN", "postgresql://offline/test")

    def _unexpected_call(*args, **kwargs):
        raise AssertionError("非法 limit 不得访问数据库或 OOH")

    monkeypatch.setattr(cli, "SessionLocal", _unexpected_call)
    monkeypatch.setattr(cli, "retry_pending_outbox", _unexpected_call)

    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--limit", limit])

    assert exc_info.value.code == 2


@pytest.mark.parametrize("limit", [1, 500])
def test_cli_accepts_inclusive_limit_bounds(cli, monkeypatch, capsys, limit):
    monkeypatch.setenv("WCDM_DSN", "postgresql://offline/test")
    _, calls = _patch_cli_dependencies(monkeypatch, cli)

    assert cli.main(["--limit", str(limit)]) == 0
    assert calls[0]["limit"] == limit
    assert calls[0]["force"] is False
    assert json.loads(capsys.readouterr().out) == _COUNTS


def test_scheduled_job_returns_counts_and_closes_session(monkeypatch):
    from app import main

    session = _FakeSession()
    calls = []
    monkeypatch.setattr(main, "SessionLocal", lambda: session)

    def _retry(db, *, limit=50, force=False):
        calls.append({"db": db, "limit": limit, "force": force})
        return dict(_COUNTS)

    monkeypatch.setattr(main, "retry_pending_outbox", _retry)

    assert main.run_ooh_outbox_retry() == _COUNTS
    assert calls == [{"db": session, "limit": 50, "force": False}]
    assert session.close_calls == 1


def test_scheduled_job_closes_session_when_retry_raises(monkeypatch):
    from app import main

    session = _FakeSession()
    error = RuntimeError("retry failed")
    monkeypatch.setattr(main, "SessionLocal", lambda: session)

    def _retry(*args, **kwargs):
        raise error

    monkeypatch.setattr(main, "retry_pending_outbox", _retry)

    with pytest.raises(RuntimeError) as exc_info:
        main.run_ooh_outbox_retry()

    assert exc_info.value is error
    assert session.close_calls == 1


def test_scheduler_registers_outbox_retry_on_existing_scheduler(monkeypatch):
    from app import main

    schedulers = []

    class _FakeScheduler:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.jobs = []
            self.started = False
            schedulers.append(self)

        def add_job(self, func, trigger, **kwargs):
            job = {"func": func, "trigger": trigger, **kwargs}
            self.jobs.append(job)
            return job

        def start(self):
            self.started = True

    class _FakeTimer:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            pass

    monkeypatch.setattr(
        "apscheduler.schedulers.background.BackgroundScheduler", _FakeScheduler
    )
    monkeypatch.setattr(main.threading, "Timer", _FakeTimer)
    monkeypatch.setattr(main, "_scheduler", None)

    main._start_auto_refresh_scheduler()

    assert len(schedulers) == 1
    scheduler = schedulers[0]
    assert scheduler.started is True
    assert len(scheduler.jobs) == 2
    outbox_jobs = [job for job in scheduler.jobs if job["id"] == "ooh_outbox_retry"]
    assert len(outbox_jobs) == 1
    job = outbox_jobs[0]
    assert job["func"] is main.run_ooh_outbox_retry
    assert job["trigger"].interval == timedelta(minutes=5)
    assert job["max_instances"] == 1
    assert job["coalesce"] is True
    assert job["replace_existing"] is True
