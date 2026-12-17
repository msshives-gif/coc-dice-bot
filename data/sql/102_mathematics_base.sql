PRAGMA foreign_keys = ON;
-- 102: Mathematics starts at 10, not 1. The Keeper Rulebook's skill list (p. 56) and the Science
-- entry (p. 75) give it 10 where the other Science specializations have 1; 003 seeded 1 for all of
-- them. Pulp heroes use the same skill (docs/PULP.md 1.16).
--
-- Values the creation steps wrote are base plus points, worked out with the old base, so they rise
-- by the same 9. Hand-entered values (source 'manual') are the player's own numbers and stay.

BEGIN;

UPDATE skill_defs SET base = 10 WHERE key = 'mathematics';

UPDATE investigator_skills SET value = value + 9
 WHERE skill_key = 'mathematics' AND specialization = '' AND source = 'allocation';

COMMIT;
