PRAGMA foreign_keys = ON;
-- 109 (lane Rs3): a Sanity roll's loss, entered by the Keeper from the roll's "Sanity loss" button, is stored on the
-- roll it was entered for (JSON: what was typed, the dice, the loss, SAN before and after, who entered it and when).
-- A roll with a stored loss takes no second one: the writer decides that in the transaction that writes the loss.
-- Additive only; NULL on every roll before this migration.

BEGIN;

ALTER TABLE rolls ADD COLUMN sanity_loss_json TEXT;

COMMIT;
