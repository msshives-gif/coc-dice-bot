PRAGMA foreign_keys = ON;
-- 129: batch 14, lane M: wound and insanity marks travel with the investigator (docs/PULP.md "Marks that travel";
-- cocbot/campaigns/carried.py). Additive only: existing marks of current participants stay in their campaigns.
-- carried_marks: the marks an investigator took out of a campaign when its membership there ended (leave, a Keeper's
-- remove, /keeper end), set in the next campaign it joins and then deleted. label, state_key and bot_key are those of
-- the campaign_conditions row they came from; from_campaign_id: that campaign; detail: what the mark's own state needs
-- to arrive as it was (JSON, fix run FX14M: a Major Wound's CON roll already made, {"con_made": 1}), NULL when nothing.
-- campaign_conditions.carried (fix run FX14M): set on a mark that arrived with a join (that detail, '{}' when none),
-- NULL on one set in the campaign: the join's reconcile, the day's insanity rules and a revert's reply read it.

BEGIN;

CREATE TABLE IF NOT EXISTS carried_marks (
  mark_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  investigator_id  INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  from_campaign_id INTEGER REFERENCES campaigns(campaign_id) ON DELETE SET NULL,
  label            TEXT NOT NULL CHECK (length(trim(label)) BETWEEN 1 AND 40),
  state_key        TEXT,
  bot_key          TEXT,
  detail           TEXT,
  carried_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_carried_marks_investigator ON carried_marks(investigator_id);
ALTER TABLE campaign_conditions ADD COLUMN carried TEXT;

COMMIT;
