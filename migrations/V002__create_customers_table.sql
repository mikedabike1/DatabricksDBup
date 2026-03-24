-- =============================================================================
-- V002: Create customers table
-- =============================================================================

CREATE TABLE IF NOT EXISTS app_db.customers (
    customer_id BIGINT    GENERATED ALWAYS AS IDENTITY,
    email       STRING    NOT NULL,
    full_name   STRING    NOT NULL,
    country     STRING,
    created_at  TIMESTAMP NOT NULL DEFAULT current_timestamp(),
    is_active   BOOLEAN   NOT NULL DEFAULT true
)
USING DELTA
TBLPROPERTIES (
    'delta.enableChangeDataFeed' = 'true',
    'delta.autoOptimize.optimizeWrite' = 'true'
);

COMMENT ON TABLE app_db.customers IS 'Customer master data';

UPDATE app_db.config
   SET value      = '2',
       updated_at = current_timestamp()
 WHERE key = 'schema_version';
