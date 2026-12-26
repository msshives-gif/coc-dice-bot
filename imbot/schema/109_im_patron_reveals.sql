-- atomic batch
-- Each finished revision records exactly the snapshot available to its readers.
-- Private row positions are never needed to draw the public snapshot.
CREATE TABLE IF NOT EXISTS im_patron_reveals (
    campaign_id INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    party TEXT NOT NULL,
    positions TEXT NOT NULL,
    PRIMARY KEY (campaign_id, revision),
    FOREIGN KEY (campaign_id, revision) REFERENCES im_patron_history(campaign_id, revision)
);
