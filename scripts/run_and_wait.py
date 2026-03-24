#!/usr/bin/env python3
"""
run_and_wait.py
===============
Triggers the DatabricksDBup Lakeflow Job and polls until it completes.
Exits 0 on SUCCESS, 1 on failure – so GitLab CI picks up the result.

Reads configuration from environment variables:
  DATABRICKS_HOST    – workspace URL
  DATABRICKS_TOKEN   – PAT (masked in CI)
  DBUP_JOB_NAME      – display name of the Databricks job (default: databricks-dbup-runner)
  POLL_INTERVAL_SEC  – seconds between status polls (default: 30)
  RUN_TIMEOUT_SEC    – hard timeout in seconds (default: 1800 = 30 min)

Usage:
    pip install databricks-sdk
    python scripts/run_and_wait.py
"""

import os
import sys
import time

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.jobs import RunLifeCycleState, RunResultState


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def find_job_id(client: WorkspaceClient, job_name: str) -> int | None:
    """Return the job_id for the first job whose name matches *job_name*."""
    for job in client.jobs.list(name=job_name):
        if job.settings and job.settings.name == job_name:
            return job.job_id
    return None


def tail_run_output(client: WorkspaceClient, run_id: int) -> None:
    """Print the task-level output/error from a completed run."""
    try:
        run = client.jobs.get_run(run_id=run_id)
        for task in run.tasks or []:
            output = client.jobs.get_run_output(run_id=task.run_id)
            if output.logs:
                print("\n--- Run logs ---")
                print(output.logs[-4000:])  # last 4 KB
            if output.error:
                print(f"\n--- Error ---\n{output.error}")
            if output.error_trace:
                print(f"\n--- Traceback ---\n{output.error_trace[-3000:]}")
    except Exception as exc:
        print(f"(Could not retrieve run output: {exc})")


def main() -> None:
    job_name = env("DBUP_JOB_NAME", "databricks-dbup-runner")
    poll_interval = int(env("POLL_INTERVAL_SEC", "30"))
    timeout_sec = int(env("RUN_TIMEOUT_SEC", "1800"))

    print("DatabricksDBup | Trigger & wait stage")
    print(f"  Job name     : {job_name}")
    print(f"  Poll interval: {poll_interval}s")
    print(f"  Timeout      : {timeout_sec}s")

    client = WorkspaceClient()

    # Locate the job
    job_id = find_job_id(client, job_name)
    if job_id is None:
        print(f"ERROR: No job named '{job_name}' found in this workspace.")
        sys.exit(1)
    print(f"  Job ID       : {job_id}")

    # Trigger a run
    run_response = client.jobs.run_now(job_id=job_id)
    run_id = run_response.run_id
    print(f"  Run ID       : {run_id}")
    print(f"\n  Run URL: {client.config.host}/#job/{job_id}/run/{run_id}\n")

    # Poll until terminal state or timeout
    deadline = time.monotonic() + timeout_sec
    last_state: str = ""

    while time.monotonic() < deadline:
        run = client.jobs.get_run(run_id=run_id)
        life_cycle = run.state.life_cycle_state if run.state else None
        state_msg = run.state.state_message or "" if run.state else ""

        state_label = str(life_cycle).replace("RunLifeCycleState.", "") if life_cycle else "UNKNOWN"
        if state_label != last_state:
            ts = time.strftime("%H:%M:%S")
            print(f"  [{ts}] State: {state_label}  {state_msg}".rstrip())
            last_state = state_label

        # Terminal states
        if life_cycle in (
            RunLifeCycleState.TERMINATED,
            RunLifeCycleState.SKIPPED,
            RunLifeCycleState.INTERNAL_ERROR,
        ):
            result_state = run.state.result_state if run.state else None
            tail_run_output(client, run_id)

            if result_state == RunResultState.SUCCESS:
                print("\n  ✓ Migration job completed successfully.\n")
                sys.exit(0)
            else:
                result_label = str(result_state).replace("RunResultState.", "") if result_state else "UNKNOWN"
                print(f"\n  ✗ Migration job FAILED (result_state={result_label}).\n")
                sys.exit(1)

        time.sleep(poll_interval)

    print(f"\nERROR: Run {run_id} did not complete within {timeout_sec}s. Cancelling…")
    try:
        client.jobs.cancel_run(run_id=run_id)
    except Exception:
        pass
    sys.exit(1)


if __name__ == "__main__":
    main()
