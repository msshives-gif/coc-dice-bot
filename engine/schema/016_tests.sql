-- atomic batch
-- Keep native histories in insertion order, including gaps in version rowids.
CREATE TEMP TABLE saved_tests AS SELECT * FROM tests;
CREATE TEMP TABLE saved_versions AS SELECT rowid AS id,* FROM test_versions;
CREATE TEMP TABLE saved_contests AS SELECT * FROM contests;
CREATE TEMP TABLE saved_marks AS SELECT * FROM sqlite_sequence WHERE name IN ('tests','contests') ORDER BY rowid;
UPDATE temp.migration_orphans SET fkid=fkid+1 WHERE child='tests';
DROP TABLE tests;
DROP TABLE contests;
DROP TABLE test_versions;

CREATE TABLE tests (
    test_id INTEGER PRIMARY KEY AUTOINCREMENT,
    request TEXT,
    roller TEXT NOT NULL,
    character_id INTEGER,
    typed_name TEXT,
    subject TEXT NOT NULL,
    label TEXT NOT NULL,
    channel TEXT,
    rules_version INTEGER,
    replaces INTEGER REFERENCES tests,
    contest_id INTEGER REFERENCES contests,
    post TEXT CHECK (post IS NULL OR contest_id IS NULL),
    last_roll_or_choice_at INTEGER CHECK (typeof(last_roll_or_choice_at) IN ('integer', 'null')),
    created_at NOT NULL,
    origin TEXT NOT NULL DEFAULT 'action' CHECK(origin IN ('action','import')),
    parent_test_id INTEGER REFERENCES tests,
    campaign_id INTEGER,
    visibility TEXT NOT NULL DEFAULT 'public' CHECK(visibility IN ('public','private','concealed')),
    was_character INTEGER NOT NULL DEFAULT 0 CHECK(was_character IN (0,1)),
    local_channel INTEGER NOT NULL DEFAULT 0 CHECK(local_channel IN (0,1)),
    permanent INTEGER NOT NULL DEFAULT 0 CHECK(permanent IN (0,1)),
    CHECK (character_id IS NULL OR typed_name IS NULL),
    CHECK (origin='import' OR (request IS NOT NULL AND channel IS NOT NULL AND rules_version IS NOT NULL
           AND (character_id IS NOT NULL OR typed_name IS NOT NULL)))
);
CREATE INDEX tests_request ON tests(request);
CREATE INDEX tests_replaces ON tests(replaces);
CREATE INDEX tests_roller_latest ON tests(roller, test_id DESC);

CREATE INDEX tests_parent ON tests(parent_test_id);
CREATE INDEX tests_contest ON tests(contest_id);
CREATE INDEX tests_character ON tests(character_id, test_id);
CREATE INDEX tests_campaign ON tests(campaign_id, test_id);
CREATE INDEX tests_channel ON tests(iif(local_channel,NULL,channel), test_id);
CREATE INDEX tests_latest ON tests(roller,character_id,test_id);

CREATE TABLE contests (
    contest_id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL CHECK (typeof(version)='integer' AND version>0),
    state TEXT NOT NULL CHECK (state IN ('open', 'answered')),
    first_test_id INTEGER NOT NULL UNIQUE REFERENCES tests,
    second_test_id INTEGER UNIQUE REFERENCES tests,
    starter TEXT NOT NULL,
    channel TEXT,
    may TEXT NOT NULL,
    until INTEGER CHECK (typeof(until) IN ('integer','null')),
    first_post TEXT,
    second_post TEXT,
    origin TEXT NOT NULL DEFAULT 'action' CHECK(origin IN ('action','import')),
    CHECK (origin='import' OR channel IS NOT NULL),
    CHECK (origin='import' OR until IS NOT NULL),
    CHECK ((state='answered') = (second_test_id IS NOT NULL)),
    CHECK (first_test_id<>second_test_id),
    CHECK (second_post IS NULL OR second_test_id IS NOT NULL)
);

CREATE TABLE test_versions (
    test_id INTEGER NOT NULL REFERENCES tests,
    version INTEGER NOT NULL CHECK (typeof(version)='integer' AND version>0),
    request TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('reading', 'adjust')),
    record TEXT NOT NULL,
    source TEXT CHECK (source IN ('thrown', 'chosen', 'same', 'derived')),
    rereads INTEGER,
    throws TEXT,
    chosen INTEGER,
    price TEXT NOT NULL,
    paid_by TEXT NOT NULL,
    created_at NOT NULL,
    origin TEXT NOT NULL DEFAULT 'action' CHECK(origin IN ('action','import')),
    CHECK(origin='import' OR request IS NOT NULL),
    PRIMARY KEY (test_id, version),
    CHECK (origin='import' OR (kind='reading') = (source IS NOT NULL)),
    CHECK ((source IS 'same') = (rereads IS NOT NULL)),
    CHECK (rereads IS NULL OR (rereads>0 AND rereads<version)),
    CHECK ((source IS 'thrown') = (throws IS NOT NULL)),
    CHECK ((source IS 'chosen') = (chosen IS NOT NULL)),
    CHECK (chosen IS NULL OR typeof(chosen)='integer'),
    CHECK (throws IS NULL OR CASE WHEN json_valid(throws)
           THEN json_type(throws)='array' AND json_array_length(throws)>0 ELSE 0 END),
    FOREIGN KEY (test_id, rereads) REFERENCES test_versions(test_id, version)
);
CREATE INDEX versions_request ON test_versions(request);

-- Games accepting readings derived without a new throw opt in in their migration.
CREATE TRIGGER versions_no_derived BEFORE INSERT ON test_versions WHEN NEW.source='derived'
BEGIN
    SELECT RAISE(ABORT, 'derived readings are not enabled');
END;
CREATE TRIGGER versions_no_derived_update BEFORE UPDATE OF source ON test_versions WHEN NEW.source='derived'
BEGIN
    SELECT RAISE(ABORT, 'derived readings are not enabled');
END;

INSERT INTO tests(test_id,request,roller,character_id,typed_name,subject,label,channel,rules_version,
                  replaces,contest_id,post,last_roll_or_choice_at,created_at) SELECT * FROM saved_tests;
INSERT INTO test_versions(rowid,test_id,version,request,kind,record,source,rereads,throws,chosen,
                          price,paid_by,created_at) SELECT * FROM saved_versions;
INSERT INTO contests(contest_id,version,state,first_test_id,second_test_id,starter,channel,may,until,
                     first_post,second_post) SELECT * FROM saved_contests;
DELETE FROM sqlite_sequence WHERE name IN ('tests','contests');
INSERT INTO sqlite_sequence SELECT * FROM saved_marks ORDER BY rowid;
DROP TABLE saved_marks;
DROP TABLE saved_tests;
DROP TABLE saved_versions;
DROP TABLE saved_contests;

-- A numbered payment with its own external id and display data. A missing
-- historical payer stays missing, even when its campaign is later removed.
CREATE TABLE payments (
    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id INTEGER NOT NULL REFERENCES tests,
    version INTEGER,
    actor TEXT NOT NULL,
    kind TEXT NOT NULL,
    record TEXT NOT NULL,
    external_key TEXT UNIQUE,
    created_at NOT NULL,
    event_id INTEGER UNIQUE,
    UNIQUE(test_id,version)
);

CREATE TRIGGER tests_no_import BEFORE INSERT ON tests WHEN NEW.origin='import'
BEGIN
    SELECT RAISE(ABORT, 'cannot import during play');
END;
CREATE TRIGGER tests_keep_origin BEFORE UPDATE OF origin ON tests WHEN NEW.origin<>OLD.origin
BEGIN
    SELECT RAISE(ABORT, 'cannot change origin');
END;
CREATE TRIGGER test_versions_no_import BEFORE INSERT ON test_versions WHEN NEW.origin='import'
BEGIN
    SELECT RAISE(ABORT, 'cannot import during play');
END;
CREATE TRIGGER test_versions_keep_origin BEFORE UPDATE OF origin ON test_versions WHEN NEW.origin<>OLD.origin
BEGIN
    SELECT RAISE(ABORT, 'cannot change origin');
END;
CREATE TRIGGER contests_no_import BEFORE INSERT ON contests WHEN NEW.origin='import'
BEGIN
    SELECT RAISE(ABORT, 'cannot import during play');
END;
CREATE TRIGGER contests_keep_origin BEFORE UPDATE OF origin ON contests WHEN NEW.origin<>OLD.origin
BEGIN
    SELECT RAISE(ABORT, 'cannot change origin');
END;

CREATE TRIGGER tests_parent BEFORE INSERT ON tests
WHEN NEW.parent_test_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM tests WHERE test_id=NEW.parent_test_id AND parent_test_id IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'a child test must reference an original test');
END;
CREATE TRIGGER tests_permanent BEFORE DELETE ON tests WHEN OLD.permanent
BEGIN
    SELECT RAISE(ABORT, 'tests are permanent');
END;
CREATE TRIGGER tests_keep BEFORE UPDATE ON tests WHEN OLD.permanent AND (
    NEW.test_id IS NOT OLD.test_id
    OR NEW.request IS NOT OLD.request
    OR NEW.roller IS NOT OLD.roller
    OR NEW.subject IS NOT OLD.subject
    OR NEW.label IS NOT OLD.label
    OR NEW.channel IS NOT OLD.channel
    OR NEW.rules_version IS NOT OLD.rules_version
    OR NEW.replaces IS NOT OLD.replaces
    OR NEW.post IS NOT OLD.post
    OR NEW.last_roll_or_choice_at IS NOT OLD.last_roll_or_choice_at
    OR NEW.created_at IS NOT OLD.created_at
    OR NEW.parent_test_id IS NOT OLD.parent_test_id
    OR NEW.visibility IS NOT OLD.visibility
    OR NEW.local_channel IS NOT OLD.local_channel
    OR NEW.permanent IS NOT OLD.permanent
    OR (OLD.contest_id IS NOT NULL AND NEW.contest_id IS NOT OLD.contest_id)
    OR (NEW.campaign_id IS NOT NULL AND NEW.campaign_id IS NOT OLD.campaign_id)
    OR ((NEW.character_id IS NOT OLD.character_id OR NEW.typed_name IS NOT OLD.typed_name
         OR NEW.was_character IS NOT OLD.was_character)
        AND NOT (OLD.character_id IS NOT NULL AND NEW.character_id IS NULL AND NEW.was_character)))
BEGIN
    SELECT RAISE(ABORT, 'the original test is permanent');
END;
CREATE TRIGGER tests_no_replace BEFORE INSERT ON tests
WHEN EXISTS (SELECT 1 FROM tests WHERE test_id=NEW.test_id AND permanent)
BEGIN
    SELECT RAISE(ABORT, 'the original test is permanent');
END;
CREATE TRIGGER versions_no_replace BEFORE INSERT ON test_versions
WHEN EXISTS (SELECT 1 FROM test_versions v JOIN tests t USING(test_id)
             WHERE v.rowid=NEW.rowid AND t.permanent)
  OR (EXISTS (SELECT 1 FROM tests WHERE test_id=NEW.test_id AND permanent)
      AND EXISTS (SELECT 1 FROM test_versions WHERE test_id=NEW.test_id AND version=NEW.version))
BEGIN
    SELECT RAISE(ABORT, 'the original test is permanent');
END;
CREATE TRIGGER versions_no_update BEFORE UPDATE ON test_versions
WHEN EXISTS (SELECT 1 FROM tests WHERE test_id=OLD.test_id AND permanent)
BEGIN
    SELECT RAISE(ABORT, 'the original test is permanent');
END;
CREATE TRIGGER payments_no_update BEFORE UPDATE ON payments
BEGIN
    SELECT RAISE(ABORT, 'payments are append-only');
END;
CREATE TRIGGER versions_no_delete BEFORE DELETE ON test_versions
WHEN EXISTS (SELECT 1 FROM tests WHERE test_id=OLD.test_id AND permanent)
BEGIN
    SELECT RAISE(ABORT, 'the original test is permanent');
END;
CREATE TRIGGER payments_no_delete BEFORE DELETE ON payments
BEGIN
    SELECT RAISE(ABORT, 'payments are append-only');
END;
CREATE TRIGGER payments_no_replace BEFORE INSERT ON payments
WHEN EXISTS (SELECT 1 FROM payments WHERE payment_id=NEW.payment_id OR external_key=NEW.external_key
             OR event_id=NEW.event_id OR (test_id=NEW.test_id AND version=NEW.version))
BEGIN
    SELECT RAISE(ABORT, 'payments are append-only');
END;
