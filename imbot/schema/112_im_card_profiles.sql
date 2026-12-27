-- atomic batch
-- Printed scores are totals, independent of a sheet's advances (p. 316).
CREATE TABLE IF NOT EXISTS im_card_scores (
    character_id INTEGER NOT NULL REFERENCES im_combatants ON DELETE CASCADE,
    subject TEXT NOT NULL,
    score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 1000),
    PRIMARY KEY (character_id, subject)
) STRICT;

-- The same weapon may use different totals in different attack entries.
CREATE TABLE IF NOT EXISTS im_card_weapons (
    weapon_id INTEGER PRIMARY KEY REFERENCES im_weapons ON DELETE CASCADE,
    character_id INTEGER NOT NULL REFERENCES im_combatants ON DELETE CASCADE,
    score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 1000)
) STRICT;
