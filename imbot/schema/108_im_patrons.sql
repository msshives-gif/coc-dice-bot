-- atomic batch
-- A campaign record, independent of every character and character journal.
CREATE TABLE IF NOT EXISTS im_patrons (
    campaign_id INTEGER PRIMARY KEY REFERENCES campaign_records(campaign_id),
    revision INTEGER NOT NULL CHECK (revision > 0),
    phase TEXT NOT NULL CHECK (phase IN ('party', 'private', 'finished')),
    choices TEXT NOT NULL,
    gm_data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS im_patron_history (
    campaign_id INTEGER NOT NULL REFERENCES im_patrons(campaign_id),
    revision INTEGER NOT NULL,
    actor TEXT NOT NULL,
    public_line TEXT NOT NULL,
    gm_line TEXT NOT NULL,
    PRIMARY KEY (campaign_id, revision)
);
