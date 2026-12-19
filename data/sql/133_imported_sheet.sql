PRAGMA foreign_keys = ON;
-- 133 (batch 16, lane I): an investigator made by /character import from a form-filled sheet PDF is marked as such
-- (cocbot/export/sheet_import.py). imported_sheet: NULL for every other investigator; for an imported one, JSON with
-- the sheet's kind, the notes the import made (names that matched nothing, numbers that were not numbers, marks
-- ticked), the derived values the sheet printed (compared with the bot's own on Review), the improvement ticks (set
-- at Finish: a draft holds none) and the starting Luck it printed. Additive only: one nullable column.

BEGIN;

ALTER TABLE investigators ADD COLUMN imported_sheet TEXT CHECK (imported_sheet IS NULL OR length(imported_sheet) <= 20000);

COMMIT;
