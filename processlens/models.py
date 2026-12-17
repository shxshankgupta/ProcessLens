"""Domain models, validation, and metric definitions for ProcessLens."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

SessionStatus = Literal["running", "paused", "completed", "incomplete", "exited"]
GroupType = Literal["pid", "app_bundle", "webkit_group"]

ACTIVE_STATUSES: tuple[str, ...] = ("running", "paused")
TERMINAL_STATUSES: tuple[str, ...] = ("completed", "incomplete", "exited")

MIN_INTERVAL_SEC = 0.5
MAX_INTERVAL_SEC = 300.0
DEFAULT_INTERVAL_SEC = 1.0

MIN_P95_SAMPLES = 20
DEFAULT_GROWTH_MIN_DURATION_SEC = 300.0  # 5 minutes
DEFAULT_GROWTH_MIN_MB = 50.0
DEFAULT_GROWTH_MIN_PERCENT = 10.0

BYTES_PER_MIB = 1024 * 1024  # Binary MiB (often displayed as MB in macOS tooling; labelled clearly)
BYTES_PER_MB = 1_000_000


@dataclass(frozen=True)
class MetricDefinition:
    """Self-documenting definition of a reported ProcessLens metric."""

    name: str
    unit: str
    source: str
    description: str


METRIC_DEFINITIONS: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        name="CPU Usage (%)",
        unit="Percent (% of one logical CPU)",
        source="psutil.Process.cpu_percent(interval=None)",
        description=(
            "100% equals one logical CPU fully utilized (e.g., up to 800% on an 8-core Mac). "
            "Measured between consecutive samples on a cached Process instance; the initial priming "
            "reading (0.0%) is never saved."
        ),
    ),
    MetricDefinition(
        name="Memory Usage (USS / RSS fallback)",
        unit="MiB (raw bytes stored in SQLite/CSV)",
        source="psutil.Process.memory_full_info().uss (fallback: memory_info().rss)",
        description=(
            "Unique Set Size (USS) measures private unshared physical RAM and tracks macOS Activity "
            "Monitor's Memory footprint more closely than RSS when readable. On macOS, reading USS "
            "for other GUI/system processes often raises AccessDenied without elevated privileges, "
            "so ProcessLens automatically falls back to Resident Set Size (RSS) and labels which "
            "metric was recorded. Summing RSS across child processes can count shared pages more than once."
        ),
    ),
    MetricDefinition(
        name="Virtual Memory (VMS)",
        unit="MiB (raw bytes stored in SQLite/CSV)",
        source="psutil.Process.memory_info().vms",
        description=(
            "Virtual memory size mapped by the process on macOS. Recorded per process in raw "
            "exports for context; not an indicator of physical RAM pressure."
        ),
    ),
    MetricDefinition(
        name="Elapsed Time & Gaps",
        unit="Seconds (s)",
        source="time.monotonic() alongside UTC ISO-8601 wall timestamps",
        description=(
            "Sampling intervals and elapsed duration use a monotonic clock so wall-clock adjustments "
            "cannot distort deltas. Intervals exceeding 1.5x the configured sampling interval "
            "(such as macOS sleep, pause/resume, or host stalls) are flagged as gaps and rendered "
            "as line breaks."
        ),
    ),
    MetricDefinition(
        name="Monitor Overhead (Self-Measurement)",
        unit="CPU (%) and RSS (MiB)",
        source="psutil.Process(os.getpid())",
        description=(
            "CPU and resident memory used by the ProcessLens Python process itself during each "
            "sampling tick, kept separate from monitored process totals."
        ),
    ),
)


@dataclass(frozen=True)
class ProcessInfo:
    """Snapshot entry for process selection in the UI."""

    pid: int
    create_time: float
    name: str
    username: str = ""
    cmdline: str = ""
    status: str = ""
    ppid: int | None = None
    exe: str = ""


@dataclass(frozen=True)
class RunningApp:
    """Grouped macOS application (or WebKit/process group) shown on the Home table."""

    key: str
    display_name: str
    group_type: GroupType
    bundle_path: str
    primary_pid: int
    primary_create_time: float
    cmdline: str
    process_count: int
    total_rss_bytes: int
    total_cpu_percent: float
    ownership_note: str = ""


@dataclass(frozen=True)
class GrowthConfig:
    """Configurable thresholds for flagging possible sustained memory growth."""

    min_duration_sec: float = DEFAULT_GROWTH_MIN_DURATION_SEC
    min_growth_mb: float = DEFAULT_GROWTH_MIN_MB
    min_growth_percent: float = DEFAULT_GROWTH_MIN_PERCENT

    def validate(self) -> None:
        if self.min_duration_sec < 60.0:
            raise ValueError("Minimum duration for memory growth detection must be at least 60 seconds.")
        if self.min_growth_mb <= 0.0:
            raise ValueError("Minimum memory growth (MB) must be greater than 0.")
        if self.min_growth_percent <= 0.0:
            raise ValueError("Minimum memory growth (%) must be greater than 0.")


@dataclass(frozen=True)
class SessionConfig:
    """Validated parameters for starting a new monitoring session."""

    target_pid: int
    target_create_time: float
    process_name: str
    cmdline: str = ""
    include_children: bool = True
    interval_sec: float = DEFAULT_INTERVAL_SEC
    notes: str = ""
    group_type: GroupType = "pid"
    bundle_path: str = ""

    def validate(self) -> None:
        if self.target_pid <= 0:
            raise ValueError("Target PID must be a positive integer.")
        if self.target_create_time <= 0.0:
            raise ValueError("Target process creation time must be positive.")
        if not self.process_name.strip():
            raise ValueError("Target process name cannot be empty.")
        if self.group_type == "app_bundle" and not self.bundle_path.strip():
            raise ValueError("Bundle path is required when recording an .app bundle.")
        if not (MIN_INTERVAL_SEC <= self.interval_sec <= MAX_INTERVAL_SEC):
            raise ValueError(
                f"Sampling interval must be between {MIN_INTERVAL_SEC}s and {MAX_INTERVAL_SEC}s."
            )


@dataclass
class ProcessSampleRecord:
    """Per-process measurement recorded at a sampling tick."""

    pid: int
    create_time: float
    ppid: int | None
    name: str
    role: Literal["root", "child"]
    cpu_percent: float | None
    rss_bytes: int | None
    vms_bytes: int | None
    status: str  # 'ok', 'priming', 'access_denied', 'exited', 'zombie', 'error'
    error_message: str | None = None
    uss_bytes: int | None = None


@dataclass
class TickSampleRecord:
    """Aggregated tick measurement stored in the `samples` table."""

    session_id: str
    seq_no: int
    recorded_at_utc: str
    monotonic_sec: float
    elapsed_sec: float
    dt_sec: float | None
    gap_detected: bool
    combined_cpu_percent: float | None
    combined_rss_bytes: int | None
    process_count: int
    missing_process_count: int
    monitor_cpu_percent: float | None
    monitor_rss_bytes: int | None
    error_message: str | None = None
    process_rows: list[ProcessSampleRecord] = field(default_factory=list)
    combined_uss_bytes: int | None = None
    memory_metric: str = "RSS"  # "USS" or "RSS"

    @property
    def primary_memory_bytes(self) -> int | None:
        if self.memory_metric == "USS" and self.combined_uss_bytes is not None:
            return self.combined_uss_bytes
        return self.combined_rss_bytes


@dataclass
class SessionRecord:
    """Persisted monitoring session metadata."""

    id: str
    process_name: str
    target_pid: int
    target_create_time: float
    cmdline: str
    include_children: bool
    interval_sec: float
    status: SessionStatus
    end_reason: str | None
    started_at_utc: str
    ended_at_utc: str | None
    start_monotonic_sec: float
    logical_cpu_count: int
    is_demo: bool = False
    notes: str = ""
    group_type: GroupType = "pid"
    bundle_path: str = ""
