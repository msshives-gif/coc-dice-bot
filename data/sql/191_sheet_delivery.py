"""Date outbox entries and retain the privacy of History events after delivery cleanup."""


def upgrade(conn):
    conn.execute("BEGIN")
    # Existing entries have no timestamp. Give them a full retention period.
    conn.execute("ALTER TABLE sheet_outbox ADD COLUMN created_at INTEGER NOT NULL DEFAULT 0")
    conn.execute("UPDATE sheet_outbox SET created_at=strftime('%s','now')")
    conn.execute("CREATE TABLE sheet_quiet_events (event_id INTEGER PRIMARY KEY REFERENCES campaign_events)")
    conn.execute("""
        INSERT INTO sheet_quiet_events
        SELECT DISTINCT history_id FROM sheet_outbox
        WHERE delivery='quiet' AND history_id IS NOT NULL
    """)
