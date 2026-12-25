-- atomic batch
-- No row means ordinary entry. Handoff leaves the draft unfinished for the normal editor.
CREATE TABLE im_creation (
    character_id INTEGER PRIMARY KEY REFERENCES im_sheets ON DELETE CASCADE,
    guided_revision INTEGER NOT NULL DEFAULT 0,
    reminders TEXT NOT NULL DEFAULT '',
    handed INTEGER NOT NULL DEFAULT 0 CHECK(handed IN (0,1))
) STRICT;

CREATE TABLE im_steps (
    character_id INTEGER REFERENCES im_creation ON DELETE CASCADE,
    step TEXT,
    method TEXT NOT NULL DEFAULT '',
    xp INTEGER NOT NULL DEFAULT 0 CHECK(xp >= 0),
    choice TEXT NOT NULL DEFAULT '',
    duty TEXT NOT NULL DEFAULT '',
    complete INTEGER NOT NULL DEFAULT 0 CHECK(complete IN (0,1)),
    influence TEXT NOT NULL DEFAULT '',
    level INTEGER NOT NULL DEFAULT 0,
    reminders TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(character_id,step)
) STRICT;

CREATE TABLE im_parts (
    character_id INTEGER,
    step TEXT,
    short_name TEXT,
    amount INTEGER NOT NULL CHECK(amount > 0),
    PRIMARY KEY(character_id,step,short_name),
    FOREIGN KEY(character_id,step) REFERENCES im_steps ON DELETE CASCADE
) STRICT;

CREATE TABLE im_picks (
    character_id INTEGER,
    step TEXT,
    slot INTEGER,
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    option TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(character_id,step,slot),
    FOREIGN KEY(character_id,step) REFERENCES im_steps ON DELETE CASCADE
) STRICT;

-- Keep the dice through a change of mind. The table can still read a roll after a failed public send.
CREATE TABLE im_creation_rolls (
    character_id INTEGER REFERENCES im_creation ON DELETE CASCADE,
    ordinal INTEGER,
    step TEXT NOT NULL,
    label TEXT NOT NULL,
    dice TEXT NOT NULL,
    result TEXT NOT NULL,
    chart TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(character_id,ordinal)
) STRICT;
