"""ProcessLens: local macOS app CPU & memory monitoring dashboard."""

from __future__ import annotations

import html
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from processlens.analytics import (
    build_plain_english_result,
    compare_sessions,
    compute_pair_comparison,
    compute_session_stats,
    format_duration_human,
)
from processlens.apps import discover_running_apps, filter_apps
from processlens.cache import IncrementalSessionStore
from processlens.charts import (
    build_compare_bars_chart,
    build_cpu_chart,
    build_memory_chart,
    build_top_helpers_chart,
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
    RunningApp,
    SessionConfig,
    SessionRecord,
)

DEFAULT_DB_PATH = Path(os.environ.get("PROCESSLENS_DB_PATH", "data/processlens.db"))

DARK_CARD_CSS = """
<style>
.block-container {
    max-width: 1360px;
    padding-top: 1.5rem;
    padding-bottom: 2.5rem;
}
.pl-header-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    margin-bottom: 0.75rem;
}
.pl-app-title {
    font-size: 1.55rem;
    font-weight: 700;
    color: #F9FAFB;
    margin: 0;
    line-height: 1.25;
}
.pl-subtitle {
    font-size: 0.9rem;
    color: #9CA3AF;
    margin: 0.15rem 0 0 0;
}
.pl-card {
    background: #111827;
    border: 1px solid #1F2937;
    border-radius: 10px;
    padding: 0.95rem 1.1rem;
    min-height: 92px;
    box-sizing: border-box;
}
.pl-card-label {
    font-size: 0.78rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #9CA3AF;
    margin-bottom: 0.35rem;
}
.pl-card-value {
    font-size: 1.65rem;
    font-weight: 700;
    color: #F9FAFB;
    line-height: 1.2;
    word-break: break-word;
}
.pl-card-sub {
    font-size: 0.8rem;
    color: #9CA3AF;
    margin-top: 0.25rem;
}
.pl-result-line {
    background: #111827;
    border-left: 3px solid #3B82F6;
    border-top: 1px solid #1F2937;
    border-right: 1px solid #1F2937;
    border-bottom: 1px solid #1F2937;
    border-radius: 8px;
    padding: 0.85rem 1rem;
    color: #E5E7EB;
    font-size: 0.96rem;
    margin: 0.75rem 0 0.9rem 0;
}
.pl-chart-heading {
    font-size: 0.95rem;
    font-weight: 600;
    color: #E5E7EB;
    margin: 0.85rem 0 0.15rem 0;
}
</style>
"""


@st.cache_resource
def get_database() -> Database:
    """Create the single shared SQLite repository per Streamlit server process."""
    return Database(DEFAULT_DB_PATH)


@st.cache_resource
def get_collector() -> BackgroundCollector:
    """Create the single background collector thread per Streamlit server process."""
    return BackgroundCollector(db=get_database())


def _render_card(label: str, value: str, sub: str = "") -> None:
    sub_html = f'<div class="pl-card-sub">{html.escape(sub)}</div>' if sub else ""
    st.markdown(
        (
            '<div class="pl-card">'
            f'<div class="pl-card-label">{html.escape(label)}</div>'
            f'<div class="pl-card-value">{html.escape(value)}</div>'
            f"{sub_html}"
            "</div>"
        ),
        unsafe_allow_html=True,
    )


def _format_run_label(session: SessionRecord, sample_count: int) -> str:
    demo_prefix = "[DEMO] " if session.is_demo and not session.process_name.startswith("[DEMO]") else ""
    return (
        f"{demo_prefix}{session.process_name} · {session.status} · "
        f"{sample_count} samples · {session.interval_sec:g}s · {session.id}"
    )


def _get_growth_config_from_state() -> GrowthConfig:
    min_minutes = float(st.session_state.get("growth_min_minutes", DEFAULT_GROWTH_MIN_DURATION_SEC / 60.0))
    min_mb = float(st.session_state.get("growth_min_mb", DEFAULT_GROWTH_MIN_MB))
    min_pct = float(st.session_state.get("growth_min_pct", DEFAULT_GROWTH_MIN_PERCENT))
    return GrowthConfig(
        min_duration_sec=min_minutes * 60.0,
        min_growth_mb=min_mb,
        min_growth_percent=min_pct,
    )


def _get_session_store() -> IncrementalSessionStore:
    store = st.session_state.get("incremental_session_store")
    if store is None:
        store = IncrementalSessionStore()
        st.session_state["incremental_session_store"] = store
    return store


def _render_session_view(
    session: SessionRecord,
    db: Database,
    growth_cfg: GrowthConfig,
    chart_key_prefix: str,
    is_live: bool = False,
) -> None:
    store = _get_session_store()
    samples, latest_process_rows, _ = store.get_session_data(db, session.id)
    stats = store.get_stats(session, samples, growth_cfg)

    latest = samples[-1] if samples else None
    use_uss = stats.memory_metric == "USS"
    mem_metric_label = "Private RAM (USS)" if use_uss else "Resident RAM (RSS fallback)"

    time_recorded = format_duration_human(stats.duration_sec) if samples else "0s"
    sample_sub = f"{stats.total_ticks} sample(s) · {session.interval_sec:g}s step"

    c1, c2, c3 = st.columns(3)
    if is_live:
        cpu_now = (
            f"{latest.combined_cpu_percent:.1f}%"
            if latest is not None and latest.combined_cpu_percent is not None
            else "—"
        )
        raw_mem_now = (
            (latest.combined_uss_bytes if use_uss else latest.combined_rss_bytes)
            if latest is not None
            else None
        )
        mem_now = f"{raw_mem_now / BYTES_PER_MIB:,.0f} MiB" if raw_mem_now is not None else "—"
        proc_sub = f"{latest.process_count} process(es)" if latest is not None else "Priming..."
        with c1:
            _render_card("CPU now", cpu_now, proc_sub)
        with c2:
            _render_card("Memory now", mem_now, mem_metric_label)
        with c3:
            _render_card("Time recorded", time_recorded, sample_sub)
    else:
        cpu_avg_txt = f"{stats.cpu.average:.1f}%" if stats.cpu.average is not None else "—"
        cpu_peak_sub = f"Peak {stats.cpu.peak:.1f}%" if stats.cpu.peak is not None else "No CPU samples"
        mem_avg_txt = f"{stats.rss_mib.average:,.0f} MiB" if stats.rss_mib.average is not None else "—"
        mem_peak_sub = (
            f"Peak {stats.rss_mib.peak:,.0f} MiB · {mem_metric_label}"
            if stats.rss_mib.peak is not None
            else mem_metric_label
        )
        with c1:
            _render_card("CPU average", cpu_avg_txt, cpu_peak_sub)
        with c2:
            _render_card("Memory average", mem_avg_txt, mem_peak_sub)
        with c3:
            _render_card("Time recorded", time_recorded, sample_sub)

    result_line = build_plain_english_result(stats)
    st.markdown(f'<div class="pl-result-line">{html.escape(result_line)}</div>', unsafe_allow_html=True)

    if not samples:
        st.info(
            "Waiting for the first sample. ProcessLens primes psutil without saving the initial 0.0% CPU reading; "
            f"data appears after {session.interval_sec:g}s."
        )
        return

    cpu_fig, mem_fig, helpers_fig = store.get_or_build_charts(
        session=session,
        ticks=samples,
        latest_process_rows=latest_process_rows,
        memory_metric=stats.memory_metric,
        build_cpu_fn=build_cpu_chart,
        build_mem_fn=build_memory_chart,
        build_helpers_fn=build_top_helpers_chart,
    )

    st.markdown('<div class="pl-chart-heading">CPU Usage (%)</div>', unsafe_allow_html=True)
    st.plotly_chart(
        cpu_fig,
        width="stretch",
        key=f"{chart_key_prefix}_cpu_{session.id}",
        config={"displayModeBar": False},
    )

    mem_heading = "Memory Usage (USS, MiB)" if use_uss else "Memory Usage (RSS fallback, MiB)"
    st.markdown(f'<div class="pl-chart-heading">{mem_heading}</div>', unsafe_allow_html=True)
    st.plotly_chart(
        mem_fig,
        width="stretch",
        key=f"{chart_key_prefix}_mem_{session.id}",
        config={"displayModeBar": False},
    )

    helpers_heading = (
        "Top 5 Helpers (Memory USS MiB)" if use_uss else "Top 5 Helpers (Memory RSS MiB)"
    )
    st.markdown(f'<div class="pl-chart-heading">{helpers_heading}</div>', unsafe_allow_html=True)
    if helpers_fig is not None:
        st.plotly_chart(
            helpers_fig,
            width="stretch",
            key=f"{chart_key_prefix}_helpers_{session.id}",
            config={"displayModeBar": False},
        )
    else:
        st.caption("No helper processes recorded in the latest tick.")

    with st.expander("Details", expanded=False):
        d1, d2, d3, d4 = st.columns(4)
        with d1:
            _render_card(
                "CPU P95",
                f"{stats.cpu.p95:.1f}%" if stats.cpu.p95 is not None else "Not enough data",
                f"Requires >= {MIN_P95_SAMPLES} samples" if stats.cpu.p95 is None else "Recorded samples",
            )
        with d2:
            _render_card(
                "Memory P95",
                f"{stats.rss_mib.p95:,.0f} MiB" if stats.rss_mib.p95 is not None else "Not enough data",
                mem_metric_label,
            )
        with d3:
            _render_card(
                "Gaps & Denied",
                f"{stats.gap_count} gaps",
                f"{stats.missing_process_readings} denied/unavailable reads",
            )
        with d4:
            mon_cpu = f"{stats.monitor_cpu_avg:.2f}%" if stats.monitor_cpu_avg is not None else "—"
            mon_rss = f"{stats.monitor_rss_mib_avg:.1f} MiB" if stats.monitor_rss_mib_avg is not None else "—"
            _render_card("Monitor Overhead", mon_cpu, f"Avg RSS {mon_rss}")

        st.caption(f"Memory trend check: {stats.memory_growth.label} — {stats.memory_growth.reason}")
        if session.include_children and not use_uss:
            st.caption(
                "Shared memory note: summing resident memory (RSS) across an app and its helpers can count shared memory pages more than once."
            )

        if latest_process_rows:
            st.markdown("**Latest Tick Process Table**")
            proc_table = pd.DataFrame(
                [
                    {
                        "Role": pr.role,
                        "PID": int(pr.pid),
                        "Name": str(pr.name),
                        "CPU (%)": round(float(pr.cpu_percent), 1) if pr.cpu_percent is not None else None,
                        "RSS (MiB)": round(float(pr.rss_bytes) / BYTES_PER_MIB, 1) if pr.rss_bytes is not None else None,
                        "USS (MiB)": round(float(pr.uss_bytes) / BYTES_PER_MIB, 1) if pr.uss_bytes is not None else None,
                        "Status": str(pr.status),
                        "Note": str(pr.error_message or ""),
                    }
                    for pr in latest_process_rows
                ]
            )
            st.dataframe(proc_table, width="stretch", hide_index=True)

        error_ticks = [s for s in samples if s.error_message]
        if error_ticks:
            st.markdown(f"**Sampling notices ({len(error_ticks)})**")
            for err_s in error_ticks[-8:]:
                st.text(f"#{err_s.seq_no} ({err_s.recorded_at_utc}): {err_s.error_message}")


def _render_home_table(db: Database, collector: BackgroundCollector) -> None:
    st.markdown("**Running macOS Apps**")
    st.caption(
        "Processes are grouped by `.app` bundle (including helpers). Safari WebKit processes without verified ownership are listed separately."
    )

    include_non_app = bool(st.session_state.get("show_non_app", False))
    if "home_proc_cache" not in st.session_state:
        st.session_state["home_proc_cache"] = {}
    if "home_apps" not in st.session_state or st.session_state.get("home_non_app_flag") != include_non_app:
        st.session_state["home_apps"] = discover_running_apps(
            proc_cache=st.session_state["home_proc_cache"],
            include_non_app=include_non_app,
            cold_prime_sleep=0.15,
        )
        st.session_state["home_non_app_flag"] = include_non_app

    col_search, col_interval, col_refresh = st.columns([4, 1.4, 1.1])
    with col_search:
        search_query = st.text_input(
            "Search running apps",
            placeholder="Filter by app name, bundle path, or PID...",
            label_visibility="collapsed",
        )
    with col_interval:
        interval_sec = st.number_input(
            "Interval (s)",
            min_value=MIN_INTERVAL_SEC,
            max_value=MAX_INTERVAL_SEC,
            value=DEFAULT_INTERVAL_SEC,
            step=0.5,
            label_visibility="collapsed",
            help="Sampling interval in seconds",
        )
    with col_refresh:
        if st.button("Refresh", width="stretch"):
            st.session_state["home_apps"] = discover_running_apps(
                proc_cache=st.session_state["home_proc_cache"],
                include_non_app=include_non_app,
                cold_prime_sleep=0.0,
            )

    apps: list[RunningApp] = st.session_state["home_apps"]
    filtered = filter_apps(apps, search_query)

    if not filtered:
        st.info("No matching running apps found. Clear the search filter or click Refresh.")
        return

    max_mem = max((a.total_rss_bytes / BYTES_PER_MIB for a in filtered), default=1.0)
    max_mem = max(max_mem, 100.0)
    max_cpu = max((a.total_cpu_percent for a in filtered), default=100.0)
    max_cpu = max(max_cpu, 100.0)

    df = pd.DataFrame(
        [
            {
                "App": a.display_name,
                "Processes": int(a.process_count),
                "Memory (MiB)": round(a.total_rss_bytes / BYTES_PER_MIB, 1),
                "CPU (%)": round(a.total_cpu_percent, 1),
                "Group": (
                    "WebKit (Unverified)"
                    if a.group_type == "webkit_group"
                    else ("App Bundle" if a.group_type == "app_bundle" else "Process")
                ),
            }
            for a in filtered
        ]
    )

    event = st.dataframe(
        df,
        width="stretch",
        height=400,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="home_apps_table",
        column_config={
            "App": st.column_config.TextColumn("App", width="large"),
            "Processes": st.column_config.NumberColumn("Processes", format="%d", width="small"),
            "Memory (MiB)": st.column_config.ProgressColumn(
                "Memory",
                format="%.0f MiB",
                min_value=0.0,
                max_value=float(round(max_mem, 0)),
                width="medium",
            ),
            "CPU (%)": st.column_config.ProgressColumn(
                "CPU",
                format="%.1f%%",
                min_value=0.0,
                max_value=float(round(max_cpu, 0)),
                width="medium",
            ),
            "Group": st.column_config.TextColumn("Grouping", width="small"),
        },
    )

    selected_rows = event.selection.rows if event and event.selection else []
    selected_app: RunningApp | None = (
        filtered[selected_rows[0]] if selected_rows and selected_rows[0] < len(filtered) else None
    )

    col_sel_info, col_rec_btn = st.columns([4, 1.3])
    with col_sel_info:
        if selected_app is not None:
            extra = f" · {selected_app.ownership_note}" if selected_app.ownership_note else ""
            st.markdown(
                f"Selected: **{selected_app.display_name}** "
                f"({selected_app.process_count} process(es), {selected_app.total_rss_bytes / BYTES_PER_MIB:,.0f} MiB){extra}"
            )
        else:
            st.caption("Select a row in the table above, then click **Record**.")
    with col_rec_btn:
        if st.button(
            "Record",
            type="primary",
            disabled=selected_app is None,
            width="stretch",
        ):
            assert selected_app is not None
            try:
                cfg = SessionConfig(
                    target_pid=selected_app.primary_pid,
                    target_create_time=selected_app.primary_create_time,
                    process_name=selected_app.display_name,
                    cmdline=selected_app.cmdline,
                    include_children=True,
                    interval_sec=float(interval_sec),
                    group_type=selected_app.group_type,
                    bundle_path=selected_app.bundle_path,
                )
                collector.start_session(cfg)
                st.rerun()
            except (ValueError, ActiveSessionExistsError, ProcessNotFoundError, DatabaseError) as exc:
                st.error(str(exc))


def _render_recording_view(
    active: SessionRecord,
    db: Database,
    collector: BackgroundCollector,
    growth_cfg: GrowthConfig,
) -> None:
    col_title, col_pause, col_stop = st.columns([5, 1.1, 1.1])
    with col_title:
        status_txt = "Recording" if active.status == "running" else "Paused"
        st.markdown(
            f'<h2 class="pl-app-title">{html.escape(active.process_name)}</h2>'
            f'<p class="pl-subtitle">{status_txt} · {active.interval_sec:g}s interval · Session {active.id}</p>',
            unsafe_allow_html=True,
        )
    with col_pause:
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
    with col_stop:
        if st.button("Stop", width="stretch"):
            try:
                stopped = collector.stop_session()
                if stopped is not None:
                    st.session_state["last_stopped_id"] = stopped.id
                st.rerun()
            except DatabaseError as exc:
                st.error(str(exc))

    poll_sec = max(1.0, min(5.0, float(active.interval_sec))) if active.status == "running" else None

    @st.fragment(run_every=poll_sec)
    def _live_fragment() -> None:
        latest_session = db.get_session(active.id)
        if latest_session is None:
            return
        if latest_session.status not in ("running", "paused"):
            st.warning(f"Session ended ({latest_session.status}: {latest_session.end_reason or 'stopped'}).")
        _render_session_view(
            latest_session,
            db=db,
            growth_cfg=growth_cfg,
            chart_key_prefix="live",
            is_live=True,
        )

    _live_fragment()


def _render_monitor_tab(db: Database, collector: BackgroundCollector, growth_cfg: GrowthConfig) -> None:
    status = collector.get_status_snapshot()
    if status.last_error:
        st.error(status.last_error)

    if status.active_session is not None:
        _render_recording_view(status.active_session, db, collector, growth_cfg)
    else:
        _render_home_table(db, collector)


def _render_compare_tab(db: Database, growth_cfg: GrowthConfig) -> None:
    sessions = db.list_sessions(include_demo=True)
    if len(sessions) < 2:
        st.info("Record at least two runs (or load `[DEMO]` runs under Advanced) to compare.")
        return

    counts = db.get_session_sample_counts()
    label_map = {_format_run_label(s, counts.get(s.id, 0)): s for s in sessions}
    labels = list(label_map.keys())

    col_a, col_b = st.columns(2)
    with col_a:
        label_a = st.selectbox("Run A (baseline)", labels, index=0, key="cmp_run_a")
    with col_b:
        default_b = 1 if len(labels) > 1 else 0
        label_b = st.selectbox("Run B (comparison)", labels, index=default_b, key="cmp_run_b")

    sess_a = label_map[label_a]
    sess_b = label_map[label_b]
    if sess_a.id == sess_b.id:
        st.info("Pick two different runs to compare.")
        return

    samples_a = db.get_session_samples(sess_a.id, include_process_rows=False)
    samples_b = db.get_session_samples(sess_b.id, include_process_rows=False)
    comparison = compare_sessions([(sess_a, samples_a), (sess_b, samples_b)], growth_config=growth_cfg)

    if comparison.warnings:
        bullets = "\n".join(f"- {w}" for w in comparison.warnings)
        st.warning(f"**Comparability warnings:**\n{bullets}")

    stats_a, stats_b = comparison.summaries[0], comparison.summaries[1]
    pair_rows = compute_pair_comparison(stats_a, stats_b)

    c1, c2, c3, c4 = st.columns(4)
    card_targets = [c1, c2, c3, c4]
    for col_widget, row in zip(card_targets, pair_rows[:4]):
        pct = row["pct_diff"]
        pct_txt = f"{pct:+.1f}% vs Run A" if isinstance(pct, (int, float)) else "N/A"
        val_b = row["run_b"]
        val_b_txt = f"{val_b:,.1f}" if isinstance(val_b, (int, float)) else "—"
        with col_widget:
            _render_card(str(row["metric"]), val_b_txt, f"Run A: {row['run_a']} · {pct_txt}")

    col_chart_cpu, col_chart_mem = st.columns(2)
    with col_chart_cpu:
        st.markdown('<div class="pl-chart-heading">CPU Comparison (%)</div>', unsafe_allow_html=True)
        st.plotly_chart(
            build_compare_bars_chart(stats_a, stats_b, metric="cpu"),
            width="stretch",
            key="cmp_bar_cpu",
            config={"displayModeBar": False},
        )
    with col_chart_mem:
        st.markdown('<div class="pl-chart-heading">Memory Comparison (MiB)</div>', unsafe_allow_html=True)
        st.plotly_chart(
            build_compare_bars_chart(stats_a, stats_b, metric="mem"),
            width="stretch",
            key="cmp_bar_mem",
            config={"displayModeBar": False},
        )

    diff_df = pd.DataFrame(
        [
            {
                "Metric": str(r["metric"]),
                "Run A": float(r["run_a"]) if r["run_a"] is not None else None,
                "Run B": float(r["run_b"]) if r["run_b"] is not None else None,
                "Difference (%)": (
                    "—"
                    if r["metric"] == "Duration (s)"
                    else (f"{r['pct_diff']:+.1f}%" if r["pct_diff"] is not None else "N/A")
                ),
            }
            for r in pair_rows
        ]
    )
    st.dataframe(diff_df, width="stretch", hide_index=True)
    st.caption(comparison.disclaimer)


def _render_saved_runs_tab(
    db: Database,
    collector: BackgroundCollector,
    growth_cfg: GrowthConfig,
) -> None:
    sessions = db.list_sessions(include_demo=True)
    if not sessions:
        st.info("No saved runs yet. Record an app on the Monitor tab or load `[DEMO]` runs under Advanced.")
        return

    counts = db.get_session_sample_counts()
    table_rows = []
    for s in sessions:
        samples = db.get_session_samples(s.id, include_process_rows=False)
        stats = compute_session_stats(s, samples, growth_config=growth_cfg)
        table_rows.append(
            {
                "Run ID": str(s.id),
                "App": str(s.process_name),
                "Type": "DEMO" if s.is_demo else "Recorded",
                "Status": str(s.status),
                "Samples": int(stats.total_ticks),
                "Duration (s)": round(float(stats.duration_sec), 1),
                "CPU Avg (%)": round(float(stats.cpu.average), 1) if stats.cpu.average is not None else None,
                "CPU P95 (%)": f"{stats.cpu.p95:.1f}%" if stats.cpu.p95 is not None else "Not enough data",
                "Memory Peak (MiB)": round(float(stats.rss_mib.peak), 1) if stats.rss_mib.peak is not None else None,
                "Started (UTC)": str(s.started_at_utc),
            }
        )
    st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)

    labels = {_format_run_label(s, counts.get(s.id, 0)): s for s in sessions}
    selected_label = st.selectbox("Inspect, export, or delete a saved run", list(labels.keys()))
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
        if st.button("Delete Run", disabled=is_active_target, width="stretch"):
            try:
                db.delete_session(selected_session.id)
                _get_session_store().invalidate(selected_session.id)
                st.success(f"Deleted run `{selected_session.id}`.")
                st.rerun()
            except (ActiveSessionExistsError, DatabaseError) as exc:
                st.error(str(exc))

    st.divider()
    _render_session_view(
        selected_session,
        db=db,
        growth_cfg=growth_cfg,
        chart_key_prefix="saved",
        is_live=False,
    )


def _render_advanced_tab(db: Database, collector: BackgroundCollector) -> None:
    col_thresh, col_demo = st.columns(2)
    with col_thresh:
        st.markdown("**Memory Growth Heuristic Thresholds**")
        st.caption(
            "Flags 'Possible memory growth' (never called a leak) only when sustained across all thresholds."
        )
        st.number_input(
            "Minimum duration (minutes)",
            min_value=1.0,
            max_value=240.0,
            value=float(st.session_state.get("growth_min_minutes", DEFAULT_GROWTH_MIN_DURATION_SEC / 60.0)),
            step=1.0,
            key="growth_min_minutes",
        )
        st.number_input(
            "Minimum sustained memory rise (MiB)",
            min_value=1.0,
            max_value=10240.0,
            value=float(st.session_state.get("growth_min_mb", DEFAULT_GROWTH_MIN_MB)),
            step=5.0,
            key="growth_min_mb",
        )
        st.number_input(
            "Minimum sustained memory rise (%)",
            min_value=1.0,
            max_value=500.0,
            value=float(st.session_state.get("growth_min_pct", DEFAULT_GROWTH_MIN_PERCENT)),
            step=1.0,
            key="growth_min_pct",
        )

    with col_demo:
        st.markdown("**Demo Data & Discovery**")
        st.caption("Load clearly labelled `[DEMO]` sample runs to test charts and comparisons.")
        if st.button("Load [DEMO] Sample Runs", width="stretch"):
            try:
                created = create_demo_sessions(db, replace_existing=True)
                store = _get_session_store()
                for d in created:
                    store.invalidate(d.id)
                st.success(f"Loaded {len(created)} `[DEMO]` run(s).")
                st.rerun()
            except DatabaseError as exc:
                st.error(f"Could not load demo runs: {exc}")

        st.checkbox(
            "Show non-.app background/CLI processes on Home",
            value=bool(st.session_state.get("show_non_app", False)),
            key="show_non_app",
        )

        status = collector.get_status_snapshot()
        st.caption(
            f"Background thread alive: {'Yes' if status.thread_alive else 'No'} · "
            f"Pending DB retries: {status.pending_retry_ticks}"
        )

    st.divider()
    st.markdown("**Metrics, Sources & Limits**")
    for metric in METRIC_DEFINITIONS:
        with st.container(border=True):
            st.markdown(f"**{metric.name}**")
            st.caption(f"Unit: {metric.unit} · Source: `{metric.source}`")
            st.write(metric.description)

    st.caption(
        "macOS local only · No Windows support · No GPU, disk, network, sensor, or battery monitoring · "
        "Does not match Activity Monitor identically · Never controls monitored processes."
    )


def main() -> None:
    st.set_page_config(page_title="ProcessLens", page_icon="🔍", layout="wide")
    st.markdown(DARK_CARD_CSS, unsafe_allow_html=True)

    try:
        db = get_database()
        collector = get_collector()
    except DatabaseError as exc:
        st.title("ProcessLens")
        st.error(f"Database initialization failed: {exc}")
        return

    st.title("ProcessLens")
    st.caption("Record one macOS app's CPU & memory and compare two runs locally.")

    status = collector.get_status_snapshot()
    if status.recovered_incomplete_on_startup > 0 and not st.session_state.get("ack_recovery"):
        st.warning(
            f"Recovered {status.recovered_incomplete_on_startup} interrupted run(s) from before app restart "
            "and marked them `incomplete` with all data kept."
        )
        if st.button("Dismiss notice"):
            st.session_state["ack_recovery"] = True
            st.rerun()

    growth_cfg = _get_growth_config_from_state()
    tab_monitor, tab_compare, tab_saved, tab_advanced = st.tabs(
        ["Monitor", "Compare", "Saved Runs", "Advanced"]
    )
    with tab_monitor:
        _render_monitor_tab(db, collector, growth_cfg)
    with tab_compare:
        _render_compare_tab(db, growth_cfg)
    with tab_saved:
        _render_saved_runs_tab(db, collector, growth_cfg)
    with tab_advanced:
        _render_advanced_tab(db, collector)


if __name__ == "__main__":
    main()
