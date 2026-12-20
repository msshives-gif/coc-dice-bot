-- The request survives removal and re-award of the talent.
CREATE TABLE IF NOT EXISTS understanding_uses (
    use_id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL UNIQUE,
    investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
    actor_user_id TEXT NOT NULL
);

