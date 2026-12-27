-- atomic batch
-- A handed sheet is seeded only once, even when the player removes every row.
CREATE TABLE IF NOT EXISTS im_standing_seed (
    character_id INTEGER PRIMARY KEY REFERENCES im_sheets ON DELETE CASCADE,
    unresolved TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS im_standing (
    standing_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES im_sheets ON DELETE CASCADE,
    faction TEXT NOT NULL,
    contact TEXT NOT NULL DEFAULT '',
    rating INTEGER,
    temporary INTEGER NOT NULL DEFAULT 0 CHECK (temporary >= 0),
    CHECK (contact <> '' OR (rating IS NOT NULL AND temporary = 0)),
    UNIQUE(character_id, faction COLLATE NOCASE, contact COLLATE NOCASE)
) STRICT;
