-- atomic batch
-- Keep issued numbers, including a removed high-water row. No affinity on
-- created_at: retain both integer clocks and exact text, including fractions.
CREATE TEMP TABLE saved_events AS SELECT * FROM events;
CREATE TEMP TABLE event_clock AS SELECT seq FROM sqlite_sequence WHERE name='events';
-- SQLite numbers references in reverse declaration order. The new last
-- reference shifts all three self-references by one.
UPDATE temp.migration_orphans SET fkid=fkid+1 WHERE child='events' AND parent='events';
DROP TABLE events;
CREATE TABLE events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    request TEXT,
    action INTEGER REFERENCES events,
    kind TEXT NOT NULL,
    character_id INTEGER,
    actor TEXT NOT NULL,
    authority TEXT,
    reason TEXT,
    lines TEXT NOT NULL,
    follows INTEGER REFERENCES events,
    reads TEXT,
    reverts INTEGER REFERENCES events,
    pays TEXT,
    paid_test_id INTEGER,
    paid_version INTEGER,
    created_at NOT NULL,
    campaign_id INTEGER REFERENCES campaign_records ON DELETE CASCADE,
    quiet INTEGER NOT NULL DEFAULT 0 CHECK (quiet IN (0,1)),
    ref INTEGER,
    origin TEXT NOT NULL DEFAULT 'action' CHECK (origin IN ('action','import')),
    reason_given INTEGER NOT NULL DEFAULT 1 CHECK (reason_given IN (0,1)),
    CHECK (origin='import' OR (request IS NOT NULL AND authority IS NOT NULL
                              AND reason IS NOT NULL AND reads IS NOT NULL))
);
INSERT INTO events(event_id, request, action, kind, character_id, actor, authority, reason, lines,
                   follows, reads, reverts, pays, paid_test_id, paid_version, created_at)
SELECT * FROM saved_events;
UPDATE sqlite_sequence SET seq=max(seq,coalesce((SELECT seq FROM event_clock),0)) WHERE name='events';
DROP TABLE saved_events;
DROP TABLE event_clock;
CREATE INDEX events_request ON events(request);
CREATE INDEX events_reverts ON events(reverts);
CREATE INDEX events_payment ON events(paid_test_id, paid_version);
CREATE INDEX events_campaign ON events(campaign_id, event_id);
CREATE INDEX events_kind ON events(campaign_id, character_id, kind, event_id);
CREATE INDEX events_character ON events(campaign_id, character_id, event_id);
CREATE INDEX events_reference ON events(kind, ref, campaign_id);
CREATE INDEX events_quiet ON events(event_id) WHERE quiet=1;

CREATE TABLE event_reversals (
    event_id INTEGER PRIMARY KEY REFERENCES events ON DELETE CASCADE,
    reversed_by INTEGER NOT NULL REFERENCES events
);
CREATE INDEX reversal_group ON event_reversals(reversed_by);
-- Leave even malformed claims intact. Only existing targets get a
-- back-link, to the earliest claimant if several name the same target.
INSERT INTO event_reversals
SELECT e.reverts, min(e.event_id) FROM events e JOIN events t ON t.event_id=e.reverts
GROUP BY e.reverts;

CREATE TABLE event_notes (
    event_id INTEGER NOT NULL REFERENCES events ON DELETE CASCADE,
    key TEXT NOT NULL,
    value INTEGER NOT NULL,
    PRIMARY KEY (event_id, key)
) WITHOUT ROWID;
CREATE INDEX notes_by_value ON event_notes(key, value);

CREATE TRIGGER events_no_import BEFORE INSERT ON events WHEN NEW.origin = 'import'
BEGIN
    SELECT RAISE(ABORT, 'cannot import during play');
END;
CREATE TRIGGER events_keep_origin BEFORE UPDATE OF origin ON events WHEN NEW.origin<>OLD.origin
BEGIN
    SELECT RAISE(ABORT, 'cannot change origin');
END;
CREATE TRIGGER event_reversals_no_insert BEFORE INSERT ON event_reversals WHEN EXISTS (SELECT 1 FROM event_reversals WHERE event_id=NEW.event_id)
BEGIN
    SELECT RAISE(ABORT, 'event_reversals is append-only');
END;
CREATE TRIGGER event_reversals_no_update BEFORE UPDATE ON event_reversals
BEGIN
    SELECT RAISE(ABORT, 'event_reversals is append-only');
END;
CREATE TRIGGER event_reversals_no_delete BEFORE DELETE ON event_reversals
WHEN EXISTS (SELECT 1 FROM events WHERE event_id=OLD.event_id)
BEGIN
    SELECT RAISE(ABORT, 'event_reversals is append-only');
END;
CREATE TRIGGER event_notes_no_insert BEFORE INSERT ON event_notes WHEN EXISTS (SELECT 1 FROM event_notes WHERE event_id=NEW.event_id AND key=NEW.key)
BEGIN
    SELECT RAISE(ABORT, 'event_notes is append-only');
END;
CREATE TRIGGER event_notes_no_update BEFORE UPDATE ON event_notes
BEGIN
    SELECT RAISE(ABORT, 'event_notes is append-only');
END;
CREATE TRIGGER event_notes_no_delete BEFORE DELETE ON event_notes
WHEN EXISTS (SELECT 1 FROM events WHERE event_id=OLD.event_id)
BEGIN
    SELECT RAISE(ABORT, 'event_notes is append-only');
END;

-- An action may annotate its own events and those it is reversing.
CREATE TRIGGER notes_in_action BEFORE INSERT ON event_notes
WHEN NOT EXISTS (
    SELECT 1 FROM events WHERE request=history_request() AND event_id IN (
        NEW.event_id, (SELECT reversed_by FROM event_reversals WHERE event_id=NEW.event_id)
    )
)
BEGIN
    SELECT RAISE(ABORT, 'note outside writing action');
END;

-- Adopt the existing delivery queue in place, including pending messages.
CREATE TABLE IF NOT EXISTS sheet_outbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            interaction_id TEXT,
            channel_id TEXT,
            actor_id TEXT NOT NULL,
            investigator_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            field TEXT NOT NULL,
            detail TEXT,
            skill_names TEXT,
            old_value, new_value, maximum INTEGER,
            history_id INTEGER,
            attack TEXT,
            reason TEXT,
            language TEXT,
            delivery TEXT NOT NULL CHECK(delivery IN ('pending','quiet','claimed','public','private','offline','unchanged')),
            late INTEGER NOT NULL DEFAULT 0
        , created_at INTEGER NOT NULL DEFAULT 0);

CREATE INDEX IF NOT EXISTS sheet_pending ON sheet_outbox(channel_id, interaction_id) WHERE delivery='pending';

CREATE INDEX IF NOT EXISTS sheet_request ON sheet_outbox(interaction_id);

CREATE INDEX IF NOT EXISTS sheet_attack ON sheet_outbox(attack) WHERE attack IS NOT NULL;

CREATE INDEX IF NOT EXISTS report_deliveries ON sheet_outbox(channel_id, created_at) WHERE delivery IN ('pending','private');

CREATE INDEX IF NOT EXISTS report_sheet_changes ON sheet_outbox(channel_id, id)
    WHERE delivery IN ('public','claimed');
