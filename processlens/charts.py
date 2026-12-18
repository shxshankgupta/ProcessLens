"""Plotly chart builders for ProcessLens styled exclusively via processlens.theme."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Sequence

import plotly.graph_objects as go

from processlens.analytics import SessionStats
from processlens.models import BYTES_PER_MIB, ProcessSampleRecord, SessionRecord, TickSampleRecord
from processlens.theme import get_chart_palette, get_plotly_base_layout, get_theme_palette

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


def _fritsch_carlson_smooth(
    seg_x: list[datetime | float],
    seg_y: list[float],
    subdivisions: int = 4,
) -> tuple[list[datetime | float], list[float]]:
    """Interpolate a contiguous segment smoothly without overshooting real sample values.

    Uses Fritsch-Carlson monotone piecewise cubic Hermite interpolation so every
    interpolated value remains strictly bounded by `[min(y_i, y_{i+1}), max(y_i, y_{i+1})]`.
    """
    n = len(seg_y)
    if n <= 2 or subdivisions <= 1:
        return list(seg_x), list(seg_y)

    is_dt = isinstance(seg_x[0], datetime)
    if is_dt:
        t0 = seg_x[0]  # type: ignore[assignment]
        tx = [(x - t0).total_seconds() for x in seg_x]  # type: ignore[operator]
    else:
        tx = [float(x) for x in seg_x]

    # Guard non-increasing timestamps
    for i in range(1, n):
        if tx[i] <= tx[i - 1]:
            return list(seg_x), list(seg_y)

    dx = [tx[i + 1] - tx[i] for i in range(n - 1)]
    secants = [(seg_y[i + 1] - seg_y[i]) / dx[i] for i in range(n - 1)]

    tangents = [0.0] * n
    tangents[0] = secants[0]
    tangents[-1] = secants[-1]
    for i in range(1, n - 1):
        if secants[i - 1] * secants[i] <= 0.0:
            tangents[i] = 0.0
        else:
            w1 = 2.0 * dx[i] + dx[i - 1]
            w2 = dx[i] + 2.0 * dx[i - 1]
            tangents[i] = (w1 + w2) / (w1 / secants[i - 1] + w2 / secants[i])

    # Fritsch-Carlson monotonicity clamp guarantees zero overshoot
    for i in range(n - 1):
        if secants[i] == 0.0:
            tangents[i] = 0.0
            tangents[i + 1] = 0.0
        else:
            alpha = tangents[i] / secants[i]
            beta = tangents[i + 1] / secants[i]
            hypot2 = alpha * alpha + beta * beta
            if hypot2 > 9.0:
                tau = 3.0 / (hypot2 ** 0.5)
                tangents[i] = tau * alpha * secants[i]
                tangents[i + 1] = tau * beta * secants[i]

    out_x: list[datetime | float] = []
    out_y: list[float] = []
    for i in range(n - 1):
        h = dx[i]
        y0, y1 = seg_y[i], seg_y[i + 1]
        m0, m1 = tangents[i], tangents[i + 1]
        lo, hi = (y0, y1) if y0 <= y1 else (y1, y0)
        for step in range(subdivisions):
            s = step / subdivisions
            s2 = s * s
            s3 = s2 * s
            h00 = 2.0 * s3 - 3.0 * s2 + 1.0
            h10 = s3 - 2.0 * s2 + s
            h01 = -2.0 * s3 + 3.0 * s2
            h11 = s3 - s2
            val = h00 * y0 + h10 * h * m0 + h01 * y1 + h11 * h * m1
            if val < lo:
                val = lo
            elif val > hi:
                val = hi
            dt_sec = tx[i] + s * h
            out_x.append((t0 + timedelta(seconds=dt_sec)) if is_dt else dt_sec)  # type: ignore[operator]
            out_y.append(round(val, 2))

    out_x.append(seg_x[-1])
    out_y.append(seg_y[-1])
    return out_x, out_y


def _build_single_area_series(
    samples: Sequence[TickSampleRecord],
    value_fn,
) -> tuple[list[datetime | float], list[float | None], list[datetime | float], list[str]]:
    segments_x: list[list[datetime | float]] = []
    segments_y: list[list[float]] = []
    cur_x: list[datetime | float] = []
    cur_y: list[float] = []

    valid_xs: list[datetime | float] = []
    valid_labels: list[str] = []

    for idx, s in enumerate(samples):
        dt_obj = _parse_local_dt(s.recorded_at_utc)
        x_pt: datetime | float = dt_obj if dt_obj is not None else s.elapsed_sec
        time_txt = dt_obj.strftime("%H:%M:%S") if dt_obj is not None else f"{s.elapsed_sec:.0f}s"

        val = value_fn(s)
        if s.gap_detected and idx > 0 and cur_x:
            segments_x.append(cur_x)
            segments_y.append(cur_y)
            cur_x = []
            cur_y = []

        if val is None:
            if cur_x:
                segments_x.append(cur_x)
                segments_y.append(cur_y)
                cur_x = []
                cur_y = []
        else:
            cur_x.append(x_pt)
            cur_y.append(float(val))

        valid_xs.append(x_pt)
        valid_labels.append(time_txt)

    if cur_x:
        segments_x.append(cur_x)
        segments_y.append(cur_y)

    xs: list[datetime | float] = []
    ys: list[float | None] = []
    for seg_idx, (sx, sy) in enumerate(zip(segments_x, segments_y)):
        if seg_idx > 0:
            xs.append(sx[0])
            ys.append(None)
        smooth_x, smooth_y = _fritsch_carlson_smooth(sx, sy, subdivisions=4)
        xs.extend(smooth_x)
        ys.extend(smooth_y)

    tick_vals, tick_texts = _select_max_6_ticks(valid_xs, valid_labels)
    return xs, ys, tick_vals, tick_texts


def _build_area_figure(
    *,
    xs: list[datetime | float],
    ys: list[float | None],
    tick_vals: list[datetime | float],
    tick_texts: list[str],
    line_color: str,
    fill_top: str,
    fill_bottom: str,
    yaxis_title: str,
    hovertemplate: str,
    theme_mode: str = "dark",
) -> go.Figure | None:
    valid_count = sum(1 for v in ys if v is not None)
    if valid_count == 0:
        return None

    xaxis_cfg: dict[str, object] = {}
    if tick_vals:
        xaxis_cfg["tickmode"] = "array"
        xaxis_cfg["tickvals"] = tick_vals
        xaxis_cfg["ticktext"] = tick_texts

    layout = get_plotly_base_layout(
        height=300,
        yaxis_title=yaxis_title,
        xaxis_cfg=xaxis_cfg,
        showlegend=False,
        theme_mode=theme_mode,
    )

    scatter_mode = "lines+markers" if valid_count == 1 else "lines"
    marker_cfg = {"size": 6, "color": line_color} if valid_count == 1 else None

    return go.Figure(
        data=[
            go.Scatter(
                x=xs,
                y=ys,
                mode=scatter_mode,
                marker=marker_cfg,
                fill="tozeroy",
                fillgradient={
                    "type": "vertical",
                    "colorscale": [[0.0, fill_bottom], [1.0, fill_top]],
                },
                line={"color": line_color, "width": 2.2, "shape": "linear"},
                connectgaps=False,
                hovertemplate=hovertemplate,
            )
        ],
        layout=layout,
        skip_invalid=True,
    )


def build_cpu_chart(
    session: SessionRecord,
    samples: Sequence[TickSampleRecord],
    theme_mode: str = "dark",
) -> go.Figure | None:
    """Full-width 300px CPU area chart: smooth bounded curve, gradient fill, <= 6 time labels."""
    del session
    cc = get_chart_palette(theme_mode)
    xs, ys, tick_vals, tick_texts = _build_single_area_series(
        samples,
        lambda s: round(s.combined_cpu_percent, 2) if s.combined_cpu_percent is not None else None,
    )
    return _build_area_figure(
        xs=xs,
        ys=ys,
        tick_vals=tick_vals,
        tick_texts=tick_texts,
        line_color=cc["cpu_line"],
        fill_top=cc["cpu_fill_top"],
        fill_bottom=cc["cpu_fill_bottom"],
        yaxis_title="CPU (%)",
        hovertemplate="%{x|%H:%M:%S}<br><b>%{y:.1f}%</b><extra></extra>",
        theme_mode=theme_mode,
    )


def build_memory_chart(
    session: SessionRecord,
    samples: Sequence[TickSampleRecord],
    memory_metric: str = "RSS",
    theme_mode: str = "dark",
) -> go.Figure | None:
    """Full-width 300px memory area chart: USS if readable across session, else RSS fallback."""
    del session
    cc = get_chart_palette(theme_mode)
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
        line_color=cc["mem_line"],
        fill_top=cc["mem_fill_top"],
        fill_bottom=cc["mem_fill_bottom"],
        yaxis_title=y_label,
        hovertemplate="%{x|%H:%M:%S}<br><b>%{y:,.1f} MiB</b><extra></extra>",
        theme_mode=theme_mode,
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
    theme_mode: str = "dark",
) -> go.Figure | None:
    """Horizontal bar chart of top 5 helpers by memory (MiB) styled with purple bars."""
    c = get_theme_palette(theme_mode)
    cc = get_chart_palette(theme_mode)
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
    layout = get_plotly_base_layout(
        height=240,
        yaxis_title="",
        xaxis_cfg={
            "title": {"text": "Memory USS (MiB)" if use_uss else "Memory RSS (MiB)", "font": {"color": c["muted"], "size": 12}},
            "showgrid": True,
            "gridcolor": cc["grid_h"],
            "griddash": "dash",
            "range": [0, max_x * 1.18],
        },
        yaxis_extra={
            "showgrid": False,
            "automargin": True,
        },
        margin={"l": 16, "r": 64, "t": 8, "b": 34},
        showlegend=False,
        theme_mode=theme_mode,
    )
    layout["hovermode"] = "y"

    return go.Figure(
        data=[
            go.Bar(
                x=mem_vals,
                y=labels,
                orientation="h",
                marker={"color": cc["helpers_bar"]},
                text=[f"{v:,.0f} MiB" for v in mem_vals],
                textposition="outside",
                textfont={"color": c["text"], "size": 12},
                hovertext=hovers,
                hovertemplate="%{hovertext}<extra></extra>",
            )
        ],
        layout=layout,
        skip_invalid=True,
    )


def build_compare_bars_chart(
    run_a: SessionStats,
    run_b: SessionStats,
    metric: str = "cpu",
    theme_mode: str = "dark",
) -> go.Figure:
    """Side-by-side grouped bar chart comparing Run A and Run B (CPU or Memory avg/peak)."""
    c = get_theme_palette(theme_mode)
    cc = get_chart_palette(theme_mode)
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
    layout = get_plotly_base_layout(
        height=290,
        yaxis_title=y_title,
        yaxis_extra={"range": [0, max_y * 1.18]},
        margin={"l": 54, "r": 16, "t": 28, "b": 34},
        showlegend=True,
        barmode="group",
        theme_mode=theme_mode,
    )

    return go.Figure(
        data=[
            go.Bar(
                name=label_a,
                x=categories,
                y=vals_a,
                marker={"color": cc["cmp_a_bar"]},
                text=[f"{v:,.1f} {unit}" for v in vals_a],
                textposition="outside",
                textfont={"color": c["text"], "size": 12},
            ),
            go.Bar(
                name=label_b,
                x=categories,
                y=vals_b,
                marker={"color": cc["cmp_b_bar"]},
                text=[f"{v:,.1f} {unit}" for v in vals_b],
                textposition="outside",
                textfont={"color": c["text"], "size": 12},
            ),
        ],
        layout=layout,
        skip_invalid=True,
    )
