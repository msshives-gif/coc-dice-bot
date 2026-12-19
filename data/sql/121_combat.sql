PRAGMA foreign_keys = ON;
-- 121: lane CB, weapon damage, armour, range and automatic fire (cocbot.combat; docs/ROLLS.md "Combat"). Additive only.
-- An investigator's own armour (points; NULL: none given); a weapon's impale yes/no (NULL: decided from its skill and
-- name); the range a firearm or Throw check was asked at; each damage roll (once per roll and weapon, by its request
-- key), the armour a Keeper typed on it and the participant it was applied to.

BEGIN;

ALTER TABLE investigators ADD COLUMN armour INTEGER CHECK (armour IS NULL OR armour BETWEEN 0 AND 99);
ALTER TABLE investigator_weapons ADD COLUMN impales INTEGER CHECK (impales IS NULL OR impales IN (0, 1));

CREATE TABLE IF NOT EXISTS combat_ranges (
  roll_id     INTEGER PRIMARY KEY,
  band        TEXT NOT NULL CHECK (band IN ('normal', 'long', 'very_long', 'point_blank')),
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS combat_damage (
  damage_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  request_key      TEXT NOT NULL UNIQUE,
  roll_id          INTEGER,
  user_id          TEXT NOT NULL,
  campaign_id      INTEGER,
  investigator_id  INTEGER,
  weapon_name      TEXT NOT NULL,
  detail_json      TEXT NOT NULL,
  armour           INTEGER CHECK (armour IS NULL OR armour BETWEEN 0 AND 99),
  armour_by        TEXT,
  applied_to       INTEGER,
  applied_by       TEXT,
  applied_at       TEXT,
  created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_combat_damage_roll ON combat_damage(roll_id);

COMMIT;
