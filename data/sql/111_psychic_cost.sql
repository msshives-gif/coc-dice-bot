PRAGMA foreign_keys = ON;
-- 111 (lane Np): the magic-point cost of a psychic power, paid from a psychic check's "Pay the cost" button, is stored
-- on the roll it was paid for (JSON: the cost's dice or the amount entered, the cost, MP before and after, what is
-- still owed, who paid and when). A roll with a stored cost takes no second one: the writer decides that in the
-- transaction that lowers the magic points. Additive only; NULL on every roll before this migration.

BEGIN;

ALTER TABLE rolls ADD COLUMN psychic_cost_json TEXT;

COMMIT;
