-- =============================================================================
-- V001: Create initial application schema
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS app_db;

-- Lightweight config/metadata table
CREATE TABLE IF NOT EXISTS app_db.config (
    key        STRING  NOT NULL,
    value      STRING  NOT NULL,
    updated_at TIMESTAMP
)
USING DELTA
TBLPROPERTIES ('delta.enableChangeDataFeed' = 'true');

INSERT INTO app_db.config (key, value, updated_at)
VALUES ('schema_version', '1', current_timestamp());
