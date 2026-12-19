PRAGMA foreign_keys = ON;
-- 112: the rest of the paper sheet (lane B1; cocbot.characters.sheet_rest): the ten backstory boxes (JSON, one
-- text per box key), the player's longer story, gear and possessions, a portrait (an image URL; the bot stores no
-- image), and cash and assets typed over the amounts worked out from Credit Rating (NULL: from Credit Rating).
-- Weapons get their own table, in the order they were added. Additive only: no table is rebuilt.

BEGIN;

ALTER TABLE investigators ADD COLUMN backstory TEXT;
ALTER TABLE investigators ADD COLUMN my_story TEXT;
ALTER TABLE investigators ADD COLUMN gear TEXT;
ALTER TABLE investigators ADD COLUMN portrait_url TEXT;
ALTER TABLE investigators ADD COLUMN cash TEXT;
ALTER TABLE investigators ADD COLUMN assets TEXT;

CREATE TABLE IF NOT EXISTS investigator_weapons (
  weapon_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  investigator_id  INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  name             TEXT NOT NULL,
  skill_key        TEXT NOT NULL,
  damage           TEXT,
  attacks          TEXT,
  weapon_range     TEXT,
  ammo             TEXT,
  malfunction      INTEGER CHECK (malfunction IS NULL OR malfunction BETWEEN 1 AND 100),
  created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_investigator_weapons_inv ON investigator_weapons(investigator_id);

COMMIT;
