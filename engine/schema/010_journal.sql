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
    created_at INTEGER NOT NULL,
    CHECK ((character_id IS NULL) <> (typed_name IS NULL))
);
CREATE INDEX tests_request ON tests(request);

CREATE TABLE test_versions (
    test_id INTEGER NOT NULL REFERENCES tests,
    version INTEGER NOT NULL,
    request TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('reading', 'adjust')),
    record TEXT NOT NULL,
    price TEXT NOT NULL,
    paid_by TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (test_id, version)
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
