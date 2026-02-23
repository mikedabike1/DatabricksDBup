"""
Serverless / warehouse cold-start test
========================================
Measures the wall-clock time from a **fully idle (STOPPED) warehouse** to
the moment the first query result is returned — the classic "0 → 1" metric.

Phases measured
---------------
  T0  Stop requested  (SDK call to stop the warehouse)
  T1  Warehouse confirmed STOPPED
  T2  Connection attempt begins  (databricks.sql.connect() called)
  T3  Query result received

Reported durations
------------------
  stop_duration     = T1 - T0   (time to reach STOPPED state)
  cold_start_total  = T3 - T2   (time from first byte sent to result returned;
                                  includes warehouse startup + TCP handshake +
                                  query planning + execution)
  time_to_result    = T3 - T0   (total elapsed since stop was requested)

The test *asserts* cold_start_total <= PERF_COLD_START_SLO_SEC (default: 60 s).

Configuration (environment variables)
--------------------------------------
  DATABRICKS_HOST            Workspace hostname (required)
  DATABRICKS_TOKEN           PAT or M2M token (required)
  DATABRICKS_HTTP_PATH       Warehouse HTTP path (required)
  DATABRICKS_WAREHOUSE_ID    Warehouse ID — without the URL prefix (required
                             for this test; used to stop the warehouse via SDK)
  PERF_TEST_QUERY            SQL to execute after cold start (default: SELECT 1)
  PERF_COLD_START_TIMEOUT    Max seconds to wait for STOPPED state (default: 600)
  PERF_COLD_START_SLO_SEC    Assertion threshold in seconds (default: 60)

Run
---
    pytest performance_tests/test_cold_start.py -v -s
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Optional

import pytest

import databricks.sql
from databricks.sdk.service.sql import State as WarehouseState

from performance_tests import config


# ---------------------------------------------------------------------------
# Tuneable threshold
# ---------------------------------------------------------------------------
COLD_START_SLO_SEC: float = float(os.environ.get("PERF_COLD_START_SLO_SEC", "60.0"))

# How often to poll the SDK for warehouse state (seconds)
_POLL_INTERVAL_SEC: float = 2.0


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class ColdStartResult:
    warehouse_id: str
    query: str

    # Raw timestamps (monotonic)
    t_stop_requested: float = 0.0
    t_stopped_confirmed: Optional[float] = None   # None if we timed out
    t_connect_start: float = 0.0
    t_result_received: Optional[float] = None      # None on error

    error: Optional[str] = None

    # ---- derived durations -----------------------------------------------

    @property
    def stop_duration(self) -> Optional[float]:
        if self.t_stopped_confirmed is None:
            return None
        return self.t_stopped_confirmed - self.t_stop_requested

    @property
    def cold_start_total(self) -> Optional[float]:
        """Time from first connection attempt to result (the 0→1 latency)."""
        if self.t_result_received is None:
            return None
        return self.t_result_received - self.t_connect_start

    @property
    def time_to_result(self) -> Optional[float]:
        """Total elapsed from stop-request to query result."""
        if self.t_result_received is None:
            return None
        return self.t_result_received - self.t_stop_requested

    def print_summary(self) -> None:
        sep = "-" * 60
        print(f"\n{sep}")
        print(f"  Databricks Serverless Cold-Start Results")
        print(sep)
        print(f"  Warehouse ID        : {self.warehouse_id}")
        print(f"  Query               : {self.query!r}")
        if self.stop_duration is not None:
            print(f"  Time to STOPPED     : {self.stop_duration:.1f} s")
        else:
            print(f"  Time to STOPPED     : (timed out waiting for STOPPED)")
        if self.cold_start_total is not None:
            print(f"  Cold-start latency  : {self.cold_start_total:.3f} s")
            print(f"    (connect + warehouse boot + query execution)")
        else:
            print(f"  Cold-start latency  : ERROR — {self.error}")
        if self.time_to_result is not None:
            print(f"  Total (stop→result) : {self.time_to_result:.1f} s")
        print(sep)
        print()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _wait_for_state(
    sdk_warehouses,
    warehouse_id: str,
    desired_state: WarehouseState,
    timeout_sec: float,
    poll_interval: float = _POLL_INTERVAL_SEC,
) -> bool:
    """
    Poll the warehouse status until it reaches *desired_state* or *timeout_sec*
    elapses.  Returns True if the desired state was reached, False on timeout.
    """
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        wh = sdk_warehouses.get(warehouse_id)
        current = wh.state
        print(f"    Warehouse state: {current}  (waiting for {desired_state})")
        if current == desired_state:
            return True
        time.sleep(poll_interval)
    return False


def _stop_warehouse(sdk_warehouses, warehouse_id: str, timeout_sec: float) -> float:
    """
    Issue a stop request and block until the warehouse is STOPPED.
    Returns the monotonic timestamp when STOPPED was confirmed.
    Raises RuntimeError on timeout.
    """
    print(f"\n  Stopping warehouse {warehouse_id} ...")
    sdk_warehouses.stop(warehouse_id)

    reached = _wait_for_state(
        sdk_warehouses,
        warehouse_id,
        WarehouseState.STOPPED,
        timeout_sec=timeout_sec,
    )
    if not reached:
        raise RuntimeError(
            f"Warehouse {warehouse_id} did not reach STOPPED state "
            f"within {timeout_sec}s"
        )
    return time.monotonic()


# ---------------------------------------------------------------------------
# Test
# ---------------------------------------------------------------------------

@pytest.mark.timeout(1400)   # 2× the default stop+cold-start budget
def test_serverless_cold_start(
    workspace_client,
    db_connection_kwargs,
    test_query,
):
    """
    Stop the Databricks SQL warehouse, then immediately issue a query and
    measure how long it takes to receive the first result.

    The test asserts cold_start_total <= COLD_START_SLO_SEC.
    """
    warehouse_id = config.load_warehouse_id()
    stop_timeout = config.PERF_COLD_START_TIMEOUT
    sdk_warehouses = workspace_client.warehouses

    result = ColdStartResult(warehouse_id=warehouse_id, query=test_query)

    # ------------------------------------------------------------------
    # Phase 1: Stop the warehouse and wait for it to reach STOPPED state
    # ------------------------------------------------------------------
    result.t_stop_requested = time.monotonic()
    print(f"\n[cold-start] Requesting warehouse stop at t=0.0 s")

    try:
        result.t_stopped_confirmed = _stop_warehouse(
            sdk_warehouses, warehouse_id, timeout_sec=stop_timeout
        )
        elapsed_stop = result.t_stopped_confirmed - result.t_stop_requested
        print(f"[cold-start] Warehouse STOPPED after {elapsed_stop:.1f} s")
    except RuntimeError as exc:
        pytest.fail(str(exc))

    # ------------------------------------------------------------------
    # Phase 2: Connect and issue the query — measure end-to-end latency
    # ------------------------------------------------------------------
    print(f"[cold-start] Issuing query immediately to trigger warehouse start ...")
    result.t_connect_start = time.monotonic()

    conn = None
    try:
        conn = databricks.sql.connect(**db_connection_kwargs)
        cursor = conn.cursor()
        cursor.execute(test_query)
        cursor.fetchall()
        result.t_result_received = time.monotonic()
    except Exception as exc:
        result.error = str(exc)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Report
    # ------------------------------------------------------------------
    result.print_summary()

    # ------------------------------------------------------------------
    # Assertions
    # ------------------------------------------------------------------
    if result.error:
        pytest.fail(
            f"Query failed during cold-start measurement: {result.error}"
        )

    cold_start = result.cold_start_total
    assert cold_start is not None
    assert cold_start <= COLD_START_SLO_SEC, (
        f"Cold-start latency {cold_start:.1f} s exceeds SLO of "
        f"{COLD_START_SLO_SEC:.1f} s"
    )


# ---------------------------------------------------------------------------
# Bonus: measure cold-start without first stopping the warehouse
# (useful when you just want to sample the current warm/cold latency)
# ---------------------------------------------------------------------------

@pytest.mark.timeout(700)
def test_query_latency_baseline(db_connection_kwargs, test_query):
    """
    Issue a single query against a *running* warehouse and record end-to-end
    latency as a baseline for comparison with the cold-start result.

    This test does NOT stop the warehouse; it only measures warm latency.
    """
    print(f"\n[baseline] Issuing warm query: {test_query!r}")
    t_start = time.monotonic()

    conn = None
    try:
        conn = databricks.sql.connect(**db_connection_kwargs)
        cursor = conn.cursor()
        cursor.execute(test_query)
        cursor.fetchall()
        latency = time.monotonic() - t_start
    except Exception as exc:
        pytest.fail(f"Baseline query failed: {exc}")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    sep = "-" * 60
    print(f"\n{sep}")
    print(f"  Warm (baseline) query latency : {latency:.3f} s")
    print(sep)
    print()

    # No hard assertion here — this is purely informational
    assert latency > 0, "Latency must be positive"
