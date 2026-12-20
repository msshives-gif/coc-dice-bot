PRAGMA foreign_keys = ON;
-- 137 (batch 16, lane R): a combined roll (Keeper Rulebook pp. 55, 92, 407): one percentile roll compared with a second
-- skill or characteristic of the same investigator, as asked with /check also: and need:. One row per first roll; a
-- pushed roll reads its first roll's row (cocbot/rolls/combined.py). target: the second subject's value at the roll.
-- mode: 'both' (each must succeed) or 'either' (one is enough). Additive only: one new table.

BEGIN;

CREATE TABLE IF NOT EXISTS roll_combined (
  roll_id        INTEGER PRIMARY KEY REFERENCES rolls(roll_id) ON DELETE CASCADE,
  subject_kind   TEXT NOT NULL CHECK (subject_kind IN ('skill', 'characteristic')),
  subject_key    TEXT NOT NULL,
  subject_label  TEXT NOT NULL,
  target         INTEGER NOT NULL,
  mode           TEXT NOT NULL CHECK (mode IN ('both', 'either'))
);

COMMIT;
