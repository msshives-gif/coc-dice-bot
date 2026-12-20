PRAGMA foreign_keys = ON;
-- 139: batch 16, lane T: an insane talent whose bonus die lasts across rolls (Pulp Cthulhu pp. 77-78: Insane accuracy
-- until a shot misses or the gun is empty, Insanely hard to hit until a Dodge fails), cocbot/pulp/runs.py. Additive only.
--   talent_runs       one row when the talent is declared (a run starts; declaring it while a run stands joins that run)
--   talent_run_rolls  one row per roll of the run, the declaring roll first; die_added: the talent's bonus die went on
--                     the roll (0: the roll was at the bonus-dice limit). Whether and where a run ended is read from the
--                     rolls as they stand (after Luck), never stored. Append-only, like roll_talents.
BEGIN;

CREATE TABLE IF NOT EXISTS talent_runs (
  run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  investigator_id INTEGER NOT NULL,
  talent_key      TEXT NOT NULL,
  campaign_id     INTEGER,
  actor_user_id   TEXT NOT NULL,
  created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_talent_runs_hero ON talent_runs(investigator_id, talent_key, run_id);

CREATE TABLE IF NOT EXISTS talent_run_rolls (
  row_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id      INTEGER NOT NULL REFERENCES talent_runs(run_id),
  roll_id     INTEGER NOT NULL UNIQUE REFERENCES rolls(roll_id),
  die_added   INTEGER NOT NULL CHECK (die_added IN (0, 1)),
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_talent_run_rolls_run ON talent_run_rolls(run_id, roll_id);

CREATE TRIGGER IF NOT EXISTS trg_talent_runs_no_update BEFORE UPDATE ON talent_runs
BEGIN SELECT RAISE(ABORT, 'talent runs are append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_talent_runs_no_delete BEFORE DELETE ON talent_runs
BEGIN SELECT RAISE(ABORT, 'talent runs are append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_talent_run_rolls_no_update BEFORE UPDATE ON talent_run_rolls
BEGIN SELECT RAISE(ABORT, 'talent runs are append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_talent_run_rolls_no_delete BEFORE DELETE ON talent_run_rolls
BEGIN SELECT RAISE(ABORT, 'talent runs are append-only'); END;

COMMIT;
