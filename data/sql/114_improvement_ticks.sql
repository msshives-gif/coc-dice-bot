PRAGMA foreign_keys = ON;
-- 114: improvement ticks in a table of their own (cocbot.rolls.improvement). A tick is not a skill value: ticking
-- a skill at its base writes no skill row, and a tick outlives its skill's value being changed or cleared.
-- roll_id: the roll whose Tick button set it (NULL: set by hand, or carried over), so the tick can be taken back
-- when that roll stops earning it. investigator_skills.improvement_mark (upstream's column) is left as it is and
-- no longer read; its marks are carried over here once. Additive only.

BEGIN;

CREATE TABLE IF NOT EXISTS investigator_ticks (
  investigator_id  INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  skill_key        TEXT NOT NULL,
  roll_id          INTEGER,
  created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY (investigator_id, skill_key)
);
CREATE INDEX IF NOT EXISTS idx_investigator_ticks_roll ON investigator_ticks(roll_id);

INSERT OR IGNORE INTO investigator_ticks (investigator_id, skill_key)
  SELECT investigator_id, skill_key FROM investigator_skills WHERE improvement_mark = 1 AND specialization = '';

COMMIT;
