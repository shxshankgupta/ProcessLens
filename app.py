"""ProcessLens: local macOS process CPU & resident memory monitoring dashboard."""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import streamlit as st

from processlens.analytics import compare_sessions, compute_session_stats
from processlens.charts import (
    build_comparison_overlay_chart,
    build_cpu_chart,
    build_memory_chart,
)
from processlens.collector import (
    BackgroundCollector,
    InvalidSessionStateError,
    ProcessNotFoundError,
)
from processlens.db import ActiveSessionExistsError, Database, DatabaseError
from processlens.demo import create_demo_sessions
from processlens.export import export_session_csv
from processlens.models import (
    BYTES_PER_MIB,
    DEFAULT_GROWTH_MIN_DURATION_SEC,
    DEFAULT_GROWTH_MIN_MB,
    DEFAULT_GROWTH_MIN_PERCENT,
    DEFAULT_INTERVAL_SEC,
    MAX_INTERVAL_SEC,
    METRIC_DEFINITIONS,
    MIN_INTERVAL_SEC,
    MIN_P95_SAMPLES,
    GrowthConfig,
    SessionConfig,
    SessionRecord,
)
from processlens.sampler import filter_processes, list_processes

DEFAULT_DB_PATH = Path(os.environ.get("PROCESSLENS_DB_PATH", "data/processlens.db"))


@st.cache_resource
def get_database() -> Database:
    """Create the single shared SQLite repository per Streamlit server process."""
    return Database(DEFAULT_DB_PATH)


@st.cache_resource
def get_collector() -> BackgroundCollector:
    """Create the single background collector thread per Streamlit server process."""
    return BackgroundCollector(db=get_database())


def _format_session_label(session: SessionRecord, sample_count: int) -> str:
    demo_prefix = "[DEMO] " if session.is_demo and not session.process_name.startswith("[DEMO]") else ""
    children_tag = "+children" if session.include_children else "root-only"
    return (
        f"{demo_prefix}{session.process_name} (PID {session.target_pid}) · "
        f"{session.status} · {sample_count} samples · {session.interval_sec:g}s · "
        f"{children_tag} · {session.id}"
    )


def _render_metric_cards(session: SessionRecord, db: Database, growth_config: GrowthConfig) -> None:
    samples = db.get_session_samples(session.id, include_process_rows=False)
    stats = compute_session_stats(session, samples, growth_config=growth_config)

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric(
        "Samples",
        f"{stats.total_ticks}",
        delta=f"{stats.duration_sec:.1f}s elapsed",
        delta_color="off",
    )
    c2.metric(
        "CPU Avg / Peak",
        f"{stats.cpu.average:.1f}%" if stats.cpu.average is not None else "—",
        delta=f"Peak {stats.cpu.peak:.1f}%" if stats.cpu.peak is not None else "Waiting for sample",
        delta_color="off",
    )
    c3.metric(
        "CPU P95",
        f"{stats.cpu.p95:.1f}%" if stats.cpu.p95 is not None else "Not enough data",
        delta=f"Need >= {MIN_P95_SAMPLES} samples" if stats.cpu.p95 is None else "From recorded samples",
        delta_color="off",
    )
    c4.metric(
        "RSS Avg / Peak",
        f"{stats.rss_mib.average:.1f} MiB" if stats.rss_mib.average is not None else "—",
        delta=f"Peak {stats.rss_mib.peak:.1f} MiB" if stats.rss_mib.peak is not None else "—",
        delta_color="off",
    )
    c5.metric(
        "RSS P95",
        f"{stats.rss_mib.p95:.1f} MiB" if stats.rss_mib.p95 is not None else "Not enough data",
        delta=f"Gaps: {stats.gap_count} · Missing: {stats.missing_process_readings}",
        delta_color="off",
    )

    if stats.memory_growth.flagged:
        st.warning(f"**{stats.memory_growth.label}:** {stats.memory_growth.reason}")
    else:
        st.caption(f"Memory trend check: {stats.memory_growth.label} — {stats.memory_growth.reason}")

    if stats.monitor_cpu_avg is not None or stats.monitor_rss_mib_avg is not None:
        mon_cpu = f"{stats.monitor_cpu_avg:.2f}% avg ({stats.monitor_cpu_peak:.2f}% peak)" if stats.monitor_cpu_avg is not None else "—"
        mon_rss = f"{stats.monitor_rss_mib_avg:.1f} MiB avg ({stats.monitor_rss_mib_peak:.1f} MiB peak)" if stats.monitor_rss_mib_avg is not None else "—"
        st.caption(f"ProcessLens self-measurement overhead: CPU {mon_cpu} · RSS {mon_rss}")

    if session.include_children:
        st.caption(
            "Note: Combined child-process RSS sums each process's resident memory and can count shared memory pages more than once."
        )


def _render_session_charts_and_breakdown(
    session: SessionRecord,
    db: Database,
    growth_config: GrowthConfig,
    chart_key_prefix: str,
) -> None:
    samples = db.get_session_samples(session.id, include_process_rows=True)
    if not samples:
        st.info(
            "No samples recorded yet. The initial CPU priming reading is intentionally not saved; "
            f"the first sample arrives after {session.interval_sec:g}s."
        )
        return

    _render_metric_cards(session, db, growth_config)

    col_cpu, col_mem = st.columns(2)
    with col_cpu:
        st.plotly_chart(
            build_cpu_chart(session, samples),
            width="stretch",
            key=f"{chart_key_prefix}_cpu_{session.id}",
        )
    with col_mem:
        st.plotly_chart(
            build_memory_chart(session, samples),
            width="stretch",
            key=f"{chart_key_prefix}_mem_{session.id}",
        )

    latest = samples[-1]
    if latest.process_rows:
        st.markdown("**Latest Tick Process Breakdown**")
        breakdown_rows = [
            {
                "Role": pr.role,
                "PID": pr.pid,
                "PPID": pr.ppid if pr.ppid is not None else "—",
                "Name": pr.name,
                "CPU (%)": round(pr.cpu_percent, 2) if pr.cpu_percent is not None else None,
                "RSS (MiB)": round(pr.rss_bytes / BYTES_PER_MIB, 2) if pr.rss_bytes is not None else None,
                "VMS (MiB)": round(pr.vms_bytes / BYTES_PER_MIB, 2) if pr.vms_bytes is not None else None,
                "Status": pr.status,
                "Note": pr.error_message or "",
            }
            for pr in latest.process_rows
        ]
        st.dataframe(pd.DataFrame(breakdown_rows), width="stretch", hide_index=True)

    error_ticks = [s for s in samples if s.error_message]
    if error_ticks:
        with st.expander(f"Recorded sampling notices ({len(error_ticks)} tick(s))"):
            for err_s in error_ticks[-10:]:
                st.text(f"#{err_s.seq_no} ({err_s.recorded_at_utc}): {err_s.error_message}")


def _render_sidebar(db: Database, collector: BackgroundCollector) -> GrowthConfig:
    with st.sidebar:
        st.header("ProcessLens")
        st.caption("Local macOS process CPU & resident memory monitor. All data stays in local SQLite.")

        status = collector.get_status_snapshot()
        st.subheader("Collector Status")
        if status.active_session is not None:
            st.success(
                f"Active: {status.active_session.process_name} (PID {status.active_session.target_pid}) · "
                f"{status.active_session.status.upper()}"
            )
        else:
            st.info("Idle — no active monitoring session")

        st.caption(
            f"Background thread alive: {'Yes' if status.thread_alive else 'No'} · "
            f"Pending DB retries: {status.pending_retry_ticks}"
        )
        if status.last_error:
            st.error(status.last_error)

        st.divider()
        st.subheader("Memory Growth Heuristic")
        st.caption(
            "Flags 'Possible memory growth' (never called a leak) only when sustained across all thresholds:"
        )
        min_minutes = st.number_input(
            "Min observation duration (minutes)",
            min_value=1.0,
            max_value=240.0,
            value=float(DEFAULT_GROWTH_MIN_DURATION_SEC / 60.0),
            step=1.0,
        )
        min_mb = st.number_input(
            "Min sustained RSS rise (MiB)",
            min_value=1.0,
            max_value=10240.0,
            value=float(DEFAULT_GROWTH_MIN_MB),
            step=5.0,
        )
        min_pct = st.number_input(
            "Min sustained RSS rise (%)",
            min_value=1.0,
            max_value=500.0,
            value=float(DEFAULT_GROWTH_MIN_PERCENT),
            step=1.0,
        )
        growth_cfg = GrowthConfig(
            min_duration_sec=float(min_minutes) * 60.0,
            min_growth_mb=float(min_mb),
            min_growth_percent=float(min_pct),
        )

        st.divider()
        st.subheader("Demo Sample Data")
        st.caption("Load clearly labelled `[DEMO]` synthetic sessions to explore charts and comparisons.")
        if st.button("Load [DEMO] Sample Sessions", width="stretch"):
            try:
                created = create_demo_sessions(db, replace_existing=True)
                st.success(f"Loaded {len(created)} [DEMO] session(s).")
                st.rerun()
            except DatabaseError as exc:
                st.error(f"Could not load demo sessions: {exc}")

        return growth_cfg


def _render_live_tab(db: Database, collector: BackgroundCollector, growth_cfg: GrowthConfig) -> None:
    status = collector.get_status_snapshot()
    active = status.active_session

    st.subheader("Monitor Controls")
    if active is None:
        col_search, col_refresh = st.columns([4, 1])
        with col_search:
            query = st.text_input(
                "Search running macOS processes (name, PID, or command)",
                placeholder="e.g., python, Safari, node, 1234",
            )
        with col_refresh:
            st.write("")
            st.write("")
            if st.button("Refresh Process List", width="stretch"):
                st.session_state["process_snapshot"] = list_processes()

        if "process_snapshot" not in st.session_state:
            st.session_state["process_snapshot"] = list_processes()

        all_procs = st.session_state["process_snapshot"]
        filtered = filter_processes(all_procs, query)

        if not filtered:
            st.warning("No matching processes found. Try clearing the search filter or refreshing.")
        else:
            options = {
                f"{p.name} (PID {p.pid}) — {p.username or 'user'}": p for p in filtered[:250]
            }
            if len(filtered) > 250:
                st.caption(f"Showing first 250 of {len(filtered)} matching processes; refine search to narrow.")

            selected_label = st.selectbox("Select process (tracked by PID + creation time)", list(options.keys()))
            selected_proc = options[selected_label]
            if selected_proc.cmdline:
                st.caption(f"Command: `{selected_proc.cmdline[:240]}`")

            c_int, c_child, c_notes = st.columns([1, 1, 2])
            with c_int:
                interval_sec = st.number_input(
                    "Sampling interval (seconds)",
                    min_value=MIN_INTERVAL_SEC,
                    max_value=MAX_INTERVAL_SEC,
                    value=DEFAULT_INTERVAL_SEC,
                    step=0.5,
                )
            with c_child:
                st.write("")
                include_children = st.checkbox(
                    "Include child processes",
                    value=True,
                    help="Tracks recursive child processes spawned by the selected PID. Combined RSS can count shared pages multiple times.",
                )
            with c_notes:
                notes = st.text_input("Session note (optional)", placeholder="e.g., Idle vs heavy load run")

            if st.button("Start Monitoring", type="primary"):
                try:
                    cfg = SessionConfig(
                        target_pid=selected_proc.pid,
                        target_create_time=selected_proc.create_time,
                        process_name=selected_proc.name,
                        cmdline=selected_proc.cmdline,
                        include_children=include_children,
                        interval_sec=float(interval_sec),
                        notes=notes,
                    )
                    started = collector.start_session(cfg)
                    st.success(
                        f"Started session `{started.id}` for {started.process_name} (PID {started.target_pid})."
                    )
                    st.rerun()
                except (ValueError, ActiveSessionExistsError, ProcessNotFoundError, DatabaseError) as exc:
                    st.error(str(exc))
    else:
        st.info(
            f"**Active Session `{active.id}`**: `{active.process_name}` (PID {active.target_pid}, "
            f"created {active.target_create_time:.2f}) · Interval: {active.interval_sec:g}s · "
            f"Children: {'Included' if active.include_children else 'Excluded'} · "
            f"Status: **{active.status.upper()}**"
        )
        b_pause, b_stop, b_refresh = st.columns([1, 1, 2])
        with b_pause:
            if active.status == "running":
                if st.button("Pause", width="stretch"):
                    try:
                        collector.pause_session()
                        st.rerun()
                    except (InvalidSessionStateError, DatabaseError) as exc:
                        st.error(str(exc))
            else:
                if st.button("Resume", type="primary", width="stretch"):
                    try:
                        collector.resume_session()
                        st.rerun()
                    except (InvalidSessionStateError, ProcessNotFoundError, DatabaseError) as exc:
                        st.error(str(exc))
        with b_stop:
            if st.button("Stop Session", width="stretch"):
                try:
                    collector.stop_session()
                    st.rerun()
                except DatabaseError as exc:
                    st.error(str(exc))
        with b_refresh:
            st.caption(
                "Collection runs in the background thread even if you close this browser tab "
                "(as long as the Streamlit server remains running)."
            )

        poll_sec = max(1.0, min(5.0, float(active.interval_sec))) if active.status == "running" else None

        @st.fragment(run_every=poll_sec)
        def _live_charts_fragment() -> None:
            latest_session = db.get_session(active.id)
            if latest_session is None:
                return
            if latest_session.status not in ("running", "paused"):
                st.warning(
                    f"Session `{latest_session.id}` ended ({latest_session.status}: "
                    f"{latest_session.end_reason or 'stopped'}). Refreshing view..."
                )
            _render_session_charts_and_breakdown(
                latest_session,
                db=db,
                growth_config=growth_cfg,
                chart_key_prefix="live",
            )

        _live_charts_fragment()


def _render_history_tab(db: Database, collector: BackgroundCollector, growth_cfg: GrowthConfig) -> None:
    st.subheader("Saved Sessions")
    sessions = db.list_sessions(include_demo=True)
    if not sessions:
        st.info("No saved sessions yet. Start monitoring a process or load `[DEMO]` sample sessions from the sidebar.")
        return

    counts = db.get_session_sample_counts()
    table_rows = []
    for s in sessions:
        samples = db.get_session_samples(s.id, include_process_rows=False)
        stats = compute_session_stats(s, samples, growth_config=growth_cfg)
        table_rows.append(
            {
                "Session ID": s.id,
                "Type": "DEMO" if s.is_demo else "Real",
                "Process": s.process_name,
                "PID": s.target_pid,
                "Status": s.status,
                "End Reason": s.end_reason or "—",
                "Children": "Yes" if s.include_children else "No",
                "Interval (s)": s.interval_sec,
                "Samples": stats.total_ticks,
                "Duration (s)": round(stats.duration_sec, 1),
                "CPU Avg (%)": round(stats.cpu.average, 2) if stats.cpu.average is not None else None,
                "CPU P95 (%)": round(stats.cpu.p95, 2) if stats.cpu.p95 is not None else "Not enough data",
                "RSS Peak (MiB)": round(stats.rss_mib.peak, 2) if stats.rss_mib.peak is not None else None,
                "Memory Check": stats.memory_growth.label,
                "Started (UTC)": s.started_at_utc,
            }
        )
    st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)

    labels = {_format_session_label(s, counts.get(s.id, 0)): s for s in sessions}
    selected_label = st.selectbox("Inspect, export, or delete a session", list(labels.keys()))
    selected_session = labels[selected_label]

    col_dl, col_del = st.columns([2, 1])
    with col_dl:
        try:
            csv_data = export_session_csv(db, selected_session.id)
            st.download_button(
                label="Export Raw Per-Process CSV",
                data=csv_data,
                file_name=f"processlens_{selected_session.id}.csv",
                mime="text/csv",
                width="stretch",
            )
        except DatabaseError as exc:
            st.error(f"Export failed: {exc}")
    with col_del:
        active = collector.get_status_snapshot().active_session
        is_active_target = active is not None and active.id == selected_session.id
        if st.button("Delete Session", disabled=is_active_target, width="stretch"):
            try:
                db.delete_session(selected_session.id)
                st.success(f"Deleted session `{selected_session.id}`.")
                st.rerun()
            except (ActiveSessionExistsError, DatabaseError) as exc:
                st.error(str(exc))
        if is_active_target:
            st.caption("Stop the active session before deleting it.")

    st.divider()
    _render_session_charts_and_breakdown(
        selected_session,
        db=db,
        growth_config=growth_cfg,
        chart_key_prefix="history",
    )


def _render_compare_tab(db: Database, growth_cfg: GrowthConfig) -> None:
    st.subheader("Compare Sessions (Descriptive)")
    sessions = db.list_sessions(include_demo=True)
    if len(sessions) < 2:
        st.info("Record or load at least two sessions to compare them.")
        return

    counts = db.get_session_sample_counts()
    label_map = {_format_session_label(s, counts.get(s.id, 0)): s for s in sessions}
    default_selection = list(label_map.keys())[:2]
    chosen_labels = st.multiselect(
        "Select 2 or more sessions to compare",
        list(label_map.keys()),
        default=default_selection,
    )

    if len(chosen_labels) < 2:
        st.info("Select at least two sessions above.")
        return

    pairs = [
        (label_map[lbl], db.get_session_samples(label_map[lbl].id, include_process_rows=False))
        for lbl in chosen_labels
    ]
    comparison = compare_sessions(pairs, growth_config=growth_cfg)

    for warn in comparison.warnings:
        st.warning(warn)

    st.caption(comparison.disclaimer)

    comp_rows = [
        {
            "Session ID": st_item.session.id,
            "Demo": "Yes" if st_item.session.is_demo else "No",
            "Process": st_item.session.process_name,
            "PID": st_item.session.target_pid,
            "Status": st_item.session.status,
            "Duration (s)": round(st_item.duration_sec, 1),
            "Interval (s)": st_item.session.interval_sec,
            "Include Children": "Yes" if st_item.session.include_children else "No",
            "Logical CPUs": st_item.session.logical_cpu_count,
            "Samples": st_item.total_ticks,
            "Gaps": st_item.gap_count,
            "CPU Avg (%)": round(st_item.cpu.average, 2) if st_item.cpu.average is not None else None,
            "CPU Peak (%)": round(st_item.cpu.peak, 2) if st_item.cpu.peak is not None else None,
            "CPU P95 (%)": round(st_item.cpu.p95, 2) if st_item.cpu.p95 is not None else "Not enough data",
            "RSS Avg (MiB)": round(st_item.rss_mib.average, 2) if st_item.rss_mib.average is not None else None,
            "RSS Peak (MiB)": round(st_item.rss_mib.peak, 2) if st_item.rss_mib.peak is not None else None,
            "RSS P95 (MiB)": round(st_item.rss_mib.p95, 2) if st_item.rss_mib.p95 is not None else "Not enough data",
            "Memory Trend": st_item.memory_growth.label,
        }
        for st_item in comparison.summaries
    ]
    st.dataframe(pd.DataFrame(comp_rows), width="stretch", hide_index=True)

    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(
            build_comparison_overlay_chart(pairs, metric="cpu"),
            width="stretch",
            key="compare_cpu",
        )
    with c2:
        st.plotly_chart(
            build_comparison_overlay_chart(pairs, metric="rss"),
            width="stretch",
            key="compare_rss",
        )


def _render_metrics_tab() -> None:
    st.subheader("Metrics, Sources, Units & Limitations")
    for metric in METRIC_DEFINITIONS:
        with st.container(border=True):
            st.markdown(f"**{metric.name}**")
            st.caption(f"Unit: {metric.unit} · Source: `{metric.source}`")
            st.write(metric.description)

    st.subheader("Important Accuracy & Scope Notes")
    st.markdown(
        """
- **macOS Local Scope**: Designed for local macOS process observation. ProcessLens does **not** support Windows, does **not** measure battery or energy impact, and does **not** attempt to match Apple Activity Monitor identically (Activity Monitor uses different sampling windows and memory compression/footprint accounting such as `phys_footprint`).
- **CPU Percentage**: Follows `psutil` semantics where `100%` represents one logical CPU fully utilized. The initial priming call returns `0.0%` and is never saved.
- **Process Identity**: Processes are matched by `(pid, create_time)` so OS PID reuse cannot silently attach samples to an unrelated process.
- **Shared Memory Caveat**: When child processes are included, summing resident memory (`RSS`) across parent and children can count shared memory pages more than once.
- **Correlation Is Not Causation**: ProcessLens reports descriptive metrics only and never claims a process caused system slowness from correlation alone.
- **No Process Control & Local Privacy**: ProcessLens never sends signals, kills, or modifies monitored processes, and never transmits data to any external or cloud service.
        """
    )


def main() -> None:
    st.set_page_config(
        page_title="ProcessLens",
        page_icon="🔍",
        layout="wide",
    )

    try:
        db = get_database()
        collector = get_collector()
    except DatabaseError as exc:
        st.title("ProcessLens")
        st.error(f"Database initialization failed: {exc}")
        return

    st.title("ProcessLens")
    st.caption("Local macOS process CPU & resident memory monitoring dashboard (SQLite-backed, read-only)")

    status = collector.get_status_snapshot()
    if status.recovered_incomplete_on_startup > 0 and not st.session_state.get("ack_recovery"):
        st.warning(
            f"Recovered {status.recovered_incomplete_on_startup} session(s) that were active before the "
            "app restarted and marked them as `incomplete` while preserving all recorded samples."
        )
        if st.button("Dismiss recovery notice"):
            st.session_state["ack_recovery"] = True
            st.rerun()

    growth_cfg = _render_sidebar(db, collector)

    tab_live, tab_history, tab_compare, tab_metrics = st.tabs(
        ["Live Monitor", "Session History & Export", "Compare Sessions", "Metrics & Limits"]
    )
    with tab_live:
        _render_live_tab(db, collector, growth_cfg)
    with tab_history:
        _render_history_tab(db, collector, growth_cfg)
    with tab_compare:
        _render_compare_tab(db, growth_cfg)
    with tab_metrics:
        _render_metrics_tab()


if __name__ == "__main__":
    main()
