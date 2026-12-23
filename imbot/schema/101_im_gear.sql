-- atomic batch
-- Money and the small items nobody lists (p. 122, W45: the player types a figure).
ALTER TABLE im_sheets ADD COLUMN solars INTEGER NOT NULL DEFAULT 0 CHECK (solars >= 0);
ALTER TABLE im_sheets ADD COLUMN sundries INTEGER NOT NULL DEFAULT 0 CHECK (sundries >= 0);

-- A weapon on the sheet. `entry` names the list row it was taken from ('' when typed by hand); its values are
-- copied when taken, so the table can change them. Lists inside a row are comma-separated names.
CREATE TABLE im_weapons (
    weapon_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES im_sheets ON DELETE CASCADE,
    entry TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT '',
    skill TEXT NOT NULL DEFAULT '',
    specialisation TEXT NOT NULL DEFAULT '',
    damage INTEGER CHECK (damage >= 0),
    bonus TEXT NOT NULL DEFAULT '',
    range TEXT NOT NULL DEFAULT '',
    magazine INTEGER CHECK (magazine >= 0),
    loaded INTEGER CHECK (loaded >= 0),
    spares INTEGER NOT NULL DEFAULT 0 CHECK (spares >= 0),
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity >= 0),
    ammunition TEXT NOT NULL DEFAULT '',
    traits TEXT NOT NULL DEFAULT '',
    qualities TEXT NOT NULL DEFAULT '',
    modifications TEXT NOT NULL DEFAULT '',
    encumbrance INTEGER NOT NULL DEFAULT 0 CHECK (encumbrance >= 0),
    powered INTEGER NOT NULL DEFAULT 1 CHECK (powered IN (0,1)),
    rolled TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT ''
) STRICT;

-- Armour, a shield or a force field. One value for every area it covers; `rend` holds what wear has taken,
-- by hit location, as "Location 2; Location 1". A piece that adds to others, marked `outer`, is worn over them (W16).
CREATE TABLE im_armour (
    armour_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES im_sheets ON DELETE CASCADE,
    entry TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT '',
    areas TEXT NOT NULL DEFAULT '',
    armour INTEGER CHECK (armour >= 0),
    worn_encumbrance INTEGER NOT NULL DEFAULT 0 CHECK (worn_encumbrance >= 0),
    carried_encumbrance INTEGER NOT NULL DEFAULT 0 CHECK (carried_encumbrance >= 0),
    traits TEXT NOT NULL DEFAULT '',
    qualities TEXT NOT NULL DEFAULT '',
    rend TEXT NOT NULL DEFAULT '',
    protection TEXT NOT NULL DEFAULT '',
    overload INTEGER CHECK (overload >= 1),
    worn INTEGER NOT NULL DEFAULT 1 CHECK (worn IN (0,1)),
    outer INTEGER NOT NULL DEFAULT 0 CHECK (outer IN (0,1)),
    powered INTEGER NOT NULL DEFAULT 1 CHECK (powered IN (0,1)),
    note TEXT NOT NULL DEFAULT ''
) STRICT;

-- Only one force field is switched on at a time (p. 142).
CREATE UNIQUE INDEX im_one_field ON im_armour(character_id) WHERE protection <> '' AND powered = 1;

-- Everything else carried. `adds` is what the item adds to the encumbrance limit while worn (p. 143).
CREATE TABLE im_gear (
    gear_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES im_sheets ON DELETE CASCADE,
    entry TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity >= 0),
    encumbrance INTEGER NOT NULL DEFAULT 0 CHECK (encumbrance >= 0),
    adds INTEGER NOT NULL DEFAULT 0 CHECK (adds >= 0),
    worn INTEGER NOT NULL DEFAULT 0 CHECK (worn IN (0,1)),
    note TEXT NOT NULL DEFAULT ''
) STRICT;

-- A condition the load holds (p. 122): the bot adds it, and takes it away only when nothing else holds it.
ALTER TABLE im_conditions ADD COLUMN load INTEGER NOT NULL DEFAULT 0 CHECK (load IN (0,1,2));
