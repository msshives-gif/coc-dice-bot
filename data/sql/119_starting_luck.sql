PRAGMA foreign_keys = ON;
-- 119 (lane P2): starting Luck, kept beside current Luck (investigators.luck), which spending, recovery and
-- adjustment change. Set at Finish (cocbot.characters.service InvestigatorService._finalize) and changed after that
-- only by the owner's correction (cocbot.characters.sheet_rest SheetRestService.set_look); the sheet PDF prints it.
-- An investigator finished before this migration gets its current Luck: the best record there is (docs/PULP.md
-- section 7). Additive only: one nullable column; drafts keep NULL. The column takes the bounds of investigators.luck
-- (0 to 999: an imported investigator can hold more than 99); the owner's correction form keeps 0 to 99.

BEGIN;

ALTER TABLE investigators ADD COLUMN luck_starting INTEGER CHECK (luck_starting IS NULL OR luck_starting BETWEEN 0 AND 999);

UPDATE investigators SET luck_starting = luck
WHERE luck IS NOT NULL AND (status = 'ready' OR (status = 'archived' AND status_before_archive = 'ready'));

COMMIT;
