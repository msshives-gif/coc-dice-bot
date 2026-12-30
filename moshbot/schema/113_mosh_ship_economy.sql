BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_ship_terms (
    character_id INTEGER PRIMARY KEY REFERENCES mosh_ships ON DELETE CASCADE,
    employer TEXT CHECK(employer IN ('company','military','owner_operator','freelancer')),
    bankruptcy INTEGER CHECK(bankruptcy BETWEEN 0 AND 99),
    debt INTEGER NOT NULL DEFAULT 0 CHECK(debt BETWEEN 0 AND 999999999999),
    resupply TEXT NOT NULL DEFAULT 'ready' CHECK(resupply IN ('ready','owed','short','empty'))
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_ship_fittings (
    item_id INTEGER PRIMARY KEY REFERENCES mosh_ship_items ON DELETE CASCADE,
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 40),
    changes TEXT NOT NULL CHECK(length(changes)<=2048 AND json_valid(changes) AND json_type(changes)='object'),
    price INTEGER NOT NULL CHECK(price BETWEEN 0 AND 999999999999),
    event_id INTEGER NOT NULL REFERENCES events,
    reading TEXT NOT NULL CHECK(length(reading)<=32)
) STRICT;
COMMIT;
