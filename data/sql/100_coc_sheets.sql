-- atomic batch
-- Preserve pre-existing violations across the two renames. The selection
-- now references the identity, while other children reference the sheet.
UPDATE temp.migration_orphans SET child='active_characters', parent='characters'
WHERE child='active_investigators' AND parent='investigators';
UPDATE temp.migration_orphans SET child='coc_sheets' WHERE child='investigators';
UPDATE temp.migration_orphans SET parent='coc_sheets' WHERE parent='investigators';

-- Fail before copying into an occupied identity space, even if numbers don't overlap.
CREATE TEMP TABLE empty_target (occupied INTEGER CHECK (occupied = 0));
INSERT INTO empty_target SELECT EXISTS (SELECT 1 FROM characters)
    OR EXISTS (SELECT 1 FROM active_characters);
DROP TABLE empty_target;

INSERT INTO characters(character_id, owner, name, variant)
SELECT investigator_id, owner_user_id, name, ruleset FROM investigators ORDER BY investigator_id;
-- The highest issued number may have been deleted. Keep it even on an empty collection.
UPDATE sqlite_sequence SET seq=max(seq, coalesce(
    (SELECT seq FROM sqlite_sequence WHERE name='investigators'), 0)) WHERE name='characters';
INSERT INTO sqlite_sequence(name, seq)
SELECT 'characters', seq FROM sqlite_sequence WHERE name='investigators'
    AND NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name='characters');

INSERT INTO active_characters(rowid, user_id, scope, character_id, updated_at)
SELECT rowid, user_id, scope, investigator_id, updated_at FROM active_investigators ORDER BY rowid;
DROP TABLE active_investigators;
DROP TRIGGER trg_investigators_archive_clears_active;
DROP TRIGGER trg_campaign_investigators_owner;

-- Let SQLite retarget the child keys and their ready checks. Rebuild only the parent,
-- with enforcement suspended by the runner until the complete batch has been checked.
ALTER TABLE investigators RENAME TO coc_sheets;
CREATE TEMP TABLE sheet_data AS SELECT
       investigator_id, status, occupation, age, pronouns, residence, birthplace, char_str, char_con,
       char_siz, char_dex, char_app, char_int, char_pow, char_edu, luck, hp_current, mp_current,
       san_current, creation_step, notes, created_at, updated_at, archived_at, status_before_archive,
       occupation_id, creation_validated, skill_point_stat, archetype_key, core_characteristic,
       low_pulp_hp, creation_talents, core_pending, char_rolls, creation_notes, rev, creation_campaign_id,
       backstory, my_story, gear, portrait_url, cash, assets, own_language, experience_package,
       experience_json, experience_san, luck_starting, age_band, armour, key_connection, san_starting,
       imported_sheet, quick_skills, believer
FROM coc_sheets;
DROP TABLE coc_sheets;

CREATE TABLE coc_sheets (
  investigator_id INTEGER PRIMARY KEY REFERENCES characters(character_id) ON DELETE CASCADE,
  status          TEXT    NOT NULL DEFAULT 'draft'
                          CHECK (status IN ('draft', 'ready', 'archived')),

  -- Biography
  occupation      TEXT,
  age             INTEGER CHECK (age IS NULL OR age BETWEEN 1 AND 150),
  pronouns        TEXT,
  residence       TEXT,
  birthplace      TEXT,

  -- Characteristics (NULL = not yet entered; drafts may be partial)
  char_str        INTEGER CHECK (char_str IS NULL OR char_str BETWEEN 0 AND 999),
  char_con        INTEGER CHECK (char_con IS NULL OR char_con BETWEEN 0 AND 999),
  char_siz        INTEGER CHECK (char_siz IS NULL OR char_siz BETWEEN 0 AND 999),
  char_dex        INTEGER CHECK (char_dex IS NULL OR char_dex BETWEEN 0 AND 999),
  char_app        INTEGER CHECK (char_app IS NULL OR char_app BETWEEN 0 AND 999),
  char_int        INTEGER CHECK (char_int IS NULL OR char_int BETWEEN 0 AND 999),
  char_pow        INTEGER CHECK (char_pow IS NULL OR char_pow BETWEEN 0 AND 999),
  char_edu        INTEGER CHECK (char_edu IS NULL OR char_edu BETWEEN 0 AND 999),
  luck            INTEGER CHECK (luck IS NULL OR luck BETWEEN 0 AND 999),

  -- Tracked resources. NULL means "at the rules-derived maximum/starting value",
  -- so they follow characteristic edits until the character takes damage etc.
  hp_current      INTEGER,
  mp_current      INTEGER,
  san_current     INTEGER,

  creation_step   TEXT,               -- resumable creation wizard position
  notes           TEXT,
  created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  archived_at     TEXT
, status_before_archive TEXT
  CHECK (status_before_archive IS NULL OR status_before_archive IN ('draft', 'ready')), occupation_id INTEGER REFERENCES occupations(occupation_id), creation_validated INTEGER NOT NULL DEFAULT 0
  CHECK (creation_validated IN (0, 1)), skill_point_stat TEXT
  CHECK (skill_point_stat IS NULL OR skill_point_stat IN ('STR','CON','SIZ','DEX','APP','INT','POW','EDU')), archetype_key TEXT, core_characteristic TEXT
  CHECK (core_characteristic IS NULL
         OR core_characteristic IN ('STR', 'CON', 'SIZ', 'DEX', 'APP', 'INT', 'POW', 'EDU')), low_pulp_hp INTEGER NOT NULL DEFAULT 0
  CHECK (low_pulp_hp IN (0, 1)), creation_talents INTEGER NOT NULL DEFAULT 2
  CHECK (creation_talents BETWEEN 0 AND 4), core_pending INTEGER NOT NULL DEFAULT 0
  CHECK (core_pending IN (0, 1)), char_rolls TEXT, creation_notes TEXT, rev INTEGER NOT NULL DEFAULT 0, creation_campaign_id INTEGER REFERENCES campaigns(campaign_id) ON DELETE SET NULL, backstory TEXT, my_story TEXT, gear TEXT, portrait_url TEXT, cash TEXT, assets TEXT, own_language TEXT, experience_package TEXT, experience_json TEXT, experience_san INTEGER NOT NULL DEFAULT 0 CHECK (experience_san BETWEEN 0 AND 99), luck_starting INTEGER CHECK (luck_starting IS NULL OR luck_starting BETWEEN 0 AND 999), age_band TEXT, armour INTEGER CHECK (armour IS NULL OR armour BETWEEN 0 AND 99), key_connection TEXT, san_starting INTEGER CHECK (san_starting IS NULL OR san_starting BETWEEN 0 AND 999), imported_sheet TEXT CHECK (imported_sheet IS NULL OR length(imported_sheet) <= 20000), quick_skills INTEGER CHECK (quick_skills IS NULL OR quick_skills IN (0, 1)), believer INTEGER NOT NULL DEFAULT 1 CHECK (believer IN (0,1)));

INSERT INTO coc_sheets SELECT * FROM sheet_data;
DROP TABLE sheet_data;

CREATE VIEW investigators AS
SELECT s.investigator_id, c.owner AS owner_user_id, c.name, s.status, c.variant AS ruleset, s.occupation, s.age,
       s.pronouns, s.residence, s.birthplace, s.char_str, s.char_con, s.char_siz, s.char_dex, s.char_app,
       s.char_int, s.char_pow, s.char_edu, s.luck, s.hp_current, s.mp_current, s.san_current,
       s.creation_step, s.notes, s.created_at, s.updated_at, s.archived_at, s.status_before_archive,
       s.occupation_id, s.creation_validated, s.skill_point_stat, s.archetype_key, s.core_characteristic,
       s.low_pulp_hp, s.creation_talents, s.core_pending, s.char_rolls, s.creation_notes, s.rev,
       s.creation_campaign_id, s.backstory, s.my_story, s.gear, s.portrait_url, s.cash, s.assets,
       s.own_language, s.experience_package, s.experience_json, s.experience_san, s.luck_starting,
       s.age_band, s.armour, s.key_connection, s.san_starting, s.imported_sheet, s.quick_skills,
       s.believer
FROM coc_sheets s JOIN characters c ON c.character_id=s.investigator_id;

CREATE VIEW active_investigators AS
SELECT user_id, scope, character_id AS investigator_id, updated_at FROM active_characters;

CREATE TRIGGER trg_campaign_investigators_owner
BEFORE INSERT ON campaign_investigators
FOR EACH ROW
WHEN NOT EXISTS (SELECT 1 FROM investigators i
                 WHERE i.investigator_id = NEW.investigator_id AND i.owner_user_id = NEW.user_id)
BEGIN
  SELECT RAISE(ABORT, 'campaign participant must own the investigator');
END;

CREATE TRIGGER active_scope_insert BEFORE INSERT ON active_characters
WHEN NEW.scope <> 'global' AND NEW.scope NOT LIKE 'guild:%' AND NEW.scope NOT LIKE 'campaign:%'
BEGIN
  SELECT RAISE(ABORT, 'CHECK constraint failed: scope = ''global'' OR scope LIKE ''guild:%'' OR scope LIKE ''campaign:%''');
END;

CREATE TRIGGER trg_active_characters_owner_ins
BEFORE INSERT ON active_characters
FOR EACH ROW
WHEN NOT EXISTS (
  SELECT 1 FROM investigators i
  WHERE i.investigator_id = NEW.character_id
    AND i.owner_user_id = NEW.user_id
    AND i.status <> 'archived'
)
BEGIN
  SELECT RAISE(ABORT, 'active investigator must be owned by the user and not archived');
END;

CREATE TRIGGER active_scope_update BEFORE UPDATE ON active_characters
WHEN NEW.scope <> 'global' AND NEW.scope NOT LIKE 'guild:%' AND NEW.scope NOT LIKE 'campaign:%'
BEGIN
  SELECT RAISE(ABORT, 'CHECK constraint failed: scope = ''global'' OR scope LIKE ''guild:%'' OR scope LIKE ''campaign:%''');
END;

CREATE TRIGGER trg_active_characters_owner_upd
BEFORE UPDATE ON active_characters
FOR EACH ROW
WHEN NOT EXISTS (
  SELECT 1 FROM investigators i
  WHERE i.investigator_id = NEW.character_id
    AND i.owner_user_id = NEW.user_id
    AND i.status <> 'archived'
)
BEGIN
  SELECT RAISE(ABORT, 'active investigator must be owned by the user and not archived');
END;

CREATE TRIGGER trg_investigators_archive_clears_active
AFTER UPDATE OF status ON coc_sheets
FOR EACH ROW
WHEN NEW.status = 'archived'
BEGIN
  DELETE FROM active_characters WHERE character_id = NEW.investigator_id;
END;

CREATE TRIGGER character_name_insert BEFORE INSERT ON characters
WHEN length(trim(NEW.name)) NOT BETWEEN 1 AND 64
BEGIN
  SELECT RAISE(ABORT, 'CHECK constraint failed: length(trim(name)) BETWEEN 1 AND 64');
END;

CREATE TRIGGER trg_investigators_ruleset_insert BEFORE INSERT ON characters
WHEN NEW.variant NOT IN ('coc7e', 'pulp')
BEGIN
  SELECT RAISE(ABORT, 'unknown ruleset');
END;

CREATE TRIGGER character_name_update BEFORE UPDATE OF name ON characters
WHEN length(trim(NEW.name)) NOT BETWEEN 1 AND 64
BEGIN
  SELECT RAISE(ABORT, 'CHECK constraint failed: length(trim(name)) BETWEEN 1 AND 64');
END;

CREATE TRIGGER trg_investigators_ruleset_update BEFORE UPDATE OF variant ON characters
WHEN NEW.variant NOT IN ('coc7e', 'pulp')
BEGIN
  SELECT RAISE(ABORT, 'unknown ruleset');
END;

-- The old partial unique index spanned what are now two tables. Check both
-- entrances to the live set and a change of name within it, under the write lock.
-- SQLite assigns an implicit rowid only after BEFORE INSERT. UPDATE OF
-- investigator_id would miss changes through rowid and its other aliases.
CREATE TRIGGER sheet_key_fixed BEFORE UPDATE ON coc_sheets
WHEN OLD.investigator_id <> NEW.investigator_id
BEGIN
    SELECT RAISE(ABORT, 'sheet identity cannot change');
END;

CREATE TRIGGER live_name_insert AFTER INSERT ON coc_sheets
WHEN NEW.status <> 'archived' AND EXISTS (
    SELECT 1 FROM characters c JOIN investigators i
      ON i.owner_user_id=c.owner AND i.name=c.name COLLATE NOCASE
    WHERE c.character_id=NEW.investigator_id AND i.status <> 'archived'
      AND i.investigator_id <> NEW.investigator_id)
BEGIN
    SELECT RAISE(ABORT, 'UNIQUE constraint failed: investigators.owner_user_id, investigators.name');
END;

CREATE TRIGGER live_name_update BEFORE UPDATE OF status ON coc_sheets
WHEN NEW.status <> 'archived' AND EXISTS (
    SELECT 1 FROM characters c JOIN investigators i
      ON i.owner_user_id=c.owner AND i.name=c.name COLLATE NOCASE
    WHERE c.character_id=NEW.investigator_id AND i.status <> 'archived'
      AND i.investigator_id <> NEW.investigator_id)
BEGIN
    SELECT RAISE(ABORT, 'UNIQUE constraint failed: investigators.owner_user_id, investigators.name');
END;

CREATE TRIGGER live_name_change BEFORE UPDATE OF owner, name ON characters
WHEN EXISTS (SELECT 1 FROM coc_sheets WHERE investigator_id=NEW.character_id AND status <> 'archived')
 AND EXISTS (SELECT 1 FROM investigators WHERE owner_user_id=NEW.owner AND name=NEW.name COLLATE NOCASE
             AND status <> 'archived' AND investigator_id <> NEW.character_id)
BEGIN
    SELECT RAISE(ABORT, 'UNIQUE constraint failed: investigators.owner_user_id, investigators.name');
END;

CREATE TRIGGER sheet_characters_UPDATE AFTER UPDATE OF name, variant ON characters
WHEN (SELECT status FROM coc_sheets WHERE investigator_id=NEW.character_id)='ready'
BEGIN
    SELECT sheet_write('investigators', NEW.character_id,
        json_object('name',OLD.name,'ruleset',OLD.variant),
        json_object('name',NEW.name,'ruleset',NEW.variant));
END;

CREATE TRIGGER sheet_coc_sheets_UPDATE AFTER UPDATE OF
    occupation, age, pronouns, residence, birthplace, notes, char_str, char_con, char_siz, char_dex,
    char_app, char_int, char_pow, char_edu, luck, hp_current, mp_current, san_current, low_pulp_hp,
    own_language, believer, backstory, my_story, gear, portrait_url, cash, assets, key_connection,
    armour, luck_starting, san_starting, archetype_key, core_characteristic
ON coc_sheets WHEN OLD.status='ready' AND NEW.status='ready'
BEGIN
    SELECT sheet_write('investigators', NEW.investigator_id,
        json_object(
            'occupation',OLD.occupation, 'age',OLD.age, 'pronouns',OLD.pronouns,
            'residence',OLD.residence, 'birthplace',OLD.birthplace, 'notes',OLD.notes,
            'char_str',OLD.char_str, 'char_con',OLD.char_con, 'char_siz',OLD.char_siz,
            'char_dex',OLD.char_dex, 'char_app',OLD.char_app, 'char_int',OLD.char_int,
            'char_pow',OLD.char_pow, 'char_edu',OLD.char_edu, 'luck',OLD.luck,
            'hp_current',OLD.hp_current, 'mp_current',OLD.mp_current,
            'san_current',OLD.san_current, 'low_pulp_hp',OLD.low_pulp_hp,
            'own_language',OLD.own_language, 'believer',OLD.believer,
            'backstory',OLD.backstory, 'my_story',OLD.my_story, 'gear',OLD.gear,
            'portrait_url',OLD.portrait_url, 'cash',OLD.cash, 'assets',OLD.assets,
            'key_connection',OLD.key_connection, 'armour',OLD.armour,
            'luck_starting',OLD.luck_starting, 'san_starting',OLD.san_starting,
            'archetype_key',OLD.archetype_key, 'core_characteristic',OLD.core_characteristic),
        json_object(
            'occupation',NEW.occupation, 'age',NEW.age, 'pronouns',NEW.pronouns,
            'residence',NEW.residence, 'birthplace',NEW.birthplace, 'notes',NEW.notes,
            'char_str',NEW.char_str, 'char_con',NEW.char_con, 'char_siz',NEW.char_siz,
            'char_dex',NEW.char_dex, 'char_app',NEW.char_app, 'char_int',NEW.char_int,
            'char_pow',NEW.char_pow, 'char_edu',NEW.char_edu, 'luck',NEW.luck,
            'hp_current',NEW.hp_current, 'mp_current',NEW.mp_current,
            'san_current',NEW.san_current, 'low_pulp_hp',NEW.low_pulp_hp,
            'own_language',NEW.own_language, 'believer',NEW.believer,
            'backstory',NEW.backstory, 'my_story',NEW.my_story, 'gear',NEW.gear,
            'portrait_url',NEW.portrait_url, 'cash',NEW.cash, 'assets',NEW.assets,
            'key_connection',NEW.key_connection, 'armour',NEW.armour,
            'luck_starting',NEW.luck_starting, 'san_starting',NEW.san_starting,
            'archetype_key',NEW.archetype_key, 'core_characteristic',NEW.core_characteristic));
END;

-- This counter belongs to the journal. Only game writers advance the screen revision.
CREATE TRIGGER revision_characters_update AFTER UPDATE OF owner, name, variant ON characters
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.character_id;
END;
CREATE TRIGGER revision_coc_sheets_insert AFTER INSERT ON coc_sheets
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.investigator_id;
END;
CREATE TRIGGER revision_coc_sheets_update AFTER UPDATE ON coc_sheets
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.investigator_id;
END;
CREATE TRIGGER revision_coc_sheets_delete AFTER DELETE ON coc_sheets
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=OLD.investigator_id;
END;
CREATE TRIGGER revision_active_characters_insert AFTER INSERT ON active_characters
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.character_id;
END;
CREATE TRIGGER revision_active_characters_update AFTER UPDATE ON active_characters
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id IN (OLD.character_id, NEW.character_id);
END;
CREATE TRIGGER revision_active_characters_delete AFTER DELETE ON active_characters
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=OLD.character_id;
END;
CREATE TRIGGER revision_investigator_skills_insert AFTER INSERT ON investigator_skills
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.investigator_id;
END;
CREATE TRIGGER revision_investigator_skills_update AFTER UPDATE ON investigator_skills
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id IN (OLD.investigator_id, NEW.investigator_id);
END;
CREATE TRIGGER revision_investigator_skills_delete AFTER DELETE ON investigator_skills
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=OLD.investigator_id;
END;
CREATE TRIGGER revision_investigator_talents_insert AFTER INSERT ON investigator_talents
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.investigator_id;
END;
CREATE TRIGGER revision_investigator_talents_update AFTER UPDATE ON investigator_talents
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id IN (OLD.investigator_id, NEW.investigator_id);
END;
CREATE TRIGGER revision_investigator_talents_delete AFTER DELETE ON investigator_talents
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=OLD.investigator_id;
END;
CREATE TRIGGER revision_investigator_weapons_insert AFTER INSERT ON investigator_weapons
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.investigator_id;
END;
CREATE TRIGGER revision_investigator_weapons_update AFTER UPDATE ON investigator_weapons
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id IN (OLD.investigator_id, NEW.investigator_id);
END;
CREATE TRIGGER revision_investigator_weapons_delete AFTER DELETE ON investigator_weapons
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=OLD.investigator_id;
END;
CREATE TRIGGER revision_investigator_ticks_insert AFTER INSERT ON investigator_ticks
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.investigator_id;
END;
CREATE TRIGGER revision_investigator_ticks_update AFTER UPDATE ON investigator_ticks
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id IN (OLD.investigator_id, NEW.investigator_id);
END;
CREATE TRIGGER revision_investigator_ticks_delete AFTER DELETE ON investigator_ticks
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=OLD.investigator_id;
END;
CREATE TRIGGER revision_investigator_occupation_picks_insert AFTER INSERT ON investigator_occupation_picks
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.investigator_id;
END;
CREATE TRIGGER revision_investigator_occupation_picks_update AFTER UPDATE ON investigator_occupation_picks
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id IN (OLD.investigator_id, NEW.investigator_id);
END;
CREATE TRIGGER revision_investigator_occupation_picks_delete AFTER DELETE ON investigator_occupation_picks
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=OLD.investigator_id;
END;
CREATE TRIGGER revision_investigator_skill_points_insert AFTER INSERT ON investigator_skill_points
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.investigator_id;
END;
CREATE TRIGGER revision_investigator_skill_points_update AFTER UPDATE ON investigator_skill_points
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id IN (OLD.investigator_id, NEW.investigator_id);
END;
CREATE TRIGGER revision_investigator_skill_points_delete AFTER DELETE ON investigator_skill_points
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=OLD.investigator_id;
END;
CREATE TRIGGER revision_investigator_quick_values_insert AFTER INSERT ON investigator_quick_values
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=NEW.investigator_id;
END;
CREATE TRIGGER revision_investigator_quick_values_update AFTER UPDATE ON investigator_quick_values
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id IN (OLD.investigator_id, NEW.investigator_id);
END;
CREATE TRIGGER revision_investigator_quick_values_delete AFTER DELETE ON investigator_quick_values
BEGIN
    UPDATE characters SET revision=revision+1 WHERE character_id=OLD.investigator_id;
END;
