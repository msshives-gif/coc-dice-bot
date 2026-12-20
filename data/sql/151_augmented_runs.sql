BEGIN;

-- rolls.target already records the skill. Keep the second comparison on the
-- declaration, shared by Luck, replacements and a push.
CREATE TABLE augmented_rolls (
    roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id),
    mythos INTEGER NOT NULL
);

-- Recover the value before the first logged edit following the use. Where
-- there is no such history, freeze the best available value at upgrade.
INSERT INTO augmented_rolls(roll_id, mythos)
SELECT t.roll_id, COALESCE((
    SELECT CAST(e.old_value AS INTEGER) FROM campaign_events e
    WHERE e.investigator_id=r.investigator_id AND e.field='cthulhu_mythos'
      AND e.event_id > (SELECT MIN(a.event_id) FROM campaign_events a
                        WHERE a.kind='pulp_augment_san' AND a.ref_id=t.roll_id)
    ORDER BY e.event_id LIMIT 1
), s.value, 0)
FROM roll_talents t JOIN rolls r ON r.roll_id=t.roll_id
LEFT JOIN investigator_skills s ON s.investigator_id=r.investigator_id
    AND s.skill_key='cthulhu_mythos' AND s.specialization=''
WHERE t.talent_key='insane_skill_augmentation' AND t.part_id='roll' AND t.how='declared';

-- The channel's campaign was recorded even for a nonparticipant. Check the
-- opening roll too, in case the hero joined that campaign afterwards.
DROP TRIGGER trg_talent_runs_no_update;
UPDATE talent_runs SET campaign_id=NULL
WHERE campaign_id IS NOT NULL AND (
    NOT EXISTS (SELECT 1 FROM campaign_investigators p
                WHERE p.investigator_id=talent_runs.investigator_id
                  AND p.campaign_id=talent_runs.campaign_id AND p.status='active')
    OR (SELECT r.luck_scope FROM talent_run_rolls m JOIN rolls r ON m.roll_id=r.roll_id
        WHERE m.run_id=talent_runs.run_id ORDER BY m.roll_id LIMIT 1) <> 'campaign'
);
CREATE TRIGGER trg_talent_runs_no_update BEFORE UPDATE ON talent_runs
BEGIN SELECT RAISE(ABORT, 'talent runs are append-only'); END;

COMMIT;
