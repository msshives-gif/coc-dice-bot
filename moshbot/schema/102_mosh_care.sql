-- atomic batch
-- Each step belongs to the original audience, even when the offer has no test.
CREATE TABLE IF NOT EXISTS mosh_care (
    event_id INTEGER PRIMARY KEY REFERENCES events,
    test_id INTEGER UNIQUE REFERENCES tests,
    campaign_id INTEGER REFERENCES campaign_records,
    channel TEXT NOT NULL,
    source_id INTEGER NOT NULL REFERENCES mosh_sheets ON DELETE CASCADE,
    character_id INTEGER NOT NULL REFERENCES mosh_sheets ON DELETE CASCADE,
    snapshot TEXT NOT NULL,
    stage TEXT NOT NULL,
    last_event INTEGER NOT NULL UNIQUE REFERENCES events
) STRICT;
CREATE INDEX IF NOT EXISTS mosh_patients ON mosh_care(character_id,stage);
