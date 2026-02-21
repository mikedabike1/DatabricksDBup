"""DatabricksDBup — DbUp-style SQL migration runner for Databricks."""

from ._result import RunResult
from ._runner import DatabricksRunner

__all__ = ["DatabricksRunner", "RunResult"]
__version__ = "0.1.0"
