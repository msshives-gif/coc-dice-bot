BEGIN;
-- Reversing a Keeper award must also restore its choice and any starting skill and SAN changes.
CREATE TABLE keeper_talent_changes (
    event_id INTEGER PRIMARY KEY REFERENCES campaign_events(event_id) ON DELETE CASCADE,
    talent_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    note TEXT,
    effects TEXT NOT NULL
);
COMMIT;
