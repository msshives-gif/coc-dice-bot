BEGIN IMMEDIATE;

ALTER TABLE eote_sheets ADD COLUMN armour_add INTEGER NOT NULL DEFAULT 0 CHECK(armour_add IN (0,1));
ALTER TABLE eote_weapons ADD COLUMN notices TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(notices) AND json_type(notices)='array');

COMMIT;
