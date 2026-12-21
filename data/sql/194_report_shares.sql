BEGIN;
-- Freeze the reporter's view. Older reports lack the evidence to construct one.
CREATE TABLE IF NOT EXISTS bug_report_shares (
    report_id INTEGER PRIMARY KEY REFERENCES bug_reports(report_id) ON DELETE CASCADE,
    body TEXT NOT NULL CHECK(length(CAST(body AS BLOB)) <= 12288)
);
CREATE INDEX IF NOT EXISTS report_sheet_changes ON sheet_outbox(channel_id, id)
    WHERE delivery IN ('public','claimed');
CREATE INDEX IF NOT EXISTS report_roll_events ON campaign_events(kind, ref_id, campaign_id);
COMMIT;
