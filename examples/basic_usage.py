"""
Minimal example for YangDevUtils, using a non-computer-vision workload.

Run from the package root after installation:
    python examples/basic_usage.py

Set a non-interactive backend first when running on a headless machine:
    MPLBACKEND=Agg python examples/basic_usage.py
"""
import time

from YangDevUtils import Logger, PerformanceMonitor

Logger.configure(log_dir="example_logs", report_dir="example_reports")
Logger.info("Example workload started")

mon = PerformanceMonitor()

for step in range(60):
    t0 = time.perf_counter()
    payload = [i * i for i in range(1000)]
    t1 = time.perf_counter()

    loop_ms = (t1 - t0) * 1000
    mon.record_latency(io=0.0, inf=loop_ms, draw=0.0, loop=loop_ms)
    mon.record_memory()
    mon.record_gpu()
    mon.record_fps(loop_ms)

print("Inference latency:", mon.stats(mon.inf_lat))
print("Memory leak:", mon.detect_memory_leak(threshold_mb=50, min_samples=20))
print("Max CPU memory:", mon.stats(mon.mem_usage)["max"], "MB")

mon.plot(save_path="example_reports/performance.png", kwargs={"TargetFPS": 30})

Logger.report("Example workload finished")
Logger.flush()
