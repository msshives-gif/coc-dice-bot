BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_enemy_ships (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    campaign_id INTEGER NOT NULL REFERENCES campaign_records,
    model TEXT NOT NULL CHECK(length(model)<=32),
    class INTEGER NOT NULL CHECK(class BETWEEN 0 AND 9),
    thrusters INTEGER NOT NULL CHECK(thrusters BETWEEN 0 AND 99),
    battle INTEGER NOT NULL CHECK(battle BETWEEN 0 AND 99),
    systems INTEGER NOT NULL CHECK(systems BETWEEN 0 AND 99),
    hull INTEGER NOT NULL CHECK(hull BETWEEN 0 AND max_hull),
    max_hull INTEGER NOT NULL CHECK(max_hull BETWEEN 0 AND 9),
    mdmg INTEGER NOT NULL DEFAULT 0 CHECK(mdmg BETWEEN 0 AND 999999999),
    output TEXT NOT NULL CHECK(length(output) BETWEEN 1 AND 6),
    armed INTEGER NOT NULL CHECK(armed IN (0,1)),
    needs_weapon INTEGER NOT NULL DEFAULT 0 CHECK(needs_weapon IN (0,1)),
    fuel INTEGER NOT NULL CHECK(fuel BETWEEN 0 AND max_fuel),
    max_fuel INTEGER NOT NULL CHECK(max_fuel BETWEEN 0 AND 9999),
    notes TEXT NOT NULL CHECK(length(notes)<=300),
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','gone')),
    reason TEXT NOT NULL DEFAULT '' CHECK(reason IN ('','destroyed','fled','surrendered','other'))
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_engagements (
    open_event INTEGER PRIMARY KEY REFERENCES events,
    campaign_id INTEGER NOT NULL REFERENCES campaign_records,
    ship_id INTEGER NOT NULL REFERENCES mosh_ships ON DELETE CASCADE,
    enemy_id INTEGER NOT NULL REFERENCES mosh_enemy_ships ON DELETE CASCADE,
    band TEXT NOT NULL CHECK(length(band) BETWEEN 1 AND 24 AND band NOT GLOB '*[^a-z]*'),
    range_event INTEGER REFERENCES events,
    end_event INTEGER REFERENCES events
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS mosh_engaged_ship ON mosh_engagements(ship_id) WHERE end_event IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS mosh_engaged_enemy ON mosh_engagements(enemy_id) WHERE end_event IS NULL;

CREATE TABLE IF NOT EXISTS mosh_ship_movements (
    seal_event INTEGER PRIMARY KEY REFERENCES events,
    open_event INTEGER NOT NULL REFERENCES mosh_engagements ON DELETE CASCADE,
    enemy_course TEXT NOT NULL CHECK(enemy_course IN ('evade','pursue','maintain')),
    enemy_burn INTEGER NOT NULL CHECK(enemy_burn BETWEEN 0 AND 9999),
    course TEXT CHECK(course IN ('evade','pursue','maintain')),
    burn INTEGER CHECK(burn BETWEEN 0 AND 9999),
    reveal_event INTEGER REFERENCES events,
    controls_event INTEGER REFERENCES events,
    advantage TEXT CHECK(advantage IN ('crew','enemy','tie','choose')),
    inclusive TEXT CHECK(inclusive IN ('crew','enemy','tie')),
    crew_test INTEGER REFERENCES tests,
    enemy_test INTEGER REFERENCES tests,
    outcome_event INTEGER REFERENCES events,
    status TEXT NOT NULL CHECK(status IN ('sealed','revealed','settled','void')),
    CHECK((course IS NULL)=(burn IS NULL) AND (burn IS NULL)=(reveal_event IS NULL)),
    CHECK(status='void' OR (status='sealed')=(reveal_event IS NULL))
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS mosh_moving ON mosh_ship_movements(open_event)
    WHERE status IN ('sealed','revealed');

CREATE TABLE IF NOT EXISTS mosh_ship_hits (
    test_id INTEGER PRIMARY KEY REFERENCES tests ON DELETE CASCADE,
    open_event INTEGER NOT NULL REFERENCES mosh_engagements ON DELETE CASCADE,
    character_id INTEGER NOT NULL REFERENCES characters ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('dealt','own')),
    amount INTEGER NOT NULL CHECK(amount BETWEEN 0 AND 999999999),
    automatic INTEGER NOT NULL CHECK(automatic BETWEEN 0 AND 999),
    applied_event INTEGER REFERENCES events,
    reading TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','applied','void')),
    CHECK((status='pending')=(applied_event IS NULL))
) STRICT;
CREATE INDEX IF NOT EXISTS mosh_awaiting_hit ON mosh_ship_hits(open_event,character_id,status);
COMMIT;
