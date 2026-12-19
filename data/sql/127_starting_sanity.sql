PRAGMA foreign_keys = ON;
-- 127 (sweep K): starting Sanity, kept beside current Sanity as starting Luck is (migration 119). Set at Finish
-- (cocbot.characters.service InvestigatorService._finalize) from POW less what an experience package took; the sheet
-- PDF prints it, so a later change to POW no longer moves it. An investigator finished before this migration gets
-- what the PDF printed until now (POW less the package's Sanity). Additive only: one nullable column; drafts keep
-- NULL (theirs follows POW while it is being made).

BEGIN;

ALTER TABLE investigators ADD COLUMN san_starting INTEGER CHECK (san_starting IS NULL OR san_starting BETWEEN 0 AND 999);

UPDATE investigators SET san_starting = MAX(0, char_pow - COALESCE(experience_san, 0))
WHERE char_pow IS NOT NULL AND (status = 'ready' OR (status = 'archived' AND status_before_archive = 'ready'));

COMMIT;
