-- atomic batch
CREATE TABLE IF NOT EXISTS waiting_hidden (
    hidden_id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL,
    viewer TEXT NOT NULL,
    entry TEXT NOT NULL,
    digest TEXT NOT NULL,
    hidden_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE(campaign_id, viewer, entry)
) STRICT;
