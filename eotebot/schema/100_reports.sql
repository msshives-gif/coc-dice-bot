BEGIN IMMEDIATE;

CREATE TABLE bug_reports (
    report_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    reporter_id TEXT NOT NULL,
    guild_id TEXT,
    channel_id TEXT,
    campaign_id INTEGER,
    character_id INTEGER,
    sheet_rev INTEGER,
    roll_id INTEGER,
    text TEXT NOT NULL,
    version TEXT NOT NULL,
    variant TEXT NOT NULL,
    language TEXT NOT NULL,
    context_json TEXT NOT NULL CHECK(length(CAST(context_json AS BLOB)) <= 20480),
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','closed')),
    closed_by TEXT,
    closed_at TEXT,
    closing_note TEXT
);

CREATE INDEX reports_by_user ON bug_reports(reporter_id, created_at);

CREATE TABLE bug_report_shares (
    report_id INTEGER PRIMARY KEY REFERENCES bug_reports(report_id) ON DELETE CASCADE,
    body TEXT NOT NULL CHECK(length(CAST(body AS BLOB)) <= 12288)
);
