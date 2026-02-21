# DatabricksDBup

A [DbUp](https://dbup.readthedocs.io/)-style SQL migration runner for Databricks, written in Python.

## Concepts

### Tracked scripts
SQL files executed **once**.  After a successful run the script's name and a SHA-256 checksum are written to a _journal table_ in Databricks (Delta Lake).  On subsequent runs the script is skipped if its name already appears in the journal.

Use tracked scripts for schema migrations: `CREATE TABLE`, `ALTER TABLE`, index creation, etc.

### Untracked scripts
SQL files executed **every time** the runner is invoked, with no journal entry written.  Use them for idempotent operations that should always be applied: refreshing views, recreating stored procedures, or running post-migration clean-up.

---

## Installation

```bash
pip install databricks-dbup
```

Or from source:

```bash
git clone <repo>
cd DatabricksDBup
pip install -e ".[dev]"
```

---

## Quick start

```python
import logging
from databricks_dbup import DatabricksRunner

logging.basicConfig(level=logging.INFO)

runner = DatabricksRunner(
    server_hostname="abc.azuredatabricks.net",
    http_path="/sql/1.0/warehouses/abc123",
    access_token="dapi...",
    catalog="main",       # Unity Catalog catalog (or "hive_metastore")
    schema="my_schema",
)

runner.add_tracked_scripts_from("./migrations/tracked")
runner.add_untracked_scripts_from("./migrations/untracked")

result = runner.run()

if result.successful:
    print(f"Applied  : {result.scripts_run}")
    print(f"Skipped  : {result.scripts_skipped}")
else:
    print(f"Failed   : {result.error}")
```

### Builder-style chaining

```python
result = (
    DatabricksRunner(
        server_hostname="abc.azuredatabricks.net",
        http_path="/sql/1.0/warehouses/abc123",
        access_token="dapi...",
        catalog="main",
        schema="my_schema",
    )
    .add_tracked_scripts_from("./migrations/tracked")
    .add_untracked_scripts_from("./migrations/untracked")
    .run()
)
```

---

## Script naming and ordering

Scripts within each directory are executed in **lexicographic filename order**.  A numeric prefix is the recommended convention:

```
migrations/
    tracked/
        001_create_customers.sql
        002_add_region_column.sql
        003_create_orders.sql
    untracked/
        refresh_customer_summary.sql
        recalculate_kpis.sql
```

---

## Journal table

The journal table is created automatically in the target catalog/schema the first time the runner executes.  Default name: `dbup_journal`.

```sql
CREATE TABLE IF NOT EXISTS `<catalog>`.`<schema>`.`dbup_journal` (
    script_name       STRING    NOT NULL,
    applied           TIMESTAMP NOT NULL,
    checksum          STRING    NOT NULL,
    execution_time_ms BIGINT    NOT NULL
) USING DELTA;
```

You can customise the table name:

```python
DatabricksRunner(
    ...,
    journal_table="my_custom_journal",
)
```

---

## Multi-statement scripts

Scripts may contain multiple SQL statements separated by semicolons.  The runner splits them internally before execution (handles `--` line comments, `/* */` block comments, and string literals correctly so semicolons inside those constructs are not treated as statement boundaries).

---

## RunResult

`runner.run()` always returns a `RunResult`:

| Attribute | Type | Description |
|---|---|---|
| `successful` | `bool` | `True` when every script ran without error |
| `scripts_run` | `list[str]` | Scripts executed during this run |
| `scripts_skipped` | `list[str]` | Tracked scripts skipped (already in journal) |
| `error` | `Exception \| None` | The exception that aborted the run, or `None` |

---

## Running the tests

```bash
pip install -e ".[dev]"
pytest
```

---

## License

Apache 2.0 — see [LICENSE](LICENSE).
