PRAGMA foreign_keys = ON;
-- 132: batch 15, lane T: Tough Guy on the hit's own post (docs/PULP.md; cocbot/pulp/tough_guy.py). Additive only.
-- tough_guy_uses: every use of a Tough Guy payment (a pulp_events talent_spend row), written explicitly. One payment
-- may now be spread over several hits until its points are used or its round is ended:
--   use   amount: the points taken off a hit (damage_id: a damage post's Apply or redo; hit_of: a typed hit's first
--         hit-point line, hp_event_id: the line the hit stands as after this use; both empty: the receipt's
--         Enter the damage)
--   hold  "Apply Tough Guy" pressed on a damage post before the Keeper applied it (damage_id)
--   end   "End of Tough Guy round": what is left is given up
-- lines (fix run FX15T, on a use): JSON [[hit number, the hit-point line the hit stands as (null: nothing written),
--   the points taken off it in all]]; a payment's use is read from the newest row of each hit whose line stands, so
--   a line the Keeper reverts gives its points back. Empty on rows copied from combat_soak (their amount counts).
-- combat_soak (migration 123) is no longer written. Every payment made before this migration is closed with an
-- "end" row, so no old payment is drawn on again; the points combat_soak recorded are copied as "use" rows.

BEGIN;

CREATE TABLE IF NOT EXISTS tough_guy_uses (
  use_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  pulp_event_id   INTEGER NOT NULL,
  investigator_id INTEGER NOT NULL,
  kind            TEXT NOT NULL CHECK (kind IN ('use', 'hold', 'end')),
  amount          INTEGER NOT NULL DEFAULT 0 CHECK (amount >= 0),
  damage_id       INTEGER,
  hit_of          INTEGER,
  hp_event_id     INTEGER,
  actor_user_id   TEXT,
  lines           TEXT,
  created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX IF NOT EXISTS tough_guy_uses_payment ON tough_guy_uses (pulp_event_id);

INSERT INTO tough_guy_uses (pulp_event_id, investigator_id, kind, amount, damage_id)
  SELECT s.pulp_event_id, e.investigator_id, 'use', s.amount, s.damage_id
  FROM combat_soak s JOIN pulp_events e ON e.event_id = s.pulp_event_id;

INSERT INTO tough_guy_uses (pulp_event_id, investigator_id, kind)
  SELECT event_id, investigator_id, 'end' FROM pulp_events
  WHERE kind = 'talent_spend' AND investigator_id IS NOT NULL
    AND json_extract(detail_json, '$.talent_key') = 'tough_guy';

COMMIT;
