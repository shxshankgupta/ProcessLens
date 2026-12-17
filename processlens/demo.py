"""Clearly labelled synthetic demo sessions for ProcessLens."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from processlens.db import Database
from processlens.models import (
    BYTES_PER_MIB,
    ProcessSampleRecord,
    SessionRecord,
    TickSampleRecord,
)


def create_demo_sessions(db: Database, replace_existing: bool = True) -> list[SessionRecord]:
    """Insert two clearly labelled [DEMO] sessions into SQLite.

    1. `demo-steady-01`: `[DEMO] SampleWorker` (480s, 5s interval, children included,
       simulated sleep gap at t=240s, steady RSS -> no memory growth).
    2. `demo-growth-01`: `[DEMO] CacheService` (420s, 5s interval, root only,
       sustained +92 MiB / +51% RSS rise -> flags 'Possible memory growth').
    """
    demo_ids = ("demo-steady-01", "demo-growth-01")
    if replace_existing:
        for sid in demo_ids:
            db.delete_session(sid)

    created: list[SessionRecord] = []
    base_utc = datetime(2026, 12, 17, 10, 0, 0, tzinfo=timezone.utc)

    # --- Demo 1: Steady worker with child processes and a sleep/stall gap ---
    steady_id = "demo-steady-01"
    if db.get_session(steady_id) is None:
        steady_session = SessionRecord(
            id=steady_id,
            process_name="[DEMO] SampleWorker",
            target_pid=42010,
            target_create_time=1765960000.0,
            cmdline="python -m sample_worker --workers 2 [SYNTHETIC DEMO]",
            include_children=True,
            interval_sec=5.0,
            status="completed",
            end_reason="demo_sample",
            started_at_utc=base_utc.isoformat(timespec="milliseconds"),
            ended_at_utc=(base_utc + timedelta(seconds=480)).isoformat(timespec="milliseconds"),
            start_monotonic_sec=1000.0,
            logical_cpu_count=8,
            is_demo=True,
            notes="Synthetic demo session (steady memory with child processes and a 25s simulated gap).",
        )
        db.create_session(steady_session)

        elapsed = 0.0
        last_mono = 1000.0
        for seq in range(1, 90):
            # Inject a 25s sleep/stall gap around seq 45
            step = 25.0 if seq == 45 else 5.0
            elapsed += step
            mono = 1000.0 + elapsed
            dt = mono - last_mono
            last_mono = mono
            gap = dt > 7.5

            root_cpu = 18.0 + 10.0 * math.sin(seq * 0.35) + (24.0 if seq % 19 == 0 else 0.0)
            c1_cpu = 9.0 + 4.0 * math.cos(seq * 0.25)
            c2_cpu = 6.5 + 3.0 * math.sin(seq * 0.45)

            root_rss = int((92.0 + 2.5 * math.sin(seq * 0.2)) * BYTES_PER_MIB)
            c1_rss = int((28.0 + 1.0 * math.cos(seq * 0.15)) * BYTES_PER_MIB)
            c2_rss = int((24.0 + 0.8 * math.sin(seq * 0.3)) * BYTES_PER_MIB)

            rows = [
                ProcessSampleRecord(
                    pid=42010,
                    create_time=1765960000.0,
                    ppid=1,
                    name="[DEMO] SampleWorker",
                    role="root",
                    cpu_percent=round(root_cpu, 2),
                    rss_bytes=root_rss,
                    vms_bytes=root_rss * 3,
                    status="ok",
                ),
                ProcessSampleRecord(
                    pid=42011,
                    create_time=1765960001.0,
                    ppid=42010,
                    name="[DEMO] worker-child-1",
                    role="child",
                    cpu_percent=round(c1_cpu, 2),
                    rss_bytes=c1_rss,
                    vms_bytes=c1_rss * 2,
                    status="ok",
                ),
                ProcessSampleRecord(
                    pid=42012,
                    create_time=1765960001.5,
                    ppid=42010,
                    name="[DEMO] worker-child-2",
                    role="child",
                    cpu_percent=round(c2_cpu, 2),
                    rss_bytes=c2_rss,
                    vms_bytes=c2_rss * 2,
                    status="ok",
                ),
            ]
            tick = TickSampleRecord(
                session_id=steady_id,
                seq_no=seq,
                recorded_at_utc=(base_utc + timedelta(seconds=elapsed)).isoformat(
                    timespec="milliseconds"
                ),
                monotonic_sec=mono,
                elapsed_sec=elapsed,
                dt_sec=dt,
                gap_detected=gap,
                combined_cpu_percent=round(root_cpu + c1_cpu + c2_cpu, 2),
                combined_rss_bytes=root_rss + c1_rss + c2_rss,
                process_count=3,
                missing_process_count=0,
                monitor_cpu_percent=0.45,
                monitor_rss_bytes=int(48.5 * BYTES_PER_MIB),
                process_rows=rows,
            )
            db.insert_tick_sample(tick)
        created.append(steady_session)

    # --- Demo 2: Sustained memory growth session ---
    growth_id = "demo-growth-01"
    if db.get_session(growth_id) is None:
        g_base = base_utc + timedelta(minutes=15)
        growth_session = SessionRecord(
            id=growth_id,
            process_name="[DEMO] CacheService",
            target_pid=43088,
            target_create_time=1765960900.0,
            cmdline="./cache_service --max-entries unlimited [SYNTHETIC DEMO]",
            include_children=False,
            interval_sec=5.0,
            status="completed",
            end_reason="demo_sample",
            started_at_utc=g_base.isoformat(timespec="milliseconds"),
            ended_at_utc=(g_base + timedelta(seconds=420)).isoformat(timespec="milliseconds"),
            start_monotonic_sec=2000.0,
            logical_cpu_count=8,
            is_demo=True,
            notes="Synthetic demo session showing sustained RSS growth (> 50 MiB and > 10% over 7 min).",
        )
        db.create_session(growth_session)

        for seq in range(1, 85):
            elapsed = seq * 5.0
            mono = 2000.0 + elapsed
            cpu = 12.0 + 3.5 * math.sin(seq * 0.3) + (0.04 * seq)
            rss_mib = 180.0 + (1.12 * seq) + 1.5 * math.sin(seq * 0.4)
            rss_bytes = int(rss_mib * BYTES_PER_MIB)
            row = ProcessSampleRecord(
                pid=43088,
                create_time=1765960900.0,
                ppid=1,
                name="[DEMO] CacheService",
                role="root",
                cpu_percent=round(cpu, 2),
                rss_bytes=rss_bytes,
                vms_bytes=rss_bytes * 3,
                status="ok",
            )
            tick = TickSampleRecord(
                session_id=growth_id,
                seq_no=seq,
                recorded_at_utc=(g_base + timedelta(seconds=elapsed)).isoformat(
                    timespec="milliseconds"
                ),
                monotonic_sec=mono,
                elapsed_sec=elapsed,
                dt_sec=5.0,
                gap_detected=False,
                combined_cpu_percent=round(cpu, 2),
                combined_rss_bytes=rss_bytes,
                process_count=1,
                missing_process_count=0,
                monitor_cpu_percent=0.40,
                monitor_rss_bytes=int(47.2 * BYTES_PER_MIB),
                process_rows=[row],
            )
            db.insert_tick_sample(tick)
        created.append(growth_session)

    return created
