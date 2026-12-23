-- atomic batch
CREATE TEMP TABLE empty_questions (occupied INTEGER CHECK (occupied = 0));
INSERT INTO empty_questions SELECT EXISTS (SELECT 1 FROM question_records);
DROP TABLE empty_questions;

-- Keep opaque snapshots, loose links (including deleted subjects) and exact dates.
INSERT INTO question_records (
    question_id, kind, campaign_id, character_id, test_id, object_id, event_id, condition_id, episode_id,
    channel_id, message_id, audience, user_id, snapshot, asked_at, status, answer, answered_by, ended_at
)
SELECT question_id, kind, campaign_id, investigator_id, roll_id, damage_id, event_id, condition_id, bout_id,
       channel_id, message_id, audience, user_id, snapshot, asked_at, status, answer, answered_by, ended_at
FROM questions ORDER BY question_id;

UPDATE sqlite_sequence SET seq=max(seq, coalesce(
    (SELECT seq FROM sqlite_sequence WHERE name='questions'), 0)) WHERE name='question_records';
INSERT INTO sqlite_sequence(name,seq)
SELECT 'question_records',seq FROM sqlite_sequence WHERE name='questions'
    AND NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name='question_records');

-- An empty copy creates a zero mark. Restore reserves a number even for that mark.
DELETE FROM sqlite_sequence WHERE name='question_records' AND seq=0
    AND NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name='questions')
    AND NOT EXISTS (SELECT 1 FROM question_records);

DROP TABLE questions;
CREATE VIEW questions AS
SELECT question_id, kind, campaign_id, character_id AS investigator_id, test_id AS roll_id,
       object_id AS damage_id, event_id, condition_id, episode_id AS bout_id, channel_id, message_id,
       audience, user_id, snapshot, asked_at, status, answer, answered_by, ended_at
FROM question_records;
