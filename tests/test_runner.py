"""Tests for DatabricksRunner using mocked Databricks connections."""

from unittest.mock import MagicMock, patch

import pytest

from databricks_dbup import DatabricksRunner, RunResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_cursor(fetchone_seq=None):
    """Return a mock cursor.

    *fetchone_seq* is a list of values returned by successive fetchone() calls.
    """
    cursor = MagicMock()
    if fetchone_seq is not None:
        cursor.fetchone.side_effect = fetchone_seq
    return cursor


def _make_connection(cursor):
    """Return a mock connection whose cursor() context manager yields *cursor*."""
    cm = MagicMock()
    cm.__enter__ = MagicMock(return_value=cursor)
    cm.__exit__ = MagicMock(return_value=False)

    conn = MagicMock()
    conn.cursor.return_value = cm
    return conn


def _make_conn_context(conn):
    """Wrap *conn* in a context-manager mock (for databricks.sql.connect)."""
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=conn)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx


def _mock_databricks_module(conn_context):
    """Return a fake databricks.sql module whose connect() returns *conn_context*."""
    mock_module = MagicMock()
    mock_module.connect.return_value = conn_context
    return mock_module


def _runner():
    return DatabricksRunner(
        server_hostname="host",
        http_path="/sql/path",
        access_token="token",
        catalog="cat",
        schema="sch",
    )


def _patch_databricks(ctx):
    """Context manager that patches importlib.import_module in the runner module."""
    return patch(
        "databricks_dbup._runner.importlib.import_module",
        return_value=_mock_databricks_module(ctx),
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestRunnerTrackedScripts:
    def test_skips_already_applied_script(self, tmp_path):
        (tmp_path / "001_a.sql").write_text("SELECT 1;")

        # fetchone returns (1,) → already applied
        cursor = _make_cursor(fetchone_seq=[(1,)])
        conn = _make_connection(cursor)
        ctx = _make_conn_context(conn)

        runner = _runner()
        runner.add_tracked_scripts_from(tmp_path)

        with _patch_databricks(ctx):
            result = runner.run()

        assert result.successful is True
        assert "001_a.sql" in result.scripts_skipped
        assert result.scripts_run == []

    def test_applies_new_script_and_records_in_journal(self, tmp_path):
        (tmp_path / "001_a.sql").write_text("SELECT 1;")

        # fetchone returns (0,) → not yet applied
        cursor = _make_cursor(fetchone_seq=[(0,)])
        conn = _make_connection(cursor)
        ctx = _make_conn_context(conn)

        runner = _runner()
        runner.add_tracked_scripts_from(tmp_path)

        with _patch_databricks(ctx):
            result = runner.run()

        assert result.successful is True
        assert "001_a.sql" in result.scripts_run
        assert result.scripts_skipped == []

    def test_scripts_applied_in_lexicographic_order(self, tmp_path):
        (tmp_path / "002_b.sql").write_text("SELECT 2;")
        (tmp_path / "001_a.sql").write_text("SELECT 1;")

        # Both scripts not yet applied
        cursor = _make_cursor(fetchone_seq=[(0,), (0,)])
        conn = _make_connection(cursor)
        ctx = _make_conn_context(conn)

        runner = _runner()
        runner.add_tracked_scripts_from(tmp_path)

        with _patch_databricks(ctx):
            result = runner.run()

        assert result.scripts_run == ["001_a.sql", "002_b.sql"]

    def test_stops_on_script_failure(self, tmp_path):
        (tmp_path / "001_a.sql").write_text("INVALID SQL;")
        (tmp_path / "002_b.sql").write_text("SELECT 2;")

        cursor = MagicMock()
        cursor.fetchone.return_value = (0,)
        cursor.execute.side_effect = [
            None,                       # USE CATALOG
            None,                       # USE SCHEMA
            None,                       # CREATE TABLE (ensure_exists)
            None,                       # SELECT COUNT (has_been_applied 001)
            Exception("syntax error"),  # execute 001_a.sql body
        ]

        conn = _make_connection(cursor)
        ctx = _make_conn_context(conn)

        runner = _runner()
        runner.add_tracked_scripts_from(tmp_path)

        with _patch_databricks(ctx):
            result = runner.run()

        assert result.successful is False
        assert result.error is not None
        assert "002_b.sql" not in result.scripts_run


class TestRunnerUntrackedScripts:
    def test_untracked_script_always_runs(self, tmp_path):
        (tmp_path / "refresh.sql").write_text("REFRESH TABLE foo;")

        cursor = _make_cursor()
        conn = _make_connection(cursor)
        ctx = _make_conn_context(conn)

        runner = _runner()
        runner.add_untracked_scripts_from(tmp_path)

        with _patch_databricks(ctx):
            result = runner.run()

        assert result.successful is True
        assert "refresh.sql" in result.scripts_run

    def test_untracked_script_not_recorded_in_journal(self, tmp_path):
        (tmp_path / "refresh.sql").write_text("REFRESH TABLE foo;")

        cursor = _make_cursor()
        conn = _make_connection(cursor)
        ctx = _make_conn_context(conn)

        runner = _runner()
        runner.add_untracked_scripts_from(tmp_path)

        with _patch_databricks(ctx):
            result = runner.run()

        # No SELECT COUNT or INSERT should reference 'refresh.sql' (no journal writes)
        all_sql_calls = " ".join(
            str(c) for c in cursor.execute.call_args_list
        )
        assert "refresh.sql" not in all_sql_calls


class TestRunnerChaining:
    def test_builder_chaining_returns_self(self, tmp_path):
        runner = _runner()
        assert runner.add_tracked_scripts_from(tmp_path) is runner
        assert runner.add_untracked_scripts_from(tmp_path) is runner

    def test_mixed_tracked_and_untracked(self, tmp_path):
        tracked_dir = tmp_path / "tracked"
        untracked_dir = tmp_path / "untracked"
        tracked_dir.mkdir()
        untracked_dir.mkdir()
        (tracked_dir / "001_migrate.sql").write_text("ALTER TABLE t ADD COLUMN x INT;")
        (untracked_dir / "refresh.sql").write_text("REFRESH TABLE t;")

        # has_been_applied returns (0,) → not yet applied
        cursor = _make_cursor(fetchone_seq=[(0,)])
        conn = _make_connection(cursor)
        ctx = _make_conn_context(conn)

        runner = _runner()
        runner.add_tracked_scripts_from(tracked_dir)
        runner.add_untracked_scripts_from(untracked_dir)

        with _patch_databricks(ctx):
            result = runner.run()

        assert result.successful is True
        assert "001_migrate.sql" in result.scripts_run
        assert "refresh.sql" in result.scripts_run


class TestRunResult:
    def test_default_result_is_successful(self):
        r = RunResult()
        assert r.successful is True
        assert r.scripts_run == []
        assert r.scripts_skipped == []
        assert r.error is None
