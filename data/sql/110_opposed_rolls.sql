PRAGMA foreign_keys = ON;
-- 110 (lane Po): opposed rolls. The roll that starts one stores its own roll_id in opposed_of; the roll that answers
-- it stores the starter's. One answer per opposed roll: the writer decides it in the transaction that stores the
-- answer, and the unique index refuses a second one. Additive only; NULL on every roll before this migration.

BEGIN;

ALTER TABLE rolls ADD COLUMN opposed_of INTEGER REFERENCES rolls(roll_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_rolls_opposed_answer ON rolls(opposed_of)
  WHERE opposed_of IS NOT NULL AND opposed_of <> roll_id;

COMMIT;
