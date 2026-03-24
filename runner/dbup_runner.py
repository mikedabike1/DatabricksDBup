#!/usr/bin/env python3
"""
DatabricksDBup Runner
=====================
A DBup-style migration runner for Databricks, designed to run as a
Databricks Lakeflow Job Python task.

Workflow
--------
1. Ensure the journal schema + table exist (Delta).
2. List all V###__description.sql files from the configured DBFS path.
3. Compare against the journal; skip already-applied (SUCCESS) migrations.
4. Execute each pending migration in version order.
5. Record the outcome (SUCCESS / FAILED) and duration in the journal.
6. Exit non-zero on the first failure so the Databricks job shows FAILED.

Journal table: <catalog>.<schema>.migration_history
Migration file naming: V###__short_description.sql  (e.g. V001__create_schema.sql)
"""

import argparse
import hashlib
import re
import sys
import time
from datetime import datetime, timezone

from pyspark.sql import SparkSession

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
MIGRATION_PATTERN = re.compile(r"^V(\d{3,})__[\w]+\.sql$", re.IGNORECASE)
JOURNAL_TABLE_NAME = "migration_history"
DBFS_READ_LIMIT_BYTES = 2 * 1024 * 1024  # 2 MB per script max


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="DatabricksDBup – schema migration runner for Databricks"
    )
    parser.add_argument(
        "--migration-path",
        required=True,
        help="DBFS path containing V###__*.sql files (e.g. dbfs:/dbup/migrations/)",
    )
    parser.add_argument(
        "--catalog",
        default="",
        help="Unity Catalog name. Leave empty for legacy Hive metastore.",
    )
    parser.add_argument(
        "--schema",
        default="dbup",
        help="Database / schema that holds the migration_history table (default: dbup).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print pending migrations without executing them.",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Spark / dbutils helpers
# ---------------------------------------------------------------------------
def get_spark() -> SparkSession:
    return SparkSession.builder.getOrCreate()


def get_dbutils(spark: SparkSession):
    try:
        from pyspark.dbutils import DBUtils  # noqa: PLC0415

        return DBUtils(spark)
    except ImportError:
        return None


# ---------------------------------------------------------------------------
# Checksum
# ---------------------------------------------------------------------------
def compute_checksum(content: str) -> str:
    """MD5 of the raw file content (encoding-normalised to UTF-8)."""
    return hashlib.md5(content.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Journal management
# ---------------------------------------------------------------------------
def journal_fqn(catalog: str, schema: str) -> str:
    """Fully-qualified name for the journal table."""
    if catalog:
        return f"`{catalog}`.`{schema}`.`{JOURNAL_TABLE_NAME}`"
    return f"`{schema}`.`{JOURNAL_TABLE_NAME}`"


def bootstrap_journal(spark: SparkSession, catalog: str, schema: str) -> None:
    """Create the catalog, schema, and journal table if they do not exist."""
    if catalog:
        spark.sql(f"CREATE CATALOG IF NOT EXISTS `{catalog}`")
        spark.sql(f"USE CATALOG `{catalog}`")

    spark.sql(f"CREATE DATABASE IF NOT EXISTS `{schema}`")

    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {journal_fqn(catalog, schema)} (
            id          BIGINT    GENERATED ALWAYS AS IDENTITY,
            version     STRING    NOT NULL,
            script_name STRING    NOT NULL,
            checksum    STRING    NOT NULL,
            applied_at  TIMESTAMP NOT NULL,
            duration_ms BIGINT    NOT NULL,
            status      STRING    NOT NULL,
            error_msg   STRING
        )
        USING DELTA
        TBLPROPERTIES ('delta.enableChangeDataFeed' = 'true')
        """
    )


def get_applied_migrations(spark: SparkSession, catalog: str, schema: str) -> dict[str, str]:
    """Return {script_name: checksum} for every SUCCESS row in the journal."""
    rows = spark.sql(
        f"""
        SELECT script_name, checksum
        FROM {journal_fqn(catalog, schema)}
        WHERE status = 'SUCCESS'
        """
    ).collect()
    return {r.script_name: r.checksum for r in rows}


def record_result(
    spark: SparkSession,
    catalog: str,
    schema: str,
    version: str,
    script_name: str,
    checksum: str,
    duration_ms: int,
    status: str,
    error_msg: str | None = None,
) -> None:
    """Write one row to the journal table."""
    # Use parameterised-style quoting; real params not supported in spark.sql,
    # so we escape single-quotes in the error message.
    safe_error = "NULL"
    if error_msg:
        safe_error = "'" + error_msg.replace("'", "''")[:2000] + "'"

    spark.sql(
        f"""
        INSERT INTO {journal_fqn(catalog, schema)}
            (version, script_name, checksum, applied_at, duration_ms, status, error_msg)
        VALUES
            ('{version}', '{script_name}', '{checksum}',
             current_timestamp(), {duration_ms}, '{status}', {safe_error})
        """
    )


# ---------------------------------------------------------------------------
# Migration file discovery
# ---------------------------------------------------------------------------
def list_migration_files(dbutils, migration_path: str) -> list[tuple[int, str, str]]:
    """
    List *.sql files in *migration_path* that match the naming convention.
    Returns a sorted list of (version_int, filename, dbfs_path).
    """
    try:
        entries = dbutils.fs.ls(migration_path)
    except Exception as exc:
        raise RuntimeError(
            f"Cannot list DBFS path '{migration_path}': {exc}"
        ) from exc

    results: list[tuple[int, str, str]] = []
    for entry in entries:
        m = MIGRATION_PATTERN.match(entry.name)
        if m:
            version_int = int(m.group(1))
            results.append((version_int, entry.name, entry.path))

    return sorted(results, key=lambda t: t[0])


def read_script(dbutils, path: str) -> str:
    """Read a DBFS file and return its content as a string."""
    try:
        return dbutils.fs.head(path, DBFS_READ_LIMIT_BYTES)
    except Exception as exc:
        raise RuntimeError(f"Cannot read '{path}': {exc}") from exc


# ---------------------------------------------------------------------------
# SQL execution
# ---------------------------------------------------------------------------
def split_statements(sql: str) -> list[str]:
    """
    Naively split SQL on semicolons.
    Strips comment-only lines and blank statements.
    Sufficient for typical DDL/DML migration scripts.
    """
    statements = []
    for raw in sql.split(";"):
        # Drop lines that are pure SQL comments or empty
        lines = [ln for ln in raw.splitlines() if not ln.strip().startswith("--")]
        cleaned = "\n".join(lines).strip()
        if cleaned:
            statements.append(cleaned)
    return statements


def execute_script(spark: SparkSession, content: str, script_name: str) -> None:
    """Execute all statements in *content* sequentially."""
    statements = split_statements(content)
    for i, stmt in enumerate(statements, start=1):
        print(f"    [stmt {i}/{len(statements)}] {stmt[:80].replace(chr(10), ' ')}…")
        spark.sql(stmt)


# ---------------------------------------------------------------------------
# Main runner
# ---------------------------------------------------------------------------
def run() -> None:
    args = parse_args()
    spark = get_spark()
    dbutils = get_dbutils(spark)

    if dbutils is None:
        print("ERROR: dbutils is not available. This script must run inside Databricks.")
        sys.exit(1)

    print("=" * 70)
    print("  DatabricksDBup Migration Runner")
    print("=" * 70)
    print(f"  Migration path : {args.migration_path}")
    journal_label = (
        f"{args.catalog}.{args.schema}.{JOURNAL_TABLE_NAME}"
        if args.catalog
        else f"{args.schema}.{JOURNAL_TABLE_NAME}"
    )
    print(f"  Journal table  : {journal_label}")
    if args.dry_run:
        print("  Mode           : DRY RUN (no changes will be applied)")
    print("=" * 70)

    # Bootstrap journal infrastructure
    if not args.dry_run:
        bootstrap_journal(spark, args.catalog, args.schema)

    applied: dict[str, str] = (
        get_applied_migrations(spark, args.catalog, args.schema)
        if not args.dry_run
        else {}
    )
    print(f"\n  Previously applied : {len(applied)} migration(s)")

    # Discover migration files
    all_migrations = list_migration_files(dbutils, args.migration_path)
    pending = [
        (v, name, path)
        for v, name, path in all_migrations
        if name not in applied
    ]

    print(f"  Total discovered   : {len(all_migrations)} migration(s)")
    print(f"  Pending            : {len(pending)} migration(s)")

    if not pending:
        print("\n  Nothing to migrate – schema is up to date.\n")
        return

    # --- Checksum guard for previously-applied scripts ---
    # If a SUCCESS'd script is re-uploaded with a different checksum, abort.
    for _, name, path in all_migrations:
        if name in applied:
            content = read_script(dbutils, path)
            current_checksum = compute_checksum(content)
            if current_checksum != applied[name]:
                print(
                    f"\nERROR: Checksum mismatch on already-applied migration '{name}'.\n"
                    f"  Stored  : {applied[name]}\n"
                    f"  Current : {current_checksum}\n"
                    "  Do NOT modify scripts that have already been applied.\n"
                )
                sys.exit(2)

    # --- Apply pending migrations ---
    applied_count = 0
    failed_count = 0

    for version_int, filename, path in pending:
        version_str = f"V{version_int:03d}"
        print(f"\n  [{version_str}] Applying {filename} …")

        content = read_script(dbutils, path)
        checksum = compute_checksum(content)
        start_ns = time.monotonic_ns()

        if args.dry_run:
            stmts = split_statements(content)
            print(f"    (dry-run) Would execute {len(stmts)} statement(s).")
            applied_count += 1
            continue

        try:
            execute_script(spark, content, filename)
            duration_ms = (time.monotonic_ns() - start_ns) // 1_000_000
            record_result(
                spark, args.catalog, args.schema,
                version_str, filename, checksum, duration_ms, "SUCCESS"
            )
            print(f"    ✓ SUCCESS ({duration_ms} ms)")
            applied_count += 1

        except Exception as exc:
            duration_ms = (time.monotonic_ns() - start_ns) // 1_000_000
            error_msg = str(exc)
            record_result(
                spark, args.catalog, args.schema,
                version_str, filename, checksum, duration_ms, "FAILED", error_msg
            )
            print(f"    ✗ FAILED  ({duration_ms} ms)")
            print(f"    Error: {error_msg[:500]}")
            failed_count += 1
            # Stop immediately – do not skip ahead to later migrations.
            break

    # --- Summary ---
    print("\n" + "=" * 70)
    print(
        f"  Done. Applied: {applied_count}  "
        f"Failed: {failed_count}  "
        f"Skipped (already applied): {len(applied)}"
    )
    print("=" * 70 + "\n")

    if failed_count > 0:
        sys.exit(1)


if __name__ == "__main__":
    run()
