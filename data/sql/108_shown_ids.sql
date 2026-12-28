-- atomic batch
DROP VIEW rolls;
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
       coalesce(a.created_at,json_extract(v.record,'$.updated_at'),t.created_at) AS updated_at,t.contest_id AS opposed_of,
       t.shown_id
FROM tests t JOIN test_versions v ON v.test_id=t.test_id AND v.version=1
LEFT JOIN test_versions a ON a.test_id=t.test_id AND a.version=2;
