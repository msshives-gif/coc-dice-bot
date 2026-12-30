BEGIN IMMEDIATE;

-- Keep the existing wound cap on the combined threshold. The editor shows one share.
ALTER TABLE eote_sheets ADD COLUMN members INTEGER NOT NULL DEFAULT 1 CHECK(members BETWEEN 1 AND 99);
ALTER TABLE eote_sheets ADD COLUMN stims INTEGER NOT NULL DEFAULT 0 CHECK(stims >= 0);
ALTER TABLE eote_sheets ADD COLUMN patches INTEGER NOT NULL DEFAULT 0 CHECK(patches >= 0);

CREATE TABLE eote_encounters (
    encounter_id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL REFERENCES campaign_records,
    place TEXT NOT NULL,
    channel TEXT NOT NULL,
    guild TEXT NOT NULL,
    message TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','recovery','closed'))
) STRICT;
CREATE UNIQUE INDEX eote_active ON eote_encounters(campaign_id) WHERE status <> 'closed';

CREATE TABLE eote_initiative (
    test_id INTEGER PRIMARY KEY REFERENCES tests,
    encounter_id INTEGER NOT NULL REFERENCES eote_encounters,
    character_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    npc INTEGER NOT NULL,
    successes INTEGER NOT NULL,
    advantage INTEGER NOT NULL,
    withdrawn INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE UNIQUE INDEX eote_entered ON eote_initiative(encounter_id,character_id) WHERE withdrawn=0;

CREATE TABLE eote_recovery (
    encounter_id INTEGER NOT NULL REFERENCES eote_encounters,
    character_id INTEGER NOT NULL REFERENCES eote_sheets ON DELETE CASCADE,
    test_id INTEGER REFERENCES tests,
    lapsed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(encounter_id,character_id)
) STRICT;

CREATE TABLE eote_treatments (
    test_id INTEGER PRIMARY KEY REFERENCES tests,
    character_id INTEGER NOT NULL,
    encounter_id INTEGER REFERENCES eote_encounters,
    injury_id INTEGER,
    place TEXT,
    closed INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE INDEX eote_patient ON eote_treatments(character_id,encounter_id);
COMMIT;
