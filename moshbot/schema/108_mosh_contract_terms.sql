BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS mosh_contract_terms (
    character_id INTEGER PRIMARY KEY REFERENCES mosh_contractors ON DELETE CASCADE,
    supplied INTEGER CHECK(supplied IN (0,1)),
    armour_note TEXT NOT NULL DEFAULT ''
) STRICT;

-- A missing legacy payer alone cannot establish who provided the hire.
INSERT OR IGNORE INTO mosh_contract_terms(character_id,supplied)
SELECT character_id, CASE WHEN hirer IS NOT NULL THEN 0 END FROM mosh_contractors;

CREATE TABLE IF NOT EXISTS mosh_contract_weapons (
    attack_id INTEGER PRIMARY KEY REFERENCES mosh_contractor_attacks ON DELETE CASCADE,
    character_id INTEGER NOT NULL REFERENCES mosh_contractors ON DELETE CASCADE,
    profile TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS mosh_loyalty (
    test_id INTEGER PRIMARY KEY REFERENCES tests,
    character_id INTEGER NOT NULL REFERENCES mosh_contractors ON DELETE CASCADE,
    used INTEGER NOT NULL CHECK(used IN (0,1)),
    cleared INTEGER NOT NULL DEFAULT 0 CHECK(cleared IN (0,1)),
    publication TEXT
) STRICT;

-- Reuse earlier journal readings without rewriting their events.
INSERT OR IGNORE INTO mosh_loyalty(test_id,character_id,used)
SELECT t.test_id,t.character_id,json_extract(v.record,'$.owed')
FROM tests t JOIN test_versions v USING(test_id) JOIN mosh_contractors k USING(character_id)
WHERE t.visibility='concealed' AND v.version=1 AND json_extract(v.record,'$.subject')='loyalty';

-- The shared campaign end event is written before the archive transition.
CREATE TRIGGER IF NOT EXISTS mosh_end_quotes AFTER UPDATE OF status ON campaign_records
WHEN NEW.status='archived' AND OLD.status='active'
BEGIN
    UPDATE mosh_wages SET closed_by=(
        SELECT max(event_id) FROM events WHERE campaign_id=NEW.campaign_id AND kind='campaign_ended'
    ) WHERE stage='quote' AND closed_by IS NULL AND character_id IN (
        SELECT character_id FROM mosh_contractors WHERE campaign_id=NEW.campaign_id
    );
END;

UPDATE mosh_wages SET closed_by=(
    SELECT max(e.event_id) FROM events e JOIN mosh_contractors k USING(campaign_id)
    WHERE k.character_id=mosh_wages.character_id AND e.kind='campaign_ended'
) WHERE stage='quote' AND closed_by IS NULL AND character_id IN (
    SELECT character_id FROM mosh_contractors JOIN campaign_records USING(campaign_id)
    WHERE campaign_records.status='archived'
);

COMMIT;
