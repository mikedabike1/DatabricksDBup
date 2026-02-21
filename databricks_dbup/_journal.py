"""Journal table management.

The journal records every tracked script that has been successfully
applied, along with a checksum and timing information.  Before running
a tracked script the runner checks the journal to decide whether to
skip it.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# DDL for the journal table.  Uses Delta Lake (the Databricks default).
_CREATE_DDL = """
CREATE TABLE IF NOT EXISTS {table} (
    script_name      STRING    NOT NULL,
    applied          TIMESTAMP NOT NULL,
    checksum         STRING    NOT NULL,
    execution_time_ms BIGINT   NOT NULL
) USING DELTA
"""

_HAS_BEEN_APPLIED = (
    "SELECT COUNT(*) FROM {table} WHERE script_name = '{script_name}'"
)

_INSERT = (
    "INSERT INTO {table} (script_name, applied, checksum, execution_time_ms) "
    "VALUES ('{script_name}', current_timestamp(), '{checksum}', {execution_time_ms})"
)


def _esc(value: str) -> str:
    """Escape single quotes for embedding in a SQL string literal."""
    return value.replace("'", "''")


class Journal:
    """Thin wrapper around the ``dbup_journal`` Delta table.

    Parameters
    ----------
    connection:
        An open ``databricks.sql`` connection.
    catalog:
        Unity Catalog catalog name (or ``hive_metastore``).
    schema:
        Database/schema name.
    table:
        Journal table name (default ``dbup_journal``).
    """

    def __init__(
        self,
        connection,
        catalog: str,
        schema: str,
        table: str = "dbup_journal",
    ) -> None:
        self._connection = connection
        # Fully-qualified, backtick-quoted name safe for use in SQL
        self._full_name = f"`{catalog}`.`{schema}`.`{table}`"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def ensure_exists(self) -> None:
        """Create the journal table if it does not already exist."""
        ddl = _CREATE_DDL.format(table=self._full_name).strip()
        logger.debug("Ensuring journal table exists: %s", self._full_name)
        with self._connection.cursor() as cursor:
            cursor.execute(ddl)

    def has_been_applied(self, script_name: str) -> bool:
        """Return ``True`` if *script_name* already has a journal entry."""
        sql = _HAS_BEEN_APPLIED.format(
            table=self._full_name,
            script_name=_esc(script_name),
        )
        with self._connection.cursor() as cursor:
            cursor.execute(sql)
            row = cursor.fetchone()
            return bool(row and row[0] > 0)

    def record(
        self,
        script_name: str,
        checksum: str,
        execution_time_ms: int,
    ) -> None:
        """Insert a journal entry for a successfully applied script."""
        sql = _INSERT.format(
            table=self._full_name,
            script_name=_esc(script_name),
            checksum=_esc(checksum),
            execution_time_ms=execution_time_ms,
        )
        with self._connection.cursor() as cursor:
            cursor.execute(sql)
        logger.debug("Recorded script in journal: %s", script_name)
