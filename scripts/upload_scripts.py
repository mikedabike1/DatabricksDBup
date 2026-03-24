#!/usr/bin/env python3
"""
upload_scripts.py
=================
Uploads migration SQL scripts and the runner Python script to DBFS so the
Databricks Lakeflow Job can access them.

Reads configuration from environment variables (set as GitLab CI/CD variables):
  DATABRICKS_HOST          – e.g. https://adb-<workspace-id>.azuredatabricks.net
  DATABRICKS_TOKEN         – personal access token (masked in CI)
  DBFS_MIGRATION_PATH      – destination DBFS path, default: dbfs:/dbup/migrations
  DBFS_RUNNER_PATH         – destination DBFS path, default: dbfs:/dbup/runner
  MIGRATIONS_DIR           – local source dir,       default: migrations
  RUNNER_SCRIPT            – local runner script,    default: runner/dbup_runner.py

Usage:
    pip install databricks-sdk
    python scripts/upload_scripts.py
"""

import os
import sys
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.files import UploadRequest  # noqa: F401 – type hint


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def upload_file(client: WorkspaceClient, local_path: Path, dbfs_path: str) -> None:
    """Upload a single local file to DBFS, overwriting if it exists."""
    print(f"  Uploading {local_path} → {dbfs_path}")
    with local_path.open("rb") as fh:
        client.dbfs.upload(dbfs_path, fh, overwrite=True)


def main() -> None:
    dbfs_migration_path = env("DBFS_MIGRATION_PATH", "dbfs:/dbup/migrations")
    dbfs_runner_path = env("DBFS_RUNNER_PATH", "dbfs:/dbup/runner")
    migrations_dir = Path(env("MIGRATIONS_DIR", "migrations"))
    runner_script = Path(env("RUNNER_SCRIPT", "runner/dbup_runner.py"))

    print("DatabricksDBup | Upload stage")
    print(f"  Migration source : {migrations_dir}")
    print(f"  Migration dest   : {dbfs_migration_path}")
    print(f"  Runner source    : {runner_script}")
    print(f"  Runner dest      : {dbfs_runner_path}")

    client = WorkspaceClient()  # Reads DATABRICKS_HOST + DATABRICKS_TOKEN from env

    # Ensure destination directories exist
    client.dbfs.mkdirs(dbfs_migration_path)
    client.dbfs.mkdirs(dbfs_runner_path)

    # Upload all .sql migration files
    sql_files = sorted(migrations_dir.glob("*.sql"))
    if not sql_files:
        print("WARNING: No .sql files found in migrations directory – nothing to upload.")
    for local_file in sql_files:
        dest = f"{dbfs_migration_path.rstrip('/')}/{local_file.name}"
        upload_file(client, local_file, dest)

    # Upload the runner script
    if not runner_script.exists():
        print(f"ERROR: Runner script not found at '{runner_script}'.")
        sys.exit(1)
    dest_runner = f"{dbfs_runner_path.rstrip('/')}/{runner_script.name}"
    upload_file(client, runner_script, dest_runner)

    print(f"\n  Uploaded {len(sql_files)} migration file(s) + 1 runner script.")
    print("Upload complete.\n")


if __name__ == "__main__":
    main()
