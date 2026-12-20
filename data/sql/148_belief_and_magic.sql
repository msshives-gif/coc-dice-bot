-- Keep the creation answer intact. A finished investigator's belief can change in play.
BEGIN;
ALTER TABLE investigators ADD COLUMN believer INTEGER NOT NULL DEFAULT 1 CHECK (believer IN (0,1));
UPDATE investigators SET believer=0
 WHERE (ruleset='pulp' AND archetype_key='scholar')
    OR (experience_package='mythos' AND CASE WHEN json_valid(experience_json)
        THEN json_extract(experience_json, '$.mythos.believer')=0 ELSE 0 END);

-- The second SAN line of one shock points to its first. Zero means voluntary belief.
ALTER TABLE campaign_events ADD COLUMN belief_source INTEGER;
CREATE INDEX belief_loss ON campaign_events(belief_source) WHERE belief_source IS NOT NULL;
-- A magic payment's wound line also owns the MP spent (to zero), including on Revert.
ALTER TABLE campaign_events ADD COLUMN mp_before INTEGER;
COMMIT;
