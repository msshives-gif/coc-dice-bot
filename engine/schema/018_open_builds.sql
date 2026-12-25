-- atomic batch
CREATE TABLE open_builds (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    run TEXT NOT NULL UNIQUE,
    guild TEXT NOT NULL,
    channel TEXT NOT NULL,
    message TEXT,
    screen INTEGER NOT NULL DEFAULT 0,
    presser TEXT NOT NULL
);
CREATE TABLE build_presses (
    request TEXT PRIMARY KEY,
    run TEXT NOT NULL REFERENCES open_builds(run) ON DELETE CASCADE,
    character_id INTEGER NOT NULL,
    presser TEXT NOT NULL
);
