"""SQLite persistence layer for ProcessLens."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from processlens.models import (
    ACTIVE_STATUSES,
    ProcessSampleRecord,
    SessionRecord,
    SessionStatus,
    TickSampleRecord,
)


class DatabaseError(RuntimeError):
    """Raised when a SQLite persistence operation fails."""


class ActiveSessionExistsError(RuntimeError):
    """Raised when attempting to start a session while another session is active."""


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format with millisecond precision."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Database:
    """Thread-safe SQLite repository coordinating UI reads and collector writes."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = self._connect()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=15.0,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 10000;")
            if str(self.db_path) != ":memory:":
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA synchronous = NORMAL;")
            return conn
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to open SQLite database at {self.db_path}: {exc}") from exc

    def _init_schema(self) -> None:
        with self._lock:
            try:
                with self._conn:
                    self._conn.executescript(
                        """
                        CREATE TABLE IF NOT EXISTS sessions (
                            id TEXT PRIMARY KEY,
                            process_name TEXT NOT NULL,
                            target_pid INTEGER NOT NULL,
                            target_create_time REAL NOT NULL,
                            cmdline TEXT NOT NULL DEFAULT '',
                            include_children INTEGER NOT NULL,
                            interval_sec REAL NOT NULL,
                            status TEXT NOT NULL,
                            end_reason TEXT,
                            started_at_utc TEXT NOT NULL,
                            ended_at_utc TEXT,
                            start_monotonic_sec REAL NOT NULL,
                            logical_cpu_count INTEGER NOT NULL,
                            is_demo INTEGER NOT NULL DEFAULT 0,
                            notes TEXT NOT NULL DEFAULT '',
                            group_type TEXT NOT NULL DEFAULT 'pid',
                            bundle_path TEXT NOT NULL DEFAULT ''
                        );

                        CREATE UNIQUE INDEX IF NOT EXISTS idx_single_active_session
                        ON sessions ((1))
                        WHERE status IN ('running', 'paused');

                        CREATE TABLE IF NOT EXISTS samples (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                            seq_no INTEGER NOT NULL,
                            recorded_at_utc TEXT NOT NULL,
                            monotonic_sec REAL NOT NULL,
                            elapsed_sec REAL NOT NULL,
                            dt_sec REAL,
                            gap_detected INTEGER NOT NULL DEFAULT 0,
                            combined_cpu_percent REAL,
                            combined_rss_bytes INTEGER,
                            combined_uss_bytes INTEGER,
                            memory_metric TEXT NOT NULL DEFAULT 'RSS',
                            process_count INTEGER NOT NULL,
                            missing_process_count INTEGER NOT NULL DEFAULT 0,
                            monitor_cpu_percent REAL,
                            monitor_rss_bytes INTEGER,
                            error_message TEXT,
                            UNIQUE(session_id, seq_no)
                        );

                        CREATE INDEX IF NOT EXISTS idx_samples_session_seq
                        ON samples (session_id, seq_no);

                        CREATE TABLE IF NOT EXISTS process_samples (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            sample_id INTEGER NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
                            session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                            pid INTEGER NOT NULL,
                            create_time REAL NOT NULL,
                            ppid INTEGER,
                            name TEXT NOT NULL,
                            role TEXT NOT NULL,
                            cpu_percent REAL,
                            rss_bytes INTEGER,
                            uss_bytes INTEGER,
                            vms_bytes INTEGER,
                            status TEXT NOT NULL,
                            error_message TEXT
                        );

                        CREATE INDEX IF NOT EXISTS idx_process_samples_sample
                        ON process_samples (sample_id);

                        CREATE INDEX IF NOT EXISTS idx_process_samples_session
                        ON process_samples (session_id);
                        """
                    )
                    self._migrate_sessions_columns()
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to initialize SQLite schema: {exc}") from exc

    def _migrate_sessions_columns(self) -> None:
        """Add new columns safely so existing saved DBs keep working."""
        migrations = {
            "sessions": {
                "group_type": "ALTER TABLE sessions ADD COLUMN group_type TEXT NOT NULL DEFAULT 'pid';",
                "bundle_path": "ALTER TABLE sessions ADD COLUMN bundle_path TEXT NOT NULL DEFAULT '';",
            },
            "samples": {
                "combined_uss_bytes": "ALTER TABLE samples ADD COLUMN combined_uss_bytes INTEGER;",
                "memory_metric": "ALTER TABLE samples ADD COLUMN memory_metric TEXT NOT NULL DEFAULT 'RSS';",
            },
            "process_samples": {
                "uss_bytes": "ALTER TABLE process_samples ADD COLUMN uss_bytes INTEGER;",
            },
        }
        for table, cols in migrations.items():
            existing = {
                str(r["name"])
                for r in self._conn.execute(f"PRAGMA table_info({table});").fetchall()
            }
            for col_name, ddl in cols.items():
                if col_name not in existing:
                    self._conn.execute(ddl)

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> SessionRecord:
        keys = row.keys()
        return SessionRecord(
            id=row["id"],
            process_name=row["process_name"],
            target_pid=int(row["target_pid"]),
            target_create_time=float(row["target_create_time"]),
            cmdline=row["cmdline"] or "",
            include_children=bool(row["include_children"]),
            interval_sec=float(row["interval_sec"]),
            status=row["status"],
            end_reason=row["end_reason"],
            started_at_utc=row["started_at_utc"],
            ended_at_utc=row["ended_at_utc"],
            start_monotonic_sec=float(row["start_monotonic_sec"]),
            logical_cpu_count=int(row["logical_cpu_count"]),
            is_demo=bool(row["is_demo"]),
            notes=row["notes"] or "",
            group_type=row["group_type"] if "group_type" in keys and row["group_type"] else "pid",
            bundle_path=row["bundle_path"] if "bundle_path" in keys and row["bundle_path"] else "",
        )

    def mark_active_sessions_incomplete(self, ended_at_utc: str | None = None) -> int:
        """Mark any sessions left running/paused from a prior app run as incomplete."""
        ts = ended_at_utc or utc_now_iso()
        with self._lock:
            try:
                with self._conn:
                    cursor = self._conn.execute(
                        """
                        UPDATE sessions
                        SET status = 'incomplete',
                            end_reason = COALESCE(end_reason, 'app_restarted'),
                            ended_at_utc = COALESCE(ended_at_utc, ?)
                        WHERE status IN ('running', 'paused')
                        """,
                        (ts,),
                    )
                    return int(cursor.rowcount)
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to recover interrupted sessions: {exc}") from exc

    def get_active_session(self) -> SessionRecord | None:
        with self._lock:
            try:
                row = self._conn.execute(
                    """
                    SELECT * FROM sessions
                    WHERE status IN ('running', 'paused')
                    ORDER BY started_at_utc DESC
                    LIMIT 1
                    """
                ).fetchone()
                return self._row_to_session(row) if row is not None else None
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to query active session: {exc}") from exc

    def create_session(self, session: SessionRecord) -> SessionRecord:
        with self._lock:
            if session.status in ACTIVE_STATUSES and self.get_active_session() is not None:
                raise ActiveSessionExistsError(
                    "Only one active monitoring session is allowed at a time. Stop the active session first."
                )
            try:
                with self._conn:
                    self._conn.execute(
                        """
                        INSERT INTO sessions (
                            id, process_name, target_pid, target_create_time, cmdline,
                            include_children, interval_sec, status, end_reason,
                            started_at_utc, ended_at_utc, start_monotonic_sec,
                            logical_cpu_count, is_demo, notes, group_type, bundle_path
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            session.id,
                            session.process_name,
                            session.target_pid,
                            session.target_create_time,
                            session.cmdline,
                            int(session.include_children),
                            session.interval_sec,
                            session.status,
                            session.end_reason,
                            session.started_at_utc,
                            session.ended_at_utc,
                            session.start_monotonic_sec,
                            session.logical_cpu_count,
                            int(session.is_demo),
                            session.notes,
                            session.group_type,
                            session.bundle_path,
                        ),
                    )
                return session
            except sqlite3.IntegrityError as exc:
                if "idx_single_active_session" in str(exc):
                    raise ActiveSessionExistsError(
                        "Only one active monitoring session is allowed at a time."
                    ) from exc
                raise DatabaseError(f"Failed to create session: {exc}") from exc
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to create session: {exc}") from exc

    def update_session_status(
        self,
        session_id: str,
        status: SessionStatus,
        end_reason: str | None = None,
        ended_at_utc: str | None = None,
    ) -> None:
        with self._lock:
            try:
                with self._conn:
                    self._conn.execute(
                        """
                        UPDATE sessions
                        SET status = ?,
                            end_reason = COALESCE(?, end_reason),
                            ended_at_utc = COALESCE(?, ended_at_utc)
                        WHERE id = ?
                        """,
                        (status, end_reason, ended_at_utc, session_id),
                    )
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to update session status: {exc}") from exc

    def get_session(self, session_id: str) -> SessionRecord | None:
        with self._lock:
            try:
                row = self._conn.execute(
                    "SELECT * FROM sessions WHERE id = ?",
                    (session_id,),
                ).fetchone()
                return self._row_to_session(row) if row is not None else None
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to read session {session_id}: {exc}") from exc

    def list_sessions(self, include_demo: bool = True) -> list[SessionRecord]:
        with self._lock:
            try:
                if include_demo:
                    rows = self._conn.execute(
                        "SELECT * FROM sessions ORDER BY started_at_utc DESC"
                    ).fetchall()
                else:
                    rows = self._conn.execute(
                        "SELECT * FROM sessions WHERE is_demo = 0 ORDER BY started_at_utc DESC"
                    ).fetchall()
                return [self._row_to_session(row) for row in rows]
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to list sessions: {exc}") from exc

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            try:
                session = self.get_session(session_id)
                if session is None:
                    return False
                if session.status in ACTIVE_STATUSES:
                    raise ActiveSessionExistsError(
                        "Cannot delete an active session. Stop the session before deleting."
                    )
                with self._conn:
                    cursor = self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
                    return cursor.rowcount > 0
            except ActiveSessionExistsError:
                raise
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to delete session {session_id}: {exc}") from exc

    def insert_tick_sample(self, tick: TickSampleRecord) -> int:
        with self._lock:
            try:
                with self._conn:
                    cursor = self._conn.execute(
                        """
                        INSERT INTO samples (
                            session_id, seq_no, recorded_at_utc, monotonic_sec, elapsed_sec,
                            dt_sec, gap_detected, combined_cpu_percent, combined_rss_bytes,
                            combined_uss_bytes, memory_metric,
                            process_count, missing_process_count, monitor_cpu_percent,
                            monitor_rss_bytes, error_message
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tick.session_id,
                            tick.seq_no,
                            tick.recorded_at_utc,
                            tick.monotonic_sec,
                            tick.elapsed_sec,
                            tick.dt_sec,
                            int(tick.gap_detected),
                            tick.combined_cpu_percent,
                            tick.combined_rss_bytes,
                            tick.combined_uss_bytes,
                            tick.memory_metric,
                            tick.process_count,
                            tick.missing_process_count,
                            tick.monitor_cpu_percent,
                            tick.monitor_rss_bytes,
                            tick.error_message,
                        ),
                    )
                    sample_id = int(cursor.lastrowid)
                    if tick.process_rows:
                        self._conn.executemany(
                            """
                            INSERT INTO process_samples (
                                sample_id, session_id, pid, create_time, ppid, name,
                                role, cpu_percent, rss_bytes, uss_bytes, vms_bytes, status, error_message
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            [
                                (
                                    sample_id,
                                    tick.session_id,
                                    row.pid,
                                    row.create_time,
                                    row.ppid,
                                    row.name,
                                    row.role,
                                    row.cpu_percent,
                                    row.rss_bytes,
                                    row.uss_bytes,
                                    row.vms_bytes,
                                    row.status,
                                    row.error_message,
                                )
                                for row in tick.process_rows
                            ],
                        )
                    return sample_id
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to store sample tick: {exc}") from exc

    @staticmethod
    def _row_to_process_sample(pr: sqlite3.Row) -> ProcessSampleRecord:
        keys = pr.keys()
        return ProcessSampleRecord(
            pid=int(pr["pid"]),
            create_time=float(pr["create_time"]),
            ppid=int(pr["ppid"]) if pr["ppid"] is not None else None,
            name=pr["name"],
            role=pr["role"],
            cpu_percent=float(pr["cpu_percent"]) if pr["cpu_percent"] is not None else None,
            rss_bytes=int(pr["rss_bytes"]) if pr["rss_bytes"] is not None else None,
            uss_bytes=(
                int(pr["uss_bytes"])
                if "uss_bytes" in keys and pr["uss_bytes"] is not None
                else None
            ),
            vms_bytes=int(pr["vms_bytes"]) if pr["vms_bytes"] is not None else None,
            status=pr["status"],
            error_message=pr["error_message"],
        )

    @staticmethod
    def _row_to_tick(
        sr: sqlite3.Row,
        process_rows: list[ProcessSampleRecord] | None = None,
    ) -> TickSampleRecord:
        keys = sr.keys()
        return TickSampleRecord(
            session_id=sr["session_id"],
            seq_no=int(sr["seq_no"]),
            recorded_at_utc=sr["recorded_at_utc"],
            monotonic_sec=float(sr["monotonic_sec"]),
            elapsed_sec=float(sr["elapsed_sec"]),
            dt_sec=float(sr["dt_sec"]) if sr["dt_sec"] is not None else None,
            gap_detected=bool(sr["gap_detected"]),
            combined_cpu_percent=(
                float(sr["combined_cpu_percent"])
                if sr["combined_cpu_percent"] is not None
                else None
            ),
            combined_rss_bytes=(
                int(sr["combined_rss_bytes"])
                if sr["combined_rss_bytes"] is not None
                else None
            ),
            combined_uss_bytes=(
                int(sr["combined_uss_bytes"])
                if "combined_uss_bytes" in keys and sr["combined_uss_bytes"] is not None
                else None
            ),
            memory_metric=(
                str(sr["memory_metric"])
                if "memory_metric" in keys and sr["memory_metric"]
                else "RSS"
            ),
            process_count=int(sr["process_count"]),
            missing_process_count=int(sr["missing_process_count"]),
            monitor_cpu_percent=(
                float(sr["monitor_cpu_percent"])
                if sr["monitor_cpu_percent"] is not None
                else None
            ),
            monitor_rss_bytes=(
                int(sr["monitor_rss_bytes"])
                if sr["monitor_rss_bytes"] is not None
                else None
            ),
            error_message=sr["error_message"],
            process_rows=process_rows if process_rows is not None else [],
        )

    def get_session_samples(self, session_id: str, include_process_rows: bool = False) -> list[TickSampleRecord]:
        with self._lock:
            try:
                sample_rows = self._conn.execute(
                    """
                    SELECT * FROM samples
                    WHERE session_id = ?
                    ORDER BY seq_no ASC
                    """,
                    (session_id,),
                ).fetchall()

                proc_by_sample: dict[int, list[ProcessSampleRecord]] = {}
                if include_process_rows and sample_rows:
                    p_rows = self._conn.execute(
                        """
                        SELECT * FROM process_samples
                        WHERE session_id = ?
                        ORDER BY sample_id ASC, role DESC, pid ASC
                        """,
                        (session_id,),
                    ).fetchall()
                    for pr in p_rows:
                        proc_by_sample.setdefault(int(pr["sample_id"]), []).append(
                            self._row_to_process_sample(pr)
                        )

                return [
                    self._row_to_tick(sr, proc_by_sample.get(int(sr["id"]), []))
                    for sr in sample_rows
                ]
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to load samples for session {session_id}: {exc}") from exc

    def get_session_samples_since(self, session_id: str, after_seq_no: int) -> list[TickSampleRecord]:
        """Incremental read: load only tick summary rows newer than `after_seq_no`."""
        with self._lock:
            try:
                sample_rows = self._conn.execute(
                    """
                    SELECT * FROM samples
                    WHERE session_id = ? AND seq_no > ?
                    ORDER BY seq_no ASC
                    """,
                    (session_id, after_seq_no),
                ).fetchall()
                return [self._row_to_tick(sr) for sr in sample_rows]
            except sqlite3.Error as exc:
                raise DatabaseError(
                    f"Failed to load incremental samples for session {session_id}: {exc}"
                ) from exc

    def get_latest_tick_process_rows(self, session_id: str) -> list[ProcessSampleRecord]:
        """Load per-process breakdown rows ONLY for the latest recorded tick."""
        with self._lock:
            try:
                latest_sample = self._conn.execute(
                    """
                    SELECT id FROM samples
                    WHERE session_id = ?
                    ORDER BY seq_no DESC
                    LIMIT 1
                    """,
                    (session_id,),
                ).fetchone()
                if latest_sample is None:
                    return []
                p_rows = self._conn.execute(
                    """
                    SELECT * FROM process_samples
                    WHERE sample_id = ?
                    ORDER BY role DESC, pid ASC
                    """,
                    (int(latest_sample["id"]),),
                ).fetchall()
                return [self._row_to_process_sample(pr) for pr in p_rows]
            except sqlite3.Error as exc:
                raise DatabaseError(
                    f"Failed to load latest process rows for session {session_id}: {exc}"
                ) from exc

    def get_session_sample_counts(self) -> dict[str, int]:
        with self._lock:
            try:
                rows = self._conn.execute(
                    "SELECT session_id, COUNT(*) AS cnt FROM samples GROUP BY session_id"
                ).fetchall()
                return {str(r["session_id"]): int(r["cnt"]) for r in rows}
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to fetch sample counts: {exc}") from exc

    def get_export_rows(self, session_id: str) -> list[dict[str, Any]]:
        """Return joined raw per-process rows with session and tick metadata for CSV export."""
        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT
                        sess.id AS session_id,
                        sess.process_name AS target_process_name,
                        sess.target_pid AS target_pid,
                        sess.target_create_time AS target_create_time,
                        sess.include_children AS include_children,
                        sess.interval_sec AS interval_sec,
                        sess.status AS session_status,
                        sess.end_reason AS session_end_reason,
                        sess.started_at_utc AS session_started_at_utc,
                        sess.ended_at_utc AS session_ended_at_utc,
                        sess.logical_cpu_count AS logical_cpu_count,
                        sess.is_demo AS is_demo,
                        s.seq_no AS sample_seq_no,
                        s.recorded_at_utc AS recorded_at_utc,
                        s.monotonic_sec AS monotonic_sec,
                        s.elapsed_sec AS elapsed_sec,
                        s.dt_sec AS dt_sec,
                        s.gap_detected AS gap_detected,
                        s.combined_cpu_percent AS combined_cpu_percent,
                        s.combined_rss_bytes AS combined_rss_bytes,
                        s.combined_uss_bytes AS combined_uss_bytes,
                        s.memory_metric AS memory_metric,
                        s.process_count AS combined_process_count,
                        s.missing_process_count AS missing_process_count,
                        s.monitor_cpu_percent AS monitor_cpu_percent,
                        s.monitor_rss_bytes AS monitor_rss_bytes,
                        s.error_message AS tick_error_message,
                        ps.role AS proc_role,
                        ps.pid AS proc_pid,
                        ps.create_time AS proc_create_time,
                        ps.ppid AS proc_ppid,
                        ps.name AS proc_name,
                        ps.cpu_percent AS proc_cpu_percent,
                        ps.rss_bytes AS proc_rss_bytes,
                        ps.uss_bytes AS proc_uss_bytes,
                        ps.vms_bytes AS proc_vms_bytes,
                        ps.status AS proc_status,
                        ps.error_message AS proc_error_message
                    FROM samples s
                    JOIN sessions sess ON sess.id = s.session_id
                    LEFT JOIN process_samples ps ON ps.sample_id = s.id
                    WHERE s.session_id = ?
                    ORDER BY s.seq_no ASC, ps.role DESC, ps.pid ASC
                    """,
                    (session_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.Error as exc:
                raise DatabaseError(f"Failed to export rows for session {session_id}: {exc}") from exc
