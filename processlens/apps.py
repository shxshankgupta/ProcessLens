"""macOS .app bundle discovery and WebKit grouping for ProcessLens."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Callable

import psutil

from processlens.models import RunningApp

WEBKIT_GROUP_KEY = "webkit_unverified"
WEBKIT_GROUP_NAME = "Safari WebKit (Unverified Ownership)"


@dataclass
class _RawProc:
    pid: int
    ppid: int | None
    create_time: float
    name: str
    exe: str
    cmdline: str
    rss_bytes: int
    cpu_percent: float


def extract_outer_app_bundle(exe_path: str) -> tuple[str, str] | None:
    """Return `(bundle_path, app_name)` for the outermost `.app` in `exe_path`, or None."""
    if not exe_path:
        return None
    parts = PurePosixPath(exe_path).parts
    accumulated: list[str] = []
    for part in parts:
        accumulated.append(part)
        if part.endswith(".app") and len(part) > 4:
            bundle_path = str(PurePosixPath(*accumulated))
            return bundle_path, part[:-4]
    return None


def is_webkit_process(name: str, exe_path: str) -> bool:
    """Return True if a process is a macOS WebKit service/renderer/networking process."""
    low_name = (name or "").lower()
    low_exe = (exe_path or "").lower()
    return (
        "webkit.framework" in low_exe
        or low_name.startswith("com.apple.webkit")
        or low_name in {"webkit", "safariwebcontent"}
    )


def _resolve_group_for_proc(
    pid: int,
    by_pid: dict[int, _RawProc],
    direct_bundle: dict[int, tuple[str, str]],
) -> tuple[str, str, str, str]:
    """Resolve `(group_key, display_name, group_type, bundle_path)` for one process."""
    if pid in direct_bundle:
        b_path, app_name = direct_bundle[pid]
        return b_path, app_name, "app_bundle", b_path

    visited: set[int] = {pid}
    cur_ppid = by_pid[pid].ppid
    while cur_ppid is not None and cur_ppid > 1 and cur_ppid not in visited:
        visited.add(cur_ppid)
        if cur_ppid in direct_bundle:
            b_path, app_name = direct_bundle[cur_ppid]
            return b_path, app_name, "app_bundle", b_path
        parent = by_pid.get(cur_ppid)
        if parent is None:
            break
        cur_ppid = parent.ppid

    proc = by_pid[pid]
    if is_webkit_process(proc.name, proc.exe):
        return WEBKIT_GROUP_KEY, WEBKIT_GROUP_NAME, "webkit_group", ""

    return f"pid:{pid}:{proc.create_time}", proc.name, "pid", ""


def group_process_snapshots(
    snapshots: list[_RawProc],
    include_non_app: bool = False,
) -> list[RunningApp]:
    """Group raw process snapshots into `.app` bundles + unverified WebKit group."""
    by_pid = {p.pid: p for p in snapshots}
    direct_bundle: dict[int, tuple[str, str]] = {}
    for p in snapshots:
        bundle = extract_outer_app_bundle(p.exe)
        if bundle is not None:
            direct_bundle[p.pid] = bundle

    grouped: dict[str, list[_RawProc]] = {}
    group_meta: dict[str, tuple[str, str, str]] = {}

    for p in snapshots:
        g_key, disp_name, g_type, b_path = _resolve_group_for_proc(p.pid, by_pid, direct_bundle)
        if not include_non_app and g_type == "pid":
            continue
        grouped.setdefault(g_key, []).append(p)
        group_meta[g_key] = (disp_name, g_type, b_path)

    apps: list[RunningApp] = []
    for g_key, members in grouped.items():
        disp_name, g_type, b_path = group_meta[g_key]
        # Prefer the main executable inside Contents/MacOS/<app_name>, else lowest ppid/pid
        def _primary_rank(m: _RawProc) -> tuple[int, int, int]:
            is_main_bin = 0 if m.exe.endswith(f"/Contents/MacOS/{disp_name}") else 1
            is_root_ppid = 0 if (m.ppid in (None, 1)) else 1
            return (is_main_bin, is_root_ppid, m.pid)

        primary = min(members, key=_primary_rank)
        total_rss = sum(m.rss_bytes for m in members)
        total_cpu = round(sum(m.cpu_percent for m in members), 1)
        note = (
            "Ownership could not be verified via parent PID or Safari.app bundle path; "
            "grouped separately to avoid misattributing shared system web views."
            if g_type == "webkit_group"
            else ""
        )
        apps.append(
            RunningApp(
                key=g_key,
                display_name=disp_name,
                group_type=g_type,  # type: ignore[arg-type]
                bundle_path=b_path,
                primary_pid=primary.pid,
                primary_create_time=primary.create_time,
                cmdline=primary.cmdline,
                process_count=len(members),
                total_rss_bytes=total_rss,
                total_cpu_percent=total_cpu,
                ownership_note=note,
            )
        )

    apps.sort(key=lambda a: (-a.total_rss_bytes, -a.total_cpu_percent, a.display_name.lower()))
    return apps


def discover_running_apps(
    proc_cache: dict[tuple[int, float], Any] | None = None,
    include_non_app: bool = False,
    cold_prime_sleep: float = 0.15,
    process_iter_fn: Callable[..., Any] = psutil.process_iter,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[RunningApp]:
    """Scan local processes and group them by `.app` bundle (sorted by memory desc)."""
    cache = proc_cache if proc_cache is not None else {}
    was_cold = len(cache) == 0

    raw_handles: list[tuple[Any, int, int | None, float, str, str, str, int]] = []
    attrs = ["pid", "ppid", "name", "create_time", "exe", "cmdline", "memory_info"]

    for proc in process_iter_fn(attrs=attrs):
        try:
            info = proc.info
            pid = int(info["pid"])
            ct = info.get("create_time")
            mem = info.get("memory_info")
            if ct is None or mem is None:
                continue
            create_time = float(ct)
            key = (pid, create_time)
            cached = cache.get(key)
            if cached is None:
                cache[key] = proc
                cached = proc
                # Prime CPU baseline on newly seen handles
                try:
                    cached.cpu_percent(interval=None)
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                    pass

            name = (info.get("name") or f"pid-{pid}").strip()
            exe = str(info.get("exe") or "")
            raw_cmd = info.get("cmdline") or []
            cmdline = (
                " ".join(str(part) for part in raw_cmd if part)
                if isinstance(raw_cmd, list)
                else str(raw_cmd)
            )
            ppid = int(info["ppid"]) if info.get("ppid") is not None else None
            raw_handles.append((cached, pid, ppid, create_time, name, exe, cmdline, int(mem.rss)))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue

    if was_cold and cold_prime_sleep > 0.0 and raw_handles:
        sleep_fn(cold_prime_sleep)

    snapshots: list[_RawProc] = []
    live_keys: set[tuple[int, float]] = set()
    for cached, pid, ppid, create_time, name, exe, cmdline, rss in raw_handles:
        live_keys.add((pid, create_time))
        cpu_val = 0.0
        if not was_cold or cold_prime_sleep > 0.0:
            try:
                cpu_val = float(cached.cpu_percent(interval=None))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                cpu_val = 0.0
        snapshots.append(
            _RawProc(
                pid=pid,
                ppid=ppid,
                create_time=create_time,
                name=name,
                exe=exe,
                cmdline=cmdline,
                rss_bytes=rss,
                cpu_percent=cpu_val,
            )
        )

    # Prune exited handles from cache
    for stale in [k for k in cache if k not in live_keys]:
        cache.pop(stale, None)

    return group_process_snapshots(snapshots, include_non_app=include_non_app)


def filter_apps(apps: list[RunningApp], query: str) -> list[RunningApp]:
    """Filter running apps by app name, bundle path, or primary PID."""
    cleaned = query.strip().lower()
    if not cleaned:
        return apps
    return [
        a
        for a in apps
        if cleaned in a.display_name.lower()
        or cleaned in str(a.primary_pid)
        or (a.bundle_path and cleaned in a.bundle_path.lower())
    ]


def resolve_group_processes(
    group_type: str,
    bundle_path: str,
    include_children: bool = True,
    process_iter_fn: Callable[..., Any] = psutil.process_iter,
) -> list[Any]:
    """Find all live psutil.Process handles belonging to an app_bundle or webkit_group."""
    procs_by_pid: dict[int, tuple[Any, int | None, str, str]] = {}
    direct_bundle: dict[int, tuple[str, str]] = {}

    for proc in process_iter_fn(attrs=["pid", "ppid", "name", "exe", "create_time"]):
        try:
            info = proc.info
            pid = int(info["pid"])
            if info.get("create_time") is None:
                continue
            ppid = int(info["ppid"]) if info.get("ppid") is not None else None
            name = str(info.get("name") or "")
            exe = str(info.get("exe") or "")
            procs_by_pid[pid] = (proc, ppid, name, exe)
            bundle = extract_outer_app_bundle(exe)
            if bundle is not None:
                direct_bundle[pid] = bundle
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue

    matched: list[Any] = []
    for pid, (proc, ppid, name, exe) in procs_by_pid.items():
        if group_type == "app_bundle":
            if pid in direct_bundle and direct_bundle[pid][0] == bundle_path:
                matched.append(proc)
                continue
            if include_children:
                visited = {pid}
                cur = ppid
                while cur is not None and cur > 1 and cur not in visited:
                    visited.add(cur)
                    if cur in direct_bundle:
                        if direct_bundle[cur][0] == bundle_path:
                            matched.append(proc)
                        break
                    parent_entry = procs_by_pid.get(cur)
                    if parent_entry is None:
                        break
                    cur = parent_entry[1]
        elif group_type == "webkit_group":
            if pid in direct_bundle:
                continue
            # Ensure it does not have a verified .app ancestor
            has_app_ancestor = False
            visited = {pid}
            cur = ppid
            while cur is not None and cur > 1 and cur not in visited:
                visited.add(cur)
                if cur in direct_bundle:
                    has_app_ancestor = True
                    break
                parent_entry = procs_by_pid.get(cur)
                if parent_entry is None:
                    break
                cur = parent_entry[1]
            if not has_app_ancestor and is_webkit_process(name, exe):
                matched.append(proc)

    return matched


class CachedGroupResolver:
    """Fast incremental resolver for `.app` bundles and WebKit groups.

    Avoids calling `proc.exe()` and `proc.name()` on all ~600 OS processes on every
    sampling tick by caching immutable `(pid, create_time) -> (bundle, is_webkit)`.
    """

    def __init__(self, process_iter_fn: Callable[..., Any] = psutil.process_iter) -> None:
        self._process_iter_fn = process_iter_fn
        # (pid, create_time) -> (proc, ppid, direct_bundle, is_webkit)
        self._known: dict[tuple[int, float], tuple[Any, int | None, tuple[str, str] | None, bool]] = {}

    def resolve(self, group_type: str, bundle_path: str, include_children: bool = True) -> list[Any]:
        procs_by_pid: dict[int, tuple[Any, int | None, bool]] = {}
        direct_bundle: dict[int, tuple[str, str]] = {}
        live_keys: set[tuple[int, float]] = set()

        for proc in self._process_iter_fn(attrs=["pid", "ppid", "create_time"]):
            try:
                info = proc.info
                pid = int(info["pid"])
                ct_raw = info.get("create_time")
                if ct_raw is None:
                    continue
                ct = float(ct_raw)
                key = (pid, ct)
                live_keys.add(key)
                ppid = int(info["ppid"]) if info.get("ppid") is not None else None

                cached = self._known.get(key)
                if cached is None:
                    try:
                        exe = str(proc.exe() or "")
                    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                        exe = ""
                    try:
                        name = str(proc.name() or "")
                    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                        name = ""
                    bundle = extract_outer_app_bundle(exe)
                    webkit = is_webkit_process(name, exe)
                    self._known[key] = (proc, ppid, bundle, webkit)
                    cached_proc = proc
                else:
                    cached_proc, _, bundle, webkit = cached

                procs_by_pid[pid] = (cached_proc, ppid, webkit)
                if bundle is not None:
                    direct_bundle[pid] = bundle
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                continue

        for stale in [k for k in self._known if k not in live_keys]:
            self._known.pop(stale, None)

        matched: list[Any] = []
        for pid, (proc_handle, ppid, webkit) in procs_by_pid.items():
            if group_type == "app_bundle":
                if pid in direct_bundle and direct_bundle[pid][0] == bundle_path:
                    matched.append(proc_handle)
                    continue
                if include_children:
                    visited = {pid}
                    cur = ppid
                    while cur is not None and cur > 1 and cur not in visited:
                        visited.add(cur)
                        if cur in direct_bundle:
                            if direct_bundle[cur][0] == bundle_path:
                                matched.append(proc_handle)
                            break
                        parent_entry = procs_by_pid.get(cur)
                        if parent_entry is None:
                            break
                        cur = parent_entry[1]
            elif group_type == "webkit_group":
                if pid in direct_bundle:
                    continue
                has_app_ancestor = False
                visited = {pid}
                cur = ppid
                while cur is not None and cur > 1 and cur not in visited:
                    visited.add(cur)
                    if cur in direct_bundle:
                        has_app_ancestor = True
                        break
                    parent_entry = procs_by_pid.get(cur)
                    if parent_entry is None:
                        break
                    cur = parent_entry[1]
                if not has_app_ancestor and webkit:
                    matched.append(proc_handle)

        return matched
