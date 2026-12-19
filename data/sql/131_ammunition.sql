PRAGMA foreign_keys = ON;
-- 131: batch 15, lane A: ammunition (docs/ROLLS.md "Ammunition"). Additive only.
-- investigator_weapons.ammo_capacity: the magazine's size (rounds a full gun holds), filled when a weapon is taken from
-- the weapons list or given in the weapon form, and by the Reload button's form; NULL: not given yet. A weapon whose
-- magazine holds 1 keeps no count. combat_picks.ammo_before / ammo_after: the round a single attack took off the sheet
-- weapon at its roll (NULL: none taken: not a sheet gun, no plain count, or a magazine of 1).

BEGIN;

ALTER TABLE investigator_weapons ADD COLUMN ammo_capacity INTEGER CHECK (ammo_capacity IS NULL OR ammo_capacity BETWEEN 1 AND 999);
ALTER TABLE combat_picks ADD COLUMN ammo_before INTEGER;
ALTER TABLE combat_picks ADD COLUMN ammo_after INTEGER;

COMMIT;
