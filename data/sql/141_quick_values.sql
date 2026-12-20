PRAGMA foreign_keys = ON;
-- 141 (fix run FX16, lane D): the quick-fire value a player gave an occupation skill that already starts at or above
-- it, or 0 for an occupation skill the player gave no value. Such a placement adds no occupation points, so the
-- points alone cannot say which value it took or where Credit Rating's remainder went (cocbot/pulp/quick_skills.py
-- held_values). One row per such skill, replaced whole by each save of the quick-fire values; cleared with the
-- occupation. Additive only: one new table.

BEGIN;

CREATE TABLE IF NOT EXISTS investigator_quick_values (
  investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  skill_key       TEXT    NOT NULL REFERENCES skill_defs(key) ON UPDATE CASCADE,
  value           INTEGER NOT NULL CHECK (value BETWEEN 0 AND 999),
  PRIMARY KEY (investigator_id, skill_key)
);

COMMIT;
