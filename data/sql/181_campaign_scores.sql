BEGIN;
-- A talent has a single History line. Expose its numerical changes at that same
-- event id, reversing the pair at the id of a Keeper's undo. Never count a cap
-- as a resource loss or offer it as a separately revertible change.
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
COMMIT;
