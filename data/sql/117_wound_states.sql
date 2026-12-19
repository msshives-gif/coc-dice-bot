PRAGMA foreign_keys = ON;
-- 117 (lane S1): conditions the bot sets on a Pulp hero after a wound (cocbot.pulp.states; docs/PULP.md "States the
-- bot holds"). state_key names the bot's own state (dying, dead, unconscious_zero, unconscious_con); NULL is a
-- Keeper's free-text condition, as every row before this migration is. state_source is the campaign_events row of the
-- hit that caused it, so reverting that hit takes the state away. Additive only.

BEGIN;

ALTER TABLE campaign_conditions ADD COLUMN state_key TEXT;
ALTER TABLE campaign_conditions ADD COLUMN state_source INTEGER;

COMMIT;
