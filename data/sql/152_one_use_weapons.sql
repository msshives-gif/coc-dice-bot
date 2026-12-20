BEGIN;
-- Earlier list additions stored the printed marker or, for Shuriken,
-- no count at all. Leave any count or capacity the player supplied alone.
UPDATE investigator_weapons SET ammo='1', ammo_capacity=1
WHERE ammo_capacity IS NULL AND (
    lower(trim(ammo)) IN ('one use', 'one-use', 'single use', 'single-use', '1 use', '一次', '一次性')
    OR (skill_key='throw' AND lower(trim(name)) IN ('shuriken', '手里剑')
        AND COALESCE(ammo,'')='' AND attacks='2' AND malfunction=100)
);
COMMIT;
