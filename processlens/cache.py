"""Incremental SQLite session buffer and chart/stats render cache for ProcessLens."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from processlens.analytics import SessionStats, compute_session_stats
from processlens.db import Database
from processlens.models import GrowthConfig, ProcessSampleRecord, SessionRecord, TickSampleRecord


@dataclass
class _SessionStateEntry:
    ticks: list[TickSampleRecord] = field(default_factory=list)
    latest_process_rows: list[ProcessSampleRecord] = field(default_factory=list)
    last_seq_no: int = 0
    stats_key: tuple[int, float, float, float] | None = None
    stats: SessionStats | None = None
    charts_seq_no: int = -1
    charts_theme: str = "dark"
    cpu_fig: Any = None
    mem_fig: Any = None
    helpers_fig: Any = None


class IncrementalSessionStore:
    """Maintains an incremental in-memory cache per session so UI refreshes never reload history."""

    def __init__(self) -> None:
        self._entries: dict[str, _SessionStateEntry] = {}

    def get_session_data(
        self,
        db: Database,
        session_id: str,
    ) -> tuple[list[TickSampleRecord], list[ProcessSampleRecord], bool]:
        """Fetch only newly committed ticks (`seq_no > last_seq_no`) and latest process rows if changed."""
        entry = self._entries.get(session_id)
        if entry is None:
            entry = _SessionStateEntry()
            self._entries[session_id] = entry

        new_ticks = db.get_session_samples_since(session_id, after_seq_no=entry.last_seq_no)
        changed = bool(new_ticks)
        if new_ticks:
            entry.ticks.extend(new_ticks)
            entry.last_seq_no = entry.ticks[-1].seq_no
            entry.latest_process_rows = db.get_latest_tick_process_rows(session_id)
        elif entry.ticks and not entry.latest_process_rows:
            entry.latest_process_rows = db.get_latest_tick_process_rows(session_id)

        return entry.ticks, entry.latest_process_rows, changed

    def get_stats(
        self,
        session: SessionRecord,
        ticks: list[TickSampleRecord],
        growth_cfg: GrowthConfig,
    ) -> SessionStats:
        entry = self._entries.setdefault(session.id, _SessionStateEntry())
        last_seq = ticks[-1].seq_no if ticks else 0
        key = (
            last_seq,
            growth_cfg.min_duration_sec,
            growth_cfg.min_growth_mb,
            growth_cfg.min_growth_percent,
        )
        if entry.stats is not None and entry.stats_key == key:
            return entry.stats
        stats = compute_session_stats(session, ticks, growth_config=growth_cfg)
        entry.stats = stats
        entry.stats_key = key
        return stats

    def get_or_build_charts(
        self,
        session: SessionRecord,
        ticks: list[TickSampleRecord],
        latest_process_rows: list[ProcessSampleRecord],
        memory_metric: str,
        build_cpu_fn: Any,
        build_mem_fn: Any,
        build_helpers_fn: Any,
        theme_mode: str = "dark",
    ) -> tuple[Any, Any, Any]:
        entry = self._entries.setdefault(session.id, _SessionStateEntry())
        last_seq = ticks[-1].seq_no if ticks else 0
        if (
            entry.charts_seq_no == last_seq
            and entry.charts_theme == theme_mode
            and entry.cpu_fig is not None
            and entry.mem_fig is not None
        ):
            return entry.cpu_fig, entry.mem_fig, entry.helpers_fig

        cpu_fig = build_cpu_fn(session, ticks)
        mem_fig = build_mem_fn(session, ticks, memory_metric=memory_metric)
        helpers_fig = build_helpers_fn(latest_process_rows, memory_metric=memory_metric)
        entry.charts_seq_no = last_seq
        entry.charts_theme = theme_mode
        entry.cpu_fig = cpu_fig
        entry.mem_fig = mem_fig
        entry.helpers_fig = helpers_fig
        return cpu_fig, mem_fig, helpers_fig

    def invalidate(self, session_id: str) -> None:
        self._entries.pop(session_id, None)
