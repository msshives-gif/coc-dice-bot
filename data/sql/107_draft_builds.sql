-- atomic batch
-- This guard also runs when an older bot finishes or archives the draft.
CREATE TRIGGER close_draft_build AFTER UPDATE OF status ON coc_sheets
WHEN NEW.status <> 'draft'
BEGIN
    DELETE FROM open_builds WHERE character_id=NEW.investigator_id;
END;
