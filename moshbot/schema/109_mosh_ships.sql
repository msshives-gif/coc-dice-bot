BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_ships (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    campaign_id INTEGER NOT NULL REFERENCES campaign_records,
    model TEXT NOT NULL,
    make TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('list','custom')),
    jump INTEGER NOT NULL CHECK(jump BETWEEN 0 AND 9),
    class INTEGER NOT NULL CHECK(class BETWEEN 0 AND 9),
    thrusters INTEGER NOT NULL CHECK(thrusters BETWEEN 0 AND 99),
    battle INTEGER NOT NULL CHECK(battle BETWEEN 0 AND 99),
    battle_base INTEGER NOT NULL CHECK(battle_base BETWEEN 0 AND battle),
    systems INTEGER NOT NULL CHECK(systems BETWEEN 0 AND 99),
    hull INTEGER NOT NULL CHECK(hull BETWEEN 0 AND max_hull),
    max_hull INTEGER NOT NULL CHECK(max_hull BETWEEN 0 AND 9),
    mdmg INTEGER NOT NULL DEFAULT 0 CHECK(mdmg>=0),
    output TEXT NOT NULL,
    needs_weapon INTEGER NOT NULL CHECK(needs_weapon IN (0,1)),
    fuel INTEGER NOT NULL CHECK(fuel BETWEEN 0 AND max_fuel),
    max_fuel INTEGER NOT NULL CHECK(max_fuel BETWEEN 0 AND 9999),
    cores INTEGER NOT NULL CHECK(cores BETWEEN 0 AND 9999),
    crew_capacity INTEGER NOT NULL CHECK(crew_capacity BETWEEN 0 AND 99999),
    cryopods INTEGER NOT NULL CHECK(cryopods BETWEEN 0 AND 9999),
    escape_pods INTEGER NOT NULL CHECK(escape_pods BETWEEN 0 AND 9999),
    hardpoints INTEGER NOT NULL CHECK(hardpoints BETWEEN 0 AND 99),
    upgrade_slots INTEGER NOT NULL CHECK(upgrade_slots BETWEEN 0 AND 99),
    others INTEGER NOT NULL DEFAULT 0 CHECK(others BETWEEN 0 AND 99999),
    transponder INTEGER NOT NULL DEFAULT 1 CHECK(transponder IN (0,1)),
    captain TEXT NOT NULL DEFAULT '',
    cargo TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','retired')),
    retired_reason TEXT NOT NULL DEFAULT ''
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_ship_items (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES mosh_ships ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('weapon','upgrade')),
    name TEXT NOT NULL,
    bonus INTEGER NOT NULL CHECK(bonus BETWEEN 0 AND 99 AND (kind='weapon' OR bonus=0))
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_ship_crew (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    ship_id INTEGER NOT NULL REFERENCES mosh_ships ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES events
) STRICT;
CREATE INDEX IF NOT EXISTS mosh_aboard ON mosh_ship_crew(ship_id);
COMMIT;
