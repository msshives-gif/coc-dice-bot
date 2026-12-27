-- atomic batch
-- Attempts point at ordinary journal tests. Only the task owns the running total.
CREATE TABLE IF NOT EXISTS im_tasks (
    task_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES characters ON DELETE CASCADE,
    campaign_id INTEGER REFERENCES campaign_records,
    channel TEXT NOT NULL,
    opener TEXT NOT NULL,
    name TEXT NOT NULL,
    subject TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    modifier INTEGER NOT NULL,
    needed INTEGER NOT NULL CHECK (needed > 0),
    total INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    maximum INTEGER CHECK (maximum > 0),
    pace TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','complete','negative','exhausted','closed','cancelled')),
    post TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS im_tasks_sheet ON im_tasks(character_id, state);

CREATE TABLE IF NOT EXISTS im_attempts (
    test_id INTEGER PRIMARY KEY REFERENCES tests,
    task_id INTEGER NOT NULL REFERENCES im_tasks ON DELETE CASCADE,
    event_id INTEGER REFERENCES events,
    contribution INTEGER,
    running INTEGER,
    goal INTEGER,
    outcome TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS im_attempts_task ON im_attempts(task_id, event_id);
