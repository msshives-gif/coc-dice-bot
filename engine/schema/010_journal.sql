-- Install after the game's identifying migration. Keep the ledger insert
-- in this transaction (the migration runner commits it).
BEGIN IMMEDIATE;

CREATE TABLE characters (
    character_id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    variant TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX characters_owner ON characters(owner);

-- Historical character numbers deliberately survive removal of a sheet.
CREATE TABLE tests (
    test_id INTEGER PRIMARY KEY AUTOINCREMENT,
    request TEXT NOT NULL,
    roller TEXT NOT NULL,
    character_id INTEGER,
    typed_name TEXT,
    subject TEXT NOT NULL,
    label TEXT NOT NULL,
    channel TEXT NOT NULL,
    rules_version INTEGER NOT NULL,
    replaces INTEGER REFERENCES tests,
    contest_id INTEGER REFERENCES contests,
    post TEXT CHECK (post IS NULL OR contest_id IS NULL),
    last_roll_or_choice_at INTEGER CHECK (typeof(last_roll_or_choice_at) IN ('integer', 'null')),
    created_at INTEGER NOT NULL,
    CHECK ((character_id IS NULL) <> (typed_name IS NULL))
);
CREATE INDEX tests_request ON tests(request);
CREATE INDEX tests_replaces ON tests(replaces);
CREATE INDEX tests_roller_latest ON tests(roller, test_id DESC);

CREATE TABLE contests (
    contest_id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL CHECK (typeof(version)='integer' AND version>0),
    state TEXT NOT NULL CHECK (state IN ('open', 'answered')),
    first_test_id INTEGER NOT NULL UNIQUE REFERENCES tests,
    second_test_id INTEGER UNIQUE REFERENCES tests,
    starter TEXT NOT NULL,
    channel TEXT NOT NULL,
    may TEXT NOT NULL,
    until INTEGER NOT NULL CHECK (typeof(until)='integer'),
    first_post TEXT,
    second_post TEXT,
    CHECK ((state='answered') = (second_test_id IS NOT NULL)),
    CHECK (first_test_id<>second_test_id),
    CHECK (second_post IS NULL OR second_test_id IS NOT NULL)
);

CREATE TABLE test_versions (
    test_id INTEGER NOT NULL REFERENCES tests,
    version INTEGER NOT NULL CHECK (typeof(version)='integer' AND version>0),
    request TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('reading', 'adjust')),
    record TEXT NOT NULL,
    source TEXT CHECK (source IN ('thrown', 'chosen', 'same')),
    rereads INTEGER,
    throws TEXT,
    chosen INTEGER,
    price TEXT NOT NULL,
    paid_by TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (test_id, version),
    CHECK ((kind='reading') = (source IS NOT NULL)),
    CHECK ((source IS 'same') = (rereads IS NOT NULL)),
    CHECK (rereads IS NULL OR (rereads>0 AND rereads<version)),
    CHECK ((source IS 'thrown') = (throws IS NOT NULL)),
    CHECK ((source IS 'chosen') = (chosen IS NOT NULL)),
    CHECK (chosen IS NULL OR typeof(chosen)='integer'),
    CHECK (throws IS NULL OR CASE WHEN json_valid(throws)
           THEN json_type(throws)='array' AND json_array_length(throws)>0 ELSE 0 END),
    FOREIGN KEY (test_id, rereads) REFERENCES test_versions(test_id, version)
);
CREATE INDEX versions_request ON test_versions(request);

CREATE TABLE events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    request TEXT NOT NULL,
    action INTEGER REFERENCES events,
    kind TEXT NOT NULL,
    character_id INTEGER,
    actor TEXT NOT NULL,
    authority TEXT NOT NULL,
    reason TEXT NOT NULL,
    lines TEXT NOT NULL,
    follows INTEGER REFERENCES events,
    reads TEXT NOT NULL,
    reverts INTEGER REFERENCES events,
    pays TEXT,
    paid_test_id INTEGER,
    paid_version INTEGER,
    created_at INTEGER NOT NULL
);
CREATE INDEX events_request ON events(request);
CREATE INDEX events_reverts ON events(reverts);
CREATE INDEX events_payment ON events(paid_test_id, paid_version);

CREATE TABLE event_causes (
    event_id INTEGER NOT NULL REFERENCES events,
    kind TEXT NOT NULL,
    record_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    PRIMARY KEY (event_id, kind, record_id, version)
);
CREATE INDEX causes_record ON event_causes(kind, record_id);

-- A confirmed action keeps the identity of the confirmation it answered, so
-- a second Confirm of the same prompt finds this receipt.
CREATE TABLE receipts (
    request TEXT PRIMARY KEY NOT NULL,
    outcome TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    confirmation TEXT
);
CREATE UNIQUE INDEX receipts_confirmation ON receipts(confirmation) WHERE confirmation IS NOT NULL;
