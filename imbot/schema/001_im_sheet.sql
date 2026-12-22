BEGIN IMMEDIATE;

CREATE TABLE im_sheets (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    finished INTEGER NOT NULL DEFAULT 0 CHECK (finished IN (0,1)),
    dominant_hand TEXT NOT NULL DEFAULT '',
    talents TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    fate_total INTEGER NOT NULL CHECK (fate_total >= 0),
    fate_now INTEGER NOT NULL CHECK (fate_now BETWEEN 0 AND fate_total),
    fate_extra INTEGER NOT NULL DEFAULT 0 CHECK (fate_extra >= 0)
) STRICT;

CREATE TABLE im_characteristics (
    character_id INTEGER REFERENCES im_sheets ON DELETE CASCADE,
    short_name TEXT,
    score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 100),
    PRIMARY KEY (character_id, short_name)
) STRICT;

CREATE TABLE im_skills (
    character_id INTEGER REFERENCES im_sheets ON DELETE CASCADE,
    name TEXT,
    advances INTEGER NOT NULL CHECK (advances BETWEEN 0 AND 4),
    PRIMARY KEY (character_id, name)
) STRICT;

CREATE TABLE im_specialisations (
    specialisation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES im_sheets ON DELETE CASCADE,
    skill TEXT NOT NULL,
    name TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    advances INTEGER NOT NULL CHECK (advances BETWEEN 0 AND 4),
    UNIQUE (character_id, skill, name, subject)
) STRICT;
