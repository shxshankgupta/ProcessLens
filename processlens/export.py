"""CSV export helper for raw per-process ProcessLens session data."""

from __future__ import annotations

import csv
import io
from typing import Any

from processlens.db import Database
from processlens.models import BYTES_PER_MIB

EXPORT_COLUMNS: tuple[str, ...] = (
    "session_id",
    "target_process_name",
    "target_pid",
    "target_create_time",
    "include_children",
    "interval_sec",
    "session_status",
    "session_end_reason",
    "session_started_at_utc",
    "session_ended_at_utc",
    "logical_cpu_count",
    "is_demo",
    "sample_seq_no",
    "recorded_at_utc",
    "monotonic_sec",
    "elapsed_sec",
    "dt_sec",
    "gap_detected",
    "combined_cpu_percent",
    "combined_rss_bytes",
    "combined_rss_mib",
    "combined_uss_bytes",
    "combined_uss_mib",
    "memory_metric",
    "combined_process_count",
    "missing_process_count",
    "monitor_cpu_percent",
    "monitor_rss_bytes",
    "monitor_rss_mib",
    "tick_error_message",
    "proc_role",
    "proc_pid",
    "proc_create_time",
    "proc_ppid",
    "proc_name",
    "proc_cpu_percent",
    "proc_rss_bytes",
    "proc_rss_mib",
    "proc_uss_bytes",
    "proc_uss_mib",
    "proc_vms_bytes",
    "proc_status",
    "proc_error_message",
)


def rows_to_csv(raw_rows: list[dict[str, Any]]) -> str:
    """Serialize joined raw per-process session rows to CSV with clearly labelled combined columns."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(EXPORT_COLUMNS), extrasaction="ignore")
    writer.writeheader()

    for row in raw_rows:
        enriched = dict(row)
        enriched["include_children"] = bool(row.get("include_children"))
        enriched["gap_detected"] = bool(row.get("gap_detected"))
        enriched["is_demo"] = bool(row.get("is_demo"))

        comb_rss = row.get("combined_rss_bytes")
        enriched["combined_rss_mib"] = (
            round(float(comb_rss) / BYTES_PER_MIB, 4) if comb_rss is not None else ""
        )
        comb_uss = row.get("combined_uss_bytes")
        enriched["combined_uss_mib"] = (
            round(float(comb_uss) / BYTES_PER_MIB, 4) if comb_uss is not None else ""
        )
        mon_rss = row.get("monitor_rss_bytes")
        enriched["monitor_rss_mib"] = (
            round(float(mon_rss) / BYTES_PER_MIB, 4) if mon_rss is not None else ""
        )
        proc_rss = row.get("proc_rss_bytes")
        enriched["proc_rss_mib"] = (
            round(float(proc_rss) / BYTES_PER_MIB, 4) if proc_rss is not None else ""
        )
        proc_uss = row.get("proc_uss_bytes")
        enriched["proc_uss_mib"] = (
            round(float(proc_uss) / BYTES_PER_MIB, 4) if proc_uss is not None else ""
        )
        writer.writerow(enriched)

    return buf.getvalue()


def export_session_csv(db: Database, session_id: str) -> str:
    """Load raw per-process rows for a session from SQLite and render CSV text."""
    raw_rows = db.get_export_rows(session_id)
    return rows_to_csv(raw_rows)
