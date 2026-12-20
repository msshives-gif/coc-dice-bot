BEGIN;
-- For a shortfall following a separate HP change, keep both hits in the same adjustment.
ALTER TABLE campaign_events ADD COLUMN magic_after INTEGER REFERENCES campaign_events(event_id);
ALTER TABLE campaign_events ADD COLUMN magic_damage INTEGER;
CREATE INDEX magic_followup ON campaign_events(magic_after) WHERE magic_after IS NOT NULL;

-- History can reverse every write of one fatal ruling together.
CREATE TABLE fatal_rulings (
    ruling INTEGER PRIMARY KEY REFERENCES campaign_events(event_id),
    death INTEGER NOT NULL UNIQUE REFERENCES campaign_events(event_id),
    removal INTEGER NOT NULL UNIQUE REFERENCES campaign_events(event_id),
    temporary_hp INTEGER UNIQUE REFERENCES campaign_events(event_id)
);
COMMIT;
