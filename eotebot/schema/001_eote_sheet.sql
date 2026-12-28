BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS eote_sheets (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    finished INTEGER NOT NULL DEFAULT 0 CHECK(finished IN (0,1)),
    species TEXT NOT NULL DEFAULT '',
    career TEXT NOT NULL DEFAULT '',
    specialisations TEXT NOT NULL DEFAULT '',
    wound_threshold INTEGER CHECK(wound_threshold > 0),
    wounds INTEGER NOT NULL DEFAULT 0 CHECK(wounds BETWEEN 0 AND 2 * wound_threshold),
    strain_threshold INTEGER CHECK(strain_threshold > 0),
    strain INTEGER NOT NULL DEFAULT 0 CHECK(strain >= 0),
    soak_extra INTEGER NOT NULL DEFAULT 0 CHECK(soak_extra >= 0),
    ranged INTEGER NOT NULL DEFAULT 0 CHECK(ranged BETWEEN 0 AND 4),
    melee INTEGER NOT NULL DEFAULT 0 CHECK(melee BETWEEN 0 AND 4),
    notes TEXT NOT NULL DEFAULT ''
) STRICT;

CREATE TABLE IF NOT EXISTS eote_scores (
    character_id INTEGER REFERENCES eote_sheets ON DELETE CASCADE,
    code TEXT,
    score INTEGER NOT NULL CHECK(score BETWEEN 1 AND 6),
    PRIMARY KEY(character_id, code)
) STRICT;

CREATE TABLE IF NOT EXISTS eote_skills (
    skill_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES eote_sheets ON DELETE CASCADE,
    code TEXT NOT NULL,
    rank INTEGER NOT NULL DEFAULT 0 CHECK(rank BETWEEN 0 AND 5),
    career_skill INTEGER NOT NULL DEFAULT 0 CHECK(career_skill IN (0,1)),
    UNIQUE(character_id, code)
) STRICT;
