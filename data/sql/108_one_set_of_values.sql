PRAGMA foreign_keys = ON;
-- 108: one set of current HP, MP, Sanity and Luck per investigator. Until now each campaign an investigator joined
-- kept its own copy of the four numbers in campaign_investigators; from now on the investigator's own columns
-- (hp_current, mp_current, san_current, luck) are the only current values, everywhere (docs/CAMPAIGNS.md).
--
-- 1. An investigator with an active participation in an active campaign takes that campaign's numbers (the most
--    recently updated participation when there are several); a campaign number that is empty leaves its own.
-- 2. A finished investigator (ready, or archived from ready) with an empty HP, MP or Sanity gets the number an
--    empty value stood for: HP and MP at their maximum, Sanity at POW (never above 99 - Cthulhu Mythos), so a
--    later rise of a characteristic no longer raises them.
-- campaign_investigators keeps its hp, mp, san and luck columns, no longer read or written. Nothing else changes.

BEGIN;

UPDATE investigators SET
  hp_current  = COALESCE((SELECT ci.hp FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id
       WHERE ci.investigator_id = investigators.investigator_id AND ci.status = 'active' AND c.status = 'active'
       ORDER BY ci.updated_at DESC, ci.campaign_id DESC LIMIT 1), hp_current),
  mp_current  = COALESCE((SELECT ci.mp FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id
       WHERE ci.investigator_id = investigators.investigator_id AND ci.status = 'active' AND c.status = 'active'
       ORDER BY ci.updated_at DESC, ci.campaign_id DESC LIMIT 1), mp_current),
  san_current = COALESCE((SELECT ci.san FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id
       WHERE ci.investigator_id = investigators.investigator_id AND ci.status = 'active' AND c.status = 'active'
       ORDER BY ci.updated_at DESC, ci.campaign_id DESC LIMIT 1), san_current),
  luck        = COALESCE((SELECT ci.luck FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id
       WHERE ci.investigator_id = investigators.investigator_id AND ci.status = 'active' AND c.status = 'active'
       ORDER BY ci.updated_at DESC, ci.campaign_id DESC LIMIT 1), luck)
WHERE EXISTS (SELECT 1 FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id
              WHERE ci.investigator_id = investigators.investigator_id AND ci.status = 'active'
                AND c.status = 'active');

UPDATE investigators SET
  hp_current = CASE WHEN hp_current IS NULL AND char_con IS NOT NULL AND char_siz IS NOT NULL
                    THEN (char_con + char_siz) / (CASE WHEN ruleset = 'pulp' AND low_pulp_hp = 0 THEN 5 ELSE 10 END)
                    ELSE hp_current END,
  mp_current = CASE WHEN mp_current IS NULL AND char_pow IS NOT NULL THEN char_pow / 5 ELSE mp_current END,
  san_current = CASE WHEN san_current IS NULL AND char_pow IS NOT NULL
                     THEN MAX(0, MIN(char_pow, 99 - COALESCE((SELECT s.value FROM investigator_skills s
                                WHERE s.investigator_id = investigators.investigator_id
                                  AND s.skill_key = 'cthulhu_mythos' AND s.specialization = ''), 0)))
                     ELSE san_current END
WHERE (status = 'ready' OR (status = 'archived' AND status_before_archive = 'ready'))
  AND (hp_current IS NULL OR mp_current IS NULL OR san_current IS NULL);

COMMIT;
