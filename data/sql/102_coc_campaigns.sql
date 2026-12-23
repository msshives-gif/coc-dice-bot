-- atomic batch
CREATE TEMP TABLE empty_target (occupied INTEGER CHECK (occupied = 0));
INSERT INTO empty_target SELECT EXISTS (SELECT 1 FROM campaign_records)
    OR EXISTS (SELECT 1 FROM campaign_people) OR EXISTS (SELECT 1 FROM campaign_links)
    OR EXISTS (SELECT 1 FROM campaign_cast) OR EXISTS (SELECT 1 FROM campaign_settings);

-- Keep every offender visible even on SQLite versions without dynamic RAISE.
CREATE TEMP TABLE migration_errors AS
SELECT printf('campaign_channels rowid=%d campaign=%d channel=NULL added_by=%s. The bot was not changed.',
              rowid, campaign_id, added_by) AS message
FROM campaign_channels WHERE channel_id IS NULL
UNION ALL
SELECT printf('campaign_investigators campaign=%d hero=%d user=%s owner=%s. The bot was not changed.',
              p.campaign_id, p.investigator_id, p.user_id, i.owner_user_id)
FROM campaign_investigators p JOIN investigators i USING(investigator_id)
WHERE p.user_id<>i.owner_user_id;
INSERT INTO empty_target SELECT EXISTS (SELECT 1 FROM migration_errors);
DROP TABLE migration_errors;
DROP TABLE empty_target;

-- The rowids and foreign key positions are unchanged. Preserve old violations
-- under the new child and parent names, including the sheet rename in 100.
UPDATE temp.migration_orphans SET parent='campaign_records' WHERE parent='campaigns';
UPDATE temp.migration_orphans SET parent='characters'
WHERE child IN ('campaign_members','campaign_investigators') AND parent='coc_sheets';
UPDATE temp.migration_orphans SET child=CASE child
    WHEN 'campaign_channels' THEN 'campaign_links'
    WHEN 'campaign_members' THEN 'campaign_people'
    WHEN 'campaign_investigators' THEN 'campaign_cast'
    WHEN 'campaign_rules' THEN 'campaign_settings'
    ELSE child END;

DROP INDEX uq_campaign_primary_keeper;
CREATE UNIQUE INDEX uq_campaign_primary_keeper
    ON campaign_people(campaign_id) WHERE role='keeper' AND status='active';

CREATE TRIGGER coc_roles_insert BEFORE INSERT ON campaign_people
WHEN NEW.role NOT IN ('keeper','assistant','player')
BEGIN
    SELECT RAISE(ABORT, 'unknown campaign role');
END;

CREATE TRIGGER coc_name_insert BEFORE INSERT ON campaign_records
WHEN length(trim(NEW.name)) > 80
BEGIN
    SELECT RAISE(ABORT, 'campaign name too long');
END;

CREATE TRIGGER coc_roles_update BEFORE UPDATE ON campaign_people
WHEN NEW.role NOT IN ('keeper','assistant','player')
BEGIN
    SELECT RAISE(ABORT, 'unknown campaign role');
END;

CREATE TRIGGER coc_name_update BEFORE UPDATE ON campaign_records
WHEN length(trim(NEW.name)) > 80
BEGIN
    SELECT RAISE(ABORT, 'campaign name too long');
END;

INSERT INTO campaign_records(campaign_id, name, status, created_by, created_at)
SELECT campaign_id, name, status, created_by, created_at FROM campaigns;
UPDATE sqlite_sequence SET seq=max(seq, coalesce(
    (SELECT seq FROM sqlite_sequence WHERE name='campaigns'), 0)) WHERE name='campaign_records';
INSERT INTO sqlite_sequence(name, seq)
SELECT 'campaign_records', seq FROM sqlite_sequence WHERE name='campaigns'
    AND NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name='campaign_records');

INSERT INTO campaign_links(link_order, channel_id, campaign_id, guild_id, added_by, added_at)
SELECT rowid, channel_id, campaign_id, guild_id, added_by, added_at FROM campaign_channels;
INSERT INTO campaign_people(rowid, campaign_id, user_id, role, status, invited_by, pending_character_id, updated_at)
SELECT rowid, campaign_id, user_id, role, status, invited_by, pending_investigator_id, updated_at FROM campaign_members;
INSERT INTO campaign_cast(rowid, campaign_id, character_id, user_id, status, joined_at, updated_at)
SELECT rowid, campaign_id, investigator_id, user_id, status, joined_at, updated_at FROM campaign_investigators;
INSERT INTO campaign_settings(rowid, campaign_id, version, settings, created_by, created_at)
SELECT rowid, campaign_id, version, rules_json, created_by, created_at FROM campaign_rules;

DROP TABLE campaign_channels;
DROP TABLE campaign_members;
DROP TABLE campaign_investigators;
DROP TABLE campaign_rules;
-- Make SQLite carry every remaining reference to the new parent, including the History guard.
DROP TRIGGER trg_campaign_events_no_delete;
DROP TABLE campaigns;
ALTER TABLE campaign_records RENAME TO campaigns;
CREATE TRIGGER trg_campaign_events_no_delete
BEFORE DELETE ON campaign_events
FOR EACH ROW
WHEN (SELECT COUNT(*) FROM campaigns WHERE campaign_id = OLD.campaign_id) > 0
BEGIN
  SELECT RAISE(ABORT, 'campaign events are append-only');
END;
ALTER TABLE campaigns RENAME TO campaign_records;

CREATE VIEW campaigns AS
SELECT campaign_id, name, status, created_by, created_at FROM campaign_records;
CREATE VIEW campaign_channels AS
SELECT channel_id, campaign_id, guild_id, added_by, added_at FROM campaign_links;
CREATE VIEW campaign_members AS
SELECT campaign_id, user_id, role, status, invited_by, pending_character_id AS pending_investigator_id, updated_at
FROM campaign_people;
CREATE VIEW campaign_investigators AS
SELECT campaign_id, character_id AS investigator_id, user_id, status, joined_at, updated_at FROM campaign_cast;
CREATE VIEW campaign_rules AS
SELECT campaign_id, version, settings AS rules_json, created_by, created_at FROM campaign_settings;
