"""Tests for the Journal class using a mock Databricks connection."""

from unittest.mock import MagicMock, call, patch

import pytest

from databricks_dbup._journal import Journal


def make_connection(fetchone_return=None):
    """Build a mock databricks connection with a cursor context manager."""
    cursor = MagicMock()
    cursor.fetchone.return_value = fetchone_return

    cm = MagicMock()
    cm.__enter__ = MagicMock(return_value=cursor)
    cm.__exit__ = MagicMock(return_value=False)

    connection = MagicMock()
    connection.cursor.return_value = cm

    return connection, cursor


class TestJournalEnsureExists:
    def test_executes_create_table_ddl(self):
        conn, cursor = make_connection()
        journal = Journal(conn, "cat", "sch", "jrnl")
        journal.ensure_exists()

        cursor.execute.assert_called_once()
        ddl = cursor.execute.call_args[0][0]
        assert "CREATE TABLE IF NOT EXISTS" in ddl
        assert "`cat`.`sch`.`jrnl`" in ddl
        assert "USING DELTA" in ddl


class TestJournalHasBeenApplied:
    def test_returns_true_when_count_gt_zero(self):
        conn, cursor = make_connection(fetchone_return=(1,))
        journal = Journal(conn, "cat", "sch", "jrnl")
        assert journal.has_been_applied("001_migrate.sql") is True

    def test_returns_false_when_count_is_zero(self):
        conn, cursor = make_connection(fetchone_return=(0,))
        journal = Journal(conn, "cat", "sch", "jrnl")
        assert journal.has_been_applied("001_migrate.sql") is False

    def test_query_contains_script_name(self):
        conn, cursor = make_connection(fetchone_return=(0,))
        journal = Journal(conn, "cat", "sch", "jrnl")
        journal.has_been_applied("001_migrate.sql")

        sql = cursor.execute.call_args[0][0]
        assert "001_migrate.sql" in sql

    def test_escapes_single_quotes_in_script_name(self):
        conn, cursor = make_connection(fetchone_return=(0,))
        journal = Journal(conn, "cat", "sch", "jrnl")
        # Unlikely but the escaping should still work
        journal.has_been_applied("it's_a_script.sql")

        sql = cursor.execute.call_args[0][0]
        assert "it''s_a_script.sql" in sql


class TestJournalRecord:
    def test_executes_insert(self):
        conn, cursor = make_connection()
        journal = Journal(conn, "cat", "sch", "jrnl")
        journal.record("001_migrate.sql", "abc123", 42)

        cursor.execute.assert_called_once()
        sql = cursor.execute.call_args[0][0]
        assert "INSERT INTO" in sql
        assert "001_migrate.sql" in sql
        assert "abc123" in sql
        assert "42" in sql

    def test_full_table_name_in_insert(self):
        conn, cursor = make_connection()
        journal = Journal(conn, "mycat", "mysch", "myjrnl")
        journal.record("001.sql", "chk", 100)

        sql = cursor.execute.call_args[0][0]
        assert "`mycat`.`mysch`.`myjrnl`" in sql
