BEGIN IMMEDIATE;

ALTER TABLE eote_sheets ADD COLUMN earned INTEGER NOT NULL DEFAULT 0 CHECK(earned BETWEEN 0 AND 999999999);
ALTER TABLE eote_sheets ADD COLUMN experience INTEGER NOT NULL DEFAULT 0 CHECK(experience BETWEEN 0 AND 999999999);
ALTER TABLE eote_sheets ADD COLUMN credits INTEGER NOT NULL DEFAULT 0 CHECK(credits BETWEEN 0 AND 999999999);
ALTER TABLE eote_weapons ADD COLUMN encumbrance INTEGER NOT NULL DEFAULT 0 CHECK(encumbrance >= 0);

CREATE TABLE eote_talents (
    talent_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES eote_sheets ON DELETE CASCADE,
    name TEXT NOT NULL,
    tree TEXT NOT NULL,
    tier INTEGER NOT NULL CHECK(tier BETWEEN 1 AND 5),
    paid INTEGER NOT NULL CHECK(paid >= 0)
) STRICT;
CREATE INDEX eote_learned ON eote_talents(character_id);

CREATE TABLE eote_gear (
    gear_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES eote_sheets ON DELETE CASCADE,
    code TEXT,
    name TEXT NOT NULL,
    encumbrance INTEGER NOT NULL CHECK(encumbrance >= 0),
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    worn INTEGER NOT NULL CHECK(worn IN (0,1)),
    increase INTEGER NOT NULL CHECK(increase >= 0),
    paid INTEGER NOT NULL CHECK(paid >= 0)
) STRICT;
CREATE INDEX eote_carried ON eote_gear(character_id);

-- Independent of test versions. A purchase can coexist with an unanswered hit.
CREATE TABLE eote_spends (
    test_id INTEGER NOT NULL REFERENCES tests,
    sequence INTEGER NOT NULL,
    side TEXT NOT NULL CHECK(side IN ('good','bad')),
    code TEXT NOT NULL,
    label TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    ordinary INTEGER NOT NULL CHECK(ordinary >= 0),
    special INTEGER NOT NULL CHECK(special >= 0),
    PRIMARY KEY(test_id, sequence)
) STRICT;
COMMIT;
