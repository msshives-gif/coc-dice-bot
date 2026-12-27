BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_drafts (
    character_id INTEGER PRIMARY KEY REFERENCES mosh_sheets ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    version TEXT NOT NULL,
    answers TEXT NOT NULL,
    manual INTEGER NOT NULL DEFAULT 0 CHECK(manual IN (0,1))
) STRICT;

-- Keep the previous release's positional sheet insert valid during rollback.
CREATE TABLE IF NOT EXISTS mosh_origins (
    character_id INTEGER PRIMARY KEY REFERENCES mosh_sheets ON DELETE CASCADE,
    method TEXT NOT NULL CHECK(method IN ('typed','guided')),
    class_changed INTEGER NOT NULL DEFAULT 0 CHECK(class_changed IN (0,1))
) STRICT;

INSERT OR IGNORE INTO mosh_origins(character_id,method)
    SELECT character_id,'typed' FROM mosh_sheets;

-- Also catch a Details edit made by a previous release during rollback.
CREATE TRIGGER IF NOT EXISTS mosh_class_changed AFTER UPDATE OF career ON mosh_sheets
WHEN OLD.finished = 1 AND OLD.career IS NOT NULL AND OLD.career IS NOT NEW.career
BEGIN
    INSERT INTO mosh_origins VALUES(NEW.character_id,'typed',1)
        ON CONFLICT(character_id) DO UPDATE SET class_changed=1;
END;
