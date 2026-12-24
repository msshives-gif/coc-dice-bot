-- atomic batch

ALTER TABLE im_sheets ADD COLUMN xp_earned INTEGER NOT NULL DEFAULT 0 CHECK (xp_earned >= 0);
ALTER TABLE im_sheets ADD COLUMN xp_spent INTEGER NOT NULL DEFAULT 0 CHECK (xp_spent BETWEEN 0 AND xp_earned);

-- A permanent number within this sheet. Copies keep the same log and can undo independently.
CREATE TABLE im_xp_log (
    character_id INTEGER REFERENCES im_sheets ON DELETE CASCADE,
    entry INTEGER CHECK (entry > 0),
    event_id INTEGER NOT NULL REFERENCES events,
    target TEXT NOT NULL,
    label TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK (amount <> 0),
    previous INTEGER,
    current INTEGER,
    note TEXT NOT NULL,
    refund_of INTEGER,
    PRIMARY KEY (character_id, entry),
    UNIQUE (character_id, refund_of),
    FOREIGN KEY (character_id, refund_of) REFERENCES im_xp_log,
    CHECK (refund_of IS NULL OR refund_of < entry),
    CHECK (CASE WHEN target = '' THEN
        (amount > 0 AND refund_of IS NULL) OR (amount < 0 AND refund_of IS NOT NULL)
    ELSE
        (amount < 0 AND refund_of IS NULL) OR (amount > 0 AND refund_of IS NOT NULL)
    END)
) STRICT;

-- A reversal has the opposite sign from its original. Neither remains actionable.
CREATE VIEW im_xp_active AS
SELECT p.*
FROM im_xp_log p
WHERE p.refund_of IS NULL AND NOT EXISTS (
    SELECT 1 FROM im_xp_log u WHERE u.character_id = p.character_id AND u.refund_of = p.entry
);

-- Starting scores, granted training and manual expenses never enter the paid advance count.
CREATE VIEW im_advances AS
SELECT character_id, target, count(*) AS bought, max(entry) AS latest
FROM im_xp_active WHERE target NOT IN ('', 'manual')
GROUP BY character_id, target;
