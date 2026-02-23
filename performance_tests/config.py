"""
Connection configuration loaded from environment variables.

Required env vars:
    DATABRICKS_HOST         Workspace hostname, e.g. adb-1234567890.1.azuredatabricks.net
    DATABRICKS_TOKEN        Personal access token or M2M OAuth token
    DATABRICKS_HTTP_PATH    SQL warehouse HTTP path, e.g. /sql/1.0/warehouses/abc123

Optional env vars:
    DATABRICKS_WAREHOUSE_ID  Warehouse ID (without /sql/1.0/warehouses/ prefix).
                             Required for cold-start tests that need to stop the warehouse
                             via the Databricks SDK.
    DATABRICKS_CATALOG       Unity Catalog name (defaults to "hive_metastore")
    DATABRICKS_SCHEMA        Schema/database name (defaults to "default")
    PERF_TEST_QUERY          SQL query used for all latency measurements.
                             Defaults to a lightweight "SELECT 1" ping.
    PERF_TEST_DURATION_SEC   How many seconds to sustain 100 RPS (default: 30)
    PERF_TEST_RPS            Target requests per second for throughput test (default: 100)
    PERF_COLD_START_TIMEOUT  Seconds to wait for warehouse to start (default: 600)
"""

import os


def _require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise EnvironmentError(
            f"Required environment variable '{name}' is not set. "
            "See performance_tests/config.py for the full list of required variables."
        )
    return value


# ---------------------------------------------------------------------------
# Connection settings
# ---------------------------------------------------------------------------
DATABRICKS_HOST: str = ""          # populated lazily to give tests a chance to skip
DATABRICKS_TOKEN: str = ""
DATABRICKS_HTTP_PATH: str = ""
DATABRICKS_WAREHOUSE_ID: str = ""  # optional; needed only for cold-start tests

DATABRICKS_CATALOG: str = os.environ.get("DATABRICKS_CATALOG", "hive_metastore")
DATABRICKS_SCHEMA: str = os.environ.get("DATABRICKS_SCHEMA", "default")

# ---------------------------------------------------------------------------
# Test parameters
# ---------------------------------------------------------------------------
PERF_TEST_QUERY: str = os.environ.get("PERF_TEST_QUERY", "SELECT 1")
PERF_TEST_DURATION_SEC: int = int(os.environ.get("PERF_TEST_DURATION_SEC", "30"))
PERF_TEST_RPS: int = int(os.environ.get("PERF_TEST_RPS", "100"))
PERF_COLD_START_TIMEOUT: int = int(os.environ.get("PERF_COLD_START_TIMEOUT", "600"))


def load_required() -> None:
    """
    Validate that all required environment variables are present.
    Call this from fixtures that actually need a live connection.
    """
    global DATABRICKS_HOST, DATABRICKS_TOKEN, DATABRICKS_HTTP_PATH
    DATABRICKS_HOST = _require("DATABRICKS_HOST")
    DATABRICKS_TOKEN = _require("DATABRICKS_TOKEN")
    DATABRICKS_HTTP_PATH = _require("DATABRICKS_HTTP_PATH")


def load_warehouse_id() -> str:
    """
    Return the warehouse ID, raising a clear error if it is not configured.
    Required for cold-start tests that need to stop the warehouse via the SDK.
    """
    global DATABRICKS_WAREHOUSE_ID
    DATABRICKS_WAREHOUSE_ID = _require("DATABRICKS_WAREHOUSE_ID")
    return DATABRICKS_WAREHOUSE_ID
