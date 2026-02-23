"""
Throughput / sustained-load test
=================================
Fires SQL queries at a target rate (default: 100 RPS) for a configurable
duration (default: 30 s) and reports detailed latency percentiles.

How it works
------------
* A list of *scheduled start times* is pre-computed: one timestamp every
  1/RPS seconds for the full test duration.
* A ThreadPoolExecutor dispatches each task at (or shortly after) its
  scheduled time.  Each worker thread sleeps until its slot, then opens a
  connection, executes the query, and records the round-trip time.
* After all tasks complete, the test asserts that:
    - p99 latency is below a configurable threshold (default: 10 s)
    - error rate is below a configurable threshold (default: 1 %)

Configuration (via environment variables or pytest fixtures)
------------------------------------------------------------
  PERF_TEST_QUERY          SQL to execute (default: "SELECT 1")
  PERF_TEST_RPS            Target requests per second (default: 100)
  PERF_TEST_DURATION_SEC   How long to sustain the load (default: 30)
  PERF_P99_THRESHOLD_SEC   p99 latency SLO in seconds (default: 10)
  PERF_ERROR_RATE_THRESHOLD  Maximum acceptable error rate 0-1 (default: 0.01)

Run
---
    pytest performance_tests/test_throughput.py -v -s
"""

from __future__ import annotations

import os
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import List, Optional

import pytest

import databricks.sql

from performance_tests import config


# ---------------------------------------------------------------------------
# Tuneable thresholds (can be overridden via env vars)
# ---------------------------------------------------------------------------
P99_THRESHOLD_SEC: float = float(os.environ.get("PERF_P99_THRESHOLD_SEC", "10.0"))
ERROR_RATE_THRESHOLD: float = float(os.environ.get("PERF_ERROR_RATE_THRESHOLD", "0.01"))


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class QueryResult:
    scheduled_at: float          # monotonic time the slot was intended to start
    started_at: float            # monotonic time the worker actually started
    finished_at: Optional[float] # monotonic time the result came back (None on error)
    error: Optional[str] = None  # exception message if the query failed

    @property
    def latency(self) -> Optional[float]:
        """End-to-end latency measured from the moment the worker started (not scheduled)."""
        if self.finished_at is None:
            return None
        return self.finished_at - self.started_at

    @property
    def schedule_slip(self) -> float:
        """How many seconds late the worker actually started vs. its scheduled slot."""
        return self.started_at - self.scheduled_at


@dataclass
class ThroughputReport:
    target_rps: int
    duration_sec: int
    results: List[QueryResult] = field(default_factory=list)

    # ---- computed stats -----------------------------------------------

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def successes(self) -> List[QueryResult]:
        return [r for r in self.results if r.error is None]

    @property
    def failures(self) -> List[QueryResult]:
        return [r for r in self.results if r.error is not None]

    @property
    def error_rate(self) -> float:
        return len(self.failures) / self.total if self.total else 0.0

    def latencies(self) -> List[float]:
        return [r.latency for r in self.successes if r.latency is not None]

    def percentile(self, p: float) -> float:
        lats = sorted(self.latencies())
        if not lats:
            return float("nan")
        idx = max(0, int(len(lats) * p / 100) - 1)
        return lats[idx]

    def print_summary(self) -> None:
        lats = self.latencies()
        sep = "-" * 60
        print(f"\n{sep}")
        print(f"  Databricks SQL Throughput Test Results")
        print(sep)
        print(f"  Target RPS          : {self.target_rps}")
        print(f"  Test duration       : {self.duration_sec} s")
        print(f"  Total requests      : {self.total}")
        print(f"  Successful          : {len(self.successes)}")
        print(f"  Failed              : {len(self.failures)}")
        print(f"  Error rate          : {self.error_rate * 100:.2f}%")
        if lats:
            print(f"\n  Latency (seconds):")
            print(f"    Min             : {min(lats):.3f}")
            print(f"    Mean            : {statistics.mean(lats):.3f}")
            print(f"    Median (p50)    : {self.percentile(50):.3f}")
            print(f"    p75             : {self.percentile(75):.3f}")
            print(f"    p90             : {self.percentile(90):.3f}")
            print(f"    p95             : {self.percentile(95):.3f}")
            print(f"    p99             : {self.percentile(99):.3f}")
            print(f"    Max             : {max(lats):.3f}")
            if len(lats) > 1:
                print(f"    Std dev         : {statistics.stdev(lats):.3f}")
        slip_vals = [r.schedule_slip for r in self.results]
        print(f"\n  Schedule slip (seconds):")
        print(f"    Mean             : {statistics.mean(slip_vals):.4f}")
        print(f"    Max              : {max(slip_vals):.4f}")
        print(sep)
        if self.failures:
            print(f"\n  Sample errors (first 5):")
            for r in self.failures[:5]:
                print(f"    - {r.error}")
        print()


# ---------------------------------------------------------------------------
# Worker logic
# ---------------------------------------------------------------------------

def _run_single_query(
    scheduled_at: float,
    query: str,
    connection_kwargs: dict,
) -> QueryResult:
    """
    Sleep until the scheduled slot, then open a connection, run the query,
    and return a QueryResult.  Each call uses a fresh connection to simulate
    independent clients hammering the warehouse.
    """
    now = time.monotonic()
    if scheduled_at > now:
        time.sleep(scheduled_at - now)

    started_at = time.monotonic()
    conn = None
    try:
        conn = databricks.sql.connect(**connection_kwargs)
        cursor = conn.cursor()
        cursor.execute(query)
        cursor.fetchall()
        finished_at = time.monotonic()
        return QueryResult(
            scheduled_at=scheduled_at,
            started_at=started_at,
            finished_at=finished_at,
        )
    except Exception as exc:
        return QueryResult(
            scheduled_at=scheduled_at,
            started_at=started_at,
            finished_at=None,
            error=str(exc),
        )
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Main test
# ---------------------------------------------------------------------------

@pytest.mark.timeout(700)  # generous upper bound: duration + connection overhead
def test_throughput_100_rps(
    db_connection_kwargs,
    test_query,
    target_rps,
    test_duration_sec,
):
    """
    Sustain *target_rps* queries per second for *test_duration_sec* seconds
    against a Databricks SQL warehouse and assert that:

      1. p99 end-to-end latency is below P99_THRESHOLD_SEC (default 10 s)
      2. Error rate is below ERROR_RATE_THRESHOLD (default 1 %)
    """
    rps = target_rps
    duration = test_duration_sec
    total_requests = rps * duration
    interval = 1.0 / rps  # seconds between consecutive request slots

    print(
        f"\nStarting throughput test: {rps} RPS × {duration} s "
        f"= {total_requests} total requests"
    )
    print(f"Query: {test_query!r}")

    # Pre-compute absolute scheduled start times (monotonic clock)
    test_start = time.monotonic()
    scheduled_times = [test_start + i * interval for i in range(total_requests)]

    # Number of concurrent workers: slightly higher than RPS to absorb latency
    # spikes without blocking the scheduler.  Capped to avoid exhausting
    # warehouse connections.
    max_workers = min(rps * 2, 200)

    report = ThroughputReport(target_rps=rps, duration_sec=duration)
    futures = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        for slot in scheduled_times:
            fut = executor.submit(
                _run_single_query,
                slot,
                test_query,
                db_connection_kwargs,
            )
            futures.append(fut)

        # Collect results as they complete
        for fut in as_completed(futures):
            report.results.append(fut.result())

    report.print_summary()

    # ---- Assertions -------------------------------------------------------
    assert report.total > 0, "No requests were issued"

    actual_error_rate = report.error_rate
    assert actual_error_rate <= ERROR_RATE_THRESHOLD, (
        f"Error rate {actual_error_rate * 100:.2f}% exceeds threshold "
        f"{ERROR_RATE_THRESHOLD * 100:.2f}%\n"
        f"Sample errors: {[r.error for r in report.failures[:3]]}"
    )

    p99 = report.percentile(99)
    assert p99 <= P99_THRESHOLD_SEC, (
        f"p99 latency {p99:.3f}s exceeds threshold {P99_THRESHOLD_SEC}s"
    )
