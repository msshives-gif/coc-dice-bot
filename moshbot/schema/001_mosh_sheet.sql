BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_sheets (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    finished INTEGER NOT NULL DEFAULT 0 CHECK(finished IN (0,1)),
    career TEXT,
    health INTEGER CHECK(health >= 0 AND health <= max_health),
    max_health INTEGER CHECK(max_health > 0),
    wounds INTEGER CHECK(wounds >= 0),
    max_wounds INTEGER,
    stress INTEGER NOT NULL CHECK(stress >= minimum),
    minimum INTEGER NOT NULL CHECK(minimum >= 0),
    notes TEXT NOT NULL DEFAULT ''
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_scores (
    character_id INTEGER REFERENCES mosh_sheets ON DELETE CASCADE,
    code TEXT,
    score INTEGER NOT NULL,
    PRIMARY KEY(character_id, code)
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_skills (
    skill_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES mosh_sheets ON DELETE CASCADE,
    code TEXT NOT NULL,
    UNIQUE(character_id, code)
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_conditions (
    condition_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES mosh_sheets ON DELETE CASCADE,
    code TEXT,
    note TEXT NOT NULL
) STRICT;
