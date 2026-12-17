PRAGMA foreign_keys = ON;
-- 105: which talent part touched which roll, and how (docs/PULP.md "Talents in play"; lane T2).
-- Upstream's rolls and roll_events are not altered: a roll row never changes after the one Luck update, so a
-- talent applied after a roll writes a NEW roll row (cocbot/pulp/roll_talents.py) and a row here on the new
-- roll naming the roll it replaces. Append-only, like roll_events.
--   how:    auto (the bot added it with the roll), declared (asked for with /check declare: before the roll),
--           applied (a button pressed after the roll; replaces_roll_id names the roll it replaces)
--   effect: bonus_die, easier, drop_penalty, or NULL (an automatic die the bot did not add: talent dice off,
--           or the roll already at the bonus-dice limit; or a declared part with no effect on the dice, recorded so
--           its failure consequence is shown: lane T3)
BEGIN;

CREATE TABLE IF NOT EXISTS roll_talents (
  row_id            INTEGER PRIMARY KEY AUTOINCREMENT,
  roll_id           INTEGER NOT NULL REFERENCES rolls(roll_id),
  talent_key        TEXT NOT NULL,
  part_id           TEXT NOT NULL,
  how               TEXT NOT NULL CHECK (how IN ('auto', 'declared', 'applied')),
  effect            TEXT CHECK (effect IS NULL OR effect IN ('bonus_die', 'easier', 'drop_penalty')),
  luck_cost         INTEGER NOT NULL DEFAULT 0 CHECK (luck_cost >= 0),
  replaces_roll_id  INTEGER REFERENCES rolls(roll_id),
  actor_user_id     TEXT NOT NULL,
  request_id        TEXT UNIQUE,
  created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  CHECK ((how = 'applied') = (replaces_roll_id IS NOT NULL)),
  CHECK (how IN ('auto', 'declared') OR effect IS NOT NULL),
  CHECK (replaces_roll_id IS NULL OR replaces_roll_id < roll_id)
);
CREATE INDEX IF NOT EXISTS idx_roll_talents_roll ON roll_talents(roll_id, row_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_roll_talents_replaces ON roll_talents(replaces_roll_id)
  WHERE replaces_roll_id IS NOT NULL;

CREATE TRIGGER IF NOT EXISTS trg_roll_talents_no_update
BEFORE UPDATE ON roll_talents
BEGIN
  SELECT RAISE(ABORT, 'roll talents are append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_roll_talents_no_delete
BEFORE DELETE ON roll_talents
BEGIN
  SELECT RAISE(ABORT, 'roll talents are append-only');
END;

COMMIT;
