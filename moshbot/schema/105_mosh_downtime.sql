BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_accounts (
    character_id INTEGER PRIMARY KEY REFERENCES mosh_sheets ON DELETE CASCADE,
    credits INTEGER NOT NULL DEFAULT 0 CHECK (credits >= 0),
    debtors INTEGER NOT NULL DEFAULT 0 CHECK (debtors >= 0),
    survived INTEGER NOT NULL DEFAULT 0 CHECK (survived >= 0),
    response TEXT
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_projects (
    character_id INTEGER NOT NULL REFERENCES mosh_sheets ON DELETE CASCADE,
    track TEXT NOT NULL,
    event_id INTEGER NOT NULL REFERENCES events,
    test_id INTEGER REFERENCES tests,
    stage TEXT NOT NULL,
    terms TEXT NOT NULL,
    PRIMARY KEY (character_id, track)
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_survivors (
    event_id INTEGER NOT NULL REFERENCES events,
    character_id INTEGER NOT NULL REFERENCES mosh_sheets ON DELETE CASCADE,
    claimed INTEGER NOT NULL DEFAULT 0 CHECK (claimed IN (0,1)),
    PRIMARY KEY (event_id, character_id)
) STRICT;

COMMIT;
