-- A declaration, its replacements and its push share one consequence.
-- incoming is the damage named on a /pulp wound preview, before the CON roll.
CREATE TABLE insane_failures (
    roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id) ON DELETE CASCADE,
    result_json TEXT NOT NULL,
    incoming INTEGER,
    applied_roll_id INTEGER REFERENCES rolls(roll_id),
    applied_request_id TEXT UNIQUE
);
