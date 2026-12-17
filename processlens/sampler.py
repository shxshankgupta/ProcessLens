"""Process discovery and psutil sampling logic for ProcessLens."""

from __future__ import annotations

import contextlib
import os
import time
from typing import Any, Callable

import psutil

from processlens.apps import CachedGroupResolver
from processlens.db import utc_now_iso
from processlens.models import GroupType, ProcessInfo, ProcessSampleRecord, TickSampleRecord

CREATE_TIME_TOLERANCE_SEC = 0.05


def get_logical_cpu_count() -> int:
    """Return the number of logical CPUs available on this host."""
    return psutil.cpu_count(logical=True) or 1


def matches_identity(proc: Any, pid: int, create_time: float, tol: float = CREATE_TIME_TOLERANCE_SEC) -> bool:
    """Return True if a process handle matches both PID and creation timestamp."""
    if getattr(proc, "pid", None) != pid:
        return False
    try:
        actual_ct = float(proc.create_time())
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
        return False
    return abs(actual_ct - create_time) <= tol


def list_processes() -> list[ProcessInfo]:
    """Return a snapshot of running local processes for the searchable selector."""
    results: list[ProcessInfo] = []
    attrs = ["pid", "name", "create_time", "username", "cmdline", "status", "ppid"]
    for proc in psutil.process_iter(attrs=attrs):
        try:
            info = proc.info
            pid = int(info["pid"])
            create_time = info.get("create_time")
            if create_time is None:
                continue
            name = (info.get("name") or f"pid-{pid}").strip()
            raw_cmd = info.get("cmdline") or []
            cmdline = " ".join(str(part) for part in raw_cmd if part) if isinstance(raw_cmd, list) else str(raw_cmd)
            results.append(
                ProcessInfo(
                    pid=pid,
                    create_time=float(create_time),
                    name=name,
                    username=str(info.get("username") or ""),
                    cmdline=cmdline,
                    status=str(info.get("status") or ""),
                    ppid=int(info["ppid"]) if info.get("ppid") is not None else None,
                )
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue

    results.sort(key=lambda p: (p.name.lower(), p.pid))
    return results


def filter_processes(processes: list[ProcessInfo], query: str) -> list[ProcessInfo]:
    """Filter processes by case-insensitive name, PID, or command line substring."""
    cleaned = query.strip().lower()
    if not cleaned:
        return processes
    return [
        p
        for p in processes
        if cleaned in p.name.lower()
        or cleaned in str(p.pid)
        or (p.cmdline and cleaned in p.cmdline.lower())
    ]


class SessionSampler:
    """Stateful sampler for one monitoring session.

    Maintains cached psutil.Process instances keyed by (pid, create_time) so
    cpu_percent(interval=None) preserves internal baselines across ticks and
    never records the initial 0.0% priming reading.
    """

    def __init__(
        self,
        target_pid: int,
        target_create_time: float,
        include_children: bool,
        process_factory: Callable[[int], Any] = psutil.Process,
        clock: Callable[[], float] = time.monotonic,
        utc_clock: Callable[[], str] = utc_now_iso,
        monitor_pid: int | None = None,
        group_type: GroupType = "pid",
        bundle_path: str = "",
        group_resolver: Callable[[str, str, bool], list[Any]] | None = None,
    ) -> None:
        self.target_pid = target_pid
        self.target_create_time = target_create_time
        self.include_children = include_children
        self._process_factory = process_factory
        self._clock = clock
        self._utc_clock = utc_clock
        self._monitor_pid = monitor_pid if monitor_pid is not None else os.getpid()
        self.group_type: GroupType = group_type
        self.bundle_path = bundle_path
        if group_resolver is not None:
            self._group_resolver = group_resolver
        else:
            self._cached_resolver = CachedGroupResolver()
            self._group_resolver = self._cached_resolver.resolve

        self._proc_cache: dict[tuple[int, float], Any] = {}
        self._proc_meta_cache: dict[tuple[int, float], tuple[str, int | None]] = {}
        self._uss_readable: dict[tuple[int, float], bool] = {}
        self._primed_keys: set[tuple[int, float]] = set()
        self._reported_zombie_keys: set[tuple[int, float]] = set()
        self._monitor_proc: Any | None = None
        self._monitor_primed: bool = False
        self.last_sample_monotonic: float | None = None

    def _get_or_verify_root(self) -> Any | None:
        root_key = (self.target_pid, self.target_create_time)
        try:
            live_proc = self._process_factory(self.target_pid)
        except (psutil.NoSuchProcess, psutil.ZombieProcess, OSError):
            self._proc_cache.pop(root_key, None)
            self._primed_keys.discard(root_key)
            return None
        except psutil.AccessDenied:
            self._proc_cache.pop(root_key, None)
            self._primed_keys.discard(root_key)
            return None

        if not matches_identity(live_proc, self.target_pid, self.target_create_time):
            self._proc_cache.pop(root_key, None)
            self._primed_keys.discard(root_key)
            return None

        return self._proc_cache.setdefault(root_key, live_proc)

    def _prime_monitor(self) -> None:
        try:
            if self._monitor_proc is None:
                self._monitor_proc = self._process_factory(self._monitor_pid)
            self._monitor_proc.cpu_percent(interval=None)
            self._monitor_primed = True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            self._monitor_primed = False

    def prime(self, preserve_last_monotonic: bool = False) -> bool:
        """Prime CPU baselines without saving an empty 0.0% sample.

        Returns False if the target process / app group no longer exists.
        """
        if self.group_type in ("app_bundle", "webkit_group"):
            members = self._group_resolver(
                self.group_type, self.bundle_path, self.include_children
            )
            if not members:
                return False
            for proc in members:
                try:
                    p_pid = int(proc.pid)
                    p_ct = float(proc.create_time())
                    p_key = (p_pid, p_ct)
                    cached = self._proc_cache.setdefault(p_key, proc)
                    cached.cpu_percent(interval=None)
                    self._primed_keys.add(p_key)
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                    continue
            self._prime_monitor()
            if not preserve_last_monotonic or self.last_sample_monotonic is None:
                self.last_sample_monotonic = self._clock()
            return True

        root = self._get_or_verify_root()
        if root is None:
            return False

        root_key = (self.target_pid, self.target_create_time)
        try:
            root.cpu_percent(interval=None)
            self._primed_keys.add(root_key)
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            return False
        except psutil.AccessDenied:
            pass

        if self.include_children:
            try:
                children = root.children(recursive=True)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                children = []
            for child in children:
                try:
                    c_pid = int(child.pid)
                    c_ct = float(child.create_time())
                    c_key = (c_pid, c_ct)
                    cached_child = self._proc_cache.setdefault(c_key, child)
                    cached_child.cpu_percent(interval=None)
                    self._primed_keys.add(c_key)
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                    continue

        self._prime_monitor()
        if not preserve_last_monotonic or self.last_sample_monotonic is None:
            self.last_sample_monotonic = self._clock()
        return True

    def prepare_resume(self) -> bool:
        """Reset CPU priming baselines after a pause while keeping last_sample_monotonic for gap detection."""
        self._primed_keys.clear()
        self._monitor_primed = False
        return self.prime(preserve_last_monotonic=True)

    def _read_process_memory(
        self, proc: Any, proc_key: tuple[int, float]
    ) -> tuple[int, int | None, int]:
        """Return `(rss_bytes, uss_bytes_or_none, vms_bytes)` probing USS once per process."""
        can_uss = self._uss_readable.get(proc_key)
        if can_uss is not False and hasattr(proc, "memory_full_info"):
            try:
                full = proc.memory_full_info()
                uss_val = getattr(full, "uss", None)
                if uss_val is not None:
                    self._uss_readable[proc_key] = True
                    return int(full.rss), int(uss_val), int(full.vms)
                self._uss_readable[proc_key] = False
            except (psutil.AccessDenied, AttributeError):
                self._uss_readable[proc_key] = False
        mem = proc.memory_info()
        return int(mem.rss), None, int(mem.vms)

    def _sample_single_process(
        self,
        proc: Any,
        proc_key: tuple[int, float],
        role: str,
    ) -> tuple[ProcessSampleRecord, bool]:
        """Collect CPU and memory metrics for one process. Returns (record, is_denied_or_error)."""
        pid, create_time = proc_key
        oneshot_ctx = proc.oneshot() if hasattr(proc, "oneshot") else contextlib.nullcontext()
        with oneshot_ctx:
            cached_meta = self._proc_meta_cache.get(proc_key)
            if cached_meta is not None:
                name, ppid = cached_meta
            else:
                name = f"pid-{pid}"
                ppid = None
                try:
                    name = str(proc.name() or name)
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                    pass
                try:
                    raw_ppid = proc.ppid()
                    ppid = int(raw_ppid) if raw_ppid is not None else None
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                    ppid = None
                self._proc_meta_cache[proc_key] = (name, ppid)

            try:
                proc_status = str(proc.status())
                if proc_status == getattr(psutil, "STATUS_ZOMBIE", "zombie"):
                    return (
                        ProcessSampleRecord(
                            pid=pid,
                            create_time=create_time,
                            ppid=ppid,
                            name=name,
                            role=role,  # type: ignore[arg-type]
                            cpu_percent=None,
                            rss_bytes=None,
                            uss_bytes=None,
                            vms_bytes=None,
                            status="zombie",
                            error_message="Process is in zombie state",
                        ),
                        False,
                    )
            except psutil.ZombieProcess:
                return (
                    ProcessSampleRecord(
                        pid=pid,
                        create_time=create_time,
                        ppid=ppid,
                        name=name,
                        role=role,  # type: ignore[arg-type]
                        cpu_percent=None,
                        rss_bytes=None,
                        uss_bytes=None,
                        vms_bytes=None,
                        status="zombie",
                        error_message="Process is in zombie state",
                    ),
                    False,
                )
            except psutil.NoSuchProcess:
                return (
                    ProcessSampleRecord(
                        pid=pid,
                        create_time=create_time,
                        ppid=ppid,
                        name=name,
                        role=role,  # type: ignore[arg-type]
                        cpu_percent=None,
                        rss_bytes=None,
                        uss_bytes=None,
                        vms_bytes=None,
                        status="exited",
                        error_message="Process exited during sampling",
                    ),
                    True,
                )
            except (psutil.AccessDenied, OSError):
                pass

            try:
                rss_bytes, uss_bytes, vms_bytes = self._read_process_memory(proc, proc_key)
            except psutil.NoSuchProcess:
                return (
                    ProcessSampleRecord(
                        pid=pid,
                        create_time=create_time,
                        ppid=ppid,
                        name=name,
                        role=role,  # type: ignore[arg-type]
                        cpu_percent=None,
                        rss_bytes=None,
                        uss_bytes=None,
                        vms_bytes=None,
                        status="exited",
                        error_message="Process exited before memory read",
                    ),
                    True,
                )
            except psutil.ZombieProcess:
                return (
                    ProcessSampleRecord(
                        pid=pid,
                        create_time=create_time,
                        ppid=ppid,
                        name=name,
                        role=role,  # type: ignore[arg-type]
                        cpu_percent=None,
                        rss_bytes=None,
                        uss_bytes=None,
                        vms_bytes=None,
                        status="zombie",
                        error_message="Zombie process",
                    ),
                    False,
                )
            except (psutil.AccessDenied, OSError) as exc:
                return (
                    ProcessSampleRecord(
                        pid=pid,
                        create_time=create_time,
                        ppid=ppid,
                        name=name,
                        role=role,  # type: ignore[arg-type]
                        cpu_percent=None,
                        rss_bytes=None,
                        uss_bytes=None,
                        vms_bytes=None,
                        status="access_denied",
                        error_message=str(exc) or "Access denied",
                    ),
                    True,
                )

            if proc_key not in self._primed_keys:
                try:
                    proc.cpu_percent(interval=None)
                    self._primed_keys.add(proc_key)
                    return (
                        ProcessSampleRecord(
                            pid=pid,
                            create_time=create_time,
                            ppid=ppid,
                            name=name,
                            role=role,  # type: ignore[arg-type]
                            cpu_percent=None,
                            rss_bytes=rss_bytes,
                            uss_bytes=uss_bytes,
                            vms_bytes=vms_bytes,
                            status="priming",
                            error_message="Initial CPU baseline priming; CPU recorded on next tick",
                        ),
                        False,
                    )
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError) as exc:
                    return (
                        ProcessSampleRecord(
                            pid=pid,
                            create_time=create_time,
                            ppid=ppid,
                            name=name,
                            role=role,  # type: ignore[arg-type]
                            cpu_percent=None,
                            rss_bytes=rss_bytes,
                            uss_bytes=uss_bytes,
                            vms_bytes=vms_bytes,
                            status="error",
                            error_message=str(exc),
                        ),
                        True,
                    )

            try:
                cpu_val = float(proc.cpu_percent(interval=None))
                return (
                    ProcessSampleRecord(
                        pid=pid,
                        create_time=create_time,
                        ppid=ppid,
                        name=name,
                        role=role,  # type: ignore[arg-type]
                        cpu_percent=cpu_val,
                        rss_bytes=rss_bytes,
                        uss_bytes=uss_bytes,
                        vms_bytes=vms_bytes,
                        status="ok",
                        error_message=None,
                    ),
                    False,
                )
            except psutil.NoSuchProcess:
                return (
                    ProcessSampleRecord(
                        pid=pid,
                        create_time=create_time,
                        ppid=ppid,
                        name=name,
                        role=role,  # type: ignore[arg-type]
                        cpu_percent=None,
                        rss_bytes=rss_bytes,
                        uss_bytes=uss_bytes,
                        vms_bytes=vms_bytes,
                        status="exited",
                        error_message="Process exited during CPU read",
                    ),
                    True,
                )
            except psutil.ZombieProcess:
                return (
                    ProcessSampleRecord(
                        pid=pid,
                        create_time=create_time,
                        ppid=ppid,
                        name=name,
                        role=role,  # type: ignore[arg-type]
                        cpu_percent=None,
                        rss_bytes=rss_bytes,
                        uss_bytes=uss_bytes,
                        vms_bytes=vms_bytes,
                        status="zombie",
                        error_message="Zombie process",
                    ),
                    False,
                )
            except (psutil.AccessDenied, OSError) as exc:
                return (
                    ProcessSampleRecord(
                        pid=pid,
                        create_time=create_time,
                        ppid=ppid,
                        name=name,
                        role=role,  # type: ignore[arg-type]
                        cpu_percent=None,
                        rss_bytes=rss_bytes,
                        uss_bytes=uss_bytes,
                        vms_bytes=vms_bytes,
                        status="access_denied" if isinstance(exc, psutil.AccessDenied) else "error",
                        error_message=str(exc) or type(exc).__name__,
                    ),
                    True,
                )

    def _sample_monitor_self(self) -> tuple[float | None, int | None]:
        try:
            if self._monitor_proc is None:
                self._monitor_proc = self._process_factory(self._monitor_pid)
            oneshot_ctx = (
                self._monitor_proc.oneshot()
                if hasattr(self._monitor_proc, "oneshot")
                else contextlib.nullcontext()
            )
            with oneshot_ctx:
                rss = int(self._monitor_proc.memory_info().rss)
                if not self._monitor_primed:
                    self._monitor_proc.cpu_percent(interval=None)
                    self._monitor_primed = True
                    return None, rss
                cpu = float(self._monitor_proc.cpu_percent(interval=None))
                return cpu, rss
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            return None, None

    def sample_tick(
        self,
        session_id: str,
        seq_no: int,
        start_monotonic_sec: float,
        interval_sec: float,
    ) -> tuple[TickSampleRecord | None, bool]:
        """Collect one sampling tick.

        Returns `(tick_record, target_alive)`.
        If the target process (or all processes in the app group) exited, returns `(None, False)`.
        """
        if self.group_type in ("app_bundle", "webkit_group"):
            return self._sample_group_tick(session_id, seq_no, start_monotonic_sec, interval_sec)

        root = self._get_or_verify_root()
        if root is None:
            return None, False

        now_mono = self._clock()
        recorded_utc = self._utc_clock()
        elapsed_sec = max(0.0, now_mono - start_monotonic_sec)
        dt_sec = (
            max(0.0, now_mono - self.last_sample_monotonic)
            if self.last_sample_monotonic is not None
            else None
        )
        gap_threshold = max(interval_sec * 1.5, interval_sec + 0.75)
        gap_detected = dt_sec is not None and dt_sec > gap_threshold
        self.last_sample_monotonic = now_mono

        root_key = (self.target_pid, self.target_create_time)
        root_row, root_missing = self._sample_single_process(root, root_key, role="root")

        if root_row.status in ("exited", "zombie"):
            return None, False

        process_rows: list[ProcessSampleRecord] = [root_row]
        active_keys: set[tuple[int, float]] = {root_key}
        missing_count = 1 if root_missing else 0
        errors: list[str] = []
        if root_row.error_message and root_row.status not in ("ok", "priming"):
            errors.append(f"root({root_row.pid}): {root_row.error_message}")

        if self.include_children:
            try:
                children = root.children(recursive=True)
            except psutil.NoSuchProcess:
                return None, False
            except (psutil.AccessDenied, psutil.ZombieProcess, OSError) as exc:
                children = []
                missing_count += 1
                errors.append(f"children_enum: {exc}")

            for child in children:
                try:
                    c_pid = int(child.pid)
                    c_ct = float(child.create_time())
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                    continue
                c_key = (c_pid, c_ct)
                if c_key in active_keys:
                    continue
                active_keys.add(c_key)
                cached_child = self._proc_cache.setdefault(c_key, child)
                c_row, c_missing = self._sample_single_process(cached_child, c_key, role="child")
                missing_count += self._handle_child_row(c_row, c_key, "child", process_rows, errors)

        self._prune_caches(active_keys)

        return self._build_tick_record(
            session_id=session_id,
            seq_no=seq_no,
            recorded_utc=recorded_utc,
            now_mono=now_mono,
            elapsed_sec=elapsed_sec,
            dt_sec=dt_sec,
            gap_detected=gap_detected,
            process_rows=process_rows,
            missing_count=missing_count,
            errors=errors,
        ), True

    def _handle_child_row(
        self,
        row: ProcessSampleRecord,
        proc_key: tuple[int, float],
        role: str,
        process_rows: list[ProcessSampleRecord],
        errors: list[str],
    ) -> int:
        """Append row, report a zombie child at most once, and return denied/error increment (0 or 1)."""
        if row.status == "zombie":
            if proc_key not in self._reported_zombie_keys:
                self._reported_zombie_keys.add(proc_key)
                row.error_message = "Process is in zombie state (reported once)"
                errors.append(f"{role}({row.pid}): {row.error_message}")
                process_rows.append(row)
            else:
                row.error_message = None
                process_rows.append(row)
            return 0  # Do not count zombie as a denied/missing read

        process_rows.append(row)
        if row.error_message and row.status not in ("ok", "priming"):
            errors.append(f"{role}({row.pid}): {row.error_message}")
        return 1 if row.status in ("access_denied", "exited", "error") else 0

    def _prune_caches(self, active_keys: set[tuple[int, float]]) -> None:
        stale_keys = [k for k in self._proc_cache if k not in active_keys]
        for k in stale_keys:
            self._proc_cache.pop(k, None)
            self._proc_meta_cache.pop(k, None)
            self._uss_readable.pop(k, None)
            self._primed_keys.discard(k)

    def _sample_group_tick(
        self,
        session_id: str,
        seq_no: int,
        start_monotonic_sec: float,
        interval_sec: float,
    ) -> tuple[TickSampleRecord | None, bool]:
        """Collect one tick across all processes belonging to an `.app` bundle or WebKit group."""
        members = self._group_resolver(self.group_type, self.bundle_path, self.include_children)
        if not members:
            return None, False

        now_mono = self._clock()
        recorded_utc = self._utc_clock()
        elapsed_sec = max(0.0, now_mono - start_monotonic_sec)
        dt_sec = (
            max(0.0, now_mono - self.last_sample_monotonic)
            if self.last_sample_monotonic is not None
            else None
        )
        gap_threshold = max(interval_sec * 1.5, interval_sec + 0.75)
        gap_detected = dt_sec is not None and dt_sec > gap_threshold
        self.last_sample_monotonic = now_mono

        process_rows: list[ProcessSampleRecord] = []
        active_keys: set[tuple[int, float]] = set()
        missing_count = 0
        non_zombie_live = 0
        errors: list[str] = []

        for proc in members:
            try:
                p_pid = int(proc.pid)
                p_ct = float(proc.create_time())
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                continue
            p_key = (p_pid, p_ct)
            if p_key in active_keys:
                continue
            active_keys.add(p_key)
            cached = self._proc_cache.setdefault(p_key, proc)
            role = (
                "root"
                if (p_pid == self.target_pid and abs(p_ct - self.target_create_time) <= CREATE_TIME_TOLERANCE_SEC)
                else "child"
            )
            row, _ = self._sample_single_process(cached, p_key, role=role)
            if row.status == "exited":
                continue
            if row.status != "zombie":
                non_zombie_live += 1
            missing_count += self._handle_child_row(row, p_key, role, process_rows, errors)

        self._prune_caches(active_keys)

        if non_zombie_live == 0:
            return None, False

        return self._build_tick_record(
            session_id=session_id,
            seq_no=seq_no,
            recorded_utc=recorded_utc,
            now_mono=now_mono,
            elapsed_sec=elapsed_sec,
            dt_sec=dt_sec,
            gap_detected=gap_detected,
            process_rows=process_rows,
            missing_count=missing_count,
            errors=errors,
        ), True

    def _build_tick_record(
        self,
        *,
        session_id: str,
        seq_no: int,
        recorded_utc: str,
        now_mono: float,
        elapsed_sec: float,
        dt_sec: float | None,
        gap_detected: bool,
        process_rows: list[ProcessSampleRecord],
        missing_count: int,
        errors: list[str],
    ) -> TickSampleRecord:
        cpu_values = [r.cpu_percent for r in process_rows if r.cpu_percent is not None]
        rss_rows = [r for r in process_rows if r.rss_bytes is not None]

        combined_cpu = sum(cpu_values) if cpu_values else None
        combined_rss = sum(r.rss_bytes for r in rss_rows if r.rss_bytes is not None) if rss_rows else None

        if rss_rows and all(r.uss_bytes is not None for r in rss_rows):
            combined_uss: int | None = sum(r.uss_bytes for r in rss_rows if r.uss_bytes is not None)
            memory_metric = "USS"
        else:
            combined_uss = None
            memory_metric = "RSS"

        monitor_cpu, monitor_rss = self._sample_monitor_self()

        return TickSampleRecord(
            session_id=session_id,
            seq_no=seq_no,
            recorded_at_utc=recorded_utc,
            monotonic_sec=now_mono,
            elapsed_sec=elapsed_sec,
            dt_sec=dt_sec,
            gap_detected=gap_detected,
            combined_cpu_percent=combined_cpu,
            combined_rss_bytes=combined_rss,
            combined_uss_bytes=combined_uss,
            memory_metric=memory_metric,
            process_count=len(process_rows),
            missing_process_count=missing_count,
            monitor_cpu_percent=monitor_cpu,
            monitor_rss_bytes=monitor_rss,
            error_message="; ".join(errors) if errors else None,
            process_rows=process_rows,
        )
