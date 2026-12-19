PRAGMA foreign_keys = ON;
-- 123: sweep C, combat (cocbot.combat; docs/ROLLS.md section 13). Additive only.
-- combat_defence: a Keeper's answer for an opposed attack whose defender the bot cannot read (a typed value against a
-- Fighting skill): whether the defender dodged or fought back, once per opposed roll (keyed by its first roll).
-- combat_soak: a paid Tough Guy reduction (a pulp_events talent_spend row) taken off by a damage post's Apply, once.

BEGIN;

CREATE TABLE IF NOT EXISTS combat_defence (
  first_roll_id  INTEGER PRIMARY KEY,
  defence        TEXT NOT NULL CHECK (defence IN ('dodge', 'fight_back')),
  chosen_by      TEXT NOT NULL,
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS combat_soak (
  pulp_event_id  INTEGER PRIMARY KEY,
  damage_id      INTEGER NOT NULL,
  amount         INTEGER NOT NULL CHECK (amount >= 0),
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

COMMIT;
