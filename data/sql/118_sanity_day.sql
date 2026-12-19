PRAGMA foreign_keys = ON;
-- 118 (lane S2): Sanity over a game day (cocbot/campaigns/sanity_day.py; docs/PULP.md "Sanity over a day").
-- A condition the bot sets (indefinitely, temporarily or permanently insane) carries a key; the Keeper's own
-- conditions keep NULL. Every campaign made before this migration gets its game day 1 now, so a day's total starts
-- from here. Additive only: one column, rows in campaign_events.

BEGIN;

ALTER TABLE campaign_conditions ADD COLUMN bot_key TEXT;

INSERT INTO campaign_events (campaign_id, actor_user_id, kind, new_value)
  SELECT c.campaign_id, c.created_by, 'game_day', '1' FROM campaigns c
  WHERE NOT EXISTS (SELECT 1 FROM campaign_events e WHERE e.campaign_id = c.campaign_id AND e.kind = 'game_day');

COMMIT;
