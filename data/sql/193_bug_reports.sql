BEGIN;
-- Snapshots survive deletion of a sheet. No references back into live play.
CREATE TABLE IF NOT EXISTS bug_reports (
    report_id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    reporter_id TEXT NOT NULL,
    guild_id TEXT,
    channel_id TEXT,
    campaign_id INTEGER,
    investigator_id INTEGER,
    sheet_rev INTEGER,
    roll_id INTEGER,
    text TEXT NOT NULL,
    version TEXT NOT NULL,
    ruleset TEXT NOT NULL,
    language TEXT NOT NULL,
    context_json TEXT NOT NULL CHECK(length(CAST(context_json AS BLOB)) <= 20480),
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','closed')),
    closed_by TEXT,
    closed_at TEXT,
    closing_note TEXT
);
CREATE INDEX IF NOT EXISTS reports_by_user ON bug_reports(reporter_id, created_at);
CREATE INDEX IF NOT EXISTS rolls_by_channel ON rolls(channel_id, roll_id);
CREATE INDEX IF NOT EXISTS questions_by_channel ON questions(channel_id, asked_at) WHERE status='open';
CREATE INDEX IF NOT EXISTS report_deliveries ON sheet_outbox(channel_id, created_at) WHERE delivery IN ('pending','private');
COMMIT;
