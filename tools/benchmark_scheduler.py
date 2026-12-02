"""Reproducible scheduler-only experiment (no TCP/SQLite/password workload).

Preload 90 flood requests then 5 requests each from two interactive clients.
Fixed 2ms simulated service, one worker by default to expose dispatch order.
Sleep simulates service duration ONLY; Condition/Events synchronize execution.
"""

import argparse
import csv
from pathlib import Path
import statistics
import threading
import time

from scheduler import RequestScheduler


def run(mode, workers=1):
    rows = []
    lock = threading.Lock()
    started = [0.0]

    def handle(client, index):
        begin = time.perf_counter()
        time.sleep(0.002)
        end = time.perf_counter()
        with lock:
            rows.append(
                dict(
                    client=client,
                    request=index,
                    start_ms=1000 * (begin - started[0]),
                    finish_ms=1000 * (end - started[0]),
                )
            )

    scheduler = RequestScheduler(
        handle,
        mode=mode,
        workers=workers,
        capacity=128,
        per_client=100,
        aging_seconds=0.05,
    )
    for client, count, priority in [
        ("flood", 90, 3),
        ("normal_b", 5, 0),
        ("normal_c", 5, 0),
    ]:
        for index in range(count):
            scheduler.submit(client, index, priority=priority)
    started[0] = time.perf_counter()
    scheduler.start()
    try:
        if not scheduler.wait_idle(30):
            raise RuntimeError("Benchmark timed out")
        elapsed = time.perf_counter() - started[0]
        metrics = scheduler.snapshot()
    finally:
        scheduler.close()
        scheduler.join()
    result = []
    for client in ("flood", "normal_b", "normal_c"):
        own = [row for row in rows if row["client"] == client]
        result.append(
            dict(
                mode=mode,
                workers=workers,
                client=client,
                requests=len(own),
                first_start_ms=round(min(row["start_ms"] for row in own), 3),
                mean_finish_ms=round(
                    statistics.mean(row["finish_ms"] for row in own), 3
                ),
                all_completed_ms=round(elapsed * 1000, 3),
                throughput_rps=round(len(rows) / elapsed, 2),
                peak_active=metrics["peak_active"],
                peak_pending=metrics["peak_pending"],
            )
        )
    assert len(rows) == 100 and metrics["failed"] == 0
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1, choices=range(1, 33))
    parser.add_argument("--output", default="scheduler_benchmark.csv")
    args = parser.parse_args()
    rows = [row for mode in RequestScheduler.MODES for row in run(mode, args.workers)]
    path = Path(args.output)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("Scheduler-only; simulated 2ms service; NOT end-to-end chat latency.")
    for row in rows:
        print(
            f"{row['mode']:8} {row['client']:9} first={row['first_start_ms']:8.3f}ms "
            f"mean finish={row['mean_finish_ms']:8.3f}ms"
        )
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
