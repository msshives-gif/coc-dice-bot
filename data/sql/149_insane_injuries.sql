-- Keep request ids even after History reopens a failure. The current receipt
-- points at the precise HP line whose revert releases the declaration.
CREATE TABLE insane_injuries (
    request_id TEXT PRIMARY KEY NOT NULL,
    hp_event_id INTEGER UNIQUE REFERENCES campaign_events(event_id)
);

-- Preserve earlier request ids without guessing which HP line they wrote.
INSERT INTO insane_injuries(request_id)
SELECT applied_request_id FROM insane_failures WHERE applied_request_id IS NOT NULL;
