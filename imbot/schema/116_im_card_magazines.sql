-- atomic batch
-- Only card weapons with a capacity. Leave the sheet inventory columns empty
-- so older releases can still use these weapons without checking a stale load.
CREATE TABLE IF NOT EXISTS im_card_magazines (
    weapon_id INTEGER PRIMARY KEY REFERENCES im_card_weapons ON DELETE CASCADE,
    character_id INTEGER NOT NULL REFERENCES im_combatants ON DELETE CASCADE,
    capacity INTEGER NOT NULL CHECK (capacity > 0),
    loaded INTEGER NOT NULL CHECK (loaded BETWEEN 0 AND capacity),
    manual INTEGER NOT NULL DEFAULT 0 CHECK (manual IN (0,1))
) STRICT;
