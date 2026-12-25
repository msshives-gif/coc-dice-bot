-- atomic batch
-- One answer or preview field at a time. No navigation state.
CREATE TABLE im_details (
    character_id INTEGER REFERENCES im_creation ON DELETE CASCADE,
    section TEXT,
    field TEXT,
    value TEXT NOT NULL,
    PRIMARY KEY(character_id,section,field)
) STRICT;

CREATE TABLE im_purchases (
    character_id INTEGER REFERENCES im_creation ON DELETE CASCADE,
    ordinal INTEGER,
    name TEXT NOT NULL,
    cost INTEGER NOT NULL CHECK(cost > 0),
    limited INTEGER NOT NULL CHECK(limited IN (0,1)),
    PRIMARY KEY(character_id,ordinal)
) STRICT;
