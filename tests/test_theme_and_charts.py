"""Tests for single theme configuration, local Barlow font bundling, and non-overshooting chart curves."""

from __future__ import annotations

from processlens.charts import build_cpu_chart, build_memory_chart, build_top_helpers_chart
from processlens.models import BYTES_PER_MIB, ProcessSampleRecord, SessionRecord, TickSampleRecord
from processlens.theme import (
    COLORS,
    FONTS_DIR,
    LIGHT_COLORS,
    SPACING,
    TYPOGRAPHY,
    build_nav_active_css,
    build_streamlit_css,
)


def test_theme_palette_typography_spacing_and_local_barlow_font() -> None:
    assert COLORS["page_bg"] == "#191a20"
    assert COLORS["card_bg"] == "#1f2029"
    assert COLORS["border"] == "#2c2d38"
    assert COLORS["text"] == "#e6e8ee"
    assert COLORS["muted"] == "#8b90a0"
    assert COLORS["blue"] == "#4489e4"
    assert COLORS["green"] == "#67c887"
    assert COLORS["purple"] == "#6a5fac"
    assert COLORS["yellow"] == "#f5d06f"
    assert COLORS["red"] == "#e2574c"

    assert TYPOGRAPHY["page_title_px"] == 28
    assert TYPOGRAPHY["section_title_px"] == 18
    assert TYPOGRAPHY["big_number_px"] == 32
    assert TYPOGRAPHY["label_px"] == 12

    assert SPACING["unit"] == 8
    assert SPACING["card_padding_px"] == 24
    assert SPACING["radius_px"] == 8

    for fname in ("Barlow-Regular.ttf", "Barlow-Medium.ttf", "Barlow-SemiBold.ttf", "Barlow-Bold.ttf"):
        assert (FONTS_DIR / fname).is_file()

    css = build_streamlit_css()
    assert 'font-family: "Barlow"' in css
    assert "data:font/ttf;base64," in css
    assert "http://" not in css
    assert "https://" not in css
    assert '[data-testid="stAppViewContainer"] *' not in css
    assert '[data-testid="stSidebar"] *' not in css
    assert '[data-testid="stIconMaterial"]' in css
    assert '"Material Symbols Rounded"' in css
    assert ".pl-metric-strip" in css
    assert "table.pl-data-table th.num" in css
    assert "@media (max-width: 900px)" in css

    nav_css = build_nav_active_css("monitor")
    assert 'content: "Current"' in nav_css
    assert "st-key-nav_btn_monitor" in nav_css

    assert LIGHT_COLORS["page_bg"] == "#f6ebdd"
    assert LIGHT_COLORS["card_bg"] == "#fffaf1"
    assert LIGHT_COLORS["border"] == "#dfd1be"
    assert LIGHT_COLORS["text"] == "#30271f"
    assert LIGHT_COLORS["muted"] == "#65574b"
    assert LIGHT_COLORS["blue"] == "#4a6d86"
    assert LIGHT_COLORS["green"] == "#325945"
    assert LIGHT_COLORS["purple"] == "#c2a4c1"

    light_css = build_streamlit_css("light")
    assert "#f6ebdd" in light_css
    assert "#fffaf1" in light_css
    assert "#30271f" in light_css
    assert "#f9e8bd" in light_css
    assert "st-key-nav_btn_monitor" in build_nav_active_css("monitor", theme_mode="light")
    assert "pointer-events: none !important" in css
    assert "pointer-events: none !important" in light_css
    assert '[class*="st-key-home_apps_box"]' in light_css
    assert "pl-apps-header" in light_css
    assert '[data-testid="stDataFrame"] > div' not in light_css
    assert '[data-testid="stExpander"] > details > summary' in light_css
    assert '[data-testid="stSelectbox"] > div:not([data-testid="stWidgetLabel"]) > div:first-child' in light_css
    assert '[data-testid="stSelectbox"] input' in light_css


def test_empty_and_single_point_charts_handle_live_startup() -> None:
    sess = SessionRecord(
        id="live-1",
        process_name="LiveApp",
        target_pid=100,
        target_create_time=1.0,
        cmdline="",
        include_children=True,
        interval_sec=1.0,
        status="running",
        end_reason=None,
        started_at_utc="2026-12-17T10:00:00.000+00:00",
        ended_at_utc=None,
        start_monotonic_sec=0.0,
        logical_cpu_count=8,
    )
    assert build_cpu_chart(sess, []) is None
    assert build_memory_chart(sess, [], memory_metric="RSS") is None

    one_tick = [
        TickSampleRecord(
            session_id="live-1",
            seq_no=1,
            recorded_at_utc="2026-12-17T10:00:01.000+00:00",
            monotonic_sec=1.0,
            elapsed_sec=1.0,
            dt_sec=1.0,
            gap_detected=False,
            combined_cpu_percent=14.5,
            combined_rss_bytes=120 * BYTES_PER_MIB,
            process_count=1,
            missing_process_count=0,
            monitor_cpu_percent=0.2,
            monitor_rss_bytes=30 * BYTES_PER_MIB,
        )
    ]
    c1 = build_cpu_chart(sess, one_tick)
    m1 = build_memory_chart(sess, one_tick, memory_metric="RSS")
    assert c1 is not None and c1.data[0].mode == "lines+markers"
    assert m1 is not None and m1.data[0].mode == "lines+markers"


def test_smooth_area_charts_do_not_overshoot_and_use_gradient_and_dashed_hgrid() -> None:
    sess = SessionRecord(
        id="smooth-1",
        process_name="SpikeApp",
        target_pid=100,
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
    # Sharp step spikes that would overshoot below 0 or above 100 under unconstrained cubic spline
    cpu_seq = [0.0, 100.0, 0.0, 100.0, 0.0, 50.0, 50.0]
    rss_seq = [100.0, 250.0, 100.0, 250.0, 100.0, 175.0, 175.0]
    ticks: list[TickSampleRecord] = []
    for idx, (cpu, rss_mib) in enumerate(zip(cpu_seq, rss_seq), start=1):
        ticks.append(
            TickSampleRecord(
                session_id="smooth-1",
                seq_no=idx,
                recorded_at_utc=f"2026-12-17T10:00:{idx * 2:02d}.000+00:00",
                monotonic_sec=float(idx * 2),
                elapsed_sec=float(idx * 2),
                dt_sec=2.0,
                gap_detected=(idx == 5),
                combined_cpu_percent=cpu,
                combined_rss_bytes=int(rss_mib * BYTES_PER_MIB),
                process_count=1,
                missing_process_count=0,
                monitor_cpu_percent=0.2,
                monitor_rss_bytes=30 * BYTES_PER_MIB,
            )
        )

    cpu_fig = build_cpu_chart(sess, ticks)
    mem_fig = build_memory_chart(sess, ticks, memory_metric="RSS")

    cpu_vals = [v for v in cpu_fig.data[0].y if v is not None]
    mem_vals = [v for v in mem_fig.data[0].y if v is not None]

    assert min(cpu_vals) >= 0.0
    assert max(cpu_vals) <= 100.0
    assert min(mem_vals) >= 100.0
    assert max(mem_vals) <= 250.0
    assert None in cpu_fig.data[0].y
    assert None in mem_fig.data[0].y

    assert cpu_fig.data[0].fillgradient.type == "vertical"
    assert mem_fig.data[0].fillgradient.type == "vertical"
    assert cpu_fig.layout.yaxis.griddash == "dash"
    assert cpu_fig.layout.yaxis.showgrid is True
    assert cpu_fig.layout.xaxis.showgrid is False

    helpers_fig = build_top_helpers_chart(
        [
            ProcessSampleRecord(
                pid=101,
                create_time=2.0,
                ppid=100,
                name="Helper",
                role="child",
                cpu_percent=5.0,
                rss_bytes=120 * BYTES_PER_MIB,
                vms_bytes=200 * BYTES_PER_MIB,
                status="ok",
            )
        ]
    )
    assert helpers_fig is not None
    assert helpers_fig.data[0].marker.color == COLORS["purple"]
