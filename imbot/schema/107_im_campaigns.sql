-- atomic batch
-- An older application can still write after rollback. Do not let its cascade orphan a player.
CREATE TRIGGER im_protect_cast BEFORE DELETE ON characters
WHEN EXISTS (
    SELECT 1 FROM campaign_cast p JOIN campaign_records c USING(campaign_id)
    WHERE p.character_id=OLD.character_id AND p.status='active' AND c.status='active'
)
BEGIN
    SELECT RAISE(ABORT, 'character in active campaign');
END;

CREATE UNIQUE INDEX im_primary_gm ON campaign_people(campaign_id)
    WHERE role='keeper' AND status='active';

CREATE TRIGGER im_roles_insert BEFORE INSERT ON campaign_people
WHEN NEW.role NOT IN ('keeper','assistant','player')
BEGIN
    SELECT RAISE(ABORT, 'unknown campaign role');
END;

CREATE TRIGGER im_roles_update BEFORE UPDATE ON campaign_people
WHEN NEW.role NOT IN ('keeper','assistant','player')
BEGIN
    SELECT RAISE(ABORT, 'unknown campaign role');
END;

CREATE TRIGGER im_name_insert BEFORE INSERT ON campaign_records
WHEN length(trim(NEW.name)) > 80
BEGIN
    SELECT RAISE(ABORT, 'campaign name too long');
END;

CREATE TRIGGER im_name_update BEFORE UPDATE ON campaign_records
WHEN length(trim(NEW.name)) > 80
BEGIN
    SELECT RAISE(ABORT, 'campaign name too long');
END;
