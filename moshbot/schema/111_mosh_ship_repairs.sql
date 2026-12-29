BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_ship_repairs (
    character_id INTEGER NOT NULL REFERENCES mosh_ships ON DELETE CASCADE,
    entry INTEGER NOT NULL CHECK(entry BETWEEN 1 AND 999999999),
    kind TEXT NOT NULL CHECK(kind IN ('minor','major')),
    source TEXT NOT NULL CHECK(source IN ('start','maintenance','after_battle','manual')),
    face INTEGER CHECK(face BETWEEN 0 AND 99),
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 48),
    effect TEXT NOT NULL CHECK(length(effect)<=120),
    effects TEXT NOT NULL CHECK(length(effects)<=4096 AND json_valid(effects)
        AND json_type(effects)='array' AND json_array_length(effects)<=4),
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','fixed','struck')),
    event_id INTEGER NOT NULL REFERENCES events,
    worsened_by INTEGER REFERENCES events CHECK(worsened_by IS NULL OR kind='major'),
    closed_by INTEGER REFERENCES events CHECK((status='open')=(closed_by IS NULL)),
    cost TEXT NOT NULL DEFAULT '' CHECK(length(cost)<=512),
    repeat_of INTEGER CHECK(repeat_of BETWEEN 1 AND entry-1),
    PRIMARY KEY(character_id,entry),
    FOREIGN KEY(character_id,repeat_of) REFERENCES mosh_ship_repairs(character_id,entry)
) STRICT;

COMMIT;
