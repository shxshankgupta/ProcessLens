"""Tests for SQLite persistence, restart recovery, collector lifecycle, and error buffering."""

from __future__ import annotations

import pytest

from processlens.collector import (
    BackgroundCollector,
    InvalidSessionStateError,
    ProcessNotFoundError,
)
from processlens.db import ActiveSessionExistsError, Database, DatabaseError
from processlens.models import BYTES_PER_MIB, SessionConfig, SessionRecord
from processlens.sampler import SessionSampler
from tests.conftest import FakeClock, FakeProcess, make_process_factory


def test_invalid_session_config_rejected() -> None:
    with pytest.raises(ValueError):
        SessionConfig(target_pid=-1, target_create_time=10.0, process_name="bad").validate()
    with pytest.raises(ValueError):
        SessionConfig(target_pid=10, target_create_time=10.0, process_name="bad", interval_sec=0.1).validate()
    with pytest.raises(ValueError):
        SessionConfig(target_pid=10, target_create_time=10.0, process_name="   ").validate()


def test_single_active_session_and_restart_recovery(tmp_path) -> None:
    db_path = tmp_path / "recovery.db"
    clock = FakeClock(start=500.0)
    root = FakeProcess(pid=7001, create_time=1234.0, name="app", cpu_seq=[10.0, 20.0])
    monitor = FakeProcess(pid=9999, create_time=100.0, name="monitor")
    registry = {7001: root, 9999: monitor}

    db1 = Database(db_path)
    collector1 = BackgroundCollector(
        db=db1,
        sampler_factory=lambda cfg: SessionSampler(
            target_pid=cfg.target_pid,
            target_create_time=cfg.target_create_time,
            include_children=cfg.include_children,
            process_factory=make_process_factory(registry),
            clock=clock,
            monitor_pid=9999,
        ),
        clock=clock,
        cpu_count_fn=lambda: 8,
        start_thread=False,
    )

    cfg = SessionConfig(
        target_pid=7001,
        target_create_time=1234.0,
        process_name="app",
        include_children=False,
        interval_sec=1.0,
    )
    sess = collector1.start_session(cfg)

    with pytest.raises(ActiveSessionExistsError):
        collector1.start_session(cfg)

    clock.advance(1.0)
    assert collector1.step_once() is True
    db1.close()

    # Simulate app restart: new Database + BackgroundCollector marks active session incomplete and keeps data
    db2 = Database(db_path)
    collector2 = BackgroundCollector(db=db2, clock=clock, start_thread=False)
    assert collector2.recovered_incomplete_on_startup == 1

    recovered = db2.get_session(sess.id)
    assert recovered is not None
    assert recovered.status == "incomplete"
    assert recovered.end_reason == "app_restarted"
    assert len(db2.get_session_samples(sess.id)) == 1
    db2.close()


def test_pause_resume_and_process_exit_lifecycle(tmp_db: Database) -> None:
    clock = FakeClock(start=100.0)
    root = FakeProcess(
        pid=8001,
        create_time=500.0,
        name="runner",
        cpu_seq=[11.0, 22.0, 33.0],
        rss_seq=[50 * BYTES_PER_MIB, 51 * BYTES_PER_MIB],
    )
    monitor = FakeProcess(pid=9999, create_time=1.0, name="monitor")
    registry = {8001: root, 9999: monitor}

    collector = BackgroundCollector(
        db=tmp_db,
        sampler_factory=lambda cfg: SessionSampler(
            target_pid=cfg.target_pid,
            target_create_time=cfg.target_create_time,
            include_children=cfg.include_children,
            process_factory=make_process_factory(registry),
            clock=clock,
            monitor_pid=9999,
        ),
        clock=clock,
        cpu_count_fn=lambda: 8,
        start_thread=False,
    )

    with pytest.raises(InvalidSessionStateError):
        collector.pause_session()

    sess = collector.start_session(
        SessionConfig(
            target_pid=8001,
            target_create_time=500.0,
            process_name="runner",
            include_children=False,
            interval_sec=1.0,
        )
    )
    clock.advance(1.0)
    assert collector.step_once() is True

    paused = collector.pause_session()
    assert paused.status == "paused"
    clock.advance(5.0)
    assert collector.step_once() is False  # Does not record while paused

    resumed = collector.resume_session()
    assert resumed.status == "running"
    clock.advance(1.0)
    assert collector.step_once() is True

    samples = tmp_db.get_session_samples(sess.id)
    assert len(samples) == 2
    assert samples[1].gap_detected is True

    # Simulate process exit
    del registry[8001]
    clock.advance(1.0)
    assert collector.step_once() is False
    ended = tmp_db.get_session(sess.id)
    assert ended is not None
    assert ended.status == "exited"
    assert ended.end_reason == "process_exited"
    assert len(tmp_db.get_session_samples(sess.id)) == 2


def test_resume_after_process_exited_while_paused(tmp_db: Database) -> None:
    clock = FakeClock(start=10.0)
    root = FakeProcess(pid=8100, create_time=90.0, name="short-lived")
    monitor = FakeProcess(pid=9999, create_time=1.0, name="monitor")
    registry = {8100: root, 9999: monitor}

    collector = BackgroundCollector(
        db=tmp_db,
        sampler_factory=lambda cfg: SessionSampler(
            target_pid=cfg.target_pid,
            target_create_time=cfg.target_create_time,
            include_children=cfg.include_children,
            process_factory=make_process_factory(registry),
            clock=clock,
            monitor_pid=9999,
        ),
        clock=clock,
        start_thread=False,
    )
    sess = collector.start_session(
        SessionConfig(target_pid=8100, target_create_time=90.0, process_name="short-lived")
    )
    collector.pause_session()
    del registry[8100]
    with pytest.raises(ProcessNotFoundError):
        collector.resume_session()
    stored = tmp_db.get_session(sess.id)
    assert stored is not None and stored.status == "exited"


def test_database_write_failure_buffers_and_recovers_without_data_loss(tmp_db: Database, monkeypatch) -> None:
    clock = FakeClock(start=50.0)
    root = FakeProcess(pid=8200, create_time=200.0, name="worker", cpu_seq=[14.0, 16.0])
    monitor = FakeProcess(pid=9999, create_time=1.0, name="monitor")
    registry = {8200: root, 9999: monitor}

    collector = BackgroundCollector(
        db=tmp_db,
        sampler_factory=lambda cfg: SessionSampler(
            target_pid=cfg.target_pid,
            target_create_time=cfg.target_create_time,
            include_children=cfg.include_children,
            process_factory=make_process_factory(registry),
            clock=clock,
            monitor_pid=9999,
        ),
        clock=clock,
        start_thread=False,
    )
    sess = collector.start_session(
        SessionConfig(target_pid=8200, target_create_time=200.0, process_name="worker", interval_sec=1.0)
    )

    orig_insert = tmp_db.insert_tick_sample

    def fail_once(tick):
        raise DatabaseError("disk busy")

    monkeypatch.setattr(tmp_db, "insert_tick_sample", fail_once)
    clock.advance(1.0)
    assert collector.step_once() is True
    snap = collector.get_status_snapshot()
    assert snap.pending_retry_ticks == 1
    assert snap.last_error is not None

    # Restore DB insert and verify buffered sample is flushed along with new sample
    monkeypatch.setattr(tmp_db, "insert_tick_sample", orig_insert)
    clock.advance(1.0)
    assert collector.step_once() is True
    assert collector.get_status_snapshot().pending_retry_ticks == 0
    assert len(tmp_db.get_session_samples(sess.id)) == 2


def test_cannot_delete_active_session_but_can_delete_stopped(tmp_db: Database) -> None:
    s = SessionRecord(
        id="del-test",
        process_name="proc",
        target_pid=555,
        target_create_time=1.0,
        cmdline="",
        include_children=False,
        interval_sec=1.0,
        status="running",
        end_reason=None,
        started_at_utc="2026-12-17T10:00:00.000+00:00",
        ended_at_utc=None,
        start_monotonic_sec=1.0,
        logical_cpu_count=8,
    )
    tmp_db.create_session(s)
    with pytest.raises(ActiveSessionExistsError):
        tmp_db.delete_session("del-test")

    tmp_db.update_session_status("del-test", "completed", "user_stopped", "2026-12-17T10:01:00.000+00:00")
    assert tmp_db.delete_session("del-test") is True
    assert tmp_db.get_session("del-test") is None
