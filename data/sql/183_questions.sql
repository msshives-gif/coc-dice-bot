BEGIN;
CREATE TABLE questions (
    question_id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    campaign_id INTEGER,
    investigator_id INTEGER,
    roll_id INTEGER,
    damage_id INTEGER,
    event_id INTEGER,
    condition_id INTEGER,
    bout_id INTEGER,
    channel_id TEXT,
    message_id TEXT,
    audience TEXT NOT NULL,
    user_id TEXT,
    snapshot TEXT NOT NULL,
    asked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','answered','stale','withdrawn')),
    answer TEXT,
    answered_by TEXT,
    ended_at TEXT
);
CREATE INDEX questions_roll ON questions(roll_id,channel_id) WHERE status='open';
CREATE INDEX questions_damage ON questions(damage_id) WHERE status='open';
COMMIT;
