-- Untracked: refreshes the customer_summary view on every run.
-- Safe to run repeatedly because the view definition is idempotent.

CREATE OR REPLACE VIEW customer_summary AS
SELECT
    region,
    COUNT(*)        AS total_customers,
    MAX(created_at) AS latest_signup
FROM customers
GROUP BY region;
