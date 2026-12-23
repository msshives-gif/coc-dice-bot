-- atomic batch
-- Wounds count up from zero to the character's maximum (pp. 214–215).
ALTER TABLE im_sheets ADD COLUMN wounds INTEGER NOT NULL DEFAULT 0 CHECK (wounds >= 0);

-- One row per Critical Wound: where it struck, the severity rolled, the table row it names.
CREATE TABLE im_critical_wounds (
    critical_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES im_sheets ON DELETE CASCADE,
    location TEXT NOT NULL,
    severity INTEGER NOT NULL CHECK (severity >= 1),
    entry TEXT NOT NULL,
    treated INTEGER NOT NULL DEFAULT 0 CHECK (treated IN (0,1)),
    event_id INTEGER REFERENCES events ON DELETE SET NULL,
    note TEXT NOT NULL DEFAULT ''
) STRICT;

-- Conditions do not stack: one row per condition, at its current step (p. 356).
CREATE TABLE im_conditions (
    condition_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES im_sheets ON DELETE CASCADE,
    name TEXT NOT NULL,
    grade INTEGER NOT NULL CHECK (grade >= 1),
    source TEXT NOT NULL DEFAULT '',
    until TEXT NOT NULL DEFAULT '',
    UNIQUE (character_id, name)
) STRICT;
