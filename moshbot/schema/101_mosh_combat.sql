BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_weapons (
    weapon_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES mosh_sheets ON DELETE CASCADE,
    profile TEXT NOT NULL,
    shots INTEGER CHECK(shots >= 0),
    manual INTEGER NOT NULL CHECK(manual IN (0,1))
) STRICT;
CREATE INDEX IF NOT EXISTS mosh_arsenal ON mosh_weapons(character_id);

CREATE TABLE IF NOT EXISTS mosh_defence (
    character_id INTEGER PRIMARY KEY REFERENCES mosh_sheets ON DELETE CASCADE,
    armour TEXT NOT NULL DEFAULT '',
    ap INTEGER NOT NULL DEFAULT 0 CHECK(ap >= 0),
    dr INTEGER NOT NULL DEFAULT 0 CHECK(dr >= 0),
    special TEXT NOT NULL DEFAULT '',
    bleeding INTEGER NOT NULL DEFAULT 0 CHECK(bleeding >= 0),
    pending TEXT NOT NULL DEFAULT ''
) STRICT;
