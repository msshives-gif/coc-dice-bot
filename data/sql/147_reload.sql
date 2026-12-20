-- Pending on the sheet until a shot fires. Keep the reminder with that attack for redraws.
BEGIN;
ALTER TABLE investigator_weapons ADD COLUMN loaded_one INTEGER NOT NULL DEFAULT 0 CHECK (loaded_one IN (0,1));
ALTER TABLE combat_picks ADD COLUMN loaded_one INTEGER NOT NULL DEFAULT 0 CHECK (loaded_one IN (0,1));
COMMIT;
