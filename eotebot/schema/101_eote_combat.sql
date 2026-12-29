BEGIN IMMEDIATE;

CREATE TABLE eote_cards (
    character_id INTEGER PRIMARY KEY REFERENCES eote_sheets ON DELETE CASCADE,
    campaign_id INTEGER NOT NULL REFERENCES campaign_records
) STRICT;

CREATE TABLE eote_weapons (
    weapon_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES eote_sheets ON DELETE CASCADE,
    name TEXT NOT NULL,
    skill TEXT NOT NULL,
    damage INTEGER NOT NULL CHECK(damage >= 0),
    adds INTEGER NOT NULL CHECK(adds IN (0,1)),
    rating INTEGER NOT NULL CHECK(rating >= 0),
    band TEXT NOT NULL,
    qualities TEXT NOT NULL CHECK(json_valid(qualities)),
    note TEXT NOT NULL
) STRICT;
CREATE INDEX eote_arsenal ON eote_weapons(character_id);

CREATE TABLE eote_injuries (
    injury_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES eote_sheets ON DELETE CASCADE,
    total INTEGER NOT NULL CHECK(total > 0),
    code TEXT NOT NULL,
    severity TEXT,
    label TEXT NOT NULL,
    effect TEXT NOT NULL,
    test_id INTEGER NOT NULL REFERENCES tests,
    version INTEGER NOT NULL,
    UNIQUE(character_id, test_id, version)
) STRICT;
COMMIT;
