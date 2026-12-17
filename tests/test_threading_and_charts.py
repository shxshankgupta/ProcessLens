"""Tests for background collector thread execution and Plotly chart builders."""

from __future__ import annotations

import time

from processlens.charts import (
    build_comparison_overlay_chart,
    build_cpu_chart,
    build_memory_chart,
)
from processlens.collector import BackgroundCollector
from processlens.db import Database
from processlens.demo import create_demo_sessions
from processlens.models import BYTES_PER_MIB, SessionConfig
from processlens.sampler import SessionSampler
from tests.conftest import FakeProcess, make_process_factory


def test_real_background_thread_collects_samples_and_stops_cleanly(tmp_db: Database) -> None:
    root = FakeProcess(
        pid=9001,
        create_time=12345.0,
        name="bg-worker",
        cpu_seq=[10.0, 20.0, 30.0, 40.0],
        rss_seq=[60 * BYTES_PER_MIB, 62 * BYTES_PER_MIB],
    )
    monitor = FakeProcess(pid=9999, create_time=1.0, name="monitor", cpu_seq=[0.5, 0.5, 0.5])
    registry = {9001: root, 9999: monitor}

    collector = BackgroundCollector(
        db=tmp_db,
        sampler_factory=lambda cfg: SessionSampler(
            target_pid=cfg.target_pid,
            target_create_time=cfg.target_create_time,
            include_children=cfg.include_children,
            process_factory=make_process_factory(registry),
            monitor_pid=9999,
        ),
        start_thread=True,
    )
    try:
        sess = collector.start_session(
            SessionConfig(
                target_pid=9001,
                target_create_time=12345.0,
                process_name="bg-worker",
                include_children=False,
                interval_sec=0.5,
            )
        )
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            if len(tmp_db.get_session_samples(sess.id)) >= 2:
                break
            time.sleep(0.1)

        samples = tmp_db.get_session_samples(sess.id)
        assert len(samples) >= 2
        assert samples[0].combined_cpu_percent == 10.0

        stopped = collector.stop_session()
        assert stopped is not None
        assert stopped.status == "completed"
    finally:
        collector.shutdown(timeout_sec=2.0)


def test_plotly_charts_render_gaps_and_overlays(tmp_db: Database) -> None:
    demos = create_demo_sessions(tmp_db)
    s0 = demos[0]
    s1 = demos[1]
    samples0 = tmp_db.get_session_samples(s0.id)
    samples1 = tmp_db.get_session_samples(s1.id)

    cpu_fig = build_cpu_chart(s0, samples0)
    mem_fig = build_memory_chart(s0, samples0)
    cmp_cpu = build_comparison_overlay_chart([(s0, samples0), (s1, samples1)], metric="cpu")
    cmp_mem = build_comparison_overlay_chart([(s0, samples0), (s1, samples1)], metric="rss")

    assert len(cpu_fig.data) == 2
    assert None in cpu_fig.data[0].y  # gap break inserted
    assert len(mem_fig.data) == 2
    assert None in mem_fig.data[0].y
    assert len(cmp_cpu.data) == 2
    assert len(cmp_mem.data) == 2
