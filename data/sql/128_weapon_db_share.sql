PRAGMA foreign_keys = ON;
-- 128: sweep D, the weapons list (data/combat_weapon_list.json; docs/ROLLS.md section 13). Additive only.
-- investigator_weapons.db_share: how much of the damage bonus the weapon adds when its formula writes none (full, half
-- or none), set when the weapon is taken from the list; NULL: decided from its name and skill family as before.

BEGIN;

ALTER TABLE investigator_weapons ADD COLUMN db_share TEXT CHECK (db_share IS NULL OR db_share IN ('full', 'half', 'none'));

COMMIT;
