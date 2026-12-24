-- atomic batch
-- A combatant card (W13): an opponent the GM makes without a full sheet. It is a `characters` row of the variant
-- 'combatant' with its im_sheets row, so it takes Wounds, Critical Wounds and conditions as a sheet does; these
-- numbers are typed instead of worked out. `armour` is one value for every hit location, or by location as
-- "Location 2; Location 4". `allowance` is the Critical Wounds it may take before it is defeated, NULL for its
-- role's (p. 317, W26, W27). `melee` and `dodge` are the targets it answers an attack with; `channel` is where it
-- was made, so an attack there offers it as a target.
CREATE TABLE im_combatants (
    character_id INTEGER PRIMARY KEY REFERENCES im_sheets ON DELETE CASCADE,
    maximum INTEGER NOT NULL CHECK (maximum >= 1),
    armour TEXT NOT NULL DEFAULT '0',
    toughness INTEGER NOT NULL DEFAULT 0 CHECK (toughness >= 0),
    role TEXT NOT NULL,
    allowance INTEGER CHECK (allowance >= 0),
    melee INTEGER CHECK (melee BETWEEN 1 AND 1000),
    dodge INTEGER CHECK (dodge BETWEEN 1 AND 1000),
    weapon TEXT NOT NULL DEFAULT '',
    damage INTEGER CHECK (damage >= 0),
    channel TEXT NOT NULL DEFAULT ''
) STRICT;

-- A force field that collapsed under its Overload (p. 142, W18) stays off until it is repaired: switching it on again
-- first asks whether it was.
ALTER TABLE im_armour ADD COLUMN collapsed INTEGER NOT NULL DEFAULT 0 CHECK (collapsed IN (0, 1));
