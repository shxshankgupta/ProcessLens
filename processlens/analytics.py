"""Descriptive statistics, memory growth detection, and session comparison."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Sequence

from processlens.models import (
    BYTES_PER_MIB,
    MIN_P95_SAMPLES,
    GrowthConfig,
    SessionRecord,
    TickSampleRecord,
)


def percentile_linear(values: Sequence[float], q: float) -> float | None:
    """Compute the q-th percentile (0..100) with linear interpolation."""
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (q / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] + frac * (ordered[hi] - ordered[lo])


@dataclass(frozen=True)
class MetricSummary:
    """Summary statistics for a single numeric series."""

    sample_count: int
    average: float | None
    peak: float | None
    p95: float | None
    p95_status: str  # "ok" or "not enough data"

    @property
    def p95_display(self) -> str:
        if self.p95 is None:
            return f"Not enough data ({self.sample_count}/{MIN_P95_SAMPLES} samples)"
        return f"{self.p95:.2f}"


@dataclass(frozen=True)
class MemoryGrowthAssessment:
    """Result of evaluating sustained memory growth on a session."""

    flagged: bool
    label: str
    reason: str
    duration_sec: float
    baseline_mib: float | None
    recent_mib: float | None
    delta_mib: float | None
    delta_percent: float | None


@dataclass(frozen=True)
class SessionStats:
    """Full descriptive statistics for one monitoring session."""

    session: SessionRecord
    total_ticks: int
    duration_sec: float
    gap_count: int
    missing_process_readings: int
    cpu: MetricSummary
    rss_mib: MetricSummary
    monitor_cpu_avg: float | None
    monitor_cpu_peak: float | None
    monitor_rss_mib_avg: float | None
    monitor_rss_mib_peak: float | None
    memory_growth: MemoryGrowthAssessment
    memory_metric: str = "RSS"  # "USS" or "RSS"


@dataclass(frozen=True)
class SessionComparisonResult:
    """Descriptive comparison across two or more sessions with mismatch warnings."""

    summaries: list[SessionStats]
    warnings: list[str]
    disclaimer: str


def _summarize_series(values: Sequence[float]) -> MetricSummary:
    count = len(values)
    if count == 0:
        return MetricSummary(
            sample_count=0,
            average=None,
            peak=None,
            p95=None,
            p95_status="not enough data",
        )
    avg_val = sum(values) / count
    peak_val = max(values)
    if count < MIN_P95_SAMPLES:
        return MetricSummary(
            sample_count=count,
            average=avg_val,
            peak=peak_val,
            p95=None,
            p95_status="not enough data",
        )
    return MetricSummary(
        sample_count=count,
        average=avg_val,
        peak=peak_val,
        p95=percentile_linear(values, 95.0),
        p95_status="ok",
    )


def evaluate_memory_growth(
    samples: Sequence[TickSampleRecord],
    config: GrowthConfig | None = None,
) -> MemoryGrowthAssessment:
    """Evaluate whether a session exhibits sustained memory growth.

    Flags "Possible memory growth" ONLY when:
      1. Elapsed observation span >= config.min_duration_sec (default 300s / 5 min)
      2. At least MIN_P95_SAMPLES (20) valid RSS samples are present
      3. Late-window median exceeds early-window baseline median by BOTH
         > config.min_growth_mb (default 50 MiB) AND > config.min_growth_percent (default 10%)
      4. Growth is sustained: >= 80% of late-window samples AND the final 3-sample median
         remain above the combined threshold (filtering out temporary spikes).

    Never describes the pattern as a memory leak.
    """
    cfg = config or GrowthConfig()
    cfg.validate()

    use_uss = bool(samples) and all(
        s.memory_metric == "USS" and s.combined_uss_bytes is not None
        for s in samples
        if s.combined_rss_bytes is not None
    )
    valid = [
        (
            s.elapsed_sec,
            (s.combined_uss_bytes if use_uss else s.combined_rss_bytes) / BYTES_PER_MIB,  # type: ignore[operator]
        )
        for s in samples
        if (s.combined_uss_bytes if use_uss else s.combined_rss_bytes) is not None
    ]
    if len(valid) < 2:
        duration = valid[0][0] if valid else 0.0
        return MemoryGrowthAssessment(
            flagged=False,
            label="Not enough data",
            reason="At least 20 valid RSS samples and minimum duration are required.",
            duration_sec=duration,
            baseline_mib=None,
            recent_mib=None,
            delta_mib=None,
            delta_percent=None,
        )

    duration_sec = max(0.0, valid[-1][0] - valid[0][0])
    if len(valid) < MIN_P95_SAMPLES or duration_sec < cfg.min_duration_sec:
        return MemoryGrowthAssessment(
            flagged=False,
            label="Below evaluation window",
            reason=(
                f"Observed {duration_sec:.0f}s across {len(valid)} valid RSS samples; "
                f"requires >= {cfg.min_duration_sec:.0f}s and >= {MIN_P95_SAMPLES} samples."
            ),
            duration_sec=duration_sec,
            baseline_mib=None,
            recent_mib=None,
            delta_mib=None,
            delta_percent=None,
        )

    rss_values = [v[1] for v in valid]
    window_size = max(5, len(rss_values) // 4)
    if window_size * 2 > len(rss_values):
        window_size = len(rss_values) // 2

    early_window = rss_values[:window_size]
    late_window = rss_values[-window_size:]

    baseline_mib = float(statistics.median(early_window))
    recent_mib = float(statistics.median(late_window))
    delta_mib = recent_mib - baseline_mib
    delta_percent = (delta_mib / baseline_mib * 100.0) if baseline_mib > 0.0 else 0.0

    required_rise_mib = max(cfg.min_growth_mb, baseline_mib * (cfg.min_growth_percent / 100.0))
    meets_magnitude = (delta_mib > cfg.min_growth_mb) and (delta_percent > cfg.min_growth_percent)

    threshold_mib = baseline_mib + required_rise_mib
    sustained_hits = sum(1 for val in late_window if val > threshold_mib)
    sustained_ratio = sustained_hits / len(late_window)
    tail_median = float(statistics.median(rss_values[-min(3, len(rss_values)) :]))
    is_sustained = (sustained_ratio >= 0.80) and (tail_median > threshold_mib)

    if meets_magnitude and is_sustained:
        return MemoryGrowthAssessment(
            flagged=True,
            label="Possible memory growth",
            reason=(
                f"Median RSS rose from {baseline_mib:.1f} MiB to {recent_mib:.1f} MiB "
                f"(+{delta_mib:.1f} MiB, +{delta_percent:.1f}%) over {duration_sec / 60.0:.1f} min "
                f"and remained sustained in {sustained_hits}/{len(late_window)} late-window samples."
            ),
            duration_sec=duration_sec,
            baseline_mib=baseline_mib,
            recent_mib=recent_mib,
            delta_mib=delta_mib,
            delta_percent=delta_percent,
        )

    if meets_magnitude and not is_sustained:
        return MemoryGrowthAssessment(
            flagged=False,
            label="Transient RSS increase (not sustained)",
            reason=(
                f"Median RSS rose +{delta_mib:.1f} MiB (+{delta_percent:.1f}%), but the increase "
                f"was not sustained through the tail window ({sustained_hits}/{len(late_window)} samples above threshold)."
            ),
            duration_sec=duration_sec,
            baseline_mib=baseline_mib,
            recent_mib=recent_mib,
            delta_mib=delta_mib,
            delta_percent=delta_percent,
        )

    return MemoryGrowthAssessment(
        flagged=False,
        label="No sustained memory growth detected",
        reason=(
            f"Median RSS changed by {delta_mib:+.1f} MiB ({delta_percent:+.1f}%) over "
            f"{duration_sec / 60.0:.1f} min (thresholds: > {cfg.min_growth_mb:.0f} MiB and > {cfg.min_growth_percent:.0f}%)."
        ),
        duration_sec=duration_sec,
        baseline_mib=baseline_mib,
        recent_mib=recent_mib,
        delta_mib=delta_mib,
        delta_percent=delta_percent,
    )


def compute_session_stats(
    session: SessionRecord,
    samples: Sequence[TickSampleRecord],
    growth_config: GrowthConfig | None = None,
) -> SessionStats:
    """Compute descriptive statistics for one session from its recorded ticks."""
    cpu_vals = [float(s.combined_cpu_percent) for s in samples if s.combined_cpu_percent is not None]
    use_uss = bool(samples) and all(
        s.memory_metric == "USS" and s.combined_uss_bytes is not None
        for s in samples
        if s.combined_rss_bytes is not None
    )
    memory_metric = "USS" if use_uss and any(s.combined_uss_bytes is not None for s in samples) else "RSS"
    rss_vals = [
        float(s.combined_uss_bytes if memory_metric == "USS" else s.combined_rss_bytes) / BYTES_PER_MIB
        for s in samples
        if (s.combined_uss_bytes if memory_metric == "USS" else s.combined_rss_bytes) is not None
    ]

    mon_cpu_vals = [float(s.monitor_cpu_percent) for s in samples if s.monitor_cpu_percent is not None]
    mon_rss_vals = [
        float(s.monitor_rss_bytes) / BYTES_PER_MIB for s in samples if s.monitor_rss_bytes is not None
    ]

    duration_sec = float(samples[-1].elapsed_sec) if samples else 0.0
    gap_count = sum(1 for s in samples if s.gap_detected)
    missing_readings = sum(int(s.missing_process_count) for s in samples)

    return SessionStats(
        session=session,
        total_ticks=len(samples),
        duration_sec=duration_sec,
        gap_count=gap_count,
        missing_process_readings=missing_readings,
        cpu=_summarize_series(cpu_vals),
        rss_mib=_summarize_series(rss_vals),
        monitor_cpu_avg=(sum(mon_cpu_vals) / len(mon_cpu_vals)) if mon_cpu_vals else None,
        monitor_cpu_peak=max(mon_cpu_vals) if mon_cpu_vals else None,
        monitor_rss_mib_avg=(sum(mon_rss_vals) / len(mon_rss_vals)) if mon_rss_vals else None,
        monitor_rss_mib_peak=max(mon_rss_vals) if mon_rss_vals else None,
        memory_growth=evaluate_memory_growth(samples, config=growth_config),
        memory_metric=memory_metric,
    )


def compare_sessions(
    sessions_with_samples: Sequence[tuple[SessionRecord, Sequence[TickSampleRecord]]],
    growth_config: GrowthConfig | None = None,
) -> SessionComparisonResult:
    """Build descriptive comparison summaries and warn when session settings or contexts differ."""
    summaries = [
        compute_session_stats(session, samples, growth_config=growth_config)
        for session, samples in sessions_with_samples
    ]
    warnings: list[str] = []

    if len(summaries) >= 2:
        proc_names = {s.session.process_name for s in summaries}
        if len(proc_names) > 1:
            warnings.append(
                f"Different target processes compared ({', '.join(sorted(proc_names))})."
            )

        intervals = {round(s.session.interval_sec, 3) for s in summaries}
        if len(intervals) > 1:
            formatted = ", ".join(f"{iv}s" for iv in sorted(intervals))
            warnings.append(
                f"Sampling intervals differ across sessions ({formatted}); CPU averaging and sample counts are not directly equivalent."
            )

        child_flags = {s.session.include_children for s in summaries}
        if len(child_flags) > 1:
            warnings.append(
                "Child-process inclusion differs across sessions (some include children, others monitor only the root PID)."
            )

        cpu_counts = {s.session.logical_cpu_count for s in summaries}
        if len(cpu_counts) > 1:
            warnings.append(
                f"Logical CPU counts differ across sessions ({sorted(cpu_counts)})."
            )

        non_completed = [
            f"{s.session.id} ({s.session.status})"
            for s in summaries
            if s.session.status != "completed"
        ]
        if non_completed:
            warnings.append(
                f"Includes non-completed session(s): {', '.join(non_completed)}."
            )

        durations = [s.duration_sec for s in summaries if s.duration_sec > 0]
        if len(durations) >= 2 and max(durations) > 2.0 * min(durations):
            warnings.append(
                f"Session durations vary significantly ({min(durations):.0f}s vs {max(durations):.0f}s)."
            )

        low_sample_sessions = [
            f"{s.session.id} ({s.total_ticks} samples)"
            for s in summaries
            if s.total_ticks < MIN_P95_SAMPLES
        ]
        if low_sample_sessions:
            warnings.append(
                f"P95 is unavailable ('not enough data') for sessions under {MIN_P95_SAMPLES} samples: {', '.join(low_sample_sessions)}."
            )

        if any(s.session.is_demo for s in summaries) and any(not s.session.is_demo for s in summaries):
            warnings.append("Comparing synthetic [DEMO] data alongside real captured sessions.")

    return SessionComparisonResult(
        summaries=summaries,
        warnings=warnings,
        disclaimer=(
            "Descriptive comparison only: observed CPU or memory differences do not prove "
            "that an app caused system slowness from correlation alone."
        ),
    )


def format_duration_human(seconds: float) -> str:
    """Format elapsed seconds as a concise human-readable duration."""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {mins:02d}m {secs:02d}s"
    if mins > 0:
        return f"{mins}m {secs:02d}s"
    return f"{secs}s"


def build_plain_english_result(stats: SessionStats) -> str:
    """Return one plain-English summary line containing average and peak CPU & memory."""
    name = stats.session.process_name
    if stats.cpu.average is None or stats.rss_mib.average is None:
        return f"Waiting for the first complete sample from {name} (initial priming reading is not saved)."

    duration_txt = format_duration_human(stats.duration_sec)
    mem_label = "USS" if stats.memory_metric == "USS" else "RSS"
    line = (
        f"{name} averaged {stats.cpu.average:.1f}% CPU (peak {stats.cpu.peak:.1f}%) "
        f"and {stats.rss_mib.average:,.0f} MiB {mem_label} memory (peak {stats.rss_mib.peak:,.0f} MiB) "
        f"over {duration_txt}."
    )
    if stats.memory_growth.flagged:
        line += " Possible memory growth detected."
    return line


def compute_pair_comparison(
    run_a: SessionStats,
    run_b: SessionStats,
) -> list[dict[str, object]]:
    """Compute side-by-side metrics and percent differences ((B - A) / A * 100) for two runs.

    Duration intentionally omits percent difference.
    """

    def _pct_diff(a_val: float | None, b_val: float | None) -> float | None:
        if a_val is None or b_val is None or a_val == 0.0:
            return None
        return ((b_val - a_val) / a_val) * 100.0

    rows_spec = [
        ("CPU Average (%)", run_a.cpu.average, run_b.cpu.average, True),
        ("CPU Peak (%)", run_a.cpu.peak, run_b.cpu.peak, True),
        ("Memory Average (MiB)", run_a.rss_mib.average, run_b.rss_mib.average, True),
        ("Memory Peak (MiB)", run_a.rss_mib.peak, run_b.rss_mib.peak, True),
        ("Duration (s)", run_a.duration_sec, run_b.duration_sec, False),
    ]
    result: list[dict[str, object]] = []
    for label, val_a, val_b, show_pct in rows_spec:
        pct = _pct_diff(val_a, val_b) if show_pct else None
        result.append(
            {
                "metric": label,
                "run_a": round(val_a, 2) if val_a is not None else None,
                "run_b": round(val_b, 2) if val_b is not None else None,
                "pct_diff": round(pct, 1) if pct is not None else None,
            }
        )
    return result
