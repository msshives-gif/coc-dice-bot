-- atomic batch
-- Only membership in this table changes. A draft remains a draft.
CREATE TABLE archived_characters (
    character_id INTEGER PRIMARY KEY REFERENCES characters ON DELETE CASCADE,
    archived_at INTEGER NOT NULL,
    archived_by TEXT NOT NULL
) STRICT;

CREATE TRIGGER archive_unseated BEFORE INSERT ON archived_characters
WHEN EXISTS (SELECT 1 FROM campaign_cast JOIN campaign_records USING(campaign_id)
             WHERE character_id=NEW.character_id AND campaign_cast.status='active'
             AND campaign_records.status='active')
BEGIN
    SELECT RAISE(ABORT, 'leave the campaign before archiving');
END;

CREATE TRIGGER archive_immutable BEFORE UPDATE ON archived_characters
BEGIN
    SELECT RAISE(ABORT, 'restore before archiving again');
END;

CREATE TRIGGER archive_clear AFTER INSERT ON archived_characters
BEGIN
    DELETE FROM active_characters WHERE character_id=NEW.character_id;
END;

CREATE TRIGGER archive_active_characters_insert BEFORE INSERT ON active_characters
WHEN EXISTS (SELECT 1 FROM archived_characters WHERE character_id=NEW.character_id)
BEGIN
    SELECT RAISE(ABORT, 'restore the character first');
END;

CREATE TRIGGER archive_active_characters_update BEFORE UPDATE ON active_characters
WHEN EXISTS (SELECT 1 FROM archived_characters WHERE character_id=NEW.character_id)
BEGIN
    SELECT RAISE(ABORT, 'restore the character first');
END;

CREATE TRIGGER archive_campaign_cast_insert BEFORE INSERT ON campaign_cast
WHEN NEW.status='active' AND EXISTS (SELECT 1 FROM archived_characters WHERE character_id=NEW.character_id)
BEGIN
    SELECT RAISE(ABORT, 'restore the character first');
END;

CREATE TRIGGER archive_campaign_cast_update BEFORE UPDATE ON campaign_cast
WHEN NEW.status='active' AND EXISTS (SELECT 1 FROM archived_characters WHERE character_id=NEW.character_id)
BEGIN
    SELECT RAISE(ABORT, 'restore the character first');
END;

CREATE VIEW live_characters AS
SELECT * FROM characters WHERE character_id NOT IN (SELECT character_id FROM archived_characters);

CREATE UNIQUE INDEX one_sheet_offer ON question_records(character_id)
WHERE status='open' AND kind='sheet.give';

CREATE TRIGGER offer_deleted BEFORE DELETE ON characters
BEGIN
    UPDATE question_records SET status='stale', answer='deleted', ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
    WHERE kind='sheet.give' AND character_id=OLD.character_id AND status='open';
END;
