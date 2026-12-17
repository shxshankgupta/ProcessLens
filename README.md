# ProcessLens

**ProcessLens** (`processlens`) is a local macOS process monitoring dashboard built with Python, `psutil`, Streamlit, Plotly, and SQLite. It observes CPU and resident memory usage of a selected macOS process (optionally including child processes) over time, stores every tick locally in SQLite, compares saved sessions descriptively, and exports raw per-process CSV data.

> **Scope & Privacy:** ProcessLens runs strictly locally on macOS. It never sends telemetry or cloud requests, never controls or signals monitored processes, does **not** support Windows, does **not** measure battery or energy impact, and does **not** attempt to match Apple Activity Monitor identically.

---

## Project Structure

```text
ProcessLens/
├── app.py                        # Streamlit UI entrypoint & st.cache_resource wiring
├── pyproject.toml                # Package metadata ("processlens") & pytest config
├── requirements.txt              # Bounded runtime and test dependencies
├── README.md                     # Setup, architecture, metrics, limits, and validation guide
├── processlens/
│   ├── __init__.py
│   ├── models.py                 # Domain dataclasses, validation, and metric definitions
│   ├── apps.py                   # .app bundle & WebKit grouping + cached group resolver
│   ├── db.py                     # SQLite WAL persistence, incremental reads, crash recovery
│   ├── sampler.py                # psutil discovery, PID+create_time matching, USS/RSS sampling
│   ├── collector.py              # Single background collector thread & retry buffer
│   ├── cache.py                  # IncrementalSessionStore (avoids full reloads on refresh)
│   ├── analytics.py              # Descriptive stats (avg/peak/P95), growth check, comparison
│   ├── export.py                 # Raw per-process CSV serialization
│   ├── charts.py                 # Dark-mode Plotly area & comparison bar charts
│   └── demo.py                   # Clearly labelled [DEMO] synthetic sample sessions
└── tests/
    ├── conftest.py               # Deterministic fake psutil.Process & monotonic clock
    ├── test_sampler.py
    ├── test_collector_and_db.py
    ├── test_analytics_and_export.py
    ├── test_apps_and_ui.py
    ├── test_step2_backend.py
    └── test_threading_and_charts.py
```

---

## Setup & Run Steps

### 1. Create a virtual environment and install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run the dashboard

```bash
streamlit run app.py
```

By default, ProcessLens stores data in `data/processlens.db` (override with `PROCESSLENS_DB_PATH=/path/to/db.sqlite`).

### 3. Explore the built-in Demo (clearly labelled)

In the **Advanced** tab, click **Load `[DEMO]` Sample Runs** to populate two clearly labelled synthetic sessions:
- `[DEMO] SampleWorker`: 480s multi-process session with child processes and a simulated 25s sleep gap.
- `[DEMO] CacheService`: 420s session demonstrating a sustained RSS rise that triggers **Possible memory growth**.

### 4. Run the test suite

```bash
pytest -v
```

---

## Architecture

1. **Single Background Collector (`st.cache_resource`)**:
   - `app.py` initializes one `Database` and one `BackgroundCollector` via `@st.cache_resource` per Streamlit server process.
   - A single daemon thread (`ProcessLensCollector`) executes sampling ticks independently of Streamlit UI reruns.
2. **SQLite Coordination (`WAL` Mode)**:
   - The collector writes tick summaries (`samples`) and per-process rows (`process_samples`) into SQLite; the UI reads directly from SQLite via `@st.fragment(run_every=...)`.
   - A partial unique index (`idx_single_active_session`) enforces **at most one active (`running` or `paused`) session** at a time.
3. **Browser Tab Close & App Restart Recovery**:
   - Closing the browser tab leaves the Streamlit server and background collector thread running, so collection continues uninterrupted.
   - If the Streamlit server restarts or terminates unexpectedly, startup recovery (`mark_active_sessions_incomplete`) marks any previously `running` or `paused` sessions as `incomplete` (`end_reason = 'app_restarted'`) and preserves all recorded samples.
4. **Error Resilience**:
   - Transient SQLite errors buffer pending ticks in memory and flush on subsequent ticks rather than silently discarding samples.
   - Process exits (`NoSuchProcess`), zombie states (`ZombieProcess`), and permission errors (`AccessDenied`) are caught and recorded explicitly.

---

## Metrics, Sources & Units

| Metric | Unit | Source | Notes |
| --- | --- | --- | --- |
| **CPU Usage (%)** | `%` (100% = 1 logical CPU fully utilized) | `psutil.Process.cpu_percent(interval=None)` | Uses cached `Process` handles keyed by `(pid, create_time)`. On an 8-core Mac, max theoretical combined CPU is `800%`. The initial `0.0%` priming reading is **never saved**. |
| **Memory Usage (USS / RSS fallback)** | `MiB` (raw bytes stored in SQLite/CSV) | `psutil.Process.memory_full_info().uss` (fallback: `memory_info().rss`) | Private unshared RAM (`USS`) is recorded when readable (closer to Activity Monitor's Memory footprint). On macOS, `memory_full_info()` raises `AccessDenied` for most other GUI apps without elevated privileges, so ProcessLens caches the probe and falls back to `RSS` (clearly labelled). Summing `RSS` across helpers can count shared pages more than once. |
| **Virtual Memory (VMS)** | `MiB` (raw bytes stored in SQLite/CSV) | `psutil.Process.memory_info().vms` | Mapped virtual address space recorded per process in exports for reference; not physical RAM usage. |
| **Elapsed Time & Gaps** | `s` (seconds) + UTC ISO-8601 | `time.monotonic()` + UTC wall clock | Interval scheduling and deltas use a monotonic clock. Intervals exceeding `max(1.5 * interval_sec, interval_sec + 0.75s)` (sleep, pause/resume, host stalls) are marked `gap_detected` and rendered as line breaks. |
| **Monitor Overhead** | `CPU (%)` and `RSS (MiB)` | `psutil.Process(os.getpid())` | Self-measurement of the ProcessLens Python process, tracked separately from the monitored target. |

---

## Statistics & Heuristics

- **Summary Metrics**: Average, Peak, P95 (linear interpolation on recorded combined samples), and sample count.
- **P95 Minimum Sample Rule**: Displays **`Not enough data`** whenever fewer than **20** valid samples are recorded.
- **Sustained Memory Growth Check (`Possible memory growth`)**:
  - Configurable in the sidebar (defaults: **>= 5 minutes**, **> 50 MiB**, and **> 10%**).
  - Compares early-window median RSS against late-window median RSS and verifies the increase is sustained (`>= 80%` of late-window samples and final 3-sample median remain above threshold).
  - Transient spikes do not trigger the flag, and ProcessLens **never** labels growth as a "memory leak".
- **Descriptive Session Comparison**:
  - Displays process name, duration, sampling interval, child-process inclusion, logical CPU count, and status side by side.
  - Emits explicit warnings whenever compared sessions differ in target process, sampling interval, child inclusion, CPU count, completion status, duration, or `< 20` sample P95 availability.
  - Never claims a process caused system slowness from correlation alone.

---

## CSV Export Format

Downloading a session CSV (`processlens_<session_id>.csv`) produces **raw per-process rows** joined with session metadata and tick-level combined totals:
- Session metadata: `session_id`, `target_process_name`, `target_pid`, `target_create_time`, `include_children`, `interval_sec`, `session_status`, `session_end_reason`, `logical_cpu_count`, `is_demo`.
- Tick totals (clearly labelled): `combined_cpu_percent`, `combined_rss_bytes`, `combined_rss_mib`, `combined_process_count`, `missing_process_count`, `monitor_cpu_percent`, `monitor_rss_bytes`, `monitor_rss_mib`, `gap_detected`.
- Per-process columns (root + each child): `proc_role` (`root` or `child`), `proc_pid`, `proc_create_time`, `proc_ppid`, `proc_name`, `proc_cpu_percent`, `proc_rss_bytes`, `proc_rss_mib`, `proc_vms_bytes`, `proc_status`, `proc_error_message`.

---

## Known Limitations

- **macOS only**: Built and documented for local macOS monitoring; Windows is unsupported.
- **No battery/energy metrics**: Does not read Apple power/energy impact metrics.
- **Not identical to Activity Monitor**: Apple Activity Monitor reports `phys_footprint` (Memory column) and uses different sampling intervals/smoothing; ProcessLens uses `psutil` `USS` (when readable, e.g., on self/owned debuggable processes) or `RSS` fallback (for other macOS GUI apps where `memory_full_info()` returns `AccessDenied`).
- **Shared memory over-counting**: Summing `RSS` across parent and child processes counts shared libraries/pages in each process's total.
- **macOS permissions**: Inspecting processes owned by `root` or other users without elevated privileges may return `access_denied` for those children/targets, which ProcessLens surfaces explicitly rather than failing silently.

---

## Manual macOS Validation Guide

Run these checks locally on macOS to validate end-to-end behavior:

1. **Baseline Process & Child Tracking**:
   - Start a test workload with child workers in another terminal, e.g.:
     ```bash
     python3 -c "import multiprocessing, time; ps=[multiprocessing.Process(target=time.sleep, args=(120,)) for _ in range(2)]; [p.start() for p in ps]; time.sleep(120)"
     ```
   - In ProcessLens, search for `python`, select that PID, enable **Include child processes**, set interval `1.0s`, and click **Start Monitoring**.
   - Verify no initial `0.0%` sample is stored before 1s elapses, and that the **Latest Tick Process Breakdown** table lists 1 `root` row and 2 `child` rows.
2. **Browser Tab Close Persistence**:
   - Note the sample count, close the browser tab for 10 seconds (keep `streamlit run app.py` running in terminal), reopen `http://localhost:8501`, and verify ~10 new samples were recorded while the tab was closed.
3. **Pause / Resume & Gap Rendering**:
   - Click **Pause**, wait 5 seconds, click **Resume**, and confirm a shaded **Gap** break appears on both CPU and RSS charts.
4. **Sleep / Stall Gap Test**:
   - Close your MacBook lid (or run `pmset sleepnow` briefly) for ~15 seconds while monitoring, wake the Mac, and confirm monotonic elapsed time and a visual gap appear cleanly without negative deltas or burst catch-up ticks.
5. **Process Exit Handling**:
   - Terminate the workload process externally (`Ctrl+C` in its terminal). Confirm ProcessLens transitions the session to `exited` (`process_exited`) and keeps all collected samples.
6. **App Restart Recovery**:
   - Start monitoring a long-lived process, stop the Streamlit server (`Ctrl+C` in the Streamlit terminal), then re-run `streamlit run app.py`. Confirm a recovery banner appears and the interrupted session is marked `incomplete` with all prior samples preserved.
7. **CSV Export Verification**:
   - Open **Session History & Export**, download the CSV for the multi-process run, and verify `proc_role` contains `root` and `child` rows alongside clearly labelled `combined_cpu_percent` and `combined_rss_mib` columns.
