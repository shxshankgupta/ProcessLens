"""Plotly chart builders for ProcessLens with explicit gap rendering and units."""

from __future__ import annotations

from datetime import datetime
from typing import Sequence

import plotly.graph_objects as go

from processlens.models import BYTES_PER_MIB, SessionRecord, TickSampleRecord


def _format_local_timestamp(iso_utc: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_utc)
        return dt.astimezone().strftime("%H:%M:%S")
    except ValueError:
        return iso_utc


def _split_series_with_gaps(
    samples: Sequence[TickSampleRecord],
    value_fn,
) -> tuple[list[str], list[float | None], list[str], list[tuple[str, str]]]:
    """Build x/y series inserting None breaks when `gap_detected` is True."""
    xs: list[str] = []
    ys: list[float | None] = []
    hover_texts: list[str] = []
    gap_spans: list[tuple[str, str]] = []

    prev_ts: str | None = None
    for idx, s in enumerate(samples):
        ts_label = _format_local_timestamp(s.recorded_at_utc)
        # Keep x-axis labels unique even if two samples share the same second
        x_val = f"{ts_label} (#{s.seq_no})"
        if s.gap_detected and idx > 0 and prev_ts is not None:
            xs.append(f"{ts_label} (#{s.seq_no}-gap)")
            ys.append(None)
            hover_texts.append("Sampling gap (sleep, pause, or host delay)")
            gap_spans.append((prev_ts, x_val))

        val = value_fn(s)
        xs.append(x_val)
        ys.append(val)
        dt_label = f"{s.dt_sec:.2f}s" if s.dt_sec is not None else "-"
        hover_texts.append(
            f"UTC: {s.recorded_at_utc}<br>"
            f"Elapsed: {s.elapsed_sec:.1f}s (Δt={dt_label})<br>"
            f"Processes: {s.process_count} (missing/err: {s.missing_process_count})"
        )
        prev_ts = x_val

    return xs, ys, hover_texts, gap_spans


def build_cpu_chart(session: SessionRecord, samples: Sequence[TickSampleRecord]) -> go.Figure:
    """Build live/recorded CPU (%) chart with timestamp x-axis, gap breaks, and monitor overhead."""
    xs, ys, hovers, gap_spans = _split_series_with_gaps(
        samples,
        lambda s: round(s.combined_cpu_percent, 2) if s.combined_cpu_percent is not None else None,
    )
    _, mon_ys, _, _ = _split_series_with_gaps(
        samples,
        lambda s: round(s.monitor_cpu_percent, 2) if s.monitor_cpu_percent is not None else None,
    )

    scope_label = "Combined CPU (Root + Children)" if session.include_children else "Root Process CPU"
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=ys,
            mode="lines+markers",
            name=scope_label,
            line={"color": "#2563EB", "width": 2.2},
            marker={"size": 4},
            connectgaps=False,
            text=hovers,
            hovertemplate="%{text}<br><b>CPU: %{y:.2f}%</b><extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=mon_ys,
            mode="lines",
            name="ProcessLens Monitor CPU",
            line={"color": "#94A3B8", "width": 1.4, "dash": "dot"},
            connectgaps=False,
            hovertemplate="Monitor CPU: %{y:.2f}%<extra></extra>",
        )
    )

    for start_x, end_x in gap_spans:
        fig.add_vrect(
            x0=start_x,
            x1=end_x,
            fillcolor="rgba(245, 158, 11, 0.16)",
            line_width=0,
            annotation_text="Gap",
            annotation_position="top left",
        )

    fig.update_layout(
        title=f"CPU Usage (% of 1 logical CPU; host max {session.logical_cpu_count * 100}%)",
        xaxis_title="Timestamp (Local Time, #Sample)",
        yaxis_title="CPU (%)",
        height=330,
        margin={"l": 45, "r": 20, "t": 45, "b": 45},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
        hovermode="x unified",
    )
    fig.update_yaxes(rangemode="tozero")
    return fig


def build_memory_chart(session: SessionRecord, samples: Sequence[TickSampleRecord]) -> go.Figure:
    """Build resident memory (RSS in MiB) chart with timestamp x-axis and gap breaks."""
    xs, ys, hovers, gap_spans = _split_series_with_gaps(
        samples,
        lambda s: round(s.combined_rss_bytes / BYTES_PER_MIB, 2)
        if s.combined_rss_bytes is not None
        else None,
    )
    _, mon_ys, _, _ = _split_series_with_gaps(
        samples,
        lambda s: round(s.monitor_rss_bytes / BYTES_PER_MIB, 2)
        if s.monitor_rss_bytes is not None
        else None,
    )

    scope_label = (
        "Combined RSS (Root + Children; may double-count shared pages)"
        if session.include_children
        else "Root Process RSS"
    )
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=ys,
            mode="lines+markers",
            name=scope_label,
            line={"color": "#059669", "width": 2.2},
            marker={"size": 4},
            connectgaps=False,
            text=hovers,
            hovertemplate="%{text}<br><b>RSS: %{y:.2f} MiB</b><extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=mon_ys,
            mode="lines",
            name="ProcessLens Monitor RSS",
            line={"color": "#94A3B8", "width": 1.4, "dash": "dot"},
            connectgaps=False,
            hovertemplate="Monitor RSS: %{y:.2f} MiB<extra></extra>",
        )
    )

    for start_x, end_x in gap_spans:
        fig.add_vrect(
            x0=start_x,
            x1=end_x,
            fillcolor="rgba(245, 158, 11, 0.16)",
            line_width=0,
            annotation_text="Gap",
            annotation_position="top left",
        )

    fig.update_layout(
        title="Resident Memory (RSS in MiB)",
        xaxis_title="Timestamp (Local Time, #Sample)",
        yaxis_title="RSS (MiB)",
        height=330,
        margin={"l": 45, "r": 20, "t": 45, "b": 45},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
        hovermode="x unified",
    )
    fig.update_yaxes(rangemode="tozero")
    return fig


def build_comparison_overlay_chart(
    sessions_with_samples: Sequence[tuple[SessionRecord, Sequence[TickSampleRecord]]],
    metric: str = "cpu",
) -> go.Figure:
    """Overlay CPU or RSS trajectories by elapsed seconds across compared sessions."""
    fig = go.Figure()
    for session, samples in sessions_with_samples:
        xs: list[float] = []
        ys: list[float | None] = []
        for idx, s in enumerate(samples):
            if s.gap_detected and idx > 0:
                xs.append(s.elapsed_sec)
                ys.append(None)
            xs.append(round(s.elapsed_sec, 2))
            if metric == "cpu":
                ys.append(round(s.combined_cpu_percent, 2) if s.combined_cpu_percent is not None else None)
            else:
                ys.append(
                    round(s.combined_rss_bytes / BYTES_PER_MIB, 2)
                    if s.combined_rss_bytes is not None
                    else None
                )

        tag = "[DEMO] " if session.is_demo and not session.process_name.startswith("[DEMO]") else ""
        label = f"{tag}{session.process_name} ({session.id}, {session.interval_sec}s)"
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines",
                name=label,
                connectgaps=False,
            )
        )

    is_cpu = metric == "cpu"
    fig.update_layout(
        title="CPU (%) Comparison by Elapsed Time" if is_cpu else "Resident Memory (RSS MiB) Comparison by Elapsed Time",
        xaxis_title="Elapsed Time (s, monotonic)",
        yaxis_title="CPU (% of 1 logical CPU)" if is_cpu else "RSS (MiB)",
        height=320,
        margin={"l": 45, "r": 20, "t": 45, "b": 45},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
    )
    fig.update_yaxes(rangemode="tozero")
    return fig
