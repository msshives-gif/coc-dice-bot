-- atomic batch
-- The newest entry is the current encounter. Keep earlier GM decisions for the campaign log.
CREATE TABLE IF NOT EXISTS im_superiority (
    campaign_id INTEGER NOT NULL REFERENCES campaign_records(campaign_id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    actor TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    action TEXT NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('prepare', 'fight')),
    total INTEGER NOT NULL CHECK (total >= 0),
    PRIMARY KEY (campaign_id, revision)
) STRICT;
