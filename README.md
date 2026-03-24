# DatabricksDBup

A DBup-style schema migration framework for Databricks.
Migrations are versioned SQL scripts tracked in a Delta Lake journal table and executed automatically by a Databricks Lakeflow Job, triggered end-to-end from a GitLab CI pipeline.

---

## How it works

```
GitLab CI
  │
  ├─ 1. validate   – check naming convention (no Databricks credentials needed)
  ├─ 2. upload     – push SQL scripts + runner.py to DBFS
  ├─ 3. deploy     – create / update the Databricks Lakeflow Job
  └─ 4. migrate    – trigger the job, tail status, exit non-zero on failure
                          │
                    Databricks Workspace
                          │
                    Lakeflow Job (dbup_cluster)
                          │
                    dbup_runner.py
                          ├─ reads V###__*.sql from DBFS
                          ├─ compares against journal table (Delta)
                          ├─ executes each pending script in version order
                          └─ records SUCCESS / FAILED + duration in journal
```

### Journal table schema

| Column       | Type      | Description                                      |
|--------------|-----------|--------------------------------------------------|
| id           | BIGINT    | Auto-increment primary key                       |
| version      | STRING    | Parsed version string, e.g. `V001`               |
| script_name  | STRING    | Filename, e.g. `V001__create_schema.sql`         |
| checksum     | STRING    | MD5 of file content (detects post-apply edits)   |
| applied_at   | TIMESTAMP | Wall-clock time the migration was applied        |
| duration_ms  | BIGINT    | Execution time in milliseconds                   |
| status       | STRING    | `SUCCESS` or `FAILED`                            |
| error_msg    | STRING    | First 2000 chars of exception on failure         |

The table is created automatically on first run at:
`<JOURNAL_CATALOG>.<JOURNAL_SCHEMA>.migration_history`

---

## Repository layout

```
DatabricksDBup/
├── .gitlab-ci.yml              # 4-stage CI pipeline
├── migrations/
│   ├── V001__create_schema.sql
│   ├── V002__create_customers_table.sql
│   └── V003__create_orders_table.sql
├── runner/
│   └── dbup_runner.py          # Runs inside Databricks as a Python task
├── databricks/
│   ├── job_definition.json     # Lakeflow Job template (${VAR} placeholders)
│   └── deploy_job.py           # Creates / updates the job via Databricks SDK
└── scripts/
    ├── validate_migrations.py  # Naming convention checker (CI stage 1)
    ├── upload_scripts.py       # DBFS uploader (CI stage 2)
    └── run_and_wait.py         # Job trigger + poller (CI stage 4)
```

---

## Migration file naming convention

```
V<version>__<description>.sql
```

- `<version>` – zero-padded integer, minimum 3 digits (`001`, `012`, `100`)
- `<description>` – alphanumeric and underscores only (`create_schema`, `add_index`)
- Extension must be `.sql`

Examples:
```
V001__create_schema.sql
V002__create_customers_table.sql
V003__create_orders_table.sql
```

Rules enforced by `validate_migrations.py`:
- Files not matching the pattern fail the pipeline immediately.
- Duplicate version numbers fail the pipeline.
- Version gaps produce a warning (not an error).
- **Never modify a script that has already been applied** – the runner checks
  checksums and aborts if a mismatch is detected.

---

## Setup

### 1. GitLab CI/CD variables

Go to **Settings → CI/CD → Variables** and add:

| Variable            | Value                                          | Masked | Protected |
|---------------------|------------------------------------------------|--------|-----------|
| `DATABRICKS_HOST`   | `https://adb-<workspace-id>.azuredatabricks.net` | No     | Yes       |
| `DATABRICKS_TOKEN`  | Your Databricks Personal Access Token          | **Yes** | Yes      |

### 2. Optional overrides (set in `.gitlab-ci.yml` `variables:` block or in CI/CD settings)

| Variable               | Default                    | Description                             |
|------------------------|----------------------------|-----------------------------------------|
| `DBUP_JOB_NAME`        | `databricks-dbup-runner`   | Display name of the Databricks job      |
| `DBFS_MIGRATION_PATH`  | `dbfs:/dbup/migrations`    | Where SQL scripts are uploaded          |
| `DBFS_RUNNER_PATH`     | `dbfs:/dbup/runner`        | Where the runner script is uploaded     |
| `JOURNAL_CATALOG`      | *(empty)*                  | Unity Catalog name; empty = Hive metastore |
| `JOURNAL_SCHEMA`       | `dbup`                     | Schema/database for the journal table   |
| `CLUSTER_SPARK_VERSION`| `14.3.x-scala2.12`         | Databricks Runtime version              |
| `CLUSTER_NODE_TYPE_ID` | `i3.xlarge`                | Worker node type (AWS). Change for Azure/GCP |
| `POLL_INTERVAL_SEC`    | `30`                       | Seconds between job status polls        |
| `RUN_TIMEOUT_SEC`      | `1800`                     | Hard timeout before CI cancels the run  |

### 3. Adding a new migration

1. Create `migrations/V004__your_description.sql` with your DDL/DML.
2. Commit and push to `main` (or `master`).
3. The GitLab pipeline validates, uploads, and runs the migration automatically.

---

## Running the runner locally (dry-run)

```bash
# Requires a Databricks-connected environment (e.g. Databricks Connect)
pip install databricks-sdk pyspark

export DATABRICKS_HOST=https://adb-<id>.azuredatabricks.net
export DATABRICKS_TOKEN=<token>

python runner/dbup_runner.py \
  --migration-path dbfs:/dbup/migrations/ \
  --schema dbup \
  --dry-run
```

## Running CI scripts locally

```bash
pip install databricks-sdk

# Validate naming convention (no credentials needed)
python scripts/validate_migrations.py migrations/

# Upload scripts to DBFS
export DATABRICKS_HOST=... DATABRICKS_TOKEN=...
python scripts/upload_scripts.py

# Deploy / update the job
python databricks/deploy_job.py

# Trigger and wait
python scripts/run_and_wait.py
```

---

## Safety guarantees

| Concern | Behaviour |
|---------|-----------|
| Already-applied migration is re-uploaded unchanged | Skipped silently |
| Already-applied migration is re-uploaded **with changes** | Runner aborts with exit code 2 |
| A migration fails mid-run | Recorded as `FAILED`; subsequent migrations are NOT run |
| Multiple CI pipelines run concurrently | `max_concurrent_runs: 1` on the job prevents overlapping runs |
| Job cluster is reused between runs | No – a fresh ephemeral cluster is created per run to ensure a clean environment |
