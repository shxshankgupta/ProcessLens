"""Tests for .app bundle grouping, WebKit separation, DB migration, and STEP 1 UI helpers."""

from __future__ import annotations

import sqlite3

import pandas as pd
import pyarrow as pa

from processlens.analytics import build_plain_english_result, compute_pair_comparison, compute_session_stats
from processlens.apps import (
    WEBKIT_GROUP_NAME,
    _RawProc,
    extract_outer_app_bundle,
    filter_apps,
    group_process_snapshots,
)
from processlens.db import Database
from processlens.models import BYTES_PER_MIB, SessionRecord, TickSampleRecord
from processlens.sampler import SessionSampler
from tests.conftest import FakeClock, FakeProcess


def test_extract_outer_app_bundle() -> None:
    assert extract_outer_app_bundle("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome") == (
        "/Applications/Google Chrome.app",
        "Google Chrome",
    )
    assert extract_outer_app_bundle(
        "/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/"
        "Versions/159/Helpers/Google Chrome Helper (Renderer).app/Contents/MacOS/Google Chrome Helper (Renderer)"
    ) == ("/Applications/Google Chrome.app", "Google Chrome")
    assert extract_outer_app_bundle(
        "/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app/Contents/MacOS/Safari"
    ) == ("/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app", "Safari")
    assert extract_outer_app_bundle("/usr/bin/python3") is None


def test_grouping_includes_helpers_and_separates_unverified_webkit() -> None:
    snaps = [
        _RawProc(
            pid=100,
            ppid=1,
            create_time=10.0,
            name="Google Chrome",
            exe="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            cmdline="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            rss_bytes=300 * BYTES_PER_MIB,
            cpu_percent=12.0,
        ),
        _RawProc(
            pid=101,
            ppid=100,
            create_time=11.0,
            name="Google Chrome Helper (Renderer)",
            exe="/Applications/Google Chrome.app/Contents/Frameworks/Helper.app/Contents/MacOS/Helper",
            cmdline="",
            rss_bytes=500 * BYTES_PER_MIB,
            cpu_percent=20.0,
        ),
        # Unrelated ppid=1 crashpad handler inside Chrome bundle still groups with Chrome
        _RawProc(
            pid=102,
            ppid=1,
            create_time=11.5,
            name="chrome_crashpad_handler",
            exe="/Applications/Google Chrome.app/Contents/Frameworks/Helpers/chrome_crashpad_handler",
            cmdline="",
            rss_bytes=20 * BYTES_PER_MIB,
            cpu_percent=0.1,
        ),
        # Safari + child WebKit process whose ppid IS Safari -> attributed to Safari
        _RawProc(
            pid=200,
            ppid=1,
            create_time=20.0,
            name="Safari",
            exe="/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app/Contents/MacOS/Safari",
            cmdline="",
            rss_bytes=200 * BYTES_PER_MIB,
            cpu_percent=5.0,
        ),
        _RawProc(
            pid=201,
            ppid=200,
            create_time=21.0,
            name="com.apple.WebKit.Networking",
            exe="/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices/com.apple.WebKit.Networking.xpc/Contents/MacOS/com.apple.WebKit.Networking",
            cmdline="",
            rss_bytes=60 * BYTES_PER_MIB,
            cpu_percent=2.0,
        ),
        # Unverified WebKit process (ppid=1 launchd XPC) -> separated
        _RawProc(
            pid=300,
            ppid=1,
            create_time=30.0,
            name="com.apple.WebKit.WebContent",
            exe="/System/Volumes/Preboot/Cryptexes/OS/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices/com.apple.WebKit.WebContent.xpc/Contents/MacOS/com.apple.WebKit.WebContent",
            cmdline="",
            rss_bytes=400 * BYTES_PER_MIB,
            cpu_percent=15.0,
        ),
        # CLI process excluded when include_non_app=False
        _RawProc(
            pid=400,
            ppid=1,
            create_time=40.0,
            name="python3",
            exe="/usr/bin/python3",
            cmdline="python3 script.py",
            rss_bytes=50 * BYTES_PER_MIB,
            cpu_percent=1.0,
        ),
    ]

    apps = group_process_snapshots(snaps, include_non_app=False)
    names = [a.display_name for a in apps]
    assert names == ["Google Chrome", WEBKIT_GROUP_NAME, "Safari"]  # Sorted by memory desc: 820, 400, 260 MiB
    assert apps[0].process_count == 3
    assert apps[0].total_rss_bytes == 820 * BYTES_PER_MIB
    assert apps[1].group_type == "webkit_group"
    assert apps[1].process_count == 1
    assert apps[2].process_count == 2
    assert len(filter_apps(apps, "webkit")) == 1


def test_app_bundle_sampler_tracks_all_helpers_and_exits_when_empty() -> None:
    clock = FakeClock(start=100.0)
    main_p = FakeProcess(pid=100, create_time=10.0, name="MyApp", cpu_seq=[10.0], rss_seq=[100 * BYTES_PER_MIB])
    helper_p = FakeProcess(pid=101, create_time=11.0, ppid=100, name="MyApp Helper", cpu_seq=[25.0], rss_seq=[200 * BYTES_PER_MIB])
    members = [main_p, helper_p]

    sampler = SessionSampler(
        target_pid=100,
        target_create_time=10.0,
        include_children=True,
        clock=clock,
        group_type="app_bundle",
        bundle_path="/Applications/MyApp.app",
        group_resolver=lambda gt, bp, inc: list(members),
    )
    assert sampler.prime() is True

    clock.advance(1.0)
    tick, alive = sampler.sample_tick("sess-bundle", 1, 100.0, 1.0)
    assert alive is True
    assert tick is not None
    assert tick.combined_cpu_percent == 35.0
    assert tick.combined_rss_bytes == 300 * BYTES_PER_MIB
    assert tick.process_count == 2

    members.clear()
    clock.advance(1.0)
    tick2, alive2 = sampler.sample_tick("sess-bundle", 2, 100.0, 1.0)
    assert alive2 is False
    assert tick2 is None


def test_legacy_sqlite_db_migrates_and_preserves_existing_sessions(tmp_path) -> None:
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            process_name TEXT NOT NULL,
            target_pid INTEGER NOT NULL,
            target_create_time REAL NOT NULL,
            cmdline TEXT NOT NULL DEFAULT '',
            include_children INTEGER NOT NULL,
            interval_sec REAL NOT NULL,
            status TEXT NOT NULL,
            end_reason TEXT,
            started_at_utc TEXT NOT NULL,
            ended_at_utc TEXT,
            start_monotonic_sec REAL NOT NULL,
            logical_cpu_count INTEGER NOT NULL,
            is_demo INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO sessions VALUES (
            'old-1', 'OldApp', 555, 123.0, 'old', 1, 1.0, 'completed', 'user_stopped',
            '2026-12-01T10:00:00.000+00:00', '2026-12-01T10:05:00.000+00:00', 10.0, 8, 0, ''
        );
        """
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    try:
        old = db.get_session("old-1")
        assert old is not None
        assert old.process_name == "OldApp"
        assert old.group_type == "pid"
        assert old.bundle_path == ""
    finally:
        db.close()


def test_plain_english_result_pair_comparison_and_arrow_p95_table() -> None:
    s1 = SessionRecord(
        id="r1",
        process_name="AppA",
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
    s2 = SessionRecord(
        id="r2",
        process_name="AppA",
        target_pid=2,
        target_create_time=2.0,
        cmdline="",
        include_children=True,
        interval_sec=1.0,
        status="completed",
        end_reason="user_stopped",
        started_at_utc="2026-12-17T10:05:00.000+00:00",
        ended_at_utc="2026-12-17T10:06:00.000+00:00",
        start_monotonic_sec=0.0,
        logical_cpu_count=8,
    )
    ticks1 = [
        TickSampleRecord(
            session_id="r1",
            seq_no=i,
            recorded_at_utc=f"2026-12-17T10:00:{i:02d}.000+00:00",
            monotonic_sec=float(i),
            elapsed_sec=float(i),
            dt_sec=1.0,
            gap_detected=False,
            combined_cpu_percent=10.0,
            combined_rss_bytes=100 * BYTES_PER_MIB,
            process_count=1,
            missing_process_count=0,
            monitor_cpu_percent=0.2,
            monitor_rss_bytes=40 * BYTES_PER_MIB,
        )
        for i in range(1, 11)
    ]
    ticks2 = [
        TickSampleRecord(
            session_id="r2",
            seq_no=i,
            recorded_at_utc=f"2026-12-17T10:05:{i:02d}.000+00:00",
            monotonic_sec=float(i),
            elapsed_sec=float(i),
            dt_sec=1.0,
            gap_detected=False,
            combined_cpu_percent=15.0,
            combined_rss_bytes=200 * BYTES_PER_MIB,
            process_count=1,
            missing_process_count=0,
            monitor_cpu_percent=0.2,
            monitor_rss_bytes=40 * BYTES_PER_MIB,
        )
        for i in range(1, 25)
    ]

    st1 = compute_session_stats(s1, ticks1)
    st2 = compute_session_stats(s2, ticks2)
    summary_line = build_plain_english_result(st1)
    assert "averaged 10.0% CPU" in summary_line
    assert "peak 10.0%" in summary_line

    pair = compute_pair_comparison(st1, st2)
    assert pair[0]["pct_diff"] == 50.0  # CPU Avg 10 -> 15 (+50%)
    assert pair[2]["pct_diff"] == 100.0  # Memory Avg 100 -> 200 (+100%)

    # Verify Saved Runs dataframe converts cleanly to PyArrow with mixed <20 and >=20 P95
    saved_df = pd.DataFrame(
        [
            {
                "Run ID": s1.id,
                "CPU Avg (%)": round(float(st1.cpu.average), 1),
                "CPU P95 (%)": f"{st1.cpu.p95:.1f}%" if st1.cpu.p95 is not None else "Not enough data",
            },
            {
                "Run ID": s2.id,
                "CPU Avg (%)": round(float(st2.cpu.average), 1),
                "CPU P95 (%)": f"{st2.cpu.p95:.1f}%" if st2.cpu.p95 is not None else "Not enough data",
            },
        ]
    )
    table = pa.Table.from_pandas(saved_df)
    assert table.num_rows == 2
