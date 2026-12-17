"""Tests for descriptive statistics, P95 thresholds, memory growth, comparison, CSV export, and demo."""

from __future__ import annotations

import csv
import io

from processlens.analytics import (
    compare_sessions,
    compute_session_stats,
    evaluate_memory_growth,
    percentile_linear,
)
from processlens.db import Database
from processlens.demo import create_demo_sessions
from processlens.export import export_session_csv
from processlens.models import (
    BYTES_PER_MIB,
    GrowthConfig,
    ProcessSampleRecord,
    SessionRecord,
    TickSampleRecord,
)


def _make_session(
    sid: str = "s1",
    name: str = "worker",
    interval_sec: float = 15.0,
    include_children: bool = True,
    status: str = "completed",
    is_demo: bool = False,
) -> SessionRecord:
    return SessionRecord(
        id=sid,
        process_name=name,
        target_pid=1000,
        target_create_time=5000.0,
        cmdline="worker --run",
        include_children=include_children,
        interval_sec=interval_sec,
        status=status,  # type: ignore[arg-type]
        end_reason="user_stopped",
        started_at_utc="2026-12-17T10:00:00.000+00:00",
        ended_at_utc="2026-12-17T10:10:00.000+00:00",
        start_monotonic_sec=100.0,
        logical_cpu_count=8,
        is_demo=is_demo,
    )


def _make_ticks(
    session_id: str,
    cpu_values: list[float],
    rss_mibs: list[float],
    step_sec: float = 15.0,
) -> list[TickSampleRecord]:
    ticks: list[TickSampleRecord] = []
    for idx, (cpu, rss_mib) in enumerate(zip(cpu_values, rss_mibs), start=1):
        elapsed = idx * step_sec
        rss_bytes = int(rss_mib * BYTES_PER_MIB)
        ticks.append(
            TickSampleRecord(
                session_id=session_id,
                seq_no=idx,
                recorded_at_utc=f"2026-12-17T10:{idx // 60:02d}:{idx % 60:02d}.000+00:00",
                monotonic_sec=100.0 + elapsed,
                elapsed_sec=elapsed,
                dt_sec=step_sec,
                gap_detected=False,
                combined_cpu_percent=cpu,
                combined_rss_bytes=rss_bytes,
                process_count=1,
                missing_process_count=0,
                monitor_cpu_percent=0.5,
                monitor_rss_bytes=int(40 * BYTES_PER_MIB),
            )
        )
    return ticks


def test_p95_requires_minimum_20_samples_and_computes_above_threshold() -> None:
    sess = _make_session()
    short_ticks = _make_ticks("s1", [10.0 + i for i in range(19)], [100.0] * 19)
    short_stats = compute_session_stats(sess, short_ticks)
    assert short_stats.cpu.sample_count == 19
    assert short_stats.cpu.p95 is None
    assert short_stats.cpu.p95_status == "not enough data"
    assert short_stats.rss_mib.p95_status == "not enough data"

    vals = [float(i) for i in range(1, 21)]  # 1..20 -> linear 95th percentile = 19.05
    full_ticks = _make_ticks("s1", vals, [100.0] * 20)
    full_stats = compute_session_stats(sess, full_ticks)
    assert full_stats.cpu.sample_count == 20
    assert full_stats.cpu.p95_status == "ok"
    assert round(full_stats.cpu.p95 or 0.0, 2) == round(percentile_linear(vals, 95.0) or 0.0, 2)
    assert round(full_stats.cpu.p95 or 0.0, 2) == 19.05


def test_memory_growth_rules_duration_magnitude_and_sustained_guard() -> None:
    # 1. Under 5 minutes (300s) -> must NOT flag even if RSS jumps 100 MiB
    too_short = _make_ticks(
        "short",
        [10.0] * 25,
        [100.0] * 10 + [220.0] * 15,
        step_sec=5.0,  # span = 120s < 300s
    )
    res_short = evaluate_memory_growth(too_short)
    assert res_short.flagged is False

    # 2. >= 5 min, > 10% (e.g. +30 MiB on 100 MiB = +30%) but <= 50 MiB -> must NOT flag
    below_mb = _make_ticks(
        "small_mb",
        [10.0] * 25,
        [100.0] * 10 + [135.0] * 15,
        step_sec=15.0,  # span = 360s >= 300s
    )
    assert evaluate_memory_growth(below_mb).flagged is False

    # 3. >= 5 min, > 50 MiB (e.g. +70 MiB on 1000 MiB = +7%) but <= 10% -> must NOT flag
    below_pct = _make_ticks(
        "small_pct",
        [10.0] * 25,
        [1000.0] * 10 + [1070.0] * 15,
        step_sec=15.0,
    )
    assert evaluate_memory_growth(below_pct).flagged is False

    # 4. Transient spike that drops back down at the tail -> must NOT flag
    transient = _make_ticks(
        "spike",
        [10.0] * 24,
        [100.0] * 6 + [220.0] * 12 + [110.0] * 6,
        step_sec=15.0,
    )
    assert evaluate_memory_growth(transient).flagged is False

    # 5. >= 5 min, > 50 MiB AND > 10% AND sustained -> flags "Possible memory growth"
    sustained = _make_ticks(
        "growth",
        [10.0] * 24,
        [100.0 + i * 4.0 for i in range(24)],  # 100 -> 192 MiB over 345s
        step_sec=15.0,
    )
    res_growth = evaluate_memory_growth(sustained)
    assert res_growth.flagged is True
    assert res_growth.label == "Possible memory growth"
    assert "leak" not in res_growth.label.lower()
    assert "leak" not in res_growth.reason.lower()

    # 6. Configurable thresholds can raise bar so growth is not flagged
    strict_cfg = GrowthConfig(min_duration_sec=600.0, min_growth_mb=200.0, min_growth_percent=50.0)
    assert evaluate_memory_growth(sustained, config=strict_cfg).flagged is False


def test_session_comparison_warns_on_differing_settings_and_avoids_causation() -> None:
    s1 = _make_session(sid="a1", name="procA", interval_sec=1.0, include_children=True, status="completed")
    s2 = _make_session(sid="b2", name="procB", interval_sec=5.0, include_children=False, status="incomplete")
    t1 = _make_ticks("a1", [15.0] * 20, [100.0] * 20, step_sec=1.0)
    t2 = _make_ticks("b2", [25.0] * 10, [150.0] * 10, step_sec=5.0)

    comp = compare_sessions([(s1, t1), (s2, t2)])
    joined_warnings = " ".join(comp.warnings)
    assert "Different target processes" in joined_warnings
    assert "Sampling intervals differ" in joined_warnings
    assert "Child-process inclusion differs" in joined_warnings
    assert "non-completed" in joined_warnings
    assert "not enough data" in joined_warnings
    assert "correlation alone" in comp.disclaimer


def test_raw_per_process_csv_export_and_demo_sessions(tmp_db: Database) -> None:
    demos = create_demo_sessions(tmp_db)
    assert len(demos) == 2
    assert all(d.is_demo for d in demos)
    assert all(d.process_name.startswith("[DEMO]") for d in demos)

    csv_text = export_session_csv(tmp_db, "demo-steady-01")
    reader = csv.DictReader(io.StringIO(csv_text))
    rows = list(reader)
    assert len(rows) > 100
    roles = {r["proc_role"] for r in rows}
    assert roles == {"root", "child"}
    assert "combined_cpu_percent" in reader.fieldnames  # type: ignore[operator]
    assert "combined_rss_bytes" in reader.fieldnames  # type: ignore[operator]
    assert "combined_rss_mib" in reader.fieldnames  # type: ignore[operator]
    assert rows[0]["target_process_name"] == "[DEMO] SampleWorker"
    assert rows[0]["is_demo"] == "True"
