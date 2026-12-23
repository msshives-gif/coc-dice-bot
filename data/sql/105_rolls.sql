-- atomic batch
CREATE TEMP TABLE migration_errors AS
SELECT printf('Roll %d has a state version inconsistent with its Luck payment.',roll_id) AS message
FROM rolls WHERE state_version IS NOT (luck_spent>0)
UNION ALL
SELECT printf('Roll %d needs exactly one matching payment for its Luck change.',r.roll_id)
FROM rolls r LEFT JOIN roll_events p USING(roll_id)
GROUP BY r.roll_id HAVING count(p.event_id)<>(r.luck_spent>0)
   OR (r.luck_spent>0 AND (p.luck_before-p.luck_after) IS NOT r.luck_spent)
UNION ALL
SELECT printf('Roll %d answers roll %d which did not open a contest.',a.roll_id,b.roll_id)
FROM rolls a JOIN rolls b ON b.roll_id=a.opposed_of WHERE b.opposed_of IS NOT b.roll_id
UNION ALL
SELECT printf('Roll %d replaces several rolls.',roll_id)
FROM roll_talents WHERE replaces_roll_id IS NOT NULL GROUP BY roll_id HAVING count(*)>1
UNION ALL
SELECT 'Roll -1 uses the number SQLite reserves during automatic allocation.' FROM rolls WHERE roll_id=-1
UNION ALL
SELECT 'Roll payment -1 uses the number SQLite reserves during automatic allocation.' FROM roll_events WHERE event_id=-1
UNION ALL
SELECT printf('Roll %d has a non-integer number.',roll_id) FROM rolls
WHERE typeof(target)<>'integer' OR typeof(base_value) NOT IN ('integer','null')
   OR typeof(bonus_penalty)<>'integer' OR typeof(natural)<>'integer' OR typeof(effective)<>'integer'
   OR typeof(luck_spent)<>'integer' OR typeof(rules_version) NOT IN ('integer','null')
UNION ALL
SELECT printf('Roll payment %d has a non-integer number.',event_id) FROM roll_events
WHERE typeof(old_effective) NOT IN ('integer','null') OR typeof(new_effective) NOT IN ('integer','null')
   OR typeof(luck_before) NOT IN ('integer','null') OR typeof(luck_after) NOT IN ('integer','null')
UNION ALL
SELECT printf('Roll %d has binary data in a text or number field.',roll_id) FROM rolls
WHERE 'blob' IN (typeof(investigator_name),typeof(guild_id),typeof(subject_key),typeof(dice_json),
                 typeof(natural_level),typeof(rules_json),typeof(effective_level),typeof(subject_label),
                 typeof(created_at),typeof(updated_at))
UNION ALL
SELECT printf('Roll payment %d has binary data in a text or number field.',event_id) FROM roll_events
WHERE 'blob' IN (typeof(old_level),typeof(new_level),typeof(created_at))
UNION ALL
SELECT 'The destination for the rolls is already occupied.'
WHERE EXISTS(SELECT 1 FROM tests) OR EXISTS(SELECT 1 FROM contests)
   OR EXISTS(SELECT 1 FROM test_versions) OR EXISTS(SELECT 1 FROM payments);
CREATE TEMP TABLE roll_check (ok INTEGER CHECK(ok=1));
INSERT INTO roll_check SELECT NOT EXISTS(SELECT 1 FROM migration_errors);
DROP TABLE roll_check;
DROP TABLE migration_errors;

DROP TRIGGER tests_parent;
DROP TRIGGER versions_no_derived;
DROP TRIGGER versions_no_derived_update;
DROP TRIGGER tests_no_import;
DROP TRIGGER test_versions_no_import;
DROP TRIGGER contests_no_import;
INSERT INTO tests(test_id,roller,character_id,typed_name,subject,label,channel,rules_version,replaces,
                  contest_id,last_roll_or_choice_at,created_at,origin,parent_test_id,campaign_id,
                  visibility,was_character,permanent)
SELECT r.roll_id,r.user_id,r.investigator_id,
       CASE WHEN r.investigator_id IS NULL THEN r.investigator_name END,
       r.subject_kind,r.subject_label,r.channel_id,r.rules_version,t.replaces_roll_id,
       r.opposed_of,CAST(strftime('%s',r.created_at) AS INTEGER),r.created_at,'import',r.parent_roll_id,
       r.campaign_id,CASE WHEN r.visibility='private' AND EXISTS(
           SELECT 1 FROM events WHERE kind='concealed_roll' AND ref=r.roll_id)
           THEN 'concealed' ELSE r.visibility END,
       r.investigator_id IS NULL AND r.investigator_name IS NOT NULL,1
FROM rolls r LEFT JOIN roll_talents t ON t.roll_id=r.roll_id AND t.how='applied' ORDER BY r.roll_id;
INSERT INTO contests(contest_id,version,state,first_test_id,second_test_id,starter,channel,may,origin)
SELECT r.roll_id,1+(a.roll_id IS NOT NULL),iif(a.roll_id IS NULL,'open','answered'),
       r.roll_id,a.roll_id,r.user_id,r.channel_id,'others','import'
FROM rolls r LEFT JOIN rolls a ON a.opposed_of=r.roll_id AND a.opposed_of<>a.roll_id
WHERE r.opposed_of=r.roll_id ORDER BY r.roll_id;

INSERT INTO test_versions(test_id,version,kind,record,price,paid_by,created_at,origin)
SELECT roll_id,1,'reading',json_object(
       'investigator_name',investigator_name,
       'guild_id',guild_id,
       'luck_scope',luck_scope,
       'subject_key',subject_key,
       'target',target,
       'base_value',base_value,
       'difficulty',difficulty,
       'bonus_penalty',bonus_penalty,
       'dice_json',dice_json,
       'natural',natural,
       'natural_level',natural_level,
       'rules_json',rules_json,
       'subject_label',subject_label,'visibility',visibility,
       'effective',natural,'effective_level',iif(luck_spent=0,effective_level,natural_level),
       'updated_at',iif(luck_spent=0,updated_at,created_at)),
       '[]','[]',created_at,'import' FROM rolls ORDER BY roll_id;
INSERT INTO payments(payment_id,test_id,version,actor,kind,record,external_key,created_at,event_id)
SELECT p.event_id,p.roll_id,iif(r.roll_id IS NULL,NULL,2),p.actor_user_id,p.kind,json_object(
       'old_effective',p.old_effective,'new_effective',p.new_effective,
       'old_level',p.old_level,'new_level',p.new_level,
       'luck_before',p.luck_before,'luck_after',p.luck_after),p.request_id,p.created_at,
       (SELECT min(e.event_id) FROM events e WHERE e.kind='luck_spend' AND e.ref=p.roll_id
          AND e.campaign_id=r.campaign_id AND r.luck_scope='campaign')
FROM roll_events p LEFT JOIN rolls r USING(roll_id) ORDER BY p.event_id;
INSERT INTO test_versions(test_id,version,kind,record,price,paid_by,created_at,origin)
SELECT r.roll_id,2,'adjust',json_object('luck_spent',r.luck_spent,'effective',r.effective,
       'effective_level',r.effective_level),json_array(json_object('luck',p.luck_after-p.luck_before)),
       iif(m.event_id IS NULL,'[]',json_array(m.event_id)),r.updated_at,'import'
FROM rolls r JOIN roll_events p USING(roll_id) JOIN payments m ON m.payment_id=p.event_id
ORDER BY r.roll_id;
UPDATE sqlite_sequence SET seq=max(seq,coalesce(
    (SELECT seq FROM sqlite_sequence WHERE name='rolls'),0)) WHERE name='tests';
UPDATE sqlite_sequence SET seq=max(seq,coalesce(
    (SELECT seq FROM sqlite_sequence WHERE name='roll_events'),0)) WHERE name='payments';
-- An empty INSERT SELECT creates a mark even when no number was ever issued.
DELETE FROM sqlite_sequence WHERE seq=0 AND (
    (name='tests' AND NOT EXISTS(SELECT 1 FROM tests) AND NOT EXISTS(SELECT 1 FROM sqlite_sequence WHERE name='rolls'))
 OR (name='payments' AND NOT EXISTS(SELECT 1 FROM payments) AND NOT EXISTS(SELECT 1 FROM sqlite_sequence WHERE name='roll_events'))
 OR (name='contests' AND NOT EXISTS(SELECT 1 FROM contests)));

-- Translate pre-existing dangling references, including a missing contest opener.
UPDATE temp.migration_orphans SET parent='tests' WHERE parent='rolls';
UPDATE temp.migration_orphans SET child='payments' WHERE child='roll_events';
UPDATE temp.migration_orphans SET child='tests',parent='contests',fkid=1
WHERE child='rolls' AND fkid=(SELECT id FROM pragma_foreign_key_list('rolls') WHERE "from"='opposed_of');
UPDATE temp.migration_orphans SET child='tests',fkid=0 WHERE child='rolls' AND parent='tests';
INSERT INTO temp.migration_orphans
SELECT 'tests',t.roll_id,'tests',2 FROM roll_talents t JOIN temp.migration_orphans o
ON o.child='roll_talents' AND o.child_row=t.row_id AND o.parent='tests'
WHERE t.replaces_roll_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM tests WHERE test_id=t.replaces_roll_id);

DROP VIEW coc_roll_details;
DROP TRIGGER development_roll_boundary;
DROP TABLE roll_events;
-- Have SQLite rewrite all the game's foreign keys, including the column name.
ALTER TABLE rolls RENAME COLUMN roll_id TO test_id;
DROP TABLE rolls;
ALTER TABLE tests RENAME TO rolls;
ALTER TABLE rolls RENAME TO tests;

CREATE VIEW rolls AS
SELECT t.test_id AS roll_id,t.roller AS user_id,t.character_id AS investigator_id,
       json_extract(v.record,'$.investigator_name') AS investigator_name,t.campaign_id,
       iif(t.local_channel,NULL,t.channel) AS channel_id,json_extract(v.record,'$.guild_id') AS guild_id,
       json_extract(v.record,'$.luck_scope') AS luck_scope,t.subject AS subject_kind,
       json_extract(v.record,'$.subject_key') AS subject_key,t.label AS subject_label,
       json_extract(v.record,'$.target') AS target,
       json_extract(v.record,'$.base_value') AS base_value,
       json_extract(v.record,'$.difficulty') AS difficulty,
       json_extract(v.record,'$.bonus_penalty') AS bonus_penalty,
       json_extract(v.record,'$.dice_json') AS dice_json,
       json_extract(v.record,'$.natural') AS natural,
       json_extract(v.record,'$.natural_level') AS natural_level,
       json_extract(v.record,'$.rules_json') AS rules_json,
       iif(json_extract(v.record,'$.local_rules'),NULL,t.rules_version) AS rules_version,
       iif(t.visibility='concealed','private',t.visibility) AS visibility,
       iif(t.parent_test_id IS NULL,'original','pushed') AS attempt,t.parent_test_id AS parent_roll_id,
       coalesce(json_extract(a.record,'$.luck_spent'),0) AS luck_spent,
       json_extract(coalesce(a.record,v.record),'$.effective') AS effective,
       json_extract(coalesce(a.record,v.record),'$.effective_level') AS effective_level,
       coalesce(a.version,v.version)-1 AS state_version,t.created_at,
       coalesce(a.created_at,json_extract(v.record,'$.updated_at'),t.created_at) AS updated_at,t.contest_id AS opposed_of
FROM tests t JOIN test_versions v ON v.test_id=t.test_id AND v.version=1
LEFT JOIN test_versions a ON a.test_id=t.test_id AND a.version=2;

CREATE VIEW coc_roll_details AS
SELECT r.roll_id, r.user_id, r.investigator_id, r.investigator_name, r.campaign_id,
       r.channel_id, r.guild_id, r.luck_scope, r.subject_kind, r.subject_key,
       r.subject_label, r.target, r.base_value, r.difficulty, r.bonus_penalty,
       r.dice_json, r.natural, r.natural_level, r.rules_json, r.rules_version,
       r.visibility, r.attempt, r.parent_roll_id, r.luck_spent, r.effective,
       r.effective_level, r.state_version, r.created_at, r.updated_at,
       s.sanity_loss_json, r.opposed_of, p.psychic_cost_json
FROM rolls r
LEFT JOIN coc_sanity_losses s ON s.roll_id = r.roll_id
LEFT JOIN coc_psychic_costs p ON p.roll_id = r.roll_id;

CREATE VIEW roll_events AS
SELECT payment_id AS event_id,test_id AS roll_id,actor AS actor_user_id,kind,
       json_extract(record,'$.old_effective') AS old_effective,
       json_extract(record,'$.new_effective') AS new_effective,
       json_extract(record,'$.old_level') AS old_level,
       json_extract(record,'$.new_level') AS new_level,
       json_extract(record,'$.luck_before') AS luck_before,
       json_extract(record,'$.luck_after') AS luck_after,
       external_key AS request_id,created_at FROM payments;

CREATE TRIGGER development_roll_boundary AFTER INSERT ON events
WHEN NEW.campaign_id IS NOT NULL AND NEW.kind='development_phase'
BEGIN
    INSERT INTO development_roll_order(event_id,last_roll_id)
    VALUES(NEW.event_id,coalesce((SELECT max(test_id) FROM tests),0));
END;
CREATE TRIGGER roll_clear_subject AFTER DELETE ON coc_sheets
BEGIN
    UPDATE tests SET character_id=NULL,was_character=1,
        typed_name=(SELECT json_extract(record,'$.investigator_name') FROM test_versions
                    WHERE test_id=tests.test_id AND version=1)
    WHERE character_id=OLD.investigator_id;
END;
CREATE TRIGGER roll_clear_campaign AFTER DELETE ON campaign_records
BEGIN
    UPDATE tests SET campaign_id=NULL WHERE campaign_id=OLD.campaign_id;
END;
CREATE UNIQUE INDEX roll_answer ON tests(contest_id) WHERE contest_id IS NOT NULL AND contest_id<>test_id;

CREATE TRIGGER personal_event_delete BEFORE DELETE ON events WHEN OLD.campaign_id IS NULL
BEGIN
    SELECT RAISE(ABORT,'roll events are append-only');
END;
CREATE TRIGGER personal_event_edit BEFORE UPDATE ON events WHEN OLD.campaign_id IS NULL
BEGIN
    SELECT RAISE(ABORT,'roll events are append-only');
END;

CREATE TRIGGER roll_payment BEFORE INSERT ON payments
BEGIN
    SELECT RAISE(ABORT,'invalid roll payment') WHERE NEW.kind IS NOT 'luck_spent' OR NEW.version IS NOT 2
        OR NOT EXISTS (
            SELECT 1 FROM tests t JOIN test_versions v ON v.test_id=t.test_id AND v.version=1
            JOIN events e ON e.event_id=NEW.event_id
            WHERE t.test_id=NEW.test_id AND t.roller=NEW.actor AND e.actor=NEW.actor
              AND e.character_id=t.character_id
              AND json_type(NEW.record,'$.luck_before')='integer' AND json_type(NEW.record,'$.luck_after')='integer'
              AND json_extract(NEW.record,'$.luck_before') > json_extract(NEW.record,'$.luck_after')
              AND json_array_length(e.lines)=1 AND json_extract(e.lines,'$[0].key')='luck'
              AND CAST(json_extract(e.lines,'$[0].old') AS TEXT)=CAST(json_extract(NEW.record,'$.luck_before') AS TEXT)
              AND CAST(json_extract(e.lines,'$[0].new') AS TEXT)=CAST(json_extract(NEW.record,'$.luck_after') AS TEXT)
              AND ((json_extract(v.record,'$.luck_scope')='campaign' AND e.campaign_id=t.campaign_id
                    AND e.kind='luck_spend' AND e.ref=t.test_id)
                OR (json_extract(v.record,'$.luck_scope')='personal' AND e.campaign_id IS NULL
                    AND e.kind='luck_spent' AND e.paid_test_id=t.test_id AND e.paid_version=NEW.version)));
END;
CREATE TRIGGER roll_version BEFORE INSERT ON test_versions
BEGIN
    SELECT RAISE(ABORT,'the original roll is permanent')
    WHERE NOT EXISTS (
        SELECT 1 WHERE json_type(NEW.record,'$.effective')='integer'
          AND json_extract(NEW.record,'$.effective') BETWEEN 1 AND 100
          AND json_type(NEW.record,'$.effective_level')='text'
          AND ((NEW.version=1 AND NEW.kind='reading' AND NEW.price='[]' AND NEW.paid_by='[]'
            AND json_type(NEW.record,'$.luck_spent') IS NULL
            AND json_extract(NEW.record,'$.luck_scope') IN ('campaign','personal','none')
            AND json_extract(NEW.record,'$.difficulty') IN ('regular','hard','extreme')
            AND json_extract(NEW.record,'$.visibility') IN ('private','public')
            AND json_type(NEW.record,'$.target')='integer' AND json_extract(NEW.record,'$.target') BETWEEN 0 AND 999
            AND json_type(NEW.record,'$.bonus_penalty')='integer'
            AND json_type(NEW.record,'$.dice_json')='text' AND json_type(NEW.record,'$.rules_json')='text'
            AND json_type(NEW.record,'$.natural_level')='text'
            AND json_type(NEW.record,'$.natural')='integer'
            AND json_extract(NEW.record,'$.natural')=json_extract(NEW.record,'$.effective'))
          OR (NEW.version=2 AND NEW.kind='adjust' AND EXISTS (
            SELECT 1 FROM test_versions v JOIN payments p ON p.test_id=v.test_id
            WHERE v.test_id=NEW.test_id AND v.version=1 AND v.kind='reading' AND p.version=2
              AND json_type(NEW.record,'$.luck_spent')='integer' AND json_extract(NEW.record,'$.luck_spent')>0
              -- Combined checks can display another reading. Compare stored scalars.
              AND json_extract(NEW.record,'$.effective')=
                  json_extract(v.record,'$.natural')-json_extract(NEW.record,'$.luck_spent')
              AND json_extract(NEW.record,'$.luck_spent')=
                  json_extract(p.record,'$.luck_before')-json_extract(p.record,'$.luck_after')
              AND json(NEW.price)=json_array(json_object('luck',-json_extract(NEW.record,'$.luck_spent')))
              AND json(NEW.paid_by)=json_array(p.event_id)))));
END;
CREATE TRIGGER roll_links BEFORE INSERT ON tests
BEGIN
    SELECT RAISE(ABORT,'invalid roll subject') WHERE NEW.subject NOT IN ('skill','characteristic','numeric');
    SELECT RAISE(ABORT,'FOREIGN KEY constraint failed')
    WHERE NOT NEW.permanent OR (NEW.character_id IS NOT NULL AND NOT EXISTS(
        SELECT 1 FROM coc_sheets WHERE investigator_id=NEW.character_id))
       OR (NEW.campaign_id IS NOT NULL AND NOT EXISTS(
        SELECT 1 FROM campaign_records WHERE campaign_id=NEW.campaign_id));
END;
CREATE TRIGGER tests_no_import BEFORE INSERT ON tests WHEN NEW.origin='import'
BEGIN
    SELECT RAISE(ABORT, 'cannot import during play');
END;
CREATE TRIGGER test_versions_no_import BEFORE INSERT ON test_versions WHEN NEW.origin='import'
BEGIN
    SELECT RAISE(ABORT, 'cannot import during play');
END;
CREATE TRIGGER contests_no_import BEFORE INSERT ON contests WHEN NEW.origin='import'
BEGIN
    SELECT RAISE(ABORT, 'cannot import during play');
END;

CREATE TRIGGER tests_parent BEFORE INSERT ON tests
WHEN NEW.parent_test_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM tests WHERE test_id=NEW.parent_test_id AND parent_test_id IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'a pushed attempt must reference an original roll');
END;
