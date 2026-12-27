-- atomic batch
-- Until the first change, read the existing talent grants directly.
CREATE TABLE IF NOT EXISTS im_corruption (
    character_id INTEGER PRIMARY KEY REFERENCES im_sheets ON DELETE CASCADE,
    total INTEGER NOT NULL CHECK(total >= 0),
    due INTEGER NOT NULL CHECK(due IN (0,1)),
    pending TEXT NOT NULL,
    takings TEXT NOT NULL DEFAULT '{}',
    test_id INTEGER REFERENCES tests ON DELETE SET NULL
) STRICT;

-- Keep reminders out of the versioned roll format so older readers can still open the roll.
CREATE TABLE IF NOT EXISTS im_test_afflictions (
    test_id INTEGER PRIMARY KEY REFERENCES tests ON DELETE CASCADE,
    names TEXT NOT NULL
) STRICT;

-- Keep the result even when the installation no longer supplies that chart.
CREATE TABLE IF NOT EXISTS im_afflictions (
    affliction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES im_sheets ON DELETE CASCADE,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    summary TEXT NOT NULL,
    extra INTEGER NOT NULL DEFAULT 0,
    UNIQUE(character_id,name COLLATE NOCASE)
) STRICT;
