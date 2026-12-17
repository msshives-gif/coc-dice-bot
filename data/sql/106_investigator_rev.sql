PRAGMA foreign_keys = ON;
-- 106: one revision number per investigator (docs/PULP.md "Out-of-date screens";
-- cocbot.characters.service.touch). Every write to an investigator's own rows adds one to it, in the
-- same transaction; a screen remembers the number it was drawn from and its write is refused when the
-- number has moved on. Existing rows start at 0. Additive only. (105 is reserved by another branch.)

BEGIN;

ALTER TABLE investigators ADD COLUMN rev INTEGER NOT NULL DEFAULT 0;

COMMIT;
