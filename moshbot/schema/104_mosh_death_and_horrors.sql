BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_deaths (
    event_id INTEGER PRIMARY KEY REFERENCES events,
    character_id INTEGER NOT NULL REFERENCES mosh_sheets ON DELETE CASCADE,
    campaign_id INTEGER REFERENCES campaign_records,
    channel TEXT NOT NULL,
    test_id INTEGER UNIQUE REFERENCES tests,
    seal_event INTEGER UNIQUE REFERENCES events,
    duration_event INTEGER UNIQUE REFERENCES events,
    loss_event INTEGER UNIQUE REFERENCES events,
    CHECK ((test_id IS NULL) = (seal_event IS NULL))
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_horrors (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    campaign_id INTEGER NOT NULL REFERENCES campaign_records,
    combat INTEGER,
    instinct INTEGER NOT NULL,
    ap INTEGER NOT NULL CHECK(ap>=0),
    wounds INTEGER NOT NULL CHECK(wounds>=0),
    max_wounds INTEGER NOT NULL CHECK(max_wounds>0),
    health INTEGER CHECK(health>0 AND health<=max_health),
    max_health INTEGER CHECK(max_health>0),
    notes TEXT NOT NULL,
    CHECK ((health IS NULL) = (max_health IS NULL))
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_attacks (
    attack_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES mosh_horrors ON DELETE CASCADE,
    name TEXT NOT NULL,
    damage TEXT NOT NULL,
    special TEXT NOT NULL
) STRICT;
