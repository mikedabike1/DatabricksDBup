"""
Shared pytest fixtures for Databricks performance tests.

All fixtures that require a live connection call config.load_required(), which
raises EnvironmentError if the necessary env vars are missing.  This causes the
test to be *errored* rather than silently skipped, making misconfiguration
immediately visible in CI.

If you want tests to skip when no credentials are present, replace the
load_required() call with a pytest.skip().
"""

import pytest
import databricks.sql

from performance_tests import config


# ---------------------------------------------------------------------------
# Session-scoped connection factory
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def db_connection_kwargs() -> dict:
    """
    Return keyword arguments suitable for databricks.sql.connect().
    Validated once per test session.
    """
    config.load_required()
    return {
        "server_hostname": config.DATABRICKS_HOST,
        "http_path": config.DATABRICKS_HTTP_PATH,
        "access_token": config.DATABRICKS_TOKEN,
    }


@pytest.fixture(scope="session")
def db_connection(db_connection_kwargs):
    """
    A single long-lived connection for tests that issue queries serially.
    Closed automatically after the session ends.
    """
    conn = databricks.sql.connect(**db_connection_kwargs)
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# Per-test connection factory (for throughput tests that open many connections)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def connection_factory(db_connection_kwargs):
    """
    Returns a callable that opens a fresh connection each time it is called.
    Used by the throughput test to simulate independent client connections.
    """
    kwargs = db_connection_kwargs  # already validated

    def _factory():
        return databricks.sql.connect(**kwargs)

    return _factory


# ---------------------------------------------------------------------------
# Databricks SDK workspace client (for warehouse management)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def workspace_client():
    """
    Databricks SDK WorkspaceClient, used to stop/start warehouses for
    cold-start tests.  Requires DATABRICKS_HOST and DATABRICKS_TOKEN.
    """
    from databricks.sdk import WorkspaceClient

    config.load_required()
    return WorkspaceClient(
        host=config.DATABRICKS_HOST,
        token=config.DATABRICKS_TOKEN,
    )


# ---------------------------------------------------------------------------
# Helpers exposed as fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def test_query() -> str:
    return config.PERF_TEST_QUERY


@pytest.fixture(scope="session")
def target_rps() -> int:
    return config.PERF_TEST_RPS


@pytest.fixture(scope="session")
def test_duration_sec() -> int:
    return config.PERF_TEST_DURATION_SEC
