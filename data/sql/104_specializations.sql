PRAGMA foreign_keys = ON;
-- 104: skill specializations (docs/PULP.md "Specializations"; cocbot/specializations.py).
-- A specialization such as Language (French) is a skill_defs row the bot adds with the first save that
-- uses it (and removes with its last use), keyed <parent>__<slug>. These two columns say which family it belongs to and the name the
-- player gave it; both are NULL on every other skill, including every row that exists before this
-- migration.
--
-- Lore is an uncommon standard skill (Keeper Rulebook p. 56, pp. 68-69), not Pulp only: its ruleset flag
-- (set by 100) is cleared. A standard 7e investigator with points on a Lore specialization gets a note
-- for the Keeper at Review. Additive only.

BEGIN;

ALTER TABLE skill_defs ADD COLUMN parent_key TEXT;
ALTER TABLE skill_defs ADD COLUMN spec_label TEXT;
CREATE INDEX IF NOT EXISTS idx_skill_defs_parent ON skill_defs(parent_key);

UPDATE skill_defs SET ruleset = NULL WHERE key = 'lore';

COMMIT;
