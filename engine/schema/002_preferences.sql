-- The selected game's language list is enforced by the preference writer.
BEGIN IMMEDIATE;
CREATE TABLE user_preferences (
    user_id TEXT PRIMARY KEY,
    language TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
