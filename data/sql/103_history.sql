-- atomic batch
CREATE TEMP TABLE empty_target (occupied INTEGER CHECK (occupied = 0));
INSERT INTO empty_target SELECT EXISTS (SELECT 1 FROM events) OR EXISTS (SELECT 1 FROM tests);
DROP TABLE empty_target;

DROP TRIGGER events_no_import;
DROP TRIGGER notes_in_action;
INSERT INTO events(event_id, campaign_id, character_id, actor, kind, lines, reason, ref,
                   reverts, created_at, quiet, origin, reason_given)
SELECT event_id, campaign_id, investigator_id, actor_user_id, kind,
       json_array(json_object('key',field,'old',old_value,'new',new_value,'asked',NULL,'row',NULL)),
       reason, ref_id, reverts_event_id, created_at,
       EXISTS (SELECT 1 FROM sheet_quiet_events q WHERE q.event_id=e.event_id), 'import', reason IS NOT NULL
FROM campaign_events e ORDER BY event_id;
UPDATE sqlite_sequence SET seq=max(seq,coalesce(
    (SELECT seq FROM sqlite_sequence WHERE name='campaign_events'),0)) WHERE name='events';
INSERT INTO event_reversals
SELECT event_id, reverted_by_event_id FROM campaign_events WHERE reverted_by_event_id IS NOT NULL;
-- Preserve explicit group membership. Resolve conflicting claims without
-- a recorded back-link deterministically, keeping the original lines.
INSERT INTO event_reversals
SELECT e.reverts, min(e.event_id) FROM events e JOIN events t ON t.event_id=e.reverts
WHERE NOT EXISTS (SELECT 1 FROM event_reversals r WHERE r.event_id=e.reverts)
GROUP BY e.reverts HAVING count(*)>1;
INSERT INTO event_notes
SELECT event_id, 'belief_source', belief_source FROM campaign_events WHERE belief_source IS NOT NULL;
INSERT INTO event_notes
SELECT event_id, 'mp_before', mp_before FROM campaign_events WHERE mp_before IS NOT NULL;
INSERT INTO event_notes
SELECT event_id, 'magic_after', magic_after FROM campaign_events WHERE magic_after IS NOT NULL;
INSERT INTO event_notes
SELECT event_id, 'magic_damage', magic_damage FROM campaign_events WHERE magic_damage IS NOT NULL;

-- Carry the old foreign-key inventory across the move. Only the subject
-- and magic note now use guards instead of declared references.
UPDATE temp.migration_orphans SET parent='events' WHERE parent='campaign_events';
UPDATE temp.migration_orphans SET child='event_reversals',
    fkid=(SELECT id FROM pragma_foreign_key_list('event_reversals') WHERE "from"='reversed_by')
WHERE child='campaign_events' AND fkid=(
    SELECT id FROM pragma_foreign_key_list('campaign_events') WHERE "from"='reverted_by_event_id');
UPDATE temp.migration_orphans SET child='events', fkid=(
    SELECT dest.id FROM pragma_foreign_key_list('campaign_events') src
    JOIN pragma_foreign_key_list('events') dest
      ON dest."from"=CASE src."from" WHEN 'reverts_event_id' THEN 'reverts' ELSE src."from" END
    WHERE src.id=migration_orphans.fkid)
WHERE child='campaign_events';

DROP VIEW campaign_score_history;
DROP TABLE sheet_quiet_events;
DROP TABLE campaign_events;
-- Retarget every incoming foreign key. Never fire live change triggers for a copy.
ALTER TABLE events RENAME TO campaign_events;
ALTER TABLE campaign_events RENAME TO events;

CREATE TRIGGER events_no_import BEFORE INSERT ON events WHEN NEW.origin = 'import'
BEGIN
    SELECT RAISE(ABORT, 'cannot import during play');
END;
CREATE TRIGGER notes_in_action BEFORE INSERT ON event_notes
WHEN NOT EXISTS (
    SELECT 1 FROM events WHERE request=history_request() AND event_id IN (
        NEW.event_id, (SELECT reversed_by FROM event_reversals WHERE event_id=NEW.event_id)
    )
)
BEGIN
    SELECT RAISE(ABORT, 'note outside writing action');
END;

-- A character's score at an encounter depends on later edits even in
-- another campaign. Match the field expression in both score view arms.
CREATE INDEX history_character_field ON events(character_id, CAST(json_extract(lines,'$[0].key') AS TEXT), event_id)
WHERE campaign_id IS NOT NULL AND character_id IS NOT NULL AND CAST(json_extract(lines,'$[0].key') AS TEXT) IS NOT NULL;

CREATE VIEW campaign_events AS
SELECT event_id, campaign_id, character_id AS investigator_id, actor AS actor_user_id, kind,
       CAST(json_extract(lines,'$[0].key') AS TEXT) AS field,
       CAST(json_extract(lines,'$[0].old') AS TEXT) AS old_value,
       CAST(json_extract(lines,'$[0].new') AS TEXT) AS new_value,
       CAST(CASE WHEN reason_given THEN reason END AS TEXT) AS reason,
       ref AS ref_id, reverts AS reverts_event_id,
       (SELECT reversed_by FROM event_reversals r WHERE r.event_id=e.event_id) AS reverted_by_event_id,
       CAST(created_at AS TEXT) AS created_at,
       (SELECT value FROM event_notes n WHERE n.event_id=e.event_id AND key='belief_source') AS belief_source,
       (SELECT value FROM event_notes n WHERE n.event_id=e.event_id AND key='mp_before') AS mp_before,
       (SELECT value FROM event_notes n WHERE n.event_id=e.event_id AND key='magic_after') AS magic_after,
       (SELECT value FROM event_notes n WHERE n.event_id=e.event_id AND key='magic_damage') AS magic_damage
FROM events e WHERE campaign_id IS NOT NULL;

CREATE VIEW sheet_quiet_events AS
SELECT event_id FROM events WHERE quiet=1 AND campaign_id IS NOT NULL;

CREATE VIEW campaign_score_history AS
SELECT event_id, campaign_id, investigator_id, kind, field, old_value, new_value,
       ref_id, reverts_event_id, reverted_by_event_id
FROM campaign_events
UNION ALL
SELECT e.event_id, e.campaign_id, e.investigator_id, e.kind, lower(j.key),
       CAST(CASE WHEN e.reverts_event_id IS NULL THEN j.before_score ELSE j.after_score END AS TEXT),
       CAST(CASE WHEN e.reverts_event_id IS NULL THEN j.after_score ELSE j.before_score END AS TEXT),
       e.ref_id, e.reverts_event_id, e.reverted_by_event_id
FROM campaign_events e
JOIN (
    SELECT k.event_id, x.key,
           CASE x.key WHEN 'SAN' THEN json_extract(x.value, '$[0]')
                ELSE coalesce(json_extract(x.value, '$[0][0]'), 0) END AS before_score,
           CASE x.key WHEN 'SAN' THEN json_extract(x.value, '$[1]')
                ELSE coalesce(json_extract(x.value, '$[1][0]'), 0) END AS after_score
    FROM keeper_talent_changes k, json_each(k.effects) x
    WHERE x.key IN ('SAN', 'cthulhu_mythos')
) j ON j.event_id=coalesce(e.reverts_event_id, e.event_id)
WHERE e.field='talent';
CREATE TRIGGER development_roll_boundary AFTER INSERT ON events
WHEN NEW.campaign_id IS NOT NULL AND NEW.kind = 'development_phase'
BEGIN
    INSERT INTO development_roll_order(event_id, last_roll_id)
    VALUES (NEW.event_id, COALESCE((SELECT MAX(roll_id) FROM rolls), 0));
END;

CREATE TRIGGER sheet_history AFTER INSERT ON events
        WHEN NEW.campaign_id IS NOT NULL AND NEW.character_id IS NOT NULL AND json_extract(NEW.lines,'$[0].key') IS NOT NULL AND NEW.kind <> 'roll'
        BEGIN
            SELECT sheet_event(NEW.character_id,
                CASE WHEN NEW.kind IN ('sanity_insanity', 'sanity_withdrawn', 'psy_halved')
                     THEN 'condition' ELSE json_extract(NEW.lines,'$[0].key') END,
                NEW.event_id, NEW.actor);
        END;

CREATE TRIGGER history_insert BEFORE INSERT ON events
BEGIN
    SELECT RAISE(ABORT, 'campaign events are append-only')
        WHERE EXISTS (SELECT 1 FROM events WHERE event_id=NEW.event_id);
    SELECT RAISE(ABORT, 'CHECK constraint failed: reason IS NULL OR length(reason) <= 200')
        WHERE NEW.campaign_id IS NOT NULL AND length(NEW.reason)>200;
    SELECT RAISE(ABORT, 'FOREIGN KEY constraint failed')
        WHERE NEW.campaign_id IS NOT NULL AND NEW.character_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM coc_sheets WHERE investigator_id=NEW.character_id);
END;

CREATE TRIGGER history_note BEFORE INSERT ON event_notes
WHEN NEW.key='magic_after' AND NOT EXISTS (SELECT 1 FROM events WHERE event_id=NEW.value)
BEGIN
    SELECT RAISE(ABORT, 'FOREIGN KEY constraint failed');
END;

-- A campaign deletion takes its own notes with it, but cannot strand
-- another campaign's reference to one of its lines.
CREATE TRIGGER history_keep_magic_target BEFORE DELETE ON events
WHEN EXISTS (
    SELECT 1 FROM event_notes n JOIN events owner ON owner.event_id=n.event_id
    WHERE n.key='magic_after' AND n.value=OLD.event_id AND owner.campaign_id IS NOT OLD.campaign_id
)
BEGIN
    SELECT RAISE(ABORT, 'FOREIGN KEY constraint failed');
END;

CREATE TRIGGER history_clear_subject AFTER DELETE ON coc_sheets
BEGIN
    UPDATE events SET character_id=NULL WHERE character_id=OLD.investigator_id AND campaign_id IS NOT NULL;
END;

CREATE TRIGGER trg_campaign_events_no_delete BEFORE DELETE ON events
WHEN EXISTS (SELECT 1 FROM campaign_records WHERE campaign_id=OLD.campaign_id)
BEGIN
    SELECT RAISE(ABORT, 'campaign events are append-only');
END;

CREATE TRIGGER trg_campaign_events_no_edit BEFORE UPDATE ON events
WHEN (NEW.campaign_id IS NOT NULL OR OLD.campaign_id IS NOT NULL) AND (
     NEW.character_id IS NOT NULL OR OLD.character_id IS NULL
     OR EXISTS (SELECT 1 FROM coc_sheets WHERE investigator_id=OLD.character_id)
     OR NEW.event_id IS NOT OLD.event_id OR NEW.campaign_id IS NOT OLD.campaign_id
     OR NEW.request IS NOT OLD.request OR NEW.action IS NOT OLD.action OR NEW.kind IS NOT OLD.kind
     OR NEW.actor IS NOT OLD.actor OR NEW.authority IS NOT OLD.authority OR NEW.reason IS NOT OLD.reason
     OR NEW.lines IS NOT OLD.lines OR NEW.follows IS NOT OLD.follows OR NEW.reads IS NOT OLD.reads
     OR NEW.reverts IS NOT OLD.reverts OR NEW.pays IS NOT OLD.pays OR NEW.paid_test_id IS NOT OLD.paid_test_id
     OR NEW.paid_version IS NOT OLD.paid_version OR NEW.created_at IS NOT OLD.created_at
     OR NEW.quiet IS NOT OLD.quiet OR NEW.ref IS NOT OLD.ref OR NEW.reason_given IS NOT OLD.reason_given)
BEGIN
    SELECT RAISE(ABORT, 'campaign events are append-only (only marking as reverted is allowed)');
END;
