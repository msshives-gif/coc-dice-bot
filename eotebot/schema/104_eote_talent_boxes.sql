BEGIN IMMEDIATE;

ALTER TABLE eote_talents ADD COLUMN code TEXT;
ALTER TABLE eote_talents ADD COLUMN spec TEXT;
ALTER TABLE eote_talents ADD COLUMN box INTEGER CHECK(box IS NULL OR box BETWEEN 1 AND 20);
CREATE UNIQUE INDEX eote_box_once ON eote_talents(character_id, spec, box) WHERE box IS NOT NULL;

COMMIT;
