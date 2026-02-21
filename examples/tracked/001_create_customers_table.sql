-- Migration: create the customers table
-- Tracked: runs once and is recorded in the journal.

CREATE TABLE IF NOT EXISTS customers (
    customer_id BIGINT  NOT NULL,
    name        STRING  NOT NULL,
    email       STRING,
    created_at  TIMESTAMP DEFAULT current_timestamp()
) USING DELTA;
