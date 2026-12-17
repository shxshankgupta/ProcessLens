"""Deterministic unit tests for process sampling, identity, gaps, and errors."""

from __future__ import annotations

import psutil

from processlens.models import BYTES_PER_MIB, ProcessInfo
from processlens.sampler import SessionSampler, filter_processes
from tests.conftest import FakeClock, FakeProcess, make_process_factory


def test_priming_does_not_save_empty_cpu_and_records_subsequent_readings() -> None:
    clock = FakeClock(start=100.0)
    root = FakeProcess(
        pid=1001,
        create_time=5000.0,
        name="worker",
        cpu_seq=[42.5, 55.0],
        rss_seq=[64 * BYTES_PER_MIB, 66 * BYTES_PER_MIB],
    )
    monitor = FakeProcess(
        pid=9999,
        create_time=4000.0,
        name="processlens",
        cpu_seq=[1.2, 1.4],
        rss_seq=[30 * BYTES_PER_MIB, 31 * BYTES_PER_MIB],
    )
    registry = {1001: root, 9999: monitor}

    sampler = SessionSampler(
        target_pid=1001,
        target_create_time=5000.0,
        include_children=False,
        process_factory=make_process_factory(registry),
        clock=clock,
        utc_clock=lambda: "2026-12-17T12:00:00.000+00:00",
        monitor_pid=9999,
    )

    assert sampler.prime() is True
    assert root.primed is True
    assert monitor.primed is True

    clock.advance(1.0)
    tick1, alive1 = sampler.sample_tick("sess-1", seq_no=1, start_monotonic_sec=100.0, interval_sec=1.0)
    assert alive1 is True
    assert tick1 is not None
    assert tick1.combined_cpu_percent == 42.5
    assert tick1.combined_rss_bytes == 64 * BYTES_PER_MIB
    assert tick1.monitor_cpu_percent == 1.2
    assert tick1.monitor_rss_bytes == 30 * BYTES_PER_MIB
    assert tick1.gap_detected is False


def test_pid_reuse_detected_via_create_time_mismatch() -> None:
    clock = FakeClock(start=200.0)
    original = FakeProcess(pid=2020, create_time=8000.0, name="target", cpu_seq=[10.0])
    monitor = FakeProcess(pid=9999, create_time=4000.0, name="monitor")
    registry = {2020: original, 9999: monitor}

    sampler = SessionSampler(
        target_pid=2020,
        target_create_time=8000.0,
        include_children=False,
        process_factory=make_process_factory(registry),
        clock=clock,
        monitor_pid=9999,
    )
    assert sampler.prime() is True

    # Simulate OS recycling PID 2020 to an unrelated process with a different create_time.
    registry[2020] = FakeProcess(pid=2020, create_time=9999.0, name="unrelated", cpu_seq=[99.0])
    clock.advance(1.0)
    tick, alive = sampler.sample_tick("sess-pid", seq_no=1, start_monotonic_sec=200.0, interval_sec=1.0)
    assert alive is False
    assert tick is None


def test_child_process_priming_combined_totals_and_access_denied() -> None:
    clock = FakeClock(start=300.0)
    child_ok = FakeProcess(
        pid=3002,
        create_time=6002.0,
        ppid=3001,
        name="child-ok",
        cpu_seq=[20.0, 22.0],
        rss_seq=[40 * BYTES_PER_MIB],
    )
    child_denied = FakeProcess(
        pid=3003,
        create_time=6003.0,
        ppid=3001,
        name="child-denied",
        raise_on_mem=psutil.AccessDenied(pid=3003),
    )
    root = FakeProcess(
        pid=3001,
        create_time=6001.0,
        name="parent",
        cpu_seq=[30.0, 35.0],
        rss_seq=[100 * BYTES_PER_MIB],
        children=[child_ok],
    )
    monitor = FakeProcess(pid=9999, create_time=4000.0, name="monitor", cpu_seq=[0.5, 0.6])
    registry = {3001: root, 3002: child_ok, 3003: child_denied, 9999: monitor}

    sampler = SessionSampler(
        target_pid=3001,
        target_create_time=6001.0,
        include_children=True,
        process_factory=make_process_factory(registry),
        clock=clock,
        monitor_pid=9999,
    )
    assert sampler.prime() is True

    # Spawn a brand new child (denied) and a new healthy child after priming
    new_child = FakeProcess(
        pid=3004,
        create_time=6004.0,
        ppid=3001,
        name="child-new",
        cpu_seq=[15.0],
        rss_seq=[25 * BYTES_PER_MIB],
    )
    root._children.append(child_denied)
    root._children.append(new_child)

    clock.advance(1.0)
    tick1, alive1 = sampler.sample_tick("sess-c", seq_no=1, start_monotonic_sec=300.0, interval_sec=1.0)
    assert alive1 is True
    assert tick1 is not None
    # new_child was priming on tick1 -> its CPU is None (not 0.0), while its RSS is recorded
    by_pid = {r.pid: r for r in tick1.process_rows}
    assert by_pid[3004].status == "priming"
    assert by_pid[3004].cpu_percent is None
    assert by_pid[3003].status == "access_denied"
    assert tick1.missing_process_count == 1
    assert tick1.combined_cpu_percent == 50.0  # 30.0 (root) + 20.0 (child_ok)
    assert tick1.combined_rss_bytes == (100 + 40 + 25) * BYTES_PER_MIB

    # Tick 2: new_child is now primed and contributes its CPU reading
    clock.advance(1.0)
    tick2, alive2 = sampler.sample_tick("sess-c", seq_no=2, start_monotonic_sec=300.0, interval_sec=1.0)
    assert alive2 is True
    assert tick2 is not None
    assert tick2.combined_cpu_percent == 35.0 + 22.0 + 15.0


def test_monotonic_gap_detection_on_sleep_or_delay() -> None:
    clock = FakeClock(start=1000.0)
    root = FakeProcess(pid=4001, create_time=10.0, name="sleepy", cpu_seq=[5.0, 5.0])
    monitor = FakeProcess(pid=9999, create_time=1.0, name="monitor")
    registry = {4001: root, 9999: monitor}

    sampler = SessionSampler(
        target_pid=4001,
        target_create_time=10.0,
        include_children=False,
        process_factory=make_process_factory(registry),
        clock=clock,
        monitor_pid=9999,
    )
    assert sampler.prime() is True

    clock.advance(1.0)
    t1, _ = sampler.sample_tick("s-gap", seq_no=1, start_monotonic_sec=1000.0, interval_sec=1.0)
    assert t1 is not None and t1.gap_detected is False

    # Simulate macOS sleep of 15 seconds
    clock.advance(15.0)
    t2, _ = sampler.sample_tick("s-gap", seq_no=2, start_monotonic_sec=1000.0, interval_sec=1.0)
    assert t2 is not None
    assert t2.gap_detected is True
    assert t2.dt_sec == 15.0
    assert t2.elapsed_sec == 16.0


def test_filter_processes_by_name_and_pid() -> None:
    procs = [
        ProcessInfo(pid=101, create_time=1.0, name="Safari", cmdline="/Applications/Safari.app"),
        ProcessInfo(pid=202, create_time=2.0, name="python3", cmdline="python3 server.py"),
    ]
    assert [p.pid for p in filter_processes(procs, "saf")] == [101]
    assert [p.pid for p in filter_processes(procs, "202")] == [202]
    assert [p.pid for p in filter_processes(procs, "server.py")] == [202]
    assert len(filter_processes(procs, "")) == 2
