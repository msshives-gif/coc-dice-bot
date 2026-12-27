BEGIN IMMEDIATE;

-- Treatment can remove part of the increase without settling a loan.
CREATE TABLE IF NOT EXISTS mosh_debt_relief (
    character_id INTEGER PRIMARY KEY REFERENCES mosh_sheets ON DELETE CASCADE,
    absorbed INTEGER NOT NULL CHECK (absorbed >= 0)
) STRICT;

COMMIT;
