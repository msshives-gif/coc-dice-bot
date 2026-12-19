PRAGMA foreign_keys = ON;
-- 134 (fix run FX15X, X-4): a Pulp draft's skill step is a stored choice, not read from the shape of its points
-- (cocbot/pulp/quick_skills.py applies). quick_skills: NULL until the first write of skill points or the switch to
-- quick-fire values; then 1 for the quick-fire step, 0 for the point budgets. Additive only: one nullable column.

BEGIN;

ALTER TABLE investigators ADD COLUMN quick_skills INTEGER CHECK (quick_skills IS NULL OR quick_skills IN (0, 1));

COMMIT;
