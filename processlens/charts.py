"""Plotly chart builders for ProcessLens (dark theme, fast rendering, area & bar charts)."""

from __future__ import annotations

from datetime import datetime
from typing import Sequence

import plotly.graph_objects as go

from processlens.analytics import SessionStats
from processlens.models import BYTES_PER_MIB, ProcessSampleRecord, SessionRecord, TickSampleRecord

DARK_PAPER_BG = "rgba(0,0,0,0)"
DARK_PLOT_BG = "#111827"
GRID_COLOR = "rgba(148, 163, 184, 0.14)"
TEXT_COLOR = "#D1D5DB"
_LOCAL_TZ = datetime.now().astimezone().tzinfo
_DT_CACHE: dict[str, datetime] = {}


def _parse_local_dt(iso_utc: str) -> datetime | None:
    cached = _DT_CACHE.get(iso_utc)
    if cached is not None:
        return cached
    try:
        dt_obj = datetime.fromisoformat(iso_utc).astimezone(_LOCAL_TZ)
        if len(_DT_CACHE) > 4000:
            _DT_CACHE.clear()
        _DT_CACHE[iso_utc] = dt_obj
        return dt_obj
    except ValueError:
        return None


def _select_max_6_ticks(
    xs: Sequence[datetime | float],
    labels: Sequence[str],
) -> tuple[list[datetime | float], list[str]]:
    """Return at most 6 evenly spaced (tickval, ticktext) pairs."""
    n = len(xs)
    if n == 0:
        return [], []
    if n <= 6:
        return list(xs), list(labels)
    indices = sorted({round(i * (n - 1) / 5) for i in range(6)})
    return [xs[i] for i in indices], [labels[i] for i in indices]


def _build_single_area_series(
    samples: Sequence[TickSampleRecord],
    value_fn,
) -> tuple[list[datetime | float], list[float | None], list[datetime | float], list[str]]:
    xs: list[datetime | float] = []
    ys: list[float | None] = []
    valid_xs: list[datetime | float] = []
    valid_labels: list[str] = []

    for idx, s in enumerate(samples):
        dt_obj = _parse_local_dt(s.recorded_at_utc)
        x_pt: datetime | float = dt_obj if dt_obj is not None else s.elapsed_sec
        time_txt = dt_obj.strftime("%H:%M:%S") if dt_obj is not None else f"{s.elapsed_sec:.0f}s"

        if s.gap_detected and idx > 0:
            xs.append(x_pt)
            ys.append(None)

        xs.append(x_pt)
        ys.append(value_fn(s))
        valid_xs.append(x_pt)
        valid_labels.append(time_txt)

    tick_vals, tick_texts = _select_max_6_ticks(valid_xs, valid_labels)
    return xs, ys, tick_vals, tick_texts


def _build_area_figure(
    *,
    xs: list[datetime | float],
    ys: list[float | None],
    tick_vals: list[datetime | float],
    tick_texts: list[str],
    line_color: str,
    fill_color: str,
    yaxis_title: str,
    hovertemplate: str,
) -> go.Figure:
    xaxis_cfg: dict[str, object] = {
        "showgrid": False,
        "tickfont": {"color": TEXT_COLOR, "size": 11},
        "zeroline": False,
    }
    if tick_vals:
        xaxis_cfg["tickmode"] = "array"
        xaxis_cfg["tickvals"] = tick_vals
        xaxis_cfg["ticktext"] = tick_texts

    return go.Figure(
        data=[
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines",
                fill="tozeroy",
                fillcolor=fill_color,
                line={"color": line_color, "width": 2.2},
                connectgaps=False,
                hovertemplate=hovertemplate,
            )
        ],
        layout={
            "title": None,
            "showlegend": False,
            "height": 300,
            "paper_bgcolor": DARK_PAPER_BG,
            "plot_bgcolor": DARK_PLOT_BG,
            "font": {"color": TEXT_COLOR, "size": 12},
            "margin": {"l": 52, "r": 18, "t": 12, "b": 38},
            "xaxis": xaxis_cfg,
            "yaxis": {
                "title": yaxis_title,
                "gridcolor": GRID_COLOR,
                "zeroline": False,
                "rangemode": "tozero",
                "tickfont": {"color": TEXT_COLOR, "size": 11},
            },
            "hovermode": "x",
        },
        skip_invalid=True,
    )


def build_cpu_chart(session: SessionRecord, samples: Sequence[TickSampleRecord]) -> go.Figure:
    """Full-width 300px CPU area chart: one line, no ProcessLens line, no legend, <= 6 time labels."""
    del session
    xs, ys, tick_vals, tick_texts = _build_single_area_series(
        samples,
        lambda s: round(s.combined_cpu_percent, 2) if s.combined_cpu_percent is not None else None,
    )
    return _build_area_figure(
        xs=xs,
        ys=ys,
        tick_vals=tick_vals,
        tick_texts=tick_texts,
        line_color="#3B82F6",
        fill_color="rgba(59, 130, 246, 0.22)",
        yaxis_title="CPU (%)",
        hovertemplate="%{x|%H:%M:%S} · %{y:.1f}%<extra></extra>",
    )


def build_memory_chart(
    session: SessionRecord,
    samples: Sequence[TickSampleRecord],
    memory_metric: str = "RSS",
) -> go.Figure:
    """Full-width 300px memory area chart: USS if readable across session, else RSS fallback."""
    del session
    use_uss = memory_metric == "USS"
    xs, ys, tick_vals, tick_texts = _build_single_area_series(
        samples,
        lambda s: round((s.combined_uss_bytes if use_uss else s.combined_rss_bytes) / BYTES_PER_MIB, 2)
        if (s.combined_uss_bytes if use_uss else s.combined_rss_bytes) is not None
        else None,
    )
    y_label = "Memory USS (MiB)" if use_uss else "Memory RSS (MiB)"
    return _build_area_figure(
        xs=xs,
        ys=ys,
        tick_vals=tick_vals,
        tick_texts=tick_texts,
        line_color="#10B981",
        fill_color="rgba(16, 185, 129, 0.22)",
        yaxis_title=y_label,
        hovertemplate="%{x|%H:%M:%S} · %{y:,.1f} MiB<extra></extra>",
    )


def get_top_helpers(process_rows: Sequence[ProcessSampleRecord], limit: int = 5) -> list[ProcessSampleRecord]:
    """Return top `limit` helper/child processes by memory (falling back to all rows if no children)."""
    helpers = [r for r in process_rows if r.role == "child" and r.rss_bytes is not None]
    if not helpers:
        helpers = [r for r in process_rows if r.rss_bytes is not None]
    helpers.sort(key=lambda r: (r.rss_bytes or 0, r.cpu_percent or 0.0), reverse=True)
    return helpers[:limit]


def build_top_helpers_chart(
    process_rows: Sequence[ProcessSampleRecord],
    memory_metric: str = "RSS",
) -> go.Figure | None:
    """Horizontal bar chart of top 5 helpers by memory (MiB) with no legend."""
    top = get_top_helpers(process_rows, limit=5)
    if not top:
        return None

    use_uss = memory_metric == "USS" and all(r.uss_bytes is not None for r in top)
    ordered = list(reversed(top))
    labels: list[str] = []
    mem_vals: list[float] = []
    hovers: list[str] = []
    for r in ordered:
        short_name = r.name if len(r.name) <= 28 else f"{r.name[:25]}..."
        labels.append(f"{short_name} ({r.pid})")
        raw_bytes = (r.uss_bytes if use_uss else r.rss_bytes) or 0
        mib = round(raw_bytes / BYTES_PER_MIB, 1)
        mem_vals.append(mib)
        cpu_txt = f"{r.cpu_percent:.1f}%" if r.cpu_percent is not None else "priming"
        metric_tag = "USS" if use_uss else "RSS"
        hovers.append(f"{r.name} (PID {r.pid})<br>{metric_tag}: {mib:,.1f} MiB<br>CPU: {cpu_txt}")

    max_x = max(mem_vals) if mem_vals else 1.0
    return go.Figure(
        data=[
            go.Bar(
                x=mem_vals,
                y=labels,
                orientation="h",
                marker_color="#6366F1",
                text=[f"{v:,.0f} MiB" for v in mem_vals],
                textposition="outside",
                hovertext=hovers,
                hovertemplate="%{hovertext}<extra></extra>",
            )
        ],
        layout={
            "title": None,
            "showlegend": False,
            "height": 240,
            "paper_bgcolor": DARK_PAPER_BG,
            "plot_bgcolor": DARK_PLOT_BG,
            "font": {"color": TEXT_COLOR, "size": 12},
            "margin": {"l": 16, "r": 64, "t": 10, "b": 34},
            "xaxis": {
                "title": "Memory USS (MiB)" if use_uss else "Memory RSS (MiB)",
                "gridcolor": GRID_COLOR,
                "zeroline": False,
                "range": [0, max_x * 1.18],
                "tickfont": {"color": TEXT_COLOR, "size": 11},
            },
            "yaxis": {
                "automargin": True,
                "tickfont": {"color": TEXT_COLOR, "size": 11},
            },
        },
        skip_invalid=True,
    )


def build_compare_bars_chart(
    run_a: SessionStats,
    run_b: SessionStats,
    metric: str = "cpu",
) -> go.Figure:
    """Side-by-side grouped bar chart comparing Run A and Run B (CPU or Memory avg/peak)."""
    label_a = f"Run A: {run_a.session.process_name} ({run_a.session.id})"
    label_b = f"Run B: {run_b.session.process_name} ({run_b.session.id})"

    if metric == "cpu":
        categories = ["CPU Average", "CPU Peak"]
        vals_a = [round(run_a.cpu.average or 0.0, 2), round(run_a.cpu.peak or 0.0, 2)]
        vals_b = [round(run_b.cpu.average or 0.0, 2), round(run_b.cpu.peak or 0.0, 2)]
        y_title = "CPU (%)"
        unit = "%"
    else:
        categories = ["Memory Average", "Memory Peak"]
        vals_a = [round(run_a.rss_mib.average or 0.0, 1), round(run_a.rss_mib.peak or 0.0, 1)]
        vals_b = [round(run_b.rss_mib.average or 0.0, 1), round(run_b.rss_mib.peak or 0.0, 1)]
        y_title = "Memory (MiB)"
        unit = "MiB"

    max_y = max(vals_a + vals_b + [1.0])
    return go.Figure(
        data=[
            go.Bar(
                name=label_a,
                x=categories,
                y=vals_a,
                marker_color="#3B82F6",
                text=[f"{v:,.1f} {unit}" for v in vals_a],
                textposition="outside",
            ),
            go.Bar(
                name=label_b,
                x=categories,
                y=vals_b,
                marker_color="#10B981",
                text=[f"{v:,.1f} {unit}" for v in vals_b],
                textposition="outside",
            ),
        ],
        layout={
            "barmode": "group",
            "title": None,
            "height": 290,
            "paper_bgcolor": DARK_PAPER_BG,
            "plot_bgcolor": DARK_PLOT_BG,
            "font": {"color": TEXT_COLOR, "size": 12},
            "margin": {"l": 52, "r": 18, "t": 32, "b": 38},
            "legend": {"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
            "xaxis": {"tickfont": {"color": TEXT_COLOR, "size": 12}},
            "yaxis": {
                "title": y_title,
                "gridcolor": GRID_COLOR,
                "zeroline": False,
                "range": [0, max_y * 1.18],
                "tickfont": {"color": TEXT_COLOR, "size": 11},
            },
        },
        skip_invalid=True,
    )
