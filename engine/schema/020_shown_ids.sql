-- A separate transaction after 019, including when 016 waits for a game import.
BEGIN IMMEDIATE;
ALTER TABLE tests ADD COLUMN shown_id TEXT;
CREATE UNIQUE INDEX tests_shown_id ON tests(shown_id);

-- A previous build can still insert rows. Remember how far this build allocated.
CREATE TABLE roll_counter (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    public_number INTEGER NOT NULL,
    last_test INTEGER NOT NULL
);
INSERT INTO roll_counter SELECT 1, mark, mark FROM
    (SELECT coalesce((SELECT seq FROM sqlite_sequence WHERE name='tests'), 0) AS mark);

DROP TRIGGER tests_keep;
CREATE TRIGGER tests_keep BEFORE UPDATE ON tests WHEN OLD.permanent AND (
    NEW.test_id IS NOT OLD.test_id
    OR NEW.request IS NOT OLD.request
    OR NEW.roller IS NOT OLD.roller
    OR NEW.subject IS NOT OLD.subject
    OR NEW.shown_id IS NOT OLD.shown_id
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
