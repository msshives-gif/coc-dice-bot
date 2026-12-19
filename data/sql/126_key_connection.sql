PRAGMA foreign_keys = ON;
-- 126: sweep P, the investigator's key connection (Keeper Rulebook p. 45): which backstory box holds it (a key of
-- cocbot.characters.sheet_rest.BACKSTORY_KEYS; NULL: none marked). Additive only.

BEGIN;

ALTER TABLE investigators ADD COLUMN key_connection TEXT;

COMMIT;
