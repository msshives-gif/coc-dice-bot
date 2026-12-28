-- atomic batch
CREATE TABLE campaign_counts (
    campaign_id INTEGER NOT NULL REFERENCES campaign_records ON DELETE CASCADE,
    revision INTEGER NOT NULL CHECK(revision > 0),
    actor TEXT NOT NULL,
    request TEXT,
    created_at INTEGER NOT NULL,
    operation TEXT NOT NULL,
    reason TEXT NOT NULL,
    previous TEXT NOT NULL CHECK(json_valid(previous)),
    balances TEXT NOT NULL CHECK(json_valid(balances)),
    holds TEXT NOT NULL CHECK(json_valid(holds)),
    PRIMARY KEY (campaign_id, revision)
) STRICT;
