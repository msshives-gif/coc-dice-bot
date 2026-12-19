PRAGMA foreign_keys = ON;
-- 120 (lane AG): age at creation for a standard 7e investigator (cocbot.characters.age; docs/ROLLS.md "Age at
-- creation"). One nullable column holding what the Age step did, as JSON: the band applied with the points taken
-- and the rolls made, or that the player skipped it (hand-typed numbers that already include age). NULL: nothing
-- done yet. Additive only; every investigator already in the database keeps NULL, and a finished one is never
-- asked (the step is a draft's).

BEGIN;

ALTER TABLE investigators ADD COLUMN age_band TEXT;

COMMIT;
