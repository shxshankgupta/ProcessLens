"""Tests for STEP 1 review fixes and STEP 2 backend optimizations (USS/RSS, zombies, incremental cache)."""

from __future__ import annotations

from dataclasses import dataclass

import psutil

from processlens.analytics import compute_pair_comparison, compute_session_stats
from processlens.cache import IncrementalSessionStore
from processlens.charts import build_cpu_chart, build_memory_chart, build_top_helpers_chart
from processlens.db import Database
from processlens.models import BYTES_PER_MIB, ProcessSampleRecord, SessionRecord, TickSampleRecord
from processlens.sampler import SessionSampler
from tests.conftest import FakeClock, FakeProcess, make_process_factory


@dataclass
class FakeFullMemInfo:
    rss: int
    vms: int
    uss: int


class FakeUssProcess(FakeProcess):
    def __init__(self, *args, uss_bytes: int | None = None, deny_uss: bool = False, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._uss_bytes = uss_bytes
        self._deny_uss = deny_uss
        self.full_info_calls = 0

    def memory_full_info(self) -> FakeFullMemInfo:
        self.full_info_calls += 1
        if self._deny_uss:
            raise psutil.AccessDenied(pid=self.pid)
        mem = self.memory_info()
        return FakeFullMemInfo(rss=mem.rss, vms=mem.vms, uss=self._uss_bytes or (mem.rss // 2))


def test_zombie_child_reported_once_and_not_counted_as_denied() -> None:
    clock = FakeClock(start=100.0)
    root = FakeProcess(pid=100, create_time=1.0, name="parent", cpu_seq=[10.0, 11.0, 12.0])
    zombie_child = FakeProcess(
        pid=101,
        create_time=2.0,
        ppid=100,
        name="defunct-child",
        status="zombie",
    )
    root._children.append(zombie_child)
    monitor = FakeProcess(pid=9999, create_time=1.0, name="monitor")
    registry = {100: root, 101: zombie_child, 9999: monitor}

    sampler = SessionSampler(
        target_pid=100,
        target_create_time=1.0,
        include_children=True,
        process_factory=make_process_factory(registry),
        clock=clock,
        monitor_pid=9999,
    )
    assert sampler.prime() is True

    clock.advance(1.0)
    tick1, alive1 = sampler.sample_tick("z-sess", 1, 100.0, 1.0)
    assert alive1 is True and tick1 is not None
    assert tick1.missing_process_count == 0
    assert tick1.error_message is not None
    assert "zombie" in tick1.error_message.lower()

    # Tick 2 and Tick 3 with same zombie child still present: no repeat notice, 0 denied count
    clock.advance(1.0)
    tick2, alive2 = sampler.sample_tick("z-sess", 2, 100.0, 1.0)
    assert alive2 is True and tick2 is not None
    assert tick2.missing_process_count == 0
    assert tick2.error_message is None

    clock.advance(1.0)
    tick3, alive3 = sampler.sample_tick("z-sess", 3, 100.0, 1.0)
    assert alive3 is True and tick3 is not None
    assert tick3.missing_process_count == 0
    assert tick3.error_message is None


def test_uss_used_when_readable_and_caches_rss_fallback_on_access_denied() -> None:
    clock = FakeClock(start=100.0)
    # Case 1: USS readable
    p_uss = FakeUssProcess(
        pid=200,
        create_time=10.0,
        name="uss-app",
        cpu_seq=[10.0, 12.0],
        rss_seq=[100 * BYTES_PER_MIB, 100 * BYTES_PER_MIB],
        uss_bytes=60 * BYTES_PER_MIB,
    )
    mon = FakeProcess(pid=9999, create_time=1.0, name="monitor")
    sampler_uss = SessionSampler(
        target_pid=200,
        target_create_time=10.0,
        include_children=False,
        process_factory=make_process_factory({200: p_uss, 9999: mon}),
        clock=clock,
        monitor_pid=9999,
    )
    assert sampler_uss.prime() is True
    clock.advance(1.0)
    tick_uss, _ = sampler_uss.sample_tick("u1", 1, 100.0, 1.0)
    assert tick_uss is not None
    assert tick_uss.memory_metric == "USS"
    assert tick_uss.combined_uss_bytes == 60 * BYTES_PER_MIB
    assert tick_uss.combined_rss_bytes == 100 * BYTES_PER_MIB

    # Case 2: USS raises AccessDenied -> falls back to RSS and does not re-probe memory_full_info on tick 2
    p_denied = FakeUssProcess(
        pid=201,
        create_time=11.0,
        name="denied-uss-app",
        cpu_seq=[10.0, 12.0],
        rss_seq=[80 * BYTES_PER_MIB, 82 * BYTES_PER_MIB],
        deny_uss=True,
    )
    sampler_rss = SessionSampler(
        target_pid=201,
        target_create_time=11.0,
        include_children=False,
        process_factory=make_process_factory({201: p_denied, 9999: mon}),
        clock=clock,
        monitor_pid=9999,
    )
    assert sampler_rss.prime() is True
    clock.advance(1.0)
    t1, _ = sampler_rss.sample_tick("r1", 1, 100.0, 1.0)
    clock.advance(1.0)
    t2, _ = sampler_rss.sample_tick("r1", 2, 100.0, 1.0)
    assert t1 is not None and t1.memory_metric == "RSS" and t1.combined_uss_bytes is None
    assert t2 is not None and t2.memory_metric == "RSS"
    assert p_denied.full_info_calls == 1  # Probed once, then cached fallback to RSS


def test_incremental_session_store_and_chart_cache(tmp_db: Database, monkeypatch) -> None:
    sess = SessionRecord(
        id="inc-1",
        process_name="IncApp",
        target_pid=10,
        target_create_time=1.0,
        cmdline="",
        include_children=True,
        interval_sec=1.0,
        status="running",
        end_reason=None,
        started_at_utc="2026-12-17T12:00:00.000+00:00",
        ended_at_utc=None,
        start_monotonic_sec=0.0,
        logical_cpu_count=8,
    )
    tmp_db.create_session(sess)
    for seq in (1, 2):
        tmp_db.insert_tick_sample(
            TickSampleRecord(
                session_id="inc-1",
                seq_no=seq,
                recorded_at_utc=f"2026-12-17T12:00:0{seq}.000+00:00",
                monotonic_sec=float(seq),
                elapsed_sec=float(seq),
                dt_sec=1.0,
                gap_detected=False,
                combined_cpu_percent=10.0 * seq,
                combined_rss_bytes=50 * BYTES_PER_MIB,
                process_count=1,
                missing_process_count=0,
                monitor_cpu_percent=0.2,
                monitor_rss_bytes=30 * BYTES_PER_MIB,
                process_rows=[
                    ProcessSampleRecord(
                        pid=10,
                        create_time=1.0,
                        ppid=1,
                        name="IncApp",
                        role="root",
                        cpu_percent=10.0 * seq,
                        rss_bytes=50 * BYTES_PER_MIB,
                        vms_bytes=100 * BYTES_PER_MIB,
                        status="ok",
                    )
                ],
            )
        )

    store = IncrementalSessionStore()
    ticks, procs, changed = store.get_session_data(tmp_db, "inc-1")
    assert changed is True and len(ticks) == 2 and len(procs) == 1

    # Ensure full reload is never called during refresh
    def forbid_full_reload(*args, **kwargs):
        raise AssertionError("Full get_session_samples should not be called by IncrementalSessionStore")

    monkeypatch.setattr(tmp_db, "get_session_samples", forbid_full_reload)

    # Refresh with no new ticks -> changed=False, cached charts returned without rebuild
    ticks2, _, changed2 = store.get_session_data(tmp_db, "inc-1")
    assert changed2 is False and len(ticks2) == 2

    from processlens.models import GrowthConfig

    stats = store.get_stats(sess, ticks2, GrowthConfig())
    c1, m1, h1 = store.get_or_build_charts(
        sess, ticks2, procs, stats.memory_metric, build_cpu_chart, build_memory_chart, build_top_helpers_chart
    )

    call_counter = {"n": 0}

    def count_build(*args, **kwargs):
        call_counter["n"] += 1
        return build_cpu_chart(*args, **kwargs)

    c2, _, _ = store.get_or_build_charts(
        sess, ticks2, procs, stats.memory_metric, count_build, build_memory_chart, build_top_helpers_chart
    )
    assert c2 is c1
    assert call_counter["n"] == 0

    # Insert tick 3 -> only tick 3 fetched incrementally
    tmp_db.insert_tick_sample(
        TickSampleRecord(
            session_id="inc-1",
            seq_no=3,
            recorded_at_utc="2026-12-17T12:00:03.000+00:00",
            monotonic_sec=3.0,
            elapsed_sec=3.0,
            dt_sec=1.0,
            gap_detected=False,
            combined_cpu_percent=30.0,
            combined_rss_bytes=52 * BYTES_PER_MIB,
            process_count=1,
            missing_process_count=0,
            monitor_cpu_percent=0.2,
            monitor_rss_bytes=30 * BYTES_PER_MIB,
        )
    )
    ticks3, _, changed3 = store.get_session_data(tmp_db, "inc-1")
    assert changed3 is True and len(ticks3) == 3


def test_pair_comparison_omits_duration_pct_difference() -> None:
    s1 = SessionRecord(
        id="p1",
        process_name="App",
        target_pid=1,
        target_create_time=1.0,
        cmdline="",
        include_children=True,
        interval_sec=1.0,
        status="completed",
        end_reason="user_stopped",
        started_at_utc="2026-12-17T10:00:00.000+00:00",
        ended_at_utc="2026-12-17T10:01:00.000+00:00",
        start_monotonic_sec=0.0,
        logical_cpu_count=8,
    )
    t1 = [
        TickSampleRecord(
            session_id="p1",
            seq_no=1,
            recorded_at_utc="2026-12-17T10:00:01.000+00:00",
            monotonic_sec=1.0,
            elapsed_sec=10.0,
            dt_sec=1.0,
            gap_detected=False,
            combined_cpu_percent=10.0,
            combined_rss_bytes=100 * BYTES_PER_MIB,
            process_count=1,
            missing_process_count=0,
            monitor_cpu_percent=0.1,
            monitor_rss_bytes=30 * BYTES_PER_MIB,
        )
    ]
    t2 = [
        TickSampleRecord(
            session_id="p1",
            seq_no=1,
            recorded_at_utc="2026-12-17T10:05:01.000+00:00",
            monotonic_sec=1.0,
            elapsed_sec=40.0,
            dt_sec=1.0,
            gap_detected=False,
            combined_cpu_percent=20.0,
            combined_rss_bytes=150 * BYTES_PER_MIB,
            process_count=1,
            missing_process_count=0,
            monitor_cpu_percent=0.1,
            monitor_rss_bytes=30 * BYTES_PER_MIB,
        )
    ]
    st1 = compute_session_stats(s1, t1)
    st2 = compute_session_stats(s1, t2)
    pair = compute_pair_comparison(st1, st2)
    dur_row = next(r for r in pair if r["metric"] == "Duration (s)")
    assert dur_row["pct_diff"] is None
