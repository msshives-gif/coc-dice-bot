PRAGMA foreign_keys = ON;
-- 107: the campaign an investigator is made for (docs/PULP.md "Making a character for a campaign"). Chosen at
-- /character create and changed on a draft's Campaign screen; character creation reads that campaign's rules
-- (its cap on starting skills, its number of Pulp talents) when it checks, never a copy of them. NULL: made for
-- no campaign. The campaign row going away leaves NULL. Additive only.

BEGIN;

ALTER TABLE investigators ADD COLUMN creation_campaign_id INTEGER REFERENCES campaigns(campaign_id) ON DELETE SET NULL;

COMMIT;
