PRAGMA foreign_keys = ON;
-- 101: what the bot rolled for an investigator's characteristics, kept so the rolls can be
-- rearranged between characteristics afterwards (docs/PULP.md, "Rearranging rolled
-- characteristics"). JSON: {"ruleset": ..., "core": ... or null, "rolls": {"STR": 45, ...}},
-- the value rolled for each characteristic, where it was rolled. NULL = nothing recorded
-- (typed-in characteristics, or investigators from before this migration). Additive only.

BEGIN;

ALTER TABLE investigators ADD COLUMN char_rolls TEXT;

COMMIT;
