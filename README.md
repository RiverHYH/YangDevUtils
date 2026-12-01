# Yang Development Utils

Two reusable utilities, originally extracted from the IGNITE dissertation
project (UCL INST0062) and now packaged as a general-purpose development
toolkit: a buffered logger and a process-level performance monitor. Neither
module imports
`cv2`, `torch`, `av` or any frame-handling API, so they can be used by any Python
workload, including non-computer-vision tasks.

| Module | Public class | Purpose |
| --- | --- | --- |
| `YangDevUtils.logger` | `Logger` | Buffered, deduplicated operational logs and evaluation reports |
| `YangDevUtils.throughputMonitor` | `PerformanceMonitor` | CPU/GPU memory, staged latency, FPS, leak detection and plotting |

## Installation

From the package root:

```bash
pip install .                       # install from source
pip install -e .                    # editable install for development
pip install dist/yangdevutils-1.0.0-py3-none-any.whl   # install the built wheel
```

GPU metrics are optional. Install the NVML binding to enable them:

```bash
pip install "YangDevUtils[gpu]"
```

Without `nvidia-ml-py`, `PerformanceMonitor` still works and records zero for GPU
metrics; it never raises at import time.

### Installing from GitHub

The package does not need to be published on PyPI. With `pyproject.toml` in the
repository root, pip can install it directly:

```bash
pip install "git+https://github.com/<owner>/<repo>.git@v1.0.0"
```

Alternatively, attach `dist/yangdevutils-1.0.0-py3-none-any.whl` to a GitHub
Release and install it by URL (no git required on the target machine):

```bash
pip install "https://github.com/<owner>/<repo>/releases/download/v1.0.0/yangdevutils-1.0.0-py3-none-any.whl"
```

`pip install YangDevUtils` by bare name only works after publishing to PyPI.
In every case the runtime dependencies are still resolved from PyPI by pip.

## Quick start

```python
import time
from YangDevUtils import Logger, PerformanceMonitor

Logger.configure(log_dir="logs", report_dir="reports")
Logger.info("Workload started")

mon = PerformanceMonitor()

for step in range(60):
    t0 = time.perf_counter()
    result = [i * i for i in range(1000)]   # stand-in for a real pipeline stage
    t1 = time.perf_counter()

    loop_ms = (t1 - t0) * 1000
    mon.record_latency(io=0.0, inf=loop_ms, draw=0.0, loop=loop_ms)
    mon.record_memory()
    mon.record_gpu()
    mon.record_fps(loop_ms)

print(mon.stats(mon.inf_lat))
print(mon.detect_memory_leak(threshold_mb=50, min_samples=20))
mon.plot(save_path="reports/performance.png", kwargs={"TargetFPS": 30})

Logger.report("Workload finished")
Logger.flush()
```

For headless machines, select a non-interactive backend before plotting:

```python
import matplotlib
matplotlib.use("Agg")
```

`plot()` automatically skips `plt.show()` on non-interactive backends.

## Logging levels via .env

Create a `.env` file in your working directory:

```dotenv
LOG_LEVEL=INFO
```

`Logger` resolves the threshold lazily on the first log call and caches it.
Entries below the threshold are dropped before they enter the aggregation
buffer, so they neither start the worker thread nor inflate deduplication
counts.

| Configured level | DEBUG | INFO | ERROR | CRITICAL |
| --- | --- | --- | --- | --- |
| `DEBUG` (or unset) | kept | kept | kept | kept |
| `INFO` | dropped | kept | kept | kept |
| `WARNING` | dropped | dropped | kept | kept |
| `ERROR` | dropped | dropped | kept | kept |
| `CRITICAL` | dropped | dropped | dropped | kept |

Resolution order, highest priority first:

1. `Logger.configure(log_level="ERROR")` — explicit override
2. Process environment variable `LOG_LEVEL`
3. `LOG_LEVEL` in `.env` (relative to the working directory)
4. Default: no filtering, all levels recorded

```python
Logger.configure(log_level="WARNING", env_file="config/.env")
```

Notes:

- Unknown tags, including the default `YOLO` from `hook_stdout()`, count as
  `INFO`. Set `LOG_LEVEL=ERROR` to suppress captured stdout as well.
- Invalid values warn on stderr and fall back to recording everything.
- `report()` is never filtered; evaluation reports are not level-tagged.
- `.env` is read once per process. Changing it at runtime has no effect; call
  `configure(log_level=...)` or restart.

A template is provided as `.env.example`.

## API summary

**`Logger`** — `configure(log_dir, report_dir, log_level, env_file)`, `info`, `debug`, `warning`, `error`,
`critical`, `report(message, report_dir)`, `flush`, `hook_interruption()`,
`hook_stdout(level="YOLO", suppress_progress=True)`.

- Log lines are aggregated in a five-second window and deduplicated as `message*count`.
- Timestamps are UTC; files are named by UTC date.
- `hook_stdout(level, suppress_progress)` is parameterised. Pass a custom level,
  for example `hook_stdout(level="APP", suppress_progress=False)`, in non-CV
  workloads. The default preserves IGNITE's original YOLO-tagged behaviour.
- `configure()` should be called before the first log call when output directories
  differ from the defaults `logs/` and `reports/`, or when an explicit level
  override is wanted. See "Logging levels via .env".

**`PerformanceMonitor`** — `record_latency(io, inf, draw, loop)`,
`record_memory()`, `record_gpu()`, `record_fps(loop_latency_ms)`,
`detect_memory_leak(threshold_mb, min_samples)`,
`detect_gpu_leak(threshold_mb, min_samples)`,
`detect_frame_drop(loop_latency_ms, threshold_ms)`, `stats(arr)`,
`plot(save_path, kwargs)`.

- `io` / `inf` / `draw` / `loop` are four generic stage slots; map them onto your
  own pipeline. `loop` should be the total iteration time.
- Leak detectors need at least `min_samples` observations (default 50).
- `plot()` accepts `kwargs={"TargetFPS": <value>}` to draw a reference line.

## Changes relative to the IGNITE originals

`throughputMonitor.py` carries five bug fixes:

1. `plot()` saved the figure twice to the same path, so the second call overwrote
   the first. It now saves once with `dpi=300`.
2. `plt.show()` is suppressed on non-interactive backends such as Agg.
3. The x-axis for AUC shading was derived from `loop_lat`; recording memory alone
   produced an empty x array. Each shaded series now uses its own `np.arange`.
4. Bare filenames passed to `save_path` no longer raise on `os.makedirs("")`.
5. Both leak detectors accept `min_samples`, so short experiments are not always
   reported as leak-free.

`logger.py` is generalised without changing its default behaviour:

- `hook_stdout()` no longer hardcodes the `YOLO` tag; `level` and
  `suppress_progress` are configurable.
- `configure()` allows callers to set output directories, an explicit level
  threshold and the `.env` path.
- A `warning()` convenience method was added, matching the other level helpers.
- `LOG_LEVEL` filtering reads the environment or a `.env` file, parsed without
  any third-party dependency.
- `atexit` guarantees a final flush on orderly shutdown.
- Failed writes report a warning to the real stderr instead of being silently
  discarded.

## Known limitations

- The manual NVML DLL fallback uses Windows paths. On Linux and macOS, GPU
  monitoring only works when NVML initialises normally.
- FPS and frame-drop terminology is retained for compatibility with IGNITE.
- `Logger` writes relative to the current working directory unless `configure()`
  is used.
- The logger buffer is flushed every five seconds; call `flush()` before reading
  log files in short-lived scripts.
- IGNITE is an academic research prototype and must not be used in real-world
  safety-critical deployments. This package inherits that disclaimer.

## Verification

```bash
python -m unittest discover -s tests -v
```

## Licence

Apache License 2.0. The full text is provided in `LICENSE`.

Copyright 2026 RiverHYH.
