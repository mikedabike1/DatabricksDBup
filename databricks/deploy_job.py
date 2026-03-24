#!/usr/bin/env python3
"""
deploy_job.py
=============
Creates or updates the DatabricksDBup Lakeflow Job in the target workspace.

The job definition template (job_definition.json) uses shell-style placeholders
(${VAR}) that are substituted with environment variables before the job is
created/updated via the Databricks SDK.

Reads configuration from environment variables (set as GitLab CI/CD variables):
  DATABRICKS_HOST          – workspace URL
  DATABRICKS_TOKEN         – personal access token (masked)
  DBUP_JOB_NAME            – job display name       (default: databricks-dbup-runner)
  DBFS_MIGRATION_PATH      – DBFS path to SQL files (default: dbfs:/dbup/migrations)
  DBFS_RUNNER_PATH         – DBFS path to runner.py (default: dbfs:/dbup/runner)
  JOURNAL_CATALOG          – Unity Catalog name     (default: empty = Hive metastore)
  JOURNAL_SCHEMA           – journal schema name    (default: dbup)
  CLUSTER_SPARK_VERSION    – e.g. 14.3.x-scala2.12
  CLUSTER_NODE_TYPE_ID     – e.g. i3.xlarge  (AWS) / Standard_DS3_v2 (Azure)

Usage:
    pip install databricks-sdk
    python databricks/deploy_job.py
"""

import json
import os
import re
import sys
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.service import jobs as jobs_svc


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
DEFAULTS: dict[str, str] = {
    "DBUP_JOB_NAME":         "databricks-dbup-runner",
    "DBFS_MIGRATION_PATH":   "dbfs:/dbup/migrations",
    "DBFS_RUNNER_PATH":      "dbfs:/dbup/runner",
    "JOURNAL_CATALOG":       "",
    "JOURNAL_SCHEMA":        "dbup",
    "CLUSTER_SPARK_VERSION": "14.3.x-scala2.12",
    "CLUSTER_NODE_TYPE_ID":  "i3.xlarge",
}

JOB_DEFINITION_PATH = Path(__file__).parent / "job_definition.json"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def env(key: str) -> str:
    return os.environ.get(key, DEFAULTS.get(key, ""))


def substitute_placeholders(template: str) -> str:
    """Replace ${VAR} tokens in *template* with their environment values."""
    def replacer(m: re.Match) -> str:
        var = m.group(1)
        val = env(var)
        return val

    return re.sub(r"\$\{([A-Z0-9_]+)\}", replacer, template)


def load_job_settings() -> dict:
    """Load the job definition template and resolve all placeholders."""
    raw = JOB_DEFINITION_PATH.read_text(encoding="utf-8")
    resolved = substitute_placeholders(raw)
    return json.loads(resolved)


def find_existing_job(client: WorkspaceClient, job_name: str) -> int | None:
    """Return the job_id of an existing job with *job_name*, or None."""
    for job in client.jobs.list(name=job_name):
        if job.settings and job.settings.name == job_name:
            return job.job_id
    return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    job_name = env("DBUP_JOB_NAME")
    print("DatabricksDBup | Deploy job stage")
    print(f"  Job name : {job_name}")

    # Load and resolve the job definition
    settings_dict = load_job_settings()
    # Override the name from env in case it was customised
    settings_dict["name"] = job_name

    client = WorkspaceClient()

    existing_job_id = find_existing_job(client, job_name)

    if existing_job_id is not None:
        print(f"  Existing job found (id={existing_job_id}) – updating…")
        client.jobs.reset(
            job_id=existing_job_id,
            new_settings=jobs_svc.JobSettings.from_dict(settings_dict),
        )
        job_id = existing_job_id
        action = "updated"
    else:
        print("  No existing job found – creating…")
        created = client.jobs.create(
            **jobs_svc.CreateJob.from_dict(settings_dict).__dict__
        )
        job_id = created.job_id
        action = "created"

    job_url = f"{client.config.host}/#job/{job_id}"
    print(f"\n  ✓ Job {action} successfully.")
    print(f"  Job ID  : {job_id}")
    print(f"  Job URL : {job_url}\n")

    # Write job ID for downstream CI stages (picked up as a dotenv artifact)
    dotenv_path = Path("job.env")
    dotenv_path.write_text(f"DBUP_JOB_ID={job_id}\n", encoding="utf-8")
    print(f"  Job ID written to {dotenv_path} for downstream CI stages.")


if __name__ == "__main__":
    main()
