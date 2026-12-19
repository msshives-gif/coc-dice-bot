PRAGMA foreign_keys = ON;
-- 130: batch 15, lane W: the weapon picked for a weapon-skill roll before the dice (docs/ROLLS.md "Combat";
-- cocbot/combat_pick.py). Additive only. One row per roll chain, keyed by its first roll (a talent's replacement, a
-- push and a Luck spend read the same row). source: sheet (weapon_id: the sheet's weapon at the roll), list (list_id:
-- data/combat_weapon_list.json), unarmed, or none (rolled without a weapon after the warning). snapshot_json: the
-- weapon's values at the roll (a list weapon's for the roller's ruleset), what every later reader uses.

BEGIN;

CREATE TABLE IF NOT EXISTS combat_picks (
  roll_id        INTEGER PRIMARY KEY REFERENCES rolls(roll_id) ON DELETE CASCADE,
  source         TEXT NOT NULL CHECK (source IN ('sheet', 'list', 'unarmed', 'none')),
  weapon_id      INTEGER,
  list_id        TEXT,
  name           TEXT NOT NULL DEFAULT '',
  snapshot_json  TEXT NOT NULL DEFAULT '{}',
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

COMMIT;
