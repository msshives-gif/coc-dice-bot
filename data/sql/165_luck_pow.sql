BEGIN;
-- A failed improvement and a reverted gain still consume the Luck roll.
CREATE TABLE luck_pow_checks (
    roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id),
    request_id TEXT NOT NULL UNIQUE,
    actor_user_id TEXT NOT NULL,
    pow_before INTEGER NOT NULL,
    percentile INTEGER NOT NULL CHECK (percentile BETWEEN 1 AND 100),
    gain_die INTEGER CHECK (gain_die BETWEEN 1 AND 10),
    pow_after INTEGER NOT NULL
);
COMMIT;
