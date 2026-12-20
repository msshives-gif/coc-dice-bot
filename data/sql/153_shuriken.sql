BEGIN;
-- Only the old full one-use default, in either sheet language.
UPDATE investigator_weapons SET ammo='2', ammo_capacity=2
WHERE skill_key='throw' AND lower(trim(name)) IN ('shuriken', '手里剑')
  AND ammo='1' AND ammo_capacity=1;
COMMIT;
