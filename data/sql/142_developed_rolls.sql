PRAGMA foreign_keys = ON;
-- The source survives clearing a tick, including a failed improvement check
-- and either skill of a combined roll. Hand-set ticks have no source roll.
BEGIN;
CREATE TABLE IF NOT EXISTS developed_rolls (
  roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id)
);
COMMIT;
