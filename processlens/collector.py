"""Single background collector thread coordinating through SQLite."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, replace
from typing import Callable

from processlens.db import ActiveSessionExistsError, Database, DatabaseError, utc_now_iso
from processlens.models import SessionConfig, SessionRecord, TickSampleRecord
from processlens.sampler import SessionSampler, get_logical_cpu_count


class ProcessNotFoundError(RuntimeError):
    """Raised when the target process cannot be found or its PID was reused."""


class InvalidSessionStateError(RuntimeError):
    """Raised when a pause/resume/stop transition is invalid for the current session state."""


@dataclass(frozen=True)
class CollectorStatus:
    """Thread-safe snapshot of collector runtime health."""

    thread_alive: bool
    active_session: SessionRecord | None
    recovered_incomplete_on_startup: int
    pending_retry_ticks: int
    last_error: str | None


class BackgroundCollector:
    """Manages a single daemon collector thread for ProcessLens.

    Intended to be instantiated once per Streamlit server process via
    `st.cache_resource` so collection continues across UI reruns and even
    when browser tabs close.
    """

    def __init__(
        self,
        db: Database,
        sampler_factory: Callable[[SessionConfig], SessionSampler] | None = None,
        clock: Callable[[], float] = time.monotonic,
        utc_clock: Callable[[], str] = utc_now_iso,
        cpu_count_fn: Callable[[], int] = get_logical_cpu_count,
        start_thread: bool = True,
    ) -> None:
        self.db = db
        self._sampler_factory = sampler_factory or self._default_sampler_factory
        self._clock = clock
        self._utc_clock = utc_clock
        self._cpu_count_fn = cpu_count_fn

        self.recovered_incomplete_on_startup = self.db.mark_active_sessions_incomplete(
            ended_at_utc=self._utc_clock()
        )

        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._stop_requested = False

        self._active_session: SessionRecord | None = None
        self._sampler: SessionSampler | None = None
        self._seq_no: int = 0
        self._next_tick_mono: float = 0.0
        self._pending_ticks: list[TickSampleRecord] = []
        self._last_error: str | None = None

        self._thread: threading.Thread | None = None
        if start_thread:
            self._thread = threading.Thread(
                target=self._run_loop,
                name="ProcessLensCollector",
                daemon=True,
            )
            self._thread.start()

    def _default_sampler_factory(self, config: SessionConfig) -> SessionSampler:
        return SessionSampler(
            target_pid=config.target_pid,
            target_create_time=config.target_create_time,
            include_children=config.include_children,
            clock=self._clock,
            utc_clock=self._utc_clock,
            group_type=config.group_type,
            bundle_path=config.bundle_path,
        )

    def start_session(self, config: SessionConfig) -> SessionRecord:
        config.validate()
        with self._lock:
            if self._active_session is not None or self.db.get_active_session() is not None:
                raise ActiveSessionExistsError(
                    "An active session is already running or paused. Stop it before starting a new one."
                )

            sampler = self._sampler_factory(config)
            if not sampler.prime():
                raise ProcessNotFoundError(
                    f"Process '{config.process_name}' (PID {config.target_pid}) is no longer running "
                    "or its PID was reassigned."
                )

            start_mono = sampler.last_sample_monotonic or self._clock()
            session = SessionRecord(
                id=uuid.uuid4().hex[:12],
                process_name=config.process_name.strip(),
                target_pid=config.target_pid,
                target_create_time=config.target_create_time,
                cmdline=config.cmdline,
                include_children=config.include_children,
                interval_sec=float(config.interval_sec),
                status="running",
                end_reason=None,
                started_at_utc=self._utc_clock(),
                ended_at_utc=None,
                start_monotonic_sec=start_mono,
                logical_cpu_count=self._cpu_count_fn(),
                is_demo=False,
                notes=config.notes.strip(),
                group_type=config.group_type,
                bundle_path=config.bundle_path,
            )
            self.db.create_session(session)
            self._active_session = session
            self._sampler = sampler
            self._seq_no = 0
            self._next_tick_mono = start_mono + session.interval_sec
            self._last_error = None
            self._wake_event.set()
            return session

    def pause_session(self) -> SessionRecord:
        with self._lock:
            if self._active_session is None:
                raise InvalidSessionStateError("No active monitoring session to pause.")
            if self._active_session.status != "running":
                raise InvalidSessionStateError(
                    f"Cannot pause session in '{self._active_session.status}' state."
                )
            self.db.update_session_status(self._active_session.id, status="paused")
            self._active_session = replace(self._active_session, status="paused")
            self._wake_event.set()
            return self._active_session

    def resume_session(self) -> SessionRecord:
        with self._lock:
            if self._active_session is None:
                raise InvalidSessionStateError("No active monitoring session to resume.")
            if self._active_session.status != "paused":
                raise InvalidSessionStateError(
                    f"Cannot resume session in '{self._active_session.status}' state."
                )
            assert self._sampler is not None
            if not self._sampler.prepare_resume():
                ended_ts = self._utc_clock()
                self.db.update_session_status(
                    self._active_session.id,
                    status="exited",
                    end_reason="process_exited_while_paused",
                    ended_at_utc=ended_ts,
                )
                self._active_session = None
                self._sampler = None
                self._wake_event.set()
                raise ProcessNotFoundError(
                    "Monitored process exited while the session was paused. Session saved as exited."
                )

            self.db.update_session_status(self._active_session.id, status="running")
            self._active_session = replace(self._active_session, status="running")
            self._next_tick_mono = self._clock() + self._active_session.interval_sec
            self._wake_event.set()
            return self._active_session

    def stop_session(self) -> SessionRecord | None:
        with self._lock:
            if self._active_session is None:
                active = self.db.get_active_session()
                if active is None:
                    return None
                ended_ts = self._utc_clock()
                self.db.update_session_status(
                    active.id,
                    status="completed",
                    end_reason="user_stopped",
                    ended_at_utc=ended_ts,
                )
                return replace(active, status="completed", end_reason="user_stopped", ended_at_utc=ended_ts)

            ended_ts = self._utc_clock()
            self._flush_pending_locked()
            self.db.update_session_status(
                self._active_session.id,
                status="completed",
                end_reason="user_stopped",
                ended_at_utc=ended_ts,
            )
            stopped = replace(
                self._active_session,
                status="completed",
                end_reason="user_stopped",
                ended_at_utc=ended_ts,
            )
            self._active_session = None
            self._sampler = None
            self._wake_event.set()
            return stopped

    def _flush_pending_locked(self) -> None:
        while self._pending_ticks:
            head = self._pending_ticks[0]
            try:
                self.db.insert_tick_sample(head)
                self._pending_ticks.pop(0)
            except DatabaseError as exc:
                self._last_error = f"Database write retry pending ({len(self._pending_ticks)} buffered): {exc}"
                break
        if not self._pending_ticks and self._last_error and "Database write retry" in self._last_error:
            self._last_error = None

    def step_once(self) -> bool:
        """Execute one collector check/tick cycle synchronously. Returns True if a sample was taken."""
        with self._lock:
            self._flush_pending_locked()
            session = self._active_session
            sampler = self._sampler
            if session is None or sampler is None or session.status != "running":
                return False

            now = self._clock()
            if now < self._next_tick_mono:
                return False

            next_seq = self._seq_no + 1
            tick, target_alive = sampler.sample_tick(
                session_id=session.id,
                seq_no=next_seq,
                start_monotonic_sec=session.start_monotonic_sec,
                interval_sec=session.interval_sec,
            )

            if not target_alive:
                ended_ts = self._utc_clock()
                try:
                    self.db.update_session_status(
                        session.id,
                        status="exited",
                        end_reason="process_exited",
                        ended_at_utc=ended_ts,
                    )
                except DatabaseError as exc:
                    self._last_error = f"Failed to mark exited session in SQLite: {exc}"
                self._active_session = None
                self._sampler = None
                return False

            if tick is not None:
                self._seq_no = next_seq
                try:
                    self.db.insert_tick_sample(tick)
                    if self._last_error and "Database" in self._last_error:
                        self._last_error = None
                except DatabaseError as exc:
                    # Never silently discard collected data: buffer for retry.
                    self._pending_ticks.append(tick)
                    self._last_error = f"Database write error (buffered {len(self._pending_ticks)} sample(s)): {exc}"

            now_after = self._clock()
            scheduled_next = self._next_tick_mono + session.interval_sec
            # Avoid burst catch-up ticks after system sleep or long stalls.
            if scheduled_next <= now_after:
                self._next_tick_mono = now_after + session.interval_sec
            else:
                self._next_tick_mono = scheduled_next
            return True

    def _run_loop(self) -> None:
        while not self._stop_requested:
            try:
                self.step_once()
            except Exception as exc:  # pragma: no cover - defensive guard for daemon thread
                with self._lock:
                    self._last_error = f"Unexpected collector error: {exc}"

            wait_sec = 0.5
            with self._lock:
                if self._active_session is not None and self._active_session.status == "running":
                    remaining = self._next_tick_mono - self._clock()
                    wait_sec = max(0.02, min(1.0, remaining))
            self._wake_event.wait(timeout=wait_sec)
            self._wake_event.clear()

    def get_status_snapshot(self) -> CollectorStatus:
        with self._lock:
            return CollectorStatus(
                thread_alive=self._thread.is_alive() if self._thread is not None else False,
                active_session=self._active_session,
                recovered_incomplete_on_startup=self.recovered_incomplete_on_startup,
                pending_retry_ticks=len(self._pending_ticks),
                last_error=self._last_error,
            )

    def shutdown(self, timeout_sec: float = 2.0) -> None:
        self._stop_requested = True
        self._wake_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout_sec)
