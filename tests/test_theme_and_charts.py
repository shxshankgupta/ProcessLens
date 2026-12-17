"""Tests for single theme configuration, local Barlow font bundling, and non-overshooting chart curves."""

from __future__ import annotations

from processlens.charts import build_cpu_chart, build_memory_chart, build_top_helpers_chart
from processlens.models import BYTES_PER_MIB, ProcessSampleRecord, SessionRecord, TickSampleRecord
from processlens.theme import COLORS, FONTS_DIR, SPACING, TYPOGRAPHY, build_streamlit_css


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
