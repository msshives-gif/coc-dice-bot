BEGIN;
-- Both answers to a hit share a claim, including a hit reduced to zero.
CREATE TABLE hit_choices (
    offer_id TEXT PRIMARY KEY NOT NULL,
    request_id TEXT UNIQUE NOT NULL
);

-- A reverted Battered line can be applied again from History. Keep the
-- original bout's condition and fallback HP even if the sheet changed.
CREATE TABLE battered_applications (
    hp_event_id INTEGER PRIMARY KEY REFERENCES campaign_events(event_id) ON DELETE CASCADE,
    previous_event INTEGER UNIQUE REFERENCES campaign_events(event_id),
    condition_id INTEGER,
    fallback_hp INTEGER
);
COMMIT;
