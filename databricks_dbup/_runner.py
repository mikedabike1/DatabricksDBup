"""Main runner: orchestrates script discovery and execution."""

from __future__ import annotations

import importlib
import logging
import time
from pathlib import Path

from ._journal import Journal
from ._result import RunResult
from ._script import SqlScript, discover_scripts
from ._sql_splitter import split_statements

logger = logging.getLogger(__name__)


class DatabricksRunner:
    """DbUp-style SQL migration runner for Databricks.

    Scripts are divided into two categories:

    **Tracked** scripts
        Executed once and recorded in a journal table.  On subsequent
        runs a tracked script is skipped if its name already appears in
        the journal.  Scripts are applied in lexicographic filename
        order, so a numeric prefix (``001_``, ``002_``, …) gives you
        deterministic ordering.

    **Untracked** scripts
        Executed on *every* run without consulting the journal.  Useful
        for idempotent operations such as refreshing views, recreating
        stored procedures, or running post-migration clean-up jobs.

    Parameters
    ----------
    server_hostname:
        Databricks workspace host, e.g. ``"abc.azuredatabricks.net"``.
    http_path:
        SQL warehouse HTTP path, e.g.
        ``"/sql/1.0/warehouses/abc123"``.
    access_token:
        Personal access token or service-principal secret.
    catalog:
        Unity Catalog catalog name (use ``"hive_metastore"`` for
        workspaces without Unity Catalog).
    schema:
        Target database / schema name.
    journal_table:
        Name of the journal table (default ``"dbup_journal"``).
    extra_connection_kwargs:
        Additional keyword arguments forwarded verbatim to
        :func:`databricks.sql.connect`.
    """

    def __init__(
        self,
        server_hostname: str,
        http_path: str,
        access_token: str,
        catalog: str,
        schema: str,
        journal_table: str = "dbup_journal",
        **extra_connection_kwargs,
    ) -> None:
        self._server_hostname = server_hostname
        self._http_path = http_path
        self._access_token = access_token
        self._catalog = catalog
        self._schema = schema
        self._journal_table = journal_table
        self._extra_connection_kwargs = extra_connection_kwargs

        self._tracked_dirs: list[Path] = []
        self._untracked_dirs: list[Path] = []

    # ------------------------------------------------------------------
    # Builder-style configuration
    # ------------------------------------------------------------------

    def add_tracked_scripts_from(self, directory: str | Path) -> "DatabricksRunner":
        """Register *directory* as a source of tracked migration scripts.

        May be called multiple times; directories are processed in the
        order they were added, with scripts within each directory sorted
        lexicographically by filename.

        Returns ``self`` so calls can be chained.
        """
        self._tracked_dirs.append(Path(directory))
        return self

    def add_untracked_scripts_from(self, directory: str | Path) -> "DatabricksRunner":
        """Register *directory* as a source of untracked scripts.

        Returns ``self`` so calls can be chained.
        """
        self._untracked_dirs.append(Path(directory))
        return self

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(self) -> RunResult:
        """Run all pending scripts and return a :class:`RunResult`.

        Execution order:

        1. All **tracked** scripts (across all registered directories),
           sorted lexicographically within each directory, directories
           in registration order.  Each script is skipped when its name
           already exists in the journal.  If a script fails, execution
           stops immediately and the failure is recorded in the result.

        2. All **untracked** scripts (same ordering rules).  These are
           always executed regardless of previous runs.  A failure also
           stops execution immediately.
        """
        result = RunResult()

        databricks_sql = importlib.import_module("databricks.sql")
        with databricks_sql.connect(
            server_hostname=self._server_hostname,
            http_path=self._http_path,
            access_token=self._access_token,
            **self._extra_connection_kwargs,
        ) as connection:
            self._use_catalog_and_schema(connection)

            journal = Journal(
                connection, self._catalog, self._schema, self._journal_table
            )
            journal.ensure_exists()

            # ── tracked scripts ────────────────────────────────────────
            for directory in self._tracked_dirs:
                scripts = discover_scripts(directory)
                for script in scripts:
                    if journal.has_been_applied(script.name):
                        logger.info("Skipping (already applied): %s", script.name)
                        result.scripts_skipped.append(script.name)
                        continue

                    elapsed_ms = self._run_script(connection, script, result)
                    if elapsed_ms is None:
                        return result

                    journal.record(script.name, script.checksum(), elapsed_ms)

            # ── untracked scripts ──────────────────────────────────────
            for directory in self._untracked_dirs:
                scripts = discover_scripts(directory)
                for script in scripts:
                    elapsed_ms = self._run_script(connection, script, result)
                    if elapsed_ms is None:
                        return result

        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _use_catalog_and_schema(self, connection) -> None:
        with connection.cursor() as cursor:
            cursor.execute(f"USE CATALOG `{self._catalog}`")
            cursor.execute(f"USE SCHEMA `{self._schema}`")

    def _run_script(
        self, connection, script: SqlScript, result: RunResult
    ) -> int | None:
        """Execute *script*, update *result*, and return elapsed milliseconds.

        Returns ``None`` on failure (after recording the error in *result*).
        """
        logger.info("Executing: %s", script.name)
        sql_text = script.read()
        statements = split_statements(sql_text)

        start = time.monotonic()
        try:
            with connection.cursor() as cursor:
                for statement in statements:
                    cursor.execute(statement)
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - start) * 1000)
            logger.error(
                "Failed after %dms — %s: %s", elapsed_ms, script.name, exc
            )
            result.successful = False
            result.error = exc
            return None

        elapsed_ms = int((time.monotonic() - start) * 1000)
        logger.info("Completed in %dms: %s", elapsed_ms, script.name)
        result.scripts_run.append(script.name)
        return elapsed_ms
