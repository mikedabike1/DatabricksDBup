-- =============================================================================
-- V003: Create orders table (partitioned by order_date)
-- =============================================================================

CREATE TABLE IF NOT EXISTS app_db.orders (
    order_id     BIGINT         GENERATED ALWAYS AS IDENTITY,
    customer_id  BIGINT         NOT NULL,
    total_amount DECIMAL(18, 2) NOT NULL,
    currency     STRING         NOT NULL DEFAULT 'USD',
    status       STRING         NOT NULL DEFAULT 'PENDING',
    order_date   DATE           NOT NULL DEFAULT current_date(),
    created_at   TIMESTAMP      NOT NULL DEFAULT current_timestamp()
)
USING DELTA
PARTITIONED BY (order_date)
TBLPROPERTIES (
    'delta.enableChangeDataFeed' = 'true',
    'delta.autoOptimize.optimizeWrite' = 'true'
);

COMMENT ON TABLE app_db.orders IS 'Customer orders, partitioned by order_date';

-- Seed allowed status values into config for reference
INSERT INTO app_db.config (key, value, updated_at)
VALUES ('order_statuses', 'PENDING,CONFIRMED,SHIPPED,DELIVERED,CANCELLED', current_timestamp());

UPDATE app_db.config
   SET value      = '3',
       updated_at = current_timestamp()
 WHERE key = 'schema_version';
