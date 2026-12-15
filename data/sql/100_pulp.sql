PRAGMA foreign_keys = ON;
-- 100: Pulp Cthulhu ruleset support (docs/PULP.md).
-- The fork numbers its own migrations from 100 so they never collide with
-- upstream's next numbers. Additive only. Existing investigators keep ruleset
-- 'coc7e' (column from 006) and get no archetype, no core characteristic and
-- no talents. Existing skills get ruleset NULL (every ruleset); the six Pulp
-- skills are flagged 'pulp' and left out of standard 7e skill lists.
--
-- FROZEN from the first start of the bot: a database records version 100 once and never runs
-- this file again, so after that first start nothing here may change. Later schema changes go
-- in new migrations numbered 101 and up.

BEGIN;

ALTER TABLE investigators ADD COLUMN archetype_key TEXT;
ALTER TABLE investigators ADD COLUMN core_characteristic TEXT
  CHECK (core_characteristic IS NULL
         OR core_characteristic IN ('STR', 'CON', 'SIZ', 'DEX', 'APP', 'INT', 'POW', 'EDU'));
-- optional low-pulp hit points, (CON+SIZ)/10, per hero (docs/PULP.md 1.19)
ALTER TABLE investigators ADD COLUMN low_pulp_hp INTEGER NOT NULL DEFAULT 0
  CHECK (low_pulp_hp IN (0, 1));
-- number of pulp talents taken at creation, per hero (docs/PULP.md 1.8, 1.20; drafts only)
ALTER TABLE investigators ADD COLUMN creation_talents INTEGER NOT NULL DEFAULT 2
  CHECK (creation_talents BETWEEN 0 AND 4);
-- 1 while the core characteristic's value was there before that characteristic became the core
-- (an archetype or core chosen or changed over a filled value), so it was not rolled on the core
-- dice; cleared when the core value is next written by a roll, by entry, or kept on purpose.
-- A validated Pulp creation cannot finish while it is 1 (docs/PULP.md 1.3).
ALTER TABLE investigators ADD COLUMN core_pending INTEGER NOT NULL DEFAULT 0
  CHECK (core_pending IN (0, 1));

-- The application only writes known rulesets (cocbot.rulesets); the database holds to it too.
-- SQLite cannot add a CHECK to the existing column from 006, so two triggers do it.
CREATE TRIGGER IF NOT EXISTS trg_investigators_ruleset_insert
BEFORE INSERT ON investigators
FOR EACH ROW
WHEN NEW.ruleset NOT IN ('coc7e', 'pulp')
BEGIN
  SELECT RAISE(ABORT, 'unknown ruleset');
END;

CREATE TRIGGER IF NOT EXISTS trg_investigators_ruleset_update
BEFORE UPDATE OF ruleset ON investigators
FOR EACH ROW
WHEN NEW.ruleset NOT IN ('coc7e', 'pulp')
BEGIN
  SELECT RAISE(ABORT, 'unknown ruleset');
END;

-- Pulp talents and insane talents a hero has (keys from data/pulp).
CREATE TABLE IF NOT EXISTS investigator_talents (
  investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  talent_key      TEXT    NOT NULL,
  kind            TEXT    NOT NULL CHECK (kind IN ('pulp', 'insane')),
  source          TEXT    NOT NULL DEFAULT 'creation' CHECK (source IN ('creation', 'award', 'insanity')),
  note            TEXT,
  added_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY (investigator_id, talent_key)
);

-- Third creation budget: archetype points (docs/PULP.md 1.13).
ALTER TABLE investigator_skill_points ADD COLUMN archetype_points INTEGER NOT NULL DEFAULT 0
  CHECK (archetype_points BETWEEN 0 AND 999);

-- Skills only one ruleset uses: NULL = every ruleset (docs/PULP.md 1.16).
ALTER TABLE skill_defs ADD COLUMN ruleset TEXT CHECK (ruleset IS NULL OR ruleset IN ('coc7e', 'pulp'));

-- Pulp skills: Lore (01) and the five psychic skills (00), as in 002-005.
INSERT OR IGNORE INTO skill_categories(category_key) VALUES ('psychic');

INSERT OR IGNORE INTO skill_defs(key, category_key, ruleset) VALUES ('lore', 'special', 'pulp');
INSERT OR IGNORE INTO skill_defs(key, category_key, ruleset) VALUES ('clairvoyance', 'psychic', 'pulp');
INSERT OR IGNORE INTO skill_defs(key, category_key, ruleset) VALUES ('divination', 'psychic', 'pulp');
INSERT OR IGNORE INTO skill_defs(key, category_key, ruleset) VALUES ('medium', 'psychic', 'pulp');
INSERT OR IGNORE INTO skill_defs(key, category_key, ruleset) VALUES ('psychometry', 'psychic', 'pulp');
INSERT OR IGNORE INTO skill_defs(key, category_key, ruleset) VALUES ('telekinesis', 'psychic', 'pulp');

UPDATE skill_defs SET base = 1 WHERE key = 'lore';
UPDATE skill_defs SET base = 0 WHERE key = 'clairvoyance';
UPDATE skill_defs SET base = 0 WHERE key = 'divination';
UPDATE skill_defs SET base = 0 WHERE key = 'medium';
UPDATE skill_defs SET base = 0 WHERE key = 'psychometry';
UPDATE skill_defs SET base = 0 WHERE key = 'telekinesis';

INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Lore' FROM skill_defs WHERE key = 'lore' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Clairvoyance' FROM skill_defs WHERE key = 'clairvoyance' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Divination' FROM skill_defs WHERE key = 'divination' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Medium' FROM skill_defs WHERE key = 'medium' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Psychometry' FROM skill_defs WHERE key = 'psychometry' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Telekinesis' FROM skill_defs WHERE key = 'telekinesis' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '学识' FROM skill_defs WHERE key = 'lore' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '千里眼' FROM skill_defs WHERE key = 'clairvoyance' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '占卜' FROM skill_defs WHERE key = 'divination' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '灵媒' FROM skill_defs WHERE key = 'medium' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '触物感知' FROM skill_defs WHERE key = 'psychometry' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;
INSERT INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '念动力' FROM skill_defs WHERE key = 'telekinesis' ON CONFLICT(skill_id, lang) DO UPDATE SET name = excluded.name;

INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Lore', (SELECT skill_id FROM skill_defs WHERE key = 'lore'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'lore', (SELECT skill_id FROM skill_defs WHERE key = 'lore'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '学识', (SELECT skill_id FROM skill_defs WHERE key = 'lore'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Clairvoyance', (SELECT skill_id FROM skill_defs WHERE key = 'clairvoyance'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'clairvoyance', (SELECT skill_id FROM skill_defs WHERE key = 'clairvoyance'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '千里眼', (SELECT skill_id FROM skill_defs WHERE key = 'clairvoyance'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Divination', (SELECT skill_id FROM skill_defs WHERE key = 'divination'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'divination', (SELECT skill_id FROM skill_defs WHERE key = 'divination'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '占卜', (SELECT skill_id FROM skill_defs WHERE key = 'divination'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Medium', (SELECT skill_id FROM skill_defs WHERE key = 'medium'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'medium', (SELECT skill_id FROM skill_defs WHERE key = 'medium'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '灵媒', (SELECT skill_id FROM skill_defs WHERE key = 'medium'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Psychometry', (SELECT skill_id FROM skill_defs WHERE key = 'psychometry'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'psychometry', (SELECT skill_id FROM skill_defs WHERE key = 'psychometry'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '触物感知', (SELECT skill_id FROM skill_defs WHERE key = 'psychometry'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Telekinesis', (SELECT skill_id FROM skill_defs WHERE key = 'telekinesis'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'telekinesis', (SELECT skill_id FROM skill_defs WHERE key = 'telekinesis'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '念动力', (SELECT skill_id FROM skill_defs WHERE key = 'telekinesis'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '念力', (SELECT skill_id FROM skill_defs WHERE key = 'telekinesis'));

-- Pulp actions log (docs/PULP.md 2.2-2.6, 2.9; cocbot/pulp/service.py).
-- One row per Luck spend or Luck recovery a hero makes under the Pulp rules, in a campaign
-- (campaign Luck and hit points) or outside one (the personal sheet). Append-only like
-- roll_events: the only change allowed is the investigator or campaign reference becoming
-- NULL when that row is deleted (ON DELETE SET NULL).
-- A Keeper's campaign Luck recovery also writes one campaign-level row (kind
-- 'recover_luck_campaign', no investigator, no Luck values) holding the request, the event ids
-- of the participants' rows and who was skipped, so a replay returns the first result.

CREATE TABLE IF NOT EXISTS pulp_events (
  event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id         TEXT    NOT NULL,                -- who acted (owner, or the Keeper for a campaign recovery)
  investigator_id INTEGER REFERENCES investigators(investigator_id) ON DELETE SET NULL,
  campaign_id     INTEGER REFERENCES campaigns(campaign_id) ON DELETE SET NULL,
  kind            TEXT    NOT NULL CHECK (kind IN ('scratch', 'avoid_death', 'ignore_fumble', 'halve_sanity',
                                                   'stay_conscious', 'talent_spend', 'recover_luck',
                                                   'recover_luck_campaign', 'heal')),
  luck_before     INTEGER CHECK (luck_before IS NULL OR luck_before >= 0),
  luck_after      INTEGER CHECK (luck_after IS NULL OR luck_after >= 0),
  hp_before       INTEGER CHECK (hp_before IS NULL OR hp_before >= 0),
  hp_after        INTEGER CHECK (hp_after IS NULL OR hp_after >= 0),
  detail_json     TEXT    NOT NULL DEFAULT '{}',
  request_id      TEXT    UNIQUE,
  created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  -- Luck values are both set or both NULL, and NULL only on the campaign-level recovery row
  CHECK ((luck_before IS NULL) = (luck_after IS NULL)
         AND (kind = 'recover_luck_campaign') = (luck_before IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_pulp_events_investigator ON pulp_events(investigator_id, event_id);
CREATE INDEX IF NOT EXISTS idx_pulp_events_campaign ON pulp_events(campaign_id, event_id);

CREATE TRIGGER IF NOT EXISTS trg_pulp_events_no_update
BEFORE UPDATE ON pulp_events
FOR EACH ROW
WHEN NEW.event_id IS NOT OLD.event_id OR NEW.user_id IS NOT OLD.user_id OR NEW.kind IS NOT OLD.kind
  OR NEW.luck_before IS NOT OLD.luck_before OR NEW.luck_after IS NOT OLD.luck_after
  OR NEW.hp_before IS NOT OLD.hp_before OR NEW.hp_after IS NOT OLD.hp_after
  OR NEW.detail_json IS NOT OLD.detail_json OR NEW.request_id IS NOT OLD.request_id
  OR NEW.created_at IS NOT OLD.created_at
  OR (NEW.investigator_id IS NOT OLD.investigator_id AND NEW.investigator_id IS NOT NULL)
  OR (NEW.campaign_id IS NOT OLD.campaign_id AND NEW.campaign_id IS NOT NULL)
BEGIN
  SELECT RAISE(ABORT, 'pulp events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_pulp_events_no_delete
BEFORE DELETE ON pulp_events
BEGIN
  SELECT RAISE(ABORT, 'pulp events are append-only');
END;

COMMIT;
