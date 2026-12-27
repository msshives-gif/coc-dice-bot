-- atomic batch
-- A rollback cannot safely erase a sheet that still occupies a seat.
CREATE TRIGGER IF NOT EXISTS mosh_protect_cast BEFORE DELETE ON characters
WHEN EXISTS (
    SELECT 1 FROM campaign_cast p JOIN campaign_records c USING(campaign_id)
    WHERE p.character_id=OLD.character_id AND p.status='active' AND c.status='active'
)
BEGIN
    SELECT RAISE(ABORT, 'character in active campaign');
END;

CREATE UNIQUE INDEX IF NOT EXISTS mosh_primary ON campaign_people(campaign_id)
    WHERE role='warden' AND status='active';

-- Only the cast present for this reading may take its effects. No pending questions for bystanders.
CREATE TABLE IF NOT EXISTS mosh_offers (
    test_id INTEGER NOT NULL REFERENCES tests,
    slot INTEGER NOT NULL,
    character_id INTEGER NOT NULL,
    condition_id INTEGER,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','taken','left')),
    PRIMARY KEY(test_id,slot,character_id)
) STRICT;
