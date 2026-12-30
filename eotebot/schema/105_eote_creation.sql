BEGIN IMMEDIATE;

CREATE TABLE eote_creation (
    character_id INTEGER PRIMARY KEY REFERENCES eote_sheets ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    version TEXT NOT NULL,
    answers TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'steps' CHECK(stage IN ('steps','applied'))
) STRICT;

ALTER TABLE eote_talents ADD COLUMN granted INTEGER NOT NULL DEFAULT 0 CHECK(granted IN (0,1));

COMMIT;
