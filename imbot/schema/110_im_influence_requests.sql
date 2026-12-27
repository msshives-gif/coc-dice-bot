-- atomic batch
-- Never join private answers into the journal. The original version remains readable on rollback.
CREATE TABLE IF NOT EXISTS im_influence_requests (
    test_id INTEGER NOT NULL,
    attempt INTEGER NOT NULL,
    version INTEGER NOT NULL,
    campaign_id INTEGER NOT NULL,
    character_id INTEGER NOT NULL,
    asker TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('waiting','withdrawn','changed','released','private','revealed','declined')),
    actor TEXT,
    reason TEXT,
    answer TEXT,
    PRIMARY KEY(test_id,attempt),
    FOREIGN KEY(test_id,version) REFERENCES test_versions(test_id,version)
);
CREATE UNIQUE INDEX IF NOT EXISTS im_influence_waiting ON im_influence_requests(test_id) WHERE status='waiting';
CREATE INDEX IF NOT EXISTS im_influence_queue ON im_influence_requests(campaign_id,status);
CREATE INDEX IF NOT EXISTS im_influence_owner ON im_influence_requests(character_id);

-- Keep a waiting decision from surviving a change made even by an older writer.
CREATE TRIGGER IF NOT EXISTS im_influence_changed AFTER INSERT ON test_versions WHEN NEW.version>1
BEGIN
    UPDATE im_influence_requests SET status='changed' WHERE test_id=NEW.test_id AND status='waiting';
END;
CREATE TRIGGER IF NOT EXISTS im_influence_left AFTER UPDATE ON campaign_cast
WHEN NEW.status!='active' OR NEW.user_id!=OLD.user_id OR NEW.character_id!=OLD.character_id
BEGIN
    UPDATE im_influence_requests SET status='released'
    WHERE campaign_id=OLD.campaign_id AND character_id=OLD.character_id AND status='waiting';
END;
CREATE TRIGGER IF NOT EXISTS im_influence_removed AFTER DELETE ON campaign_cast
BEGIN
    UPDATE im_influence_requests SET status='released'
    WHERE campaign_id=OLD.campaign_id AND character_id=OLD.character_id AND status='waiting';
END;
CREATE TRIGGER IF NOT EXISTS im_influence_end AFTER UPDATE OF status ON campaign_records WHEN NEW.status!='active'
BEGIN
    UPDATE im_influence_requests SET status='released' WHERE campaign_id=OLD.campaign_id AND status='waiting';
END;
CREATE TRIGGER IF NOT EXISTS im_influence_transfer AFTER UPDATE OF owner ON characters WHEN NEW.owner!=OLD.owner
BEGIN
    UPDATE im_influence_requests SET status='released' WHERE character_id=OLD.character_id AND status='waiting';
END;
