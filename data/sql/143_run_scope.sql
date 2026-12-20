PRAGMA foreign_keys = ON;
BEGIN;

-- Explicit fight boundaries survive rejudging a roll after Luck. Migration 139
-- already stores the campaign, and its run and membership rows stay immutable.
CREATE TABLE IF NOT EXISTS talent_run_ends (
  run_id INTEGER PRIMARY KEY REFERENCES talent_runs(run_id),
  reason TEXT NOT NULL CHECK (reason IN ('fight','day')),
  actor_user_id TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS talent_run_choices (
  roll_id INTEGER PRIMARY KEY REFERENCES talent_run_rolls(roll_id),
  hit INTEGER NOT NULL CHECK (hit IN (0,1)),
  actor_user_id TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

COMMIT;
