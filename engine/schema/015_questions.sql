-- atomic batch
-- Links are historical identifiers. A missing subject does not erase its question.
CREATE TABLE question_records (
    question_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    campaign_id INTEGER,
    character_id INTEGER,
    test_id INTEGER,
    object_id INTEGER,
    event_id INTEGER,
    condition_id INTEGER,
    episode_id INTEGER,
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

CREATE INDEX questions_test ON question_records(test_id,channel_id) WHERE status='open';
CREATE INDEX questions_object ON question_records(object_id) WHERE status='open';
CREATE INDEX questions_channel ON question_records(channel_id,asked_at) WHERE status='open';
