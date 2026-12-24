-- atomic batch
-- Addresses are delivery metadata. Even a permanent reading can acquire a post.
CREATE TABLE posts (
    about_kind TEXT NOT NULL,
    about_id INTEGER NOT NULL,
    side INTEGER NOT NULL CHECK (side >= 0),
    destination TEXT,
    part INTEGER NOT NULL CHECK (part >= 0),
    message_id TEXT NOT NULL,
    private INTEGER NOT NULL CHECK (private IN (0,1)),
    context TEXT,
    PRIMARY KEY (about_kind, about_id, side, destination, part, private)
);

-- All three older columns addressed public messages only. Use the columns shared
-- by 010 and 016, since installations can defer 016 to a later upgrade.
INSERT INTO posts(about_kind, about_id, side, destination, part, message_id, private)
SELECT 'test', test_id, 0, channel, 0, post, 0
FROM tests WHERE post IS NOT NULL
UNION ALL
SELECT 'contest', c.contest_id, 1, c.channel, 0, c.first_post, 0
FROM contests c WHERE c.first_post IS NOT NULL
UNION ALL
SELECT 'contest', c.contest_id, 2, c.channel, 0, c.second_post, 0
FROM contests c WHERE c.second_post IS NOT NULL;

-- A rollback can replace an existing message. Follow it only while the two
-- versions agreed on the old address. An independent newer address wins.
CREATE TRIGGER posts_follow_post AFTER UPDATE OF post ON tests
WHEN NEW.post IS NOT NULL AND OLD.post IS NOT NEW.post
BEGIN
    UPDATE posts SET message_id=NEW.post, context=NULL
    WHERE about_kind='test' AND about_id=NEW.test_id AND side=0 AND destination=NEW.channel
      AND part=0 AND private=0 AND message_id=OLD.post;
END;
CREATE TRIGGER posts_follow_first_post AFTER UPDATE OF first_post ON contests
WHEN NEW.first_post IS NOT NULL AND OLD.first_post IS NOT NEW.first_post
BEGIN
    UPDATE posts SET message_id=NEW.first_post, context=NULL
    WHERE about_kind='contest' AND about_id=NEW.contest_id AND side=1 AND destination=NEW.channel
      AND part=0 AND private=0 AND message_id=OLD.first_post;
END;
CREATE TRIGGER posts_follow_second_post AFTER UPDATE OF second_post ON contests
WHEN NEW.second_post IS NOT NULL AND OLD.second_post IS NOT NEW.second_post
BEGIN
    UPDATE posts SET message_id=NEW.second_post, context=NULL
    WHERE about_kind='contest' AND about_id=NEW.contest_id AND side=2 AND destination=NEW.channel
      AND part=0 AND private=0 AND message_id=OLD.second_post;
END;
