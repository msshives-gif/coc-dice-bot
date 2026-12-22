-- The migration runner commits the row and ledger entry together.
BEGIN IMMEDIATE;
CREATE TABLE control_generation (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    lineage TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK (typeof(generation) = 'integer' AND generation BETWEEN 0 AND 1295),
    started_at TEXT NOT NULL
);
INSERT INTO control_generation VALUES (1, lower(hex(randomblob(16))), 0, strftime('%Y-%m-%dT%H:%M:%fZ','now'));
