-- atomic batch
CREATE TABLE active_characters (
    user_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    character_id INTEGER NOT NULL REFERENCES characters(character_id) ON DELETE CASCADE,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (user_id, scope)
);

CREATE TRIGGER active_owner_insert BEFORE INSERT ON active_characters
WHEN EXISTS (SELECT 1 FROM characters WHERE character_id=NEW.character_id AND owner<>NEW.user_id)
BEGIN
    SELECT RAISE(ABORT, 'active character must belong to the user');
END;

CREATE TRIGGER active_owner_update BEFORE UPDATE ON active_characters
WHEN EXISTS (SELECT 1 FROM characters WHERE character_id=NEW.character_id AND owner<>NEW.user_id)
BEGIN
    SELECT RAISE(ABORT, 'active character must belong to the user');
END;
