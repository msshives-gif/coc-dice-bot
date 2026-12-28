BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_contractors (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    campaign_id INTEGER NOT NULL REFERENCES campaign_records,
    hirer INTEGER REFERENCES mosh_sheets ON DELETE SET NULL,
    occupation TEXT NOT NULL,
    face INTEGER CHECK(face BETWEEN 0 AND 99),
    salary INTEGER NOT NULL CHECK(salary>=0),
    combat INTEGER NOT NULL CHECK(combat BETWEEN 0 AND 99),
    instinct INTEGER NOT NULL CHECK(instinct BETWEEN 0 AND 99),
    loyalty INTEGER NOT NULL CHECK(loyalty BETWEEN 0 AND 99),
    wounds INTEGER NOT NULL DEFAULT 0 CHECK(wounds BETWEEN 0 AND max_wounds),
    max_wounds INTEGER NOT NULL CHECK(max_wounds>0),
    armour TEXT NOT NULL DEFAULT '',
    ap INTEGER NOT NULL DEFAULT 0 CHECK(ap>=0),
    dr INTEGER NOT NULL DEFAULT 0 CHECK(dr>=0),
    controller TEXT,
    beneficiary TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    owed INTEGER NOT NULL DEFAULT 0 CHECK(owed IN (0,1)),
    status TEXT NOT NULL DEFAULT 'serving' CHECK(status IN ('serving','dismissed'))
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_contractor_attacks (
    attack_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES mosh_contractors ON DELETE CASCADE,
    name TEXT NOT NULL,
    damage TEXT NOT NULL,
    special TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_motivations (
    character_id INTEGER PRIMARY KEY REFERENCES mosh_contractors ON DELETE CASCADE,
    face INTEGER CHECK(face BETWEEN 0 AND 99),
    note TEXT NOT NULL,
    shown INTEGER NOT NULL CHECK(shown IN (0,1))
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_wages (
    event_id INTEGER PRIMARY KEY REFERENCES events,
    character_id INTEGER NOT NULL REFERENCES mosh_contractors ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('salary','hazard')),
    stage TEXT NOT NULL CHECK(stage IN ('quote','paid','unpaid','covered')),
    months INTEGER NOT NULL CHECK(months>0),
    amount INTEGER NOT NULL CHECK(amount>=0),
    due INTEGER NOT NULL CHECK(due>=0),
    reading TEXT CHECK(reading IN ('rolled','agreed')),
    closed_by INTEGER REFERENCES events
) STRICT;

CREATE UNIQUE INDEX IF NOT EXISTS mosh_open_wage ON mosh_wages(character_id) WHERE stage='quote' AND closed_by IS NULL;

COMMIT;
