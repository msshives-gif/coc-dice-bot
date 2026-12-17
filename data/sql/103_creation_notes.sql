PRAGMA foreign_keys = ON;
-- 103: the notes the Review step showed when a hero's creation was finished (warnings for the Keeper,
-- not the notes about points left unspent), kept so the sheet can show them later in any language.
-- JSON written by cocbot.i18n.encode_msgs: each note's message code and parameters. NULL = no notes,
-- or finished before this migration. Additive only.

BEGIN;

ALTER TABLE investigators ADD COLUMN creation_notes TEXT;

COMMIT;
