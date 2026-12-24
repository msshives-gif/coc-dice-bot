-- atomic batch
-- One identity per taking. Draws granted by a row go away with it.
CREATE TABLE im_talents (
    talent_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES im_sheets ON DELETE CASCADE,
    entry TEXT NOT NULL,
    taking INTEGER NOT NULL CHECK(taking > 0),
    option TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    waived INTEGER NOT NULL CHECK(waived IN (0,1)),
    used INTEGER NOT NULL DEFAULT 0 CHECK(used >= 0),
    rolled TEXT NOT NULL DEFAULT '',
    parent_id INTEGER REFERENCES im_talents ON DELETE CASCADE,
    UNIQUE(character_id, entry, taking)
) STRICT;
