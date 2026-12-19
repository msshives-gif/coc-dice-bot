PRAGMA foreign_keys = ON;
-- 115 (lane X): the optional experienced-investigator packages (Investigator Handbook pp. 61-62; docs/PULP.md
-- "Experience packages"; cocbot.characters.experience). The package an investigator took (NULL: none), what it rolled
-- and was given (JSON: the War variant, the Sanity roll of each package taken on this investigator so a second take
-- reuses it, the agreed Cthulhu Mythos and "believer"), the starting Sanity it takes away while current Sanity is
-- still the starting value, and a fourth kind of creation points spent only on the package's skills.
-- Additive only: every existing investigator gets no package, 0 and NULL; no table is rebuilt.

BEGIN;

ALTER TABLE investigators ADD COLUMN experience_package TEXT;
ALTER TABLE investigators ADD COLUMN experience_json TEXT;
ALTER TABLE investigators ADD COLUMN experience_san INTEGER NOT NULL DEFAULT 0 CHECK (experience_san BETWEEN 0 AND 99);
ALTER TABLE investigator_skill_points ADD COLUMN package_points INTEGER NOT NULL DEFAULT 0
  CHECK (package_points BETWEEN 0 AND 999);

COMMIT;
