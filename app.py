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
from processlens.theme import SPACING, build_nav_active_css, build_streamlit_css

NAV_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("monitor", "Monitor", "Record an app’s CPU & memory"),
    ("compare", "Compare", "See what changed between runs"),
    ("saved", "Saved Runs", "Review and export recordings"),
    ("advanced", "Advanced", "Tune monitoring and load demos"),
)

DEFAULT_DB_PATH = Path(os.environ.get("PROCESSLENS_DB_PATH", "data/processlens.db"))


@st.cache_resource
def get_database() -> Database:
    """Create the single shared SQLite repository per Streamlit server process."""
    return Database(DEFAULT_DB_PATH)


@st.cache_resource
def get_collector() -> BackgroundCollector:
    """Create the single background collector thread per Streamlit server process."""
    return BackgroundCollector(db=get_database())


def _render_card(label: str, value: str, sub: str = "", pill_class: str = "") -> None:
    sub_html = f'<div class="pl-card-sub">{html.escape(sub)}</div>' if sub else ""
    label_cls = f"pl-pill {pill_class}" if pill_class else "pl-card-label"
    st.markdown(
        (
            '<div class="pl-card">'
            f'<div class="{label_cls}">{html.escape(label)}</div>'
            f'<div class="pl-card-value">{html.escape(value)}</div>'
            f"{sub_html}"
            "</div>"
        ),
        unsafe_allow_html=True,
    )


def _render_metric_strip(cells: list[tuple[str, str, str, str]], compact: bool = False) -> None:
    """Render one unified multi-column metric strip with vertical dividers and small pill labels."""
    strip_cls = "pl-metric-strip pl-metric-strip--compact" if compact else "pl-metric-strip"
    inner_parts: list[str] = []
    for pill_class, label, value, sub in cells:
        sub_html = f'<div class="pl-card-sub">{html.escape(sub)}</div>' if sub else ""
        inner_parts.append(
            '<div class="pl-metric-cell">'
            f'<div class="pl-pill {pill_class}">{html.escape(label)}</div>'
            f'<div class="pl-card-value">{html.escape(value)}</div>'
            f"{sub_html}"
            "</div>"
        )
    st.markdown(
        f'<div class="{strip_cls}" style="--pl-cols:{len(cells)};">{"".join(inner_parts)}</div>',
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


def _get_theme_mode() -> str:
    return "light" if st.session_state.get("light_theme_toggle", False) else "dark"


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
        _render_metric_strip(
            [
                ("pl-pill-cpu", "CPU now", cpu_now, proc_sub),
                ("pl-pill-mem", "Memory now", mem_now, mem_metric_label),
                ("pl-pill-warn", "Time recorded", time_recorded, sample_sub),
            ]
        )
    else:
        cpu_avg_txt = f"{stats.cpu.average:.1f}%" if stats.cpu.average is not None else "—"
        cpu_peak_sub = f"Peak {stats.cpu.peak:.1f}%" if stats.cpu.peak is not None else "No CPU samples"
        mem_avg_txt = f"{stats.rss_mib.average:,.0f} MiB" if stats.rss_mib.average is not None else "—"
        mem_peak_sub = (
            f"Peak {stats.rss_mib.peak:,.0f} MiB · {mem_metric_label}"
            if stats.rss_mib.peak is not None
            else mem_metric_label
        )
        _render_metric_strip(
            [
                ("pl-pill-cpu", "CPU average", cpu_avg_txt, cpu_peak_sub),
                ("pl-pill-mem", "Memory average", mem_avg_txt, mem_peak_sub),
                ("pl-pill-warn", "Time recorded", time_recorded, sample_sub),
            ]
        )

    result_line = build_plain_english_result(stats)
    st.markdown(f'<div class="pl-result-line">{html.escape(result_line)}</div>', unsafe_allow_html=True)

    theme_mode = _get_theme_mode()
    if samples:
        cpu_fig, mem_fig, helpers_fig = store.get_or_build_charts(
            session=session,
            ticks=samples,
            latest_process_rows=latest_process_rows,
            memory_metric=stats.memory_metric,
            build_cpu_fn=lambda s, t: build_cpu_chart(s, t, theme_mode=theme_mode),
            build_mem_fn=lambda s, t, memory_metric="RSS": build_memory_chart(
                s, t, memory_metric=memory_metric, theme_mode=theme_mode
            ),
            build_helpers_fn=lambda rows, memory_metric="RSS": build_top_helpers_chart(
                rows, memory_metric=memory_metric, theme_mode=theme_mode
            ),
            theme_mode=theme_mode,
        )
    else:
        cpu_fig, mem_fig, helpers_fig = None, None, None

    col_cpu, col_mem = st.columns(2)
    with col_cpu:
        with st.container(border=True, key=f"pl_chart_card_{chart_key_prefix}_cpu_{session.id}"):
            st.markdown('<div class="pl-chart-card-title">CPU Usage (%)</div>', unsafe_allow_html=True)
            if cpu_fig is not None:
                st.plotly_chart(
                    cpu_fig,
                    width="stretch",
                    height=300,
                    theme=None,
                    key=f"{chart_key_prefix}_cpu_{session.id}",
                    config={"displayModeBar": False},
                )
            else:
                st.markdown('<div class="pl-empty-chart">Collecting data...</div>', unsafe_allow_html=True)

    mem_heading = "Memory Usage (USS, MiB)" if use_uss else "Memory Usage (RSS fallback, MiB)"
    with col_mem:
        with st.container(border=True, key=f"pl_chart_card_{chart_key_prefix}_mem_{session.id}"):
            st.markdown(f'<div class="pl-chart-card-title">{mem_heading}</div>', unsafe_allow_html=True)
            if mem_fig is not None:
                st.plotly_chart(
                    mem_fig,
                    width="stretch",
                    height=300,
                    theme=None,
                    key=f"{chart_key_prefix}_mem_{session.id}",
                    config={"displayModeBar": False},
                )
            else:
                st.markdown('<div class="pl-empty-chart">Collecting data...</div>', unsafe_allow_html=True)

    helpers_heading = (
        "Top 5 Helpers (Memory USS MiB)" if use_uss else "Top 5 Helpers (Memory RSS MiB)"
    )
    with st.container(border=True, key=f"pl_chart_card_{chart_key_prefix}_helpers_{session.id}"):
        st.markdown(f'<div class="pl-chart-card-title">{helpers_heading}</div>', unsafe_allow_html=True)
        if helpers_fig is not None:
            st.plotly_chart(
                helpers_fig,
                width="stretch",
                height=240,
                theme=None,
                key=f"{chart_key_prefix}_helpers_{session.id}",
                config={"displayModeBar": False},
            )
        else:
            empty_msg = "Collecting data..." if not samples else "No helper processes recorded in the latest tick."
            st.markdown(f'<div class="pl-empty-chart">{empty_msg}</div>', unsafe_allow_html=True)

    if not samples:
        return

    with st.expander("Details", expanded=False):
        mon_cpu = f"{stats.monitor_cpu_avg:.2f}%" if stats.monitor_cpu_avg is not None else "—"
        mon_rss = f"{stats.monitor_rss_mib_avg:.1f} MiB" if stats.monitor_rss_mib_avg is not None else "—"
        _render_metric_strip(
            [
                (
                    "pl-pill-cpu",
                    "CPU P95",
                    f"{stats.cpu.p95:.1f}%" if stats.cpu.p95 is not None else "Not enough data",
                    f"Requires >= {MIN_P95_SAMPLES} samples" if stats.cpu.p95 is None else "Recorded samples",
                ),
                (
                    "pl-pill-mem",
                    "Memory P95",
                    f"{stats.rss_mib.p95:,.0f} MiB" if stats.rss_mib.p95 is not None else "Not enough data",
                    mem_metric_label,
                ),
                (
                    "pl-pill-warn",
                    "Gaps & Denied",
                    f"{stats.gap_count} gaps",
                    f"{stats.missing_process_readings} denied/unavailable reads",
                ),
                (
                    "pl-pill-purple",
                    "Monitor Overhead",
                    mon_cpu,
                    f"Avg RSS {mon_rss}",
                ),
            ],
            compact=True,
        )

        st.caption(f"Memory trend check: {stats.memory_growth.label} — {stats.memory_growth.reason}")
        if session.include_children and not use_uss:
            st.caption(
                "Shared memory note: summing resident memory (RSS) across an app and its helpers can count shared memory pages more than once."
            )

        if latest_process_rows:
            st.markdown("**Latest Tick Process Table**")
            proc_rows_html: list[str] = []
            for pr in latest_process_rows:
                cpu_cell = f"{float(pr.cpu_percent):.1f}" if pr.cpu_percent is not None else "—"
                rss_cell = f"{float(pr.rss_bytes) / BYTES_PER_MIB:.1f}" if pr.rss_bytes is not None else "None"
                uss_cell = f"{float(pr.uss_bytes) / BYTES_PER_MIB:.1f}" if pr.uss_bytes is not None else "None"
                proc_rows_html.append(
                    "<tr>"
                    f"<td>{html.escape(str(pr.role))}</td>"
                    f'<td class="num">{int(pr.pid)}</td>'
                    f"<td>{html.escape(str(pr.name))}</td>"
                    f'<td class="num">{cpu_cell}</td>'
                    f'<td class="num">{rss_cell}</td>'
                    f'<td class="num">{uss_cell}</td>'
                    f"<td>{html.escape(str(pr.status))}</td>"
                    f"<td>{html.escape(str(pr.error_message or ''))}</td>"
                    "</tr>"
                )
            st.markdown(
                '<div class="pl-data-table-wrap">'
                '<table class="pl-data-table" aria-label="Latest tick process breakdown">'
                "<thead><tr>"
                "<th>Role</th>"
                '<th class="num">PID</th>'
                "<th>Name</th>"
                '<th class="num">CPU (%)</th>'
                '<th class="num">RSS (MiB)</th>'
                '<th class="num">USS (MiB)</th>'
                "<th>Status</th>"
                "<th>Note</th>"
                "</tr></thead>"
                f"<tbody>{''.join(proc_rows_html)}</tbody>"
                "</table></div>",
                unsafe_allow_html=True,
            )

        error_ticks = [s for s in samples if s.error_message]
        if error_ticks:
            st.markdown(f"**Sampling notices ({len(error_ticks)})**")
            for err_s in error_ticks[-8:]:
                st.text(f"#{err_s.seq_no} ({err_s.recorded_at_utc}): {err_s.error_message}")


def _render_home_table(db: Database, collector: BackgroundCollector) -> None:
    st.markdown('<h2 class="pl-page-title">Running macOS Apps</h2>', unsafe_allow_html=True)
    st.markdown(
        '<p class="pl-page-subtitle">Processes are grouped by .app bundle (including helpers).</p>',
        unsafe_allow_html=True,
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

    col_search, col_interval_label, col_interval, col_refresh = st.columns(
        [4.5, 1.35, 1.25, 0.95],
        vertical_alignment="center",
    )
    with col_search:
        search_query = st.text_input(
            "Search running apps",
            placeholder="Search by app name, bundle path, or PID",
            label_visibility="collapsed",
        )
    with col_interval_label:
        st.markdown('<div class="pl-inline-label">Refresh interval (s)</div>', unsafe_allow_html=True)
    with col_interval:
        interval_sec = st.number_input(
            "Refresh interval (s)",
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

    def _app_identity(app_obj: RunningApp) -> str:
        return f"{app_obj.primary_pid}:{app_obj.primary_create_time:.6f}:{app_obj.display_name}"

    def _on_app_checkbox_change(target_id: str, target_key: str) -> None:
        checked = bool(st.session_state.get(target_key, False))
        if checked:
            st.session_state["home_selected_app_id"] = target_id
            for k in list(st.session_state.keys()):
                if str(k).startswith("home_app_chk_") and k != target_key:
                    st.session_state[k] = False
        elif st.session_state.get("home_selected_app_id") == target_id:
            st.session_state["home_selected_app_id"] = None

    selected_id = st.session_state.get("home_selected_app_id")
    filtered_ids = {_app_identity(a): a for a in filtered}
    if selected_id not in filtered_ids:
        selected_id = None

    with st.container(border=False, key="home_apps_box"):
        st.markdown(
            '<div class="pl-apps-header">'
            "<div></div>"
            "<div>App</div>"
            '<div class="num">Processes</div>'
            "<div>Memory</div>"
            "<div>CPU</div>"
            "<div>Grouping</div>"
            "</div>",
            unsafe_allow_html=True,
        )
        for app_item in filtered:
            aid = _app_identity(app_item)
            chk_key = f"home_app_chk_{app_item.primary_pid}_{int(app_item.primary_create_time * 1000)}_{app_item.group_type}"
            is_sel = aid == selected_id
            st.session_state[chk_key] = is_sel

            mem_mib = float(app_item.total_rss_bytes) / BYTES_PER_MIB
            cpu_pct = float(app_item.total_cpu_percent)
            mem_fill = max(1.5 if mem_mib > 0 else 0.0, min(100.0, (mem_mib / max_mem) * 100.0))
            cpu_fill = max(1.5 if cpu_pct > 0 else 0.0, min(100.0, (cpu_pct / max_cpu) * 100.0))
            grp_txt = (
                "WebKit (Unverified)"
                if app_item.group_type == "webkit_group"
                else ("App Bundle" if app_item.group_type == "app_bundle" else "Process")
            )

            col_chk, col_data = st.columns([0.05, 0.95], gap="small", vertical_alignment="center")
            with col_chk:
                st.checkbox(
                    f"Select {app_item.display_name}",
                    key=chk_key,
                    label_visibility="collapsed",
                    on_change=_on_app_checkbox_change,
                    args=(aid, chk_key),
                )
            with col_data:
                st.markdown(
                    '<div class="pl-app-row-grid">'
                    f'<div class="pl-app-name" title="{html.escape(app_item.display_name)}">{html.escape(app_item.display_name)}</div>'
                    f'<div class="pl-app-proc">{int(app_item.process_count)}</div>'
                    '<div class="pl-bar-cell">'
                    f'<div class="pl-bar-track"><div class="pl-bar-fill pl-bar-fill--mem" style="width:{mem_fill:.1f}%"></div></div>'
                    f'<span class="pl-bar-val">{mem_mib:,.0f} MiB</span>'
                    "</div>"
                    '<div class="pl-bar-cell">'
                    f'<div class="pl-bar-track"><div class="pl-bar-fill pl-bar-fill--cpu" style="width:{cpu_fill:.1f}%"></div></div>'
                    f'<span class="pl-bar-val">{cpu_pct:.1f}%</span>'
                    "</div>"
                    f'<div class="pl-app-group">{html.escape(grp_txt)}</div>'
                    "</div>",
                    unsafe_allow_html=True,
                )

    selected_app: RunningApp | None = filtered_ids.get(selected_id) if selected_id else None

    col_sel_info, col_rec_btn = st.columns([5, 1.15], vertical_alignment="center")
    with col_sel_info:
        if selected_app is not None:
            extra = f" · {selected_app.ownership_note}" if selected_app.ownership_note else ""
            st.markdown(
                f"Selected: **{selected_app.display_name}** "
                f"({selected_app.process_count} process(es), {selected_app.total_rss_bytes / BYTES_PER_MIB:,.0f} MiB){extra}"
            )
        else:
            st.caption("Select an app above to start recording.")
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
    col_title, col_pause, col_stop = st.columns([5, 1.15, 1.15], vertical_alignment="center")
    with col_title:
        status_txt = "Recording" if active.status == "running" else "Paused"
        st.markdown(
            f'<h2 class="pl-page-title" style="margin:0 !important;">{html.escape(active.process_name)}</h2>'
            f'<p class="pl-section-sub" style="margin:4px 0 0 0 !important;">{status_txt} · {active.interval_sec:g}s interval · Session {active.id}</p>',
            unsafe_allow_html=True,
        )
    with col_pause:
        if active.status == "running":
            if st.button("Pause", key="recording_pause_btn", width="stretch"):
                try:
                    collector.pause_session()
                    st.rerun()
                except (InvalidSessionStateError, DatabaseError) as exc:
                    st.error(str(exc))
        else:
            if st.button("Resume", key="recording_resume_btn", type="primary", width="stretch"):
                try:
                    collector.resume_session()
                    st.rerun()
                except (InvalidSessionStateError, ProcessNotFoundError, DatabaseError) as exc:
                    st.error(str(exc))
    with col_stop:
        if st.button("Stop", key="recording_stop_btn", width="stretch"):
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
    st.markdown('<h2 class="pl-page-title">Compare runs</h2>', unsafe_allow_html=True)
    st.markdown(
        '<p class="pl-page-subtitle">Compare CPU and memory across two recorded or demo runs.</p>',
        unsafe_allow_html=True,
    )

    sessions = db.list_sessions(include_demo=True)
    if len(sessions) < 2:
        st.info("Record at least two runs (or load `[DEMO]` runs under Advanced) to compare.")
        return

    counts = db.get_session_sample_counts()
    label_map = {_format_run_label(s, counts.get(s.id, 0)): s for s in sessions}
    labels = list(label_map.keys())

    col_a, col_b = st.columns(2)
    with col_a:
        with st.container(border=True, key="cmp_box_a"):
            st.markdown('<div class="pl-cmp-badge pl-cmp-badge--a">Run A (baseline)</div>', unsafe_allow_html=True)
            label_a = st.selectbox(
                "Run A (baseline)",
                labels,
                index=0,
                key="cmp_run_a",
                label_visibility="collapsed",
            )
    with col_b:
        with st.container(border=True, key="cmp_box_b"):
            st.markdown('<div class="pl-cmp-badge pl-cmp-badge--b">Run B (comparison)</div>', unsafe_allow_html=True)
            default_b = 1 if len(labels) > 1 else 0
            label_b = st.selectbox(
                "Run B (comparison)",
                labels,
                index=default_b,
                key="cmp_run_b",
                label_visibility="collapsed",
            )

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
        st.warning(f"**Comparability warnings**\n\n{bullets}")

    stats_a, stats_b = comparison.summaries[0], comparison.summaries[1]
    pair_rows = compute_pair_comparison(stats_a, stats_b)

    pill_classes = ("pl-pill-cpu", "pl-pill-cpu", "pl-pill-mem", "pl-pill-mem")
    c1, c2, c3, c4 = st.columns(4)
    card_targets = [c1, c2, c3, c4]
    for col_widget, row, pill_cls in zip(card_targets, pair_rows[:4], pill_classes):
        pct = row["pct_diff"]
        pct_txt = f"{pct:+.1f}% vs Run A" if isinstance(pct, (int, float)) else "N/A"
        val_b = row["run_b"]
        val_b_txt = f"{val_b:,.1f}" if isinstance(val_b, (int, float)) else "—"
        with col_widget:
            _render_card(str(row["metric"]), val_b_txt, f"Run A: {row['run_a']} · {pct_txt}", pill_class=pill_cls)

    theme_mode = _get_theme_mode()
    col_chart_cpu, col_chart_mem = st.columns(2)
    with col_chart_cpu:
        with st.container(border=True, key="pl_chart_card_cmp_cpu"):
            st.markdown('<div class="pl-chart-card-title">CPU Comparison (%)</div>', unsafe_allow_html=True)
            st.plotly_chart(
                build_compare_bars_chart(stats_a, stats_b, metric="cpu", theme_mode=theme_mode),
                width="stretch",
                height=290,
                theme=None,
                key="cmp_bar_cpu",
                config={"displayModeBar": False},
            )
    with col_chart_mem:
        with st.container(border=True, key="pl_chart_card_cmp_mem"):
            st.markdown('<div class="pl-chart-card-title">Memory Comparison (MiB)</div>', unsafe_allow_html=True)
            st.plotly_chart(
                build_compare_bars_chart(stats_a, stats_b, metric="mem", theme_mode=theme_mode),
                width="stretch",
                height=290,
                theme=None,
                key="cmp_bar_mem",
                config={"displayModeBar": False},
            )

    table_rows_html: list[str] = []
    for r in pair_rows:
        metric_txt = html.escape(str(r["metric"]))
        run_a_txt = html.escape(f"{float(r['run_a']):,.2f}".rstrip("0").rstrip(".")) if r["run_a"] is not None else "—"
        run_b_txt = html.escape(f"{float(r['run_b']):,.2f}".rstrip("0").rstrip(".")) if r["run_b"] is not None else "—"
        diff_txt = (
            "—"
            if r["metric"] == "Duration (s)"
            else (f"{r['pct_diff']:+.1f}%" if r["pct_diff"] is not None else "N/A")
        )
        table_rows_html.append(
            "<tr>"
            f"<td>{metric_txt}</td>"
            f'<td class="num">{run_a_txt}</td>'
            f'<td class="num">{run_b_txt}</td>'
            f'<td class="num">{html.escape(diff_txt)}</td>'
            "</tr>"
        )
    st.markdown(
        '<div class="pl-data-table-wrap">'
        '<table class="pl-data-table" aria-label="Detailed run comparison">'
        "<thead><tr>"
        "<th>Metric</th>"
        '<th class="num">Run A</th>'
        '<th class="num">Run B</th>'
        '<th class="num">Difference (%)</th>'
        "</tr></thead>"
        f"<tbody>{''.join(table_rows_html)}</tbody>"
        "</table></div>",
        unsafe_allow_html=True,
    )
    st.caption(comparison.disclaimer)


def _render_saved_runs_tab(
    db: Database,
    collector: BackgroundCollector,
    growth_cfg: GrowthConfig,
) -> None:
    st.markdown('<h2 class="pl-page-title">Saved Runs</h2>', unsafe_allow_html=True)
    st.markdown(
        '<p class="pl-page-subtitle">Inspect a recording, export its raw per-process data, or delete it.</p>',
        unsafe_allow_html=True,
    )

    sessions = db.list_sessions(include_demo=True)
    if not sessions:
        st.info("No saved runs yet. Record an app on the Monitor tab or load `[DEMO]` runs under Advanced.")
        return

    counts = db.get_session_sample_counts()
    labels_by_id = {s.id: _format_run_label(s, counts.get(s.id, 0)) for s in sessions}
    sessions_by_label = {lbl: s for s, lbl in zip(sessions, labels_by_id.values())}
    label_list = list(labels_by_id.values())

    active_id = str(st.session_state.get("saved_selected_id", ""))
    if active_id not in labels_by_id:
        active_id = sessions[0].id
        st.session_state["saved_selected_id"] = active_id

    if st.session_state.get("saved_run_picker") not in sessions_by_label:
        st.session_state["saved_run_picker"] = labels_by_id[active_id]
    else:
        active_id = sessions_by_label[st.session_state["saved_run_picker"]].id
        st.session_state["saved_selected_id"] = active_id

    saved_rows_html: list[str] = []
    for s in sessions:
        samples = db.get_session_samples(s.id, include_process_rows=False)
        stats = compute_session_stats(s, samples, growth_config=growth_cfg)
        row_cls = ' class="is-selected"' if s.id == active_id else ""
        dur_txt = f"{round(float(stats.duration_sec), 1):g}"
        cpu_avg_txt = f"{stats.cpu.average:.1f}" if stats.cpu.average is not None else "—"
        cpu_p95_txt = f"{stats.cpu.p95:.1f}%" if stats.cpu.p95 is not None else "Not enough data"
        mem_pk_txt = f"{stats.rss_mib.peak:.1f}" if stats.rss_mib.peak is not None else "—"
        run_type = "DEMO" if s.is_demo else "Recorded"
        saved_rows_html.append(
            f"<tr{row_cls}>"
            f"<td>{html.escape(str(s.id))}</td>"
            f"<td>{html.escape(str(s.process_name))}</td>"
            f"<td>{html.escape(run_type)}</td>"
            f"<td>{html.escape(str(s.status))}</td>"
            f'<td class="num">{int(stats.total_ticks)}</td>'
            f'<td class="num">{dur_txt}</td>'
            f'<td class="num">{cpu_avg_txt}</td>'
            f'<td class="num">{html.escape(cpu_p95_txt)}</td>'
            f'<td class="num">{mem_pk_txt}</td>'
            f"<td>{html.escape(str(s.started_at_utc))}</td>"
            "</tr>"
        )
    st.markdown(
        '<div class="pl-data-table-wrap">'
        '<table class="pl-data-table" aria-label="Saved runs table">'
        "<thead><tr>"
        "<th>Run ID</th>"
        "<th>App</th>"
        "<th>Type</th>"
        "<th>Status</th>"
        '<th class="num">Samples</th>'
        '<th class="num">Duration (s)</th>'
        '<th class="num">CPU Avg (%)</th>'
        '<th class="num">CPU P95 (%)</th>'
        '<th class="num">Memory Peak (MiB)</th>'
        "<th>Started (UTC)</th>"
        "</tr></thead>"
        f"<tbody>{''.join(saved_rows_html)}</tbody>"
        "</table></div>",
        unsafe_allow_html=True,
    )

    def _on_saved_picker_change() -> None:
        picked = st.session_state.get("saved_run_picker")
        if picked in sessions_by_label:
            st.session_state["saved_selected_id"] = sessions_by_label[picked].id

    col_pick, col_dl, col_del = st.columns([5.2, 2.0, 1.25], vertical_alignment="bottom")
    with col_pick:
        selected_label = st.selectbox(
            "Selected run",
            label_list,
            key="saved_run_picker",
            on_change=_on_saved_picker_change,
        )
        selected_session = sessions_by_label[selected_label]
        st.session_state["saved_selected_id"] = selected_session.id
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
        if st.button("Delete Run", key="saved_delete_btn", disabled=is_active_target, width="stretch"):
            try:
                db.delete_session(selected_session.id)
                _get_session_store().invalidate(selected_session.id)
                st.session_state.pop("saved_selected_id", None)
                st.session_state.pop("saved_run_picker", None)
                st.success(f"Deleted run `{selected_session.id}`.")
                st.rerun()
            except (ActiveSessionExistsError, DatabaseError) as exc:
                st.error(str(exc))

    _render_session_view(
        selected_session,
        db=db,
        growth_cfg=growth_cfg,
        chart_key_prefix="saved",
        is_live=False,
    )


def _render_advanced_tab(db: Database, collector: BackgroundCollector) -> None:
    st.markdown('<h2 class="pl-page-title">Advanced</h2>', unsafe_allow_html=True)
    st.markdown(
        '<p class="pl-page-subtitle">Adjust monitoring thresholds, load demo data, and look up metric definitions.</p>',
        unsafe_allow_html=True,
    )

    col_thresh, col_demo = st.columns(2)
    with col_thresh:
        with st.container(border=True, key="adv_thresholds_card"):
            st.markdown('<div class="pl-chart-card-title">Memory Growth Heuristic Thresholds</div>', unsafe_allow_html=True)
            st.caption(
                "Flags 'Possible memory growth' (never called a leak) only when sustained across all thresholds."
            )
            threshold_specs = [
                (
                    "Minimum duration (minutes)",
                    "growth_min_minutes",
                    1.0,
                    240.0,
                    float(st.session_state.get("growth_min_minutes", DEFAULT_GROWTH_MIN_DURATION_SEC / 60.0)),
                    1.0,
                ),
                (
                    "Minimum sustained memory rise (MiB)",
                    "growth_min_mb",
                    1.0,
                    10240.0,
                    float(st.session_state.get("growth_min_mb", DEFAULT_GROWTH_MIN_MB)),
                    5.0,
                ),
                (
                    "Minimum sustained memory rise (%)",
                    "growth_min_pct",
                    1.0,
                    500.0,
                    float(st.session_state.get("growth_min_pct", DEFAULT_GROWTH_MIN_PERCENT)),
                    1.0,
                ),
            ]
            for label_txt, state_key, min_v, max_v, val_v, step_v in threshold_specs:
                row_lbl, row_inp = st.columns([1.45, 1.0], vertical_alignment="center")
                with row_lbl:
                    st.markdown(f'<div class="pl-setting-label">{html.escape(label_txt)}</div>', unsafe_allow_html=True)
                with row_inp:
                    st.number_input(
                        label_txt,
                        min_value=min_v,
                        max_value=max_v,
                        value=val_v,
                        step=step_v,
                        key=state_key,
                        label_visibility="collapsed",
                    )

    with col_demo:
        with st.container(border=True, key="adv_demo_card"):
            st.markdown('<div class="pl-chart-card-title">Demo Data & Discovery</div>', unsafe_allow_html=True)
            st.caption("Load clearly labelled `[DEMO]` sample runs to test charts and comparisons.")
            if st.button("Load [DEMO] Sample Runs"):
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
    st.markdown('<div class="pl-section-title">Metrics, Sources & Limits</div>', unsafe_allow_html=True)
    for idx in range(0, len(METRIC_DEFINITIONS), 2):
        pair = METRIC_DEFINITIONS[idx : idx + 2]
        if len(pair) == 2:
            m_cols = st.columns(2)
            for m_col, metric in zip(m_cols, pair):
                with m_col:
                    with st.container(border=True, key=f"adv_metric_{metric.name}"):
                        st.markdown(f"**{metric.name}**")
                        st.caption(f"Unit: {metric.unit} · Source: `{metric.source}`")
                        st.write(metric.description)
        else:
            metric = pair[0]
            with st.container(border=True, key=f"adv_metric_{metric.name}"):
                st.markdown(f"**{metric.name}**")
                st.caption(f"Unit: {metric.unit} · Source: `{metric.source}`")
                st.write(metric.description)

    st.caption(
        "macOS local only · No Windows support · No GPU, disk, network, sensor, or battery monitoring · "
        "Does not match Activity Monitor identically · Never controls monitored processes."
    )


def main() -> None:
    st.set_page_config(page_title="ProcessLens", page_icon="🔍", layout="wide")
    st.session_state.setdefault("light_theme_toggle", False)
    theme_mode = _get_theme_mode()
    st.markdown(build_streamlit_css(theme_mode), unsafe_allow_html=True)

    try:
        db = get_database()
        collector = get_collector()
    except DatabaseError as exc:
        st.title("ProcessLens")
        st.error(f"Database initialization failed: {exc}")
        return

    valid_navs = {item[0] for item in NAV_ITEMS}
    active_nav = str(st.session_state.get("active_nav", "monitor"))
    if active_nav not in valid_navs:
        active_nav = "monitor"
        st.session_state["active_nav"] = active_nav

    col_brand, col_toggle = st.columns([6.4, 1.3], vertical_alignment="center")
    with col_brand:
        st.markdown('<div class="pl-brand-row"><div class="pl-brand">ProcessLens</div></div>', unsafe_allow_html=True)
    with col_toggle:
        st.toggle("Light theme", key="light_theme_toggle")

    with st.container(key="nav_strip"):
        nav_cols = st.columns(len(NAV_ITEMS))
        for col_widget, (nav_id, title, subtitle) in zip(nav_cols, NAV_ITEMS):
            with col_widget:
                if st.button(
                    f"**{title}**\n\n{subtitle}",
                    key=f"nav_btn_{nav_id}",
                    width="stretch",
                ):
                    if active_nav != nav_id:
                        st.session_state["active_nav"] = nav_id
                        st.rerun()

    st.markdown(build_nav_active_css(active_nav, theme_mode=theme_mode), unsafe_allow_html=True)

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
    if active_nav == "monitor":
        _render_monitor_tab(db, collector, growth_cfg)
    elif active_nav == "compare":
        _render_compare_tab(db, growth_cfg)
    elif active_nav == "saved":
        _render_saved_runs_tab(db, collector, growth_cfg)
    else:
        _render_advanced_tab(db, collector)


if __name__ == "__main__":
    main()
