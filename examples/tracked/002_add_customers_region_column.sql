-- Migration: add region column to customers
-- Tracked: runs once and is recorded in the journal.

ALTER TABLE customers ADD COLUMN region STRING;
