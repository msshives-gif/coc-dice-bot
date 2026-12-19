PRAGMA foreign_keys = ON;
-- 124: sweep O, the other names an occupation is found by ("Dilettante", "Author", "Big Game Hunter": the books'
-- names for entries the catalogue lists under another). JSON list of names, written by
-- cocbot.occupations.catalogue.sync_all from the catalogue files; '[]' for none and for homebrew. Additive only.

BEGIN;

ALTER TABLE occupations ADD COLUMN aliases_json TEXT NOT NULL DEFAULT '[]';

COMMIT;
