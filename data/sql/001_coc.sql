-- Call of Cthulhu schema and skill data. The migration runner commits.
BEGIN IMMEDIATE;

CREATE TABLE skill_categories (
  category_key TEXT PRIMARY KEY
);

CREATE TABLE skill_defs (
  skill_id INTEGER PRIMARY KEY AUTOINCREMENT,
  key TEXT NOT NULL UNIQUE,           -- canonical key like "spot_hidden"
  category_key TEXT,
  base INTEGER NOT NULL DEFAULT 0,
  is_derived INTEGER NOT NULL DEFAULT 0,
  derived_formula TEXT, ruleset TEXT CHECK (ruleset IS NULL OR ruleset IN ('coc7e', 'pulp')), parent_key TEXT, spec_label TEXT,
  FOREIGN KEY (category_key) REFERENCES skill_categories(category_key)
);

CREATE TABLE skill_def_i18n (
  skill_id INTEGER NOT NULL,
  lang TEXT NOT NULL,                 -- 'en', 'zh', later 'ja', 'ko', ...
  name TEXT NOT NULL,
  PRIMARY KEY (skill_id, lang),
  FOREIGN KEY (skill_id) REFERENCES skill_defs(skill_id) ON DELETE CASCADE
);

CREATE INDEX idx_skill_def_i18n_name
ON skill_def_i18n(lang, name);

CREATE TABLE skill_def_aliases (
  lang TEXT NOT NULL,
  alias TEXT NOT NULL,
  skill_id INTEGER NOT NULL,
  PRIMARY KEY (lang, alias),
  FOREIGN KEY (skill_id) REFERENCES skill_defs(skill_id) ON DELETE CASCADE
);

CREATE INDEX idx_skill_def_aliases_alias
ON skill_def_aliases(lang, alias);

CREATE TABLE investigators (
  investigator_id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_user_id   TEXT    NOT NULL,
  name            TEXT    NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 64),
  status          TEXT    NOT NULL DEFAULT 'draft'
                          CHECK (status IN ('draft', 'ready', 'archived')),
  ruleset         TEXT    NOT NULL DEFAULT 'coc7e',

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

CREATE INDEX idx_investigators_owner
  ON investigators(owner_user_id, status);

CREATE UNIQUE INDEX uq_investigators_owner_name_live
  ON investigators(owner_user_id, name COLLATE NOCASE)
  WHERE status <> 'archived';

CREATE TABLE investigator_skills (
  investigator_id  INTEGER NOT NULL
                   REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  skill_key        TEXT    NOT NULL
                   REFERENCES skill_defs(key) ON UPDATE CASCADE,
  specialization   TEXT    NOT NULL DEFAULT '',   -- reserved: Language (French), Pilot (Aircraft), ...
  value            INTEGER NOT NULL CHECK (value BETWEEN 0 AND 999),
  updated_at       TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), source TEXT NOT NULL DEFAULT 'manual'
  CHECK (source IN ('manual', 'allocation')),
  PRIMARY KEY (investigator_id, skill_key, specialization)
);

CREATE TABLE active_investigators (
  user_id         TEXT    NOT NULL,
  scope           TEXT    NOT NULL CHECK (scope = 'global' OR scope LIKE 'guild:%' OR scope LIKE 'campaign:%'),
  investigator_id INTEGER NOT NULL
                  REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  updated_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY (user_id, scope)
);

CREATE TRIGGER trg_active_investigators_owner_ins
BEFORE INSERT ON active_investigators
FOR EACH ROW
WHEN NOT EXISTS (
  SELECT 1 FROM investigators i
  WHERE i.investigator_id = NEW.investigator_id
    AND i.owner_user_id = NEW.user_id
    AND i.status <> 'archived'
)
BEGIN
  SELECT RAISE(ABORT, 'active investigator must be owned by the user and not archived');
END;

CREATE TRIGGER trg_active_investigators_owner_upd
BEFORE UPDATE ON active_investigators
FOR EACH ROW
WHEN NOT EXISTS (
  SELECT 1 FROM investigators i
  WHERE i.investigator_id = NEW.investigator_id
    AND i.owner_user_id = NEW.user_id
    AND i.status <> 'archived'
)
BEGIN
  SELECT RAISE(ABORT, 'active investigator must be owned by the user and not archived');
END;

CREATE TRIGGER trg_investigators_archive_clears_active
AFTER UPDATE OF status ON investigators
FOR EACH ROW
WHEN NEW.status = 'archived'
BEGIN
  DELETE FROM active_investigators WHERE investigator_id = NEW.investigator_id;
END;

CREATE TABLE occupations (
  occupation_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  key               TEXT    NOT NULL UNIQUE,
  source            TEXT    NOT NULL CHECK (source IN ('builtin', 'homebrew')),
  owner_user_id     TEXT,                       -- homebrew only
  name_en           TEXT    NOT NULL,
  name_zh           TEXT,
  era               TEXT,                       -- NULL | 'classic' | 'modern'
  rulebook_variant  INTEGER NOT NULL DEFAULT 0,
  credit_min        INTEGER NOT NULL CHECK (credit_min BETWEEN 0 AND 99),
  credit_max        INTEGER NOT NULL CHECK (credit_max BETWEEN 0 AND 99),
  skill_points_json TEXT    NOT NULL,           -- [{"stats": [...], "mult": n}, ...]
  slots_json        TEXT    NOT NULL,           -- [{"kind", "count", "options"}, ...]
  keeper_note_zh    TEXT,
  verified          INTEGER NOT NULL DEFAULT 0,
  issues_json       TEXT    NOT NULL DEFAULT '[]',
  retired           INTEGER NOT NULL DEFAULT 0, -- removed from the catalogue; kept for references
  created_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), aliases_json TEXT NOT NULL DEFAULT '[]',
  CHECK (credit_min <= credit_max),
  CHECK ((source = 'homebrew') = (owner_user_id IS NOT NULL))
);

CREATE INDEX idx_occupations_owner ON occupations(owner_user_id);

CREATE TABLE investigator_occupation_picks (
  investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  slot_index      INTEGER NOT NULL,
  pick_index      INTEGER NOT NULL,
  skill_key       TEXT    NOT NULL REFERENCES skill_defs(key) ON UPDATE CASCADE,
  PRIMARY KEY (investigator_id, slot_index, pick_index),
  UNIQUE (investigator_id, skill_key)          -- one skill fills at most one slot
);

CREATE TABLE investigator_skill_points (
  investigator_id   INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  skill_key         TEXT    NOT NULL REFERENCES skill_defs(key) ON UPDATE CASCADE,
  occupation_points INTEGER NOT NULL DEFAULT 0 CHECK (occupation_points BETWEEN 0 AND 999),
  interest_points   INTEGER NOT NULL DEFAULT 0 CHECK (interest_points BETWEEN 0 AND 999), archetype_points INTEGER NOT NULL DEFAULT 0
  CHECK (archetype_points BETWEEN 0 AND 999), package_points INTEGER NOT NULL DEFAULT 0
  CHECK (package_points BETWEEN 0 AND 999),
  PRIMARY KEY (investigator_id, skill_key)
);

CREATE TABLE campaigns (
  campaign_id INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 80),
  status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
  created_by  TEXT NOT NULL,
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE campaign_channels (
  channel_id  TEXT PRIMARY KEY,
  campaign_id INTEGER NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
  guild_id    TEXT,
  added_by    TEXT NOT NULL,
  added_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX idx_campaign_channels_campaign ON campaign_channels(campaign_id);

CREATE TABLE campaign_members (
  campaign_id INTEGER NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
  user_id     TEXT NOT NULL,
  role        TEXT NOT NULL CHECK (role IN ('keeper', 'assistant', 'player')),
  status      TEXT NOT NULL CHECK (status IN ('invited', 'requested', 'active', 'removed')),
  invited_by  TEXT,
  -- investigator a player asked to join with, until a Keeper approves the request
  pending_investigator_id INTEGER REFERENCES investigators(investigator_id) ON DELETE SET NULL,
  updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY (campaign_id, user_id)
);

CREATE INDEX idx_campaign_members_user ON campaign_members(user_id, status);

CREATE UNIQUE INDEX uq_campaign_primary_keeper
  ON campaign_members(campaign_id) WHERE role = 'keeper' AND status = 'active';

CREATE TABLE campaign_investigators (
  campaign_id     INTEGER NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
  investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  user_id         TEXT NOT NULL,
  status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'left')),
  joined_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY (campaign_id, investigator_id)
);

CREATE UNIQUE INDEX uq_campaign_one_active_investigator_per_player
  ON campaign_investigators(campaign_id, user_id) WHERE status = 'active';

CREATE TRIGGER trg_campaign_investigators_owner
BEFORE INSERT ON campaign_investigators
FOR EACH ROW
WHEN NOT EXISTS (SELECT 1 FROM investigators i
                 WHERE i.investigator_id = NEW.investigator_id AND i.owner_user_id = NEW.user_id)
BEGIN
  SELECT RAISE(ABORT, 'campaign participant must own the investigator');
END;

CREATE TABLE campaign_conditions (
  condition_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  campaign_id     INTEGER NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
  investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  label           TEXT NOT NULL CHECK (length(trim(label)) BETWEEN 1 AND 40),
  added_by        TEXT NOT NULL,
  added_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  removed_by      TEXT,
  removed_at      TEXT
, state_key TEXT, state_source INTEGER, bot_key TEXT, carried TEXT);

CREATE INDEX idx_campaign_conditions_active
  ON campaign_conditions(campaign_id, investigator_id) WHERE removed_at IS NULL;

CREATE TABLE campaign_events (
  event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  campaign_id     INTEGER NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
  investigator_id INTEGER REFERENCES investigators(investigator_id) ON DELETE SET NULL,
  actor_user_id   TEXT NOT NULL,
  kind            TEXT NOT NULL,
  field           TEXT,
  old_value       TEXT,
  new_value       TEXT,
  reason          TEXT CHECK (reason IS NULL OR length(reason) <= 200),
  ref_id          INTEGER,                 -- e.g. condition_id
  reverts_event_id     INTEGER REFERENCES campaign_events(event_id),
  reverted_by_event_id INTEGER REFERENCES campaign_events(event_id),
  created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
, belief_source INTEGER, mp_before INTEGER, magic_after INTEGER REFERENCES campaign_events(event_id), magic_damage INTEGER);

CREATE INDEX idx_campaign_events_campaign ON campaign_events(campaign_id, event_id);

CREATE INDEX idx_campaign_events_investigator ON campaign_events(campaign_id, investigator_id, event_id);

CREATE TRIGGER trg_campaign_events_no_delete
BEFORE DELETE ON campaign_events
FOR EACH ROW
WHEN (SELECT COUNT(*) FROM campaigns WHERE campaign_id = OLD.campaign_id) > 0
BEGIN
  SELECT RAISE(ABORT, 'campaign events are append-only');
END;

CREATE TRIGGER trg_campaign_events_no_edit
BEFORE UPDATE ON campaign_events
FOR EACH ROW
WHEN NEW.event_id IS NOT OLD.event_id OR NEW.campaign_id IS NOT OLD.campaign_id
  OR NEW.actor_user_id IS NOT OLD.actor_user_id OR NEW.kind IS NOT OLD.kind OR NEW.field IS NOT OLD.field
  OR NEW.old_value IS NOT OLD.old_value OR NEW.new_value IS NOT OLD.new_value OR NEW.reason IS NOT OLD.reason
  OR NEW.created_at IS NOT OLD.created_at OR NEW.reverts_event_id IS NOT OLD.reverts_event_id
  OR NEW.ref_id IS NOT OLD.ref_id
  OR (OLD.reverted_by_event_id IS NOT NULL AND NEW.reverted_by_event_id IS NOT OLD.reverted_by_event_id)
  OR (NEW.investigator_id IS NOT OLD.investigator_id AND NEW.investigator_id IS NOT NULL)
BEGIN
  SELECT RAISE(ABORT, 'campaign events are append-only (only marking as reverted is allowed)');
END;

CREATE TABLE campaign_rules (
  campaign_id INTEGER NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
  version     INTEGER NOT NULL CHECK (version >= 1),
  rules_json  TEXT NOT NULL,
  created_by  TEXT NOT NULL,
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY (campaign_id, version)
);

CREATE TABLE rolls (
  roll_id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id         TEXT NOT NULL,
  investigator_id INTEGER REFERENCES investigators(investigator_id) ON DELETE SET NULL,
  investigator_name TEXT,
  campaign_id     INTEGER REFERENCES campaigns(campaign_id) ON DELETE SET NULL,
  channel_id      TEXT,
  guild_id        TEXT,
  luck_scope      TEXT NOT NULL CHECK (luck_scope IN ('campaign', 'personal', 'none')),
  subject_kind    TEXT NOT NULL CHECK (subject_kind IN ('skill', 'characteristic', 'numeric')),
  subject_key     TEXT,
  subject_label   TEXT NOT NULL,
  -- 0 (untrained Cthulhu Mythos, Luck 0) and above 100 (improved skills) are valid targets
  target          INTEGER NOT NULL CHECK (target BETWEEN 0 AND 999),
  base_value      INTEGER,
  difficulty      TEXT NOT NULL DEFAULT 'regular' CHECK (difficulty IN ('regular', 'hard', 'extreme')),
  bonus_penalty   INTEGER NOT NULL DEFAULT 0,
  dice_json       TEXT NOT NULL,
  natural         INTEGER NOT NULL CHECK (natural BETWEEN 1 AND 100),
  natural_level   TEXT NOT NULL,
  rules_json      TEXT NOT NULL,
  rules_version   INTEGER,
  visibility      TEXT NOT NULL CHECK (visibility IN ('public', 'private')),
  attempt         TEXT NOT NULL DEFAULT 'original' CHECK (attempt IN ('original', 'pushed')),
  parent_roll_id  INTEGER REFERENCES rolls(roll_id),
  luck_spent      INTEGER NOT NULL DEFAULT 0 CHECK (luck_spent >= 0),
  effective       INTEGER NOT NULL CHECK (effective BETWEEN 1 AND 100),
  effective_level TEXT NOT NULL,
  state_version   INTEGER NOT NULL DEFAULT 0,
  created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), sanity_loss_json TEXT, opposed_of INTEGER REFERENCES rolls(roll_id), psychic_cost_json TEXT,
  CHECK (effective = natural - luck_spent),
  CHECK ((attempt = 'original' AND parent_roll_id IS NULL) OR (attempt = 'pushed' AND parent_roll_id IS NOT NULL))
);

CREATE INDEX idx_rolls_user ON rolls(user_id, roll_id);

CREATE INDEX idx_rolls_investigator ON rolls(investigator_id, roll_id);

CREATE INDEX idx_rolls_campaign ON rolls(campaign_id, roll_id);

CREATE TRIGGER trg_rolls_pushed_parent
BEFORE INSERT ON rolls
FOR EACH ROW
WHEN NEW.attempt = 'pushed'
 AND NOT EXISTS (SELECT 1 FROM rolls p WHERE p.roll_id = NEW.parent_roll_id AND p.attempt = 'original')
BEGIN
  SELECT RAISE(ABORT, 'a pushed attempt must reference an original roll');
END;

CREATE TRIGGER trg_rolls_immutable
BEFORE UPDATE ON rolls
FOR EACH ROW
WHEN NEW.roll_id IS NOT OLD.roll_id OR NEW.user_id IS NOT OLD.user_id
  OR (NEW.campaign_id IS NOT OLD.campaign_id AND NEW.campaign_id IS NOT NULL) OR NEW.channel_id IS NOT OLD.channel_id
  OR NEW.guild_id IS NOT OLD.guild_id OR NEW.luck_scope IS NOT OLD.luck_scope
  OR NEW.subject_kind IS NOT OLD.subject_kind OR NEW.subject_key IS NOT OLD.subject_key
  OR NEW.subject_label IS NOT OLD.subject_label OR NEW.target IS NOT OLD.target
  OR NEW.base_value IS NOT OLD.base_value OR NEW.difficulty IS NOT OLD.difficulty
  OR NEW.bonus_penalty IS NOT OLD.bonus_penalty OR NEW.dice_json IS NOT OLD.dice_json
  OR NEW.natural IS NOT OLD.natural OR NEW.natural_level IS NOT OLD.natural_level
  OR NEW.rules_json IS NOT OLD.rules_json OR NEW.rules_version IS NOT OLD.rules_version
  OR NEW.visibility IS NOT OLD.visibility OR NEW.attempt IS NOT OLD.attempt
  OR NEW.parent_roll_id IS NOT OLD.parent_roll_id OR NEW.created_at IS NOT OLD.created_at
  OR NEW.investigator_name IS NOT OLD.investigator_name
  OR (NEW.investigator_id IS NOT OLD.investigator_id AND NEW.investigator_id IS NOT NULL)
  OR NEW.luck_spent < OLD.luck_spent OR NEW.state_version <= OLD.state_version AND
     (NEW.luck_spent IS NOT OLD.luck_spent OR NEW.effective IS NOT OLD.effective)
BEGIN
  SELECT RAISE(ABORT, 'the original roll is permanent');
END;

CREATE TRIGGER trg_rolls_no_delete
BEFORE DELETE ON rolls
BEGIN
  SELECT RAISE(ABORT, 'rolls are permanent');
END;

CREATE TABLE roll_events (
  event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  roll_id         INTEGER NOT NULL REFERENCES rolls(roll_id),
  actor_user_id   TEXT NOT NULL,
  kind            TEXT NOT NULL CHECK (kind IN ('luck_spent')),
  old_effective   INTEGER,
  new_effective   INTEGER,
  old_level       TEXT,
  new_level       TEXT,
  luck_before     INTEGER,
  luck_after      INTEGER,
  request_id      TEXT UNIQUE,
  created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX idx_roll_events_roll ON roll_events(roll_id, event_id);

CREATE TRIGGER trg_roll_events_no_update
BEFORE UPDATE ON roll_events
BEGIN
  SELECT RAISE(ABORT, 'roll events are append-only');
END;

CREATE TRIGGER trg_roll_events_no_delete
BEFORE DELETE ON roll_events
BEGIN
  SELECT RAISE(ABORT, 'roll events are append-only');
END;

CREATE TRIGGER trg_investigators_ruleset_insert
BEFORE INSERT ON investigators
FOR EACH ROW
WHEN NEW.ruleset NOT IN ('coc7e', 'pulp')
BEGIN
  SELECT RAISE(ABORT, 'unknown ruleset');
END;

CREATE TRIGGER trg_investigators_ruleset_update
BEFORE UPDATE OF ruleset ON investigators
FOR EACH ROW
WHEN NEW.ruleset NOT IN ('coc7e', 'pulp')
BEGIN
  SELECT RAISE(ABORT, 'unknown ruleset');
END;

CREATE TABLE investigator_talents (
  investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  talent_key      TEXT    NOT NULL,
  kind            TEXT    NOT NULL CHECK (kind IN ('pulp', 'insane')),
  source          TEXT    NOT NULL DEFAULT 'creation' CHECK (source IN ('creation', 'award', 'insanity')),
  note            TEXT,
  added_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY (investigator_id, talent_key)
);

CREATE TABLE pulp_events (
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

CREATE INDEX idx_pulp_events_investigator ON pulp_events(investigator_id, event_id);

CREATE INDEX idx_pulp_events_campaign ON pulp_events(campaign_id, event_id);

CREATE TRIGGER trg_pulp_events_no_update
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

CREATE TRIGGER trg_pulp_events_no_delete
BEFORE DELETE ON pulp_events
BEGIN
  SELECT RAISE(ABORT, 'pulp events are append-only');
END;

CREATE INDEX idx_skill_defs_parent ON skill_defs(parent_key);

CREATE TABLE roll_talents (
  row_id            INTEGER PRIMARY KEY AUTOINCREMENT,
  roll_id           INTEGER NOT NULL REFERENCES rolls(roll_id),
  talent_key        TEXT NOT NULL,
  part_id           TEXT NOT NULL,
  how               TEXT NOT NULL CHECK (how IN ('auto', 'declared', 'applied')),
  effect            TEXT CHECK (effect IS NULL OR effect IN ('bonus_die', 'easier', 'drop_penalty')),
  luck_cost         INTEGER NOT NULL DEFAULT 0 CHECK (luck_cost >= 0),
  replaces_roll_id  INTEGER REFERENCES rolls(roll_id),
  actor_user_id     TEXT NOT NULL,
  request_id        TEXT UNIQUE,
  created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  CHECK ((how = 'applied') = (replaces_roll_id IS NOT NULL)),
  CHECK (how IN ('auto', 'declared') OR effect IS NOT NULL),
  CHECK (replaces_roll_id IS NULL OR replaces_roll_id < roll_id)
);

CREATE INDEX idx_roll_talents_roll ON roll_talents(roll_id, row_id);

CREATE UNIQUE INDEX idx_roll_talents_replaces ON roll_talents(replaces_roll_id)
  WHERE replaces_roll_id IS NOT NULL;

CREATE TRIGGER trg_roll_talents_no_update
BEFORE UPDATE ON roll_talents
BEGIN
  SELECT RAISE(ABORT, 'roll talents are append-only');
END;

CREATE TRIGGER trg_roll_talents_no_delete
BEFORE DELETE ON roll_talents
BEGIN
  SELECT RAISE(ABORT, 'roll talents are append-only');
END;

CREATE UNIQUE INDEX idx_rolls_opposed_answer ON rolls(opposed_of)
  WHERE opposed_of IS NOT NULL AND opposed_of <> roll_id;

CREATE TABLE investigator_weapons (
  weapon_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  investigator_id  INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  name             TEXT NOT NULL,
  skill_key        TEXT NOT NULL,
  damage           TEXT,
  attacks          TEXT,
  weapon_range     TEXT,
  ammo             TEXT,
  malfunction      INTEGER CHECK (malfunction IS NULL OR malfunction BETWEEN 1 AND 100),
  created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
, impales INTEGER CHECK (impales IS NULL OR impales IN (0, 1)), db_share TEXT CHECK (db_share IS NULL OR db_share IN ('full', 'half', 'none')), ammo_capacity INTEGER CHECK (ammo_capacity IS NULL OR ammo_capacity BETWEEN 1 AND 999), loaded_one INTEGER NOT NULL DEFAULT 0 CHECK (loaded_one IN (0,1)));

CREATE INDEX idx_investigator_weapons_inv ON investigator_weapons(investigator_id);

CREATE TABLE investigator_ticks (
  investigator_id  INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  skill_key        TEXT NOT NULL,
  roll_id          INTEGER,
  created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY (investigator_id, skill_key)
);

CREATE INDEX idx_investigator_ticks_roll ON investigator_ticks(roll_id);

CREATE TABLE combat_ranges (
  roll_id     INTEGER PRIMARY KEY,
  band        TEXT NOT NULL CHECK (band IN ('normal', 'long', 'very_long', 'point_blank')),
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE combat_damage (
  damage_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  request_key      TEXT NOT NULL UNIQUE,
  roll_id          INTEGER,
  user_id          TEXT NOT NULL,
  campaign_id      INTEGER,
  investigator_id  INTEGER,
  weapon_name      TEXT NOT NULL,
  detail_json      TEXT NOT NULL,
  armour           INTEGER CHECK (armour IS NULL OR armour BETWEEN 0 AND 99),
  armour_by        TEXT,
  applied_to       INTEGER,
  applied_by       TEXT,
  applied_at       TEXT,
  created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX idx_combat_damage_roll ON combat_damage(roll_id);

CREATE TABLE combat_defence (
  first_roll_id  INTEGER PRIMARY KEY,
  defence        TEXT NOT NULL CHECK (defence IN ('dodge', 'fight_back')),
  chosen_by      TEXT NOT NULL,
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE carried_marks (
  mark_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  investigator_id  INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  from_campaign_id INTEGER REFERENCES campaigns(campaign_id) ON DELETE SET NULL,
  label            TEXT NOT NULL CHECK (length(trim(label)) BETWEEN 1 AND 40),
  state_key        TEXT,
  bot_key          TEXT,
  detail           TEXT,
  carried_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX idx_carried_marks_investigator ON carried_marks(investigator_id);

CREATE TABLE combat_picks (
  roll_id        INTEGER PRIMARY KEY REFERENCES rolls(roll_id) ON DELETE CASCADE,
  source         TEXT NOT NULL CHECK (source IN ('sheet', 'list', 'unarmed', 'none')),
  weapon_id      INTEGER,
  list_id        TEXT,
  name           TEXT NOT NULL DEFAULT '',
  snapshot_json  TEXT NOT NULL DEFAULT '{}',
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
, ammo_before INTEGER, ammo_after INTEGER, loaded_one INTEGER NOT NULL DEFAULT 0 CHECK (loaded_one IN (0,1)));

CREATE TABLE tough_guy_uses (
  use_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  pulp_event_id   INTEGER NOT NULL,
  investigator_id INTEGER NOT NULL,
  kind            TEXT NOT NULL CHECK (kind IN ('use', 'hold', 'end')),
  amount          INTEGER NOT NULL DEFAULT 0 CHECK (amount >= 0),
  damage_id       INTEGER,
  hit_of          INTEGER,
  hp_event_id     INTEGER,
  actor_user_id   TEXT,
  lines           TEXT,
  created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX tough_guy_uses_payment ON tough_guy_uses (pulp_event_id);

CREATE TABLE roll_combined (
  roll_id        INTEGER PRIMARY KEY REFERENCES rolls(roll_id) ON DELETE CASCADE,
  subject_kind   TEXT NOT NULL CHECK (subject_kind IN ('skill', 'characteristic')),
  subject_key    TEXT NOT NULL,
  subject_label  TEXT NOT NULL,
  target         INTEGER NOT NULL,
  mode           TEXT NOT NULL CHECK (mode IN ('both', 'either'))
);

CREATE TABLE talent_runs (
  run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  investigator_id INTEGER NOT NULL,
  talent_key      TEXT NOT NULL,
  campaign_id     INTEGER,
  actor_user_id   TEXT NOT NULL,
  created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX idx_talent_runs_hero ON talent_runs(investigator_id, talent_key, run_id);

CREATE TABLE talent_run_rolls (
  row_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id      INTEGER NOT NULL REFERENCES talent_runs(run_id),
  roll_id     INTEGER NOT NULL UNIQUE REFERENCES rolls(roll_id),
  die_added   INTEGER NOT NULL CHECK (die_added IN (0, 1)),
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX idx_talent_run_rolls_run ON talent_run_rolls(run_id, roll_id);

CREATE TRIGGER trg_talent_runs_no_delete BEFORE DELETE ON talent_runs
BEGIN SELECT RAISE(ABORT, 'talent runs are append-only'); END;

CREATE TRIGGER trg_talent_run_rolls_no_update BEFORE UPDATE ON talent_run_rolls
BEGIN SELECT RAISE(ABORT, 'talent runs are append-only'); END;

CREATE TRIGGER trg_talent_run_rolls_no_delete BEFORE DELETE ON talent_run_rolls
BEGIN SELECT RAISE(ABORT, 'talent runs are append-only'); END;

CREATE TABLE investigator_quick_values (
  investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
  skill_key       TEXT    NOT NULL REFERENCES skill_defs(key) ON UPDATE CASCADE,
  value           INTEGER NOT NULL CHECK (value BETWEEN 0 AND 999),
  PRIMARY KEY (investigator_id, skill_key)
);

CREATE TABLE developed_rolls (
  roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id)
);

CREATE TABLE talent_run_ends (
  run_id INTEGER PRIMARY KEY REFERENCES talent_runs(run_id),
  reason TEXT NOT NULL CHECK (reason IN ('fight','day')),
  actor_user_id TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE talent_run_choices (
  roll_id INTEGER PRIMARY KEY REFERENCES talent_run_rolls(roll_id),
  hit INTEGER NOT NULL CHECK (hit IN (0,1)),
  actor_user_id TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE insane_failures (
    roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id) ON DELETE CASCADE,
    result_json TEXT NOT NULL,
    incoming INTEGER,
    applied_roll_id INTEGER REFERENCES rolls(roll_id),
    applied_request_id TEXT UNIQUE
);

CREATE INDEX belief_loss ON campaign_events(belief_source) WHERE belief_source IS NOT NULL;

CREATE TABLE insane_injuries (
    request_id TEXT PRIMARY KEY NOT NULL,
    hp_event_id INTEGER UNIQUE REFERENCES campaign_events(event_id)
);

CREATE INDEX magic_followup ON campaign_events(magic_after) WHERE magic_after IS NOT NULL;

CREATE TABLE fatal_rulings (
    ruling INTEGER PRIMARY KEY REFERENCES campaign_events(event_id),
    death INTEGER NOT NULL UNIQUE REFERENCES campaign_events(event_id),
    removal INTEGER NOT NULL UNIQUE REFERENCES campaign_events(event_id),
    temporary_hp INTEGER UNIQUE REFERENCES campaign_events(event_id)
);

CREATE TABLE augmented_rolls (
    roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id),
    mythos INTEGER NOT NULL
);

CREATE TRIGGER trg_talent_runs_no_update BEFORE UPDATE ON talent_runs
BEGIN SELECT RAISE(ABORT, 'talent runs are append-only'); END;

CREATE TABLE hit_choices (
    offer_id TEXT PRIMARY KEY NOT NULL,
    request_id TEXT UNIQUE NOT NULL
);

CREATE TABLE battered_applications (
    hp_event_id INTEGER PRIMARY KEY REFERENCES campaign_events(event_id) ON DELETE CASCADE,
    previous_event INTEGER UNIQUE REFERENCES campaign_events(event_id),
    condition_id INTEGER,
    fallback_hp INTEGER
);

CREATE TABLE luck_pow_checks (
    roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id),
    request_id TEXT NOT NULL UNIQUE,
    actor_user_id TEXT NOT NULL,
    pow_before INTEGER NOT NULL,
    percentile INTEGER NOT NULL CHECK (percentile BETWEEN 1 AND 100),
    gain_die INTEGER CHECK (gain_die BETWEEN 1 AND 10),
    pow_after INTEGER NOT NULL
);

CREATE TABLE zero_hit_answers (
    request_id TEXT PRIMARY KEY,
    investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
    campaign_id INTEGER REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
    actor_user_id TEXT NOT NULL,
    answers TEXT NOT NULL,
    previous_marks TEXT,
    death_mark INTEGER,
    undone INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE understanding_uses (
    use_id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL UNIQUE,
    investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
    actor_user_id TEXT NOT NULL
);

CREATE TABLE keeper_talent_changes (
    event_id INTEGER PRIMARY KEY REFERENCES campaign_events(event_id) ON DELETE CASCADE,
    talent_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    note TEXT,
    effects TEXT NOT NULL
);

CREATE TABLE development_roll_order (
    event_id INTEGER PRIMARY KEY REFERENCES campaign_events(event_id) ON DELETE CASCADE,
    last_roll_id INTEGER NOT NULL
);

CREATE TRIGGER development_roll_boundary AFTER INSERT ON campaign_events
WHEN NEW.kind = 'development_phase'
BEGIN
    INSERT INTO development_roll_order(event_id, last_roll_id)
    VALUES (NEW.event_id, COALESCE((SELECT MAX(roll_id) FROM rolls), 0));
END;

CREATE VIEW campaign_score_history AS
SELECT event_id, campaign_id, investigator_id, kind, field, old_value, new_value,
       ref_id, reverts_event_id, reverted_by_event_id
FROM campaign_events
UNION ALL
SELECT e.event_id, e.campaign_id, e.investigator_id, e.kind, lower(j.key),
       CAST(CASE WHEN e.reverts_event_id IS NULL THEN j.before_score ELSE j.after_score END AS TEXT),
       CAST(CASE WHEN e.reverts_event_id IS NULL THEN j.after_score ELSE j.before_score END AS TEXT),
       e.ref_id, e.reverts_event_id, e.reverted_by_event_id
FROM campaign_events e
JOIN (
    SELECT k.event_id, x.key,
           CASE x.key WHEN 'SAN' THEN json_extract(x.value, '$[0]')
                ELSE coalesce(json_extract(x.value, '$[0][0]'), 0) END AS before_score,
           CASE x.key WHEN 'SAN' THEN json_extract(x.value, '$[1]')
                ELSE coalesce(json_extract(x.value, '$[1][0]'), 0) END AS after_score
    FROM keeper_talent_changes k, json_each(k.effects) x
    WHERE x.key IN ('SAN', 'cthulhu_mythos')
) j ON j.event_id=coalesce(e.reverts_event_id, e.event_id)
WHERE e.field='talent';

CREATE TABLE questions (
    question_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    campaign_id INTEGER,
    investigator_id INTEGER,
    roll_id INTEGER,
    damage_id INTEGER,
    event_id INTEGER,
    condition_id INTEGER,
    bout_id INTEGER,
    channel_id TEXT,
    message_id TEXT,
    audience TEXT NOT NULL,
    user_id TEXT,
    snapshot TEXT NOT NULL,
    asked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','answered','stale','withdrawn')),
    answer TEXT,
    answered_by TEXT,
    ended_at TEXT
);

CREATE INDEX questions_roll ON questions(roll_id,channel_id) WHERE status='open';

CREATE INDEX questions_damage ON questions(damage_id) WHERE status='open';

CREATE TABLE sheet_outbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            interaction_id TEXT,
            channel_id TEXT,
            actor_id TEXT NOT NULL,
            investigator_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            field TEXT NOT NULL,
            detail TEXT,
            skill_names TEXT,
            old_value, new_value, maximum INTEGER,
            history_id INTEGER,
            attack TEXT,
            reason TEXT,
            language TEXT,
            delivery TEXT NOT NULL CHECK(delivery IN ('pending','quiet','claimed','public','private','offline','unchanged')),
            late INTEGER NOT NULL DEFAULT 0
        , created_at INTEGER NOT NULL DEFAULT 0);

CREATE INDEX sheet_pending ON sheet_outbox(channel_id, interaction_id) WHERE delivery='pending';

CREATE INDEX sheet_request ON sheet_outbox(interaction_id);

CREATE INDEX sheet_attack ON sheet_outbox(attack) WHERE attack IS NOT NULL;

CREATE TRIGGER sheet_investigators_UPDATE AFTER UPDATE OF name,occupation,age,pronouns,residence,birthplace,notes,char_str,char_con,char_siz,char_dex,char_app,char_int,char_pow,char_edu,luck,hp_current,mp_current,san_current,low_pulp_hp,own_language,believer,backstory,my_story,gear,portrait_url,cash,assets,key_connection,armour,luck_starting,san_starting,ruleset,archetype_key,core_characteristic ON investigators
                WHEN OLD.status='ready' AND NEW.status='ready'
                BEGIN
                    SELECT sheet_write('investigators', NEW.investigator_id, json_object('name',OLD.name,'occupation',OLD.occupation,'age',OLD.age,'pronouns',OLD.pronouns,'residence',OLD.residence,'birthplace',OLD.birthplace,'notes',OLD.notes,'char_str',OLD.char_str,'char_con',OLD.char_con,'char_siz',OLD.char_siz,'char_dex',OLD.char_dex,'char_app',OLD.char_app,'char_int',OLD.char_int,'char_pow',OLD.char_pow,'char_edu',OLD.char_edu,'luck',OLD.luck,'hp_current',OLD.hp_current,'mp_current',OLD.mp_current,'san_current',OLD.san_current,'low_pulp_hp',OLD.low_pulp_hp,'own_language',OLD.own_language,'believer',OLD.believer,'backstory',OLD.backstory,'my_story',OLD.my_story,'gear',OLD.gear,'portrait_url',OLD.portrait_url,'cash',OLD.cash,'assets',OLD.assets,'key_connection',OLD.key_connection,'armour',OLD.armour,'luck_starting',OLD.luck_starting,'san_starting',OLD.san_starting,'ruleset',OLD.ruleset,'archetype_key',OLD.archetype_key,'core_characteristic',OLD.core_characteristic), json_object('name',NEW.name,'occupation',NEW.occupation,'age',NEW.age,'pronouns',NEW.pronouns,'residence',NEW.residence,'birthplace',NEW.birthplace,'notes',NEW.notes,'char_str',NEW.char_str,'char_con',NEW.char_con,'char_siz',NEW.char_siz,'char_dex',NEW.char_dex,'char_app',NEW.char_app,'char_int',NEW.char_int,'char_pow',NEW.char_pow,'char_edu',NEW.char_edu,'luck',NEW.luck,'hp_current',NEW.hp_current,'mp_current',NEW.mp_current,'san_current',NEW.san_current,'low_pulp_hp',NEW.low_pulp_hp,'own_language',NEW.own_language,'believer',NEW.believer,'backstory',NEW.backstory,'my_story',NEW.my_story,'gear',NEW.gear,'portrait_url',NEW.portrait_url,'cash',NEW.cash,'assets',NEW.assets,'key_connection',NEW.key_connection,'armour',NEW.armour,'luck_starting',NEW.luck_starting,'san_starting',NEW.san_starting,'ruleset',NEW.ruleset,'archetype_key',NEW.archetype_key,'core_characteristic',NEW.core_characteristic));
                END;

CREATE TRIGGER sheet_investigator_skills_INSERT AFTER INSERT ON investigator_skills
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_skills', NEW.investigator_id, NULL, json_object('skill_key',NEW.skill_key,'value',NEW.value,'specialization',NEW.specialization));
                END;

CREATE TRIGGER sheet_investigator_skills_UPDATE AFTER UPDATE OF skill_key,value,specialization ON investigator_skills
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_skills', NEW.investigator_id, json_object('skill_key',OLD.skill_key,'value',OLD.value,'specialization',OLD.specialization), json_object('skill_key',NEW.skill_key,'value',NEW.value,'specialization',NEW.specialization));
                END;

CREATE TRIGGER sheet_investigator_skills_DELETE AFTER DELETE ON investigator_skills
                WHEN (SELECT status FROM investigators WHERE investigator_id=OLD.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_skills', OLD.investigator_id, json_object('skill_key',OLD.skill_key,'value',OLD.value,'specialization',OLD.specialization), NULL);
                END;

CREATE TRIGGER sheet_investigator_ticks_INSERT AFTER INSERT ON investigator_ticks
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_ticks', NEW.investigator_id, NULL, json_object('skill_key',NEW.skill_key));
                END;

CREATE TRIGGER sheet_investigator_ticks_UPDATE AFTER UPDATE OF skill_key ON investigator_ticks
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_ticks', NEW.investigator_id, json_object('skill_key',OLD.skill_key), json_object('skill_key',NEW.skill_key));
                END;

CREATE TRIGGER sheet_investigator_ticks_DELETE AFTER DELETE ON investigator_ticks
                WHEN (SELECT status FROM investigators WHERE investigator_id=OLD.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_ticks', OLD.investigator_id, json_object('skill_key',OLD.skill_key), NULL);
                END;

CREATE TRIGGER sheet_investigator_talents_INSERT AFTER INSERT ON investigator_talents
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_talents', NEW.investigator_id, NULL, json_object('talent_key',NEW.talent_key,'note',NEW.note));
                END;

CREATE TRIGGER sheet_investigator_talents_UPDATE AFTER UPDATE OF talent_key,note ON investigator_talents
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_talents', NEW.investigator_id, json_object('talent_key',OLD.talent_key,'note',OLD.note), json_object('talent_key',NEW.talent_key,'note',NEW.note));
                END;

CREATE TRIGGER sheet_investigator_talents_DELETE AFTER DELETE ON investigator_talents
                WHEN (SELECT status FROM investigators WHERE investigator_id=OLD.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_talents', OLD.investigator_id, json_object('talent_key',OLD.talent_key,'note',OLD.note), NULL);
                END;

CREATE TRIGGER sheet_investigator_weapons_INSERT AFTER INSERT ON investigator_weapons
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_weapons', NEW.investigator_id, NULL, json_object('weapon_id',NEW.weapon_id,'name',NEW.name,'skill_key',NEW.skill_key,'damage',NEW.damage,'attacks',NEW.attacks,'weapon_range',NEW.weapon_range,'ammo',NEW.ammo,'malfunction',NEW.malfunction,'impales',NEW.impales,'db_share',NEW.db_share,'ammo_capacity',NEW.ammo_capacity,'loaded_one',NEW.loaded_one));
                END;

CREATE TRIGGER sheet_investigator_weapons_UPDATE AFTER UPDATE OF weapon_id,name,skill_key,damage,attacks,weapon_range,ammo,malfunction,impales,db_share,ammo_capacity,loaded_one ON investigator_weapons
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_weapons', NEW.investigator_id, json_object('weapon_id',OLD.weapon_id,'name',OLD.name,'skill_key',OLD.skill_key,'damage',OLD.damage,'attacks',OLD.attacks,'weapon_range',OLD.weapon_range,'ammo',OLD.ammo,'malfunction',OLD.malfunction,'impales',OLD.impales,'db_share',OLD.db_share,'ammo_capacity',OLD.ammo_capacity,'loaded_one',OLD.loaded_one), json_object('weapon_id',NEW.weapon_id,'name',NEW.name,'skill_key',NEW.skill_key,'damage',NEW.damage,'attacks',NEW.attacks,'weapon_range',NEW.weapon_range,'ammo',NEW.ammo,'malfunction',NEW.malfunction,'impales',NEW.impales,'db_share',NEW.db_share,'ammo_capacity',NEW.ammo_capacity,'loaded_one',NEW.loaded_one));
                END;

CREATE TRIGGER sheet_investigator_weapons_DELETE AFTER DELETE ON investigator_weapons
                WHEN (SELECT status FROM investigators WHERE investigator_id=OLD.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('investigator_weapons', OLD.investigator_id, json_object('weapon_id',OLD.weapon_id,'name',OLD.name,'skill_key',OLD.skill_key,'damage',OLD.damage,'attacks',OLD.attacks,'weapon_range',OLD.weapon_range,'ammo',OLD.ammo,'malfunction',OLD.malfunction,'impales',OLD.impales,'db_share',OLD.db_share,'ammo_capacity',OLD.ammo_capacity,'loaded_one',OLD.loaded_one), NULL);
                END;

CREATE TRIGGER sheet_campaign_conditions_INSERT AFTER INSERT ON campaign_conditions
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('campaign_conditions', NEW.investigator_id, NULL, json_object('condition_id',NEW.condition_id,'label',NEW.label,'bot_key',NEW.bot_key,'state_key',NEW.state_key,'removed_at',NEW.removed_at));
                END;

CREATE TRIGGER sheet_campaign_conditions_UPDATE AFTER UPDATE OF condition_id,label,bot_key,state_key,removed_at ON campaign_conditions
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('campaign_conditions', NEW.investigator_id, json_object('condition_id',OLD.condition_id,'label',OLD.label,'bot_key',OLD.bot_key,'state_key',OLD.state_key,'removed_at',OLD.removed_at), json_object('condition_id',NEW.condition_id,'label',NEW.label,'bot_key',NEW.bot_key,'state_key',NEW.state_key,'removed_at',NEW.removed_at));
                END;

CREATE TRIGGER sheet_campaign_conditions_DELETE AFTER DELETE ON campaign_conditions
                WHEN (SELECT status FROM investigators WHERE investigator_id=OLD.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('campaign_conditions', OLD.investigator_id, json_object('condition_id',OLD.condition_id,'label',OLD.label,'bot_key',OLD.bot_key,'state_key',OLD.state_key,'removed_at',OLD.removed_at), NULL);
                END;

CREATE TRIGGER sheet_carried_marks_INSERT AFTER INSERT ON carried_marks
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('carried_marks', NEW.investigator_id, NULL, json_object('mark_id',NEW.mark_id,'label',NEW.label,'bot_key',NEW.bot_key,'state_key',NEW.state_key));
                END;

CREATE TRIGGER sheet_carried_marks_UPDATE AFTER UPDATE OF mark_id,label,bot_key,state_key ON carried_marks
                WHEN (SELECT status FROM investigators WHERE investigator_id=NEW.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('carried_marks', NEW.investigator_id, json_object('mark_id',OLD.mark_id,'label',OLD.label,'bot_key',OLD.bot_key,'state_key',OLD.state_key), json_object('mark_id',NEW.mark_id,'label',NEW.label,'bot_key',NEW.bot_key,'state_key',NEW.state_key));
                END;

CREATE TRIGGER sheet_carried_marks_DELETE AFTER DELETE ON carried_marks
                WHEN (SELECT status FROM investigators WHERE investigator_id=OLD.investigator_id)='ready'
                BEGIN
                    SELECT sheet_write('carried_marks', OLD.investigator_id, json_object('mark_id',OLD.mark_id,'label',OLD.label,'bot_key',OLD.bot_key,'state_key',OLD.state_key), NULL);
                END;

CREATE TRIGGER sheet_history AFTER INSERT ON campaign_events
        WHEN NEW.investigator_id IS NOT NULL AND NEW.field IS NOT NULL AND NEW.kind <> 'roll'
        BEGIN
            SELECT sheet_event(NEW.investigator_id,
                CASE WHEN NEW.kind IN ('sanity_insanity', 'sanity_withdrawn', 'psy_halved')
                     THEN 'condition' ELSE NEW.field END,
                NEW.event_id, NEW.actor_user_id);
        END;

CREATE TABLE sheet_quiet_events (event_id INTEGER PRIMARY KEY REFERENCES campaign_events);

CREATE TABLE bug_reports (
    report_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    reporter_id TEXT NOT NULL,
    guild_id TEXT,
    channel_id TEXT,
    campaign_id INTEGER,
    investigator_id INTEGER,
    sheet_rev INTEGER,
    roll_id INTEGER,
    text TEXT NOT NULL,
    version TEXT NOT NULL,
    ruleset TEXT NOT NULL,
    language TEXT NOT NULL,
    context_json TEXT NOT NULL CHECK(length(CAST(context_json AS BLOB)) <= 20480),
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','closed')),
    closed_by TEXT,
    closed_at TEXT,
    closing_note TEXT
);

CREATE INDEX reports_by_user ON bug_reports(reporter_id, created_at);

CREATE INDEX rolls_by_channel ON rolls(channel_id, roll_id);

CREATE INDEX questions_by_channel ON questions(channel_id, asked_at) WHERE status='open';

CREATE INDEX report_deliveries ON sheet_outbox(channel_id, created_at) WHERE delivery IN ('pending','private');

CREATE TABLE bug_report_shares (
    report_id INTEGER PRIMARY KEY REFERENCES bug_reports(report_id) ON DELETE CASCADE,
    body TEXT NOT NULL CHECK(length(CAST(body AS BLOB)) <= 12288)
);

CREATE INDEX report_sheet_changes ON sheet_outbox(channel_id, id)
    WHERE delivery IN ('public','claimed');

CREATE INDEX report_roll_events ON campaign_events(kind, ref_id, campaign_id);

CREATE TABLE weapon_pick_cutoff (started_at TEXT PRIMARY KEY NOT NULL);

INSERT INTO skill_categories VALUES ('combat');

INSERT INTO skill_categories VALUES ('craft');

INSERT INTO skill_categories VALUES ('general');

INSERT INTO skill_categories VALUES ('science');

INSERT INTO skill_categories VALUES ('shooting');

INSERT INTO skill_categories VALUES ('special');

INSERT INTO skill_categories VALUES ('psychic');

INSERT INTO skill_defs VALUES (1, 'accounting', 'general', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (2, 'anthropology', 'general', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (3, 'appraise', 'general', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (4, 'archaeology', 'general', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (5, 'acting', 'craft', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (6, 'fine_art', 'craft', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (7, 'photography', 'craft', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (8, 'forgery', 'craft', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (9, 'literature', 'craft', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (10, 'calligraphy', 'craft', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (11, 'music_theory', 'craft', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (12, 'cuisine', 'craft', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (13, 'charm', 'general', 15, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (14, 'climb', 'general', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (15, 'computer_use', 'general', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (16, 'credit_rating', 'general', 0, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (17, 'cthulhu_mythos', 'general', 0, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (18, 'disguise', 'general', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (19, 'dodge', 'general', 0, 1, 'DEX/2', NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (20, 'drive_auto', 'general', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (21, 'electrical_repair', 'general', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (22, 'electronics', 'general', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (23, 'fast_talk', 'general', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (24, 'whip', 'combat', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (25, 'chainsaw', 'combat', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (26, 'brawl', 'combat', 25, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (27, 'axe', 'combat', 15, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (28, 'sword', 'combat', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (29, 'garrote', 'combat', 15, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (30, 'flail', 'combat', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (31, 'spear', 'combat', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (32, 'rifle_shotgun', 'shooting', 25, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (33, 'submachine_gun', 'shooting', 15, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (34, 'bow', 'shooting', 15, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (35, 'flamethrower', 'shooting', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (36, 'machine_gun', 'shooting', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (37, 'handgun', 'shooting', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (38, 'heavy_weapon', 'shooting', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (39, 'first_aid', 'general', 30, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (40, 'history', 'general', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (41, 'intimidate', 'general', 15, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (42, 'jump', 'general', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (43, 'language_foreign', 'general', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (44, 'language_own', 'general', 0, 1, 'EDU', NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (45, 'law', 'general', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (46, 'library_use', 'general', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (47, 'listen', 'general', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (48, 'locksmith', 'general', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (49, 'mechanical_repair', 'general', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (50, 'medicine', 'general', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (51, 'natural_world', 'general', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (52, 'navigate', 'general', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (53, 'occult', 'general', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (54, 'operate_heavy_machinery', 'general', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (55, 'persuade', 'general', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (56, 'pilot', 'general', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (57, 'psychoanalysis', 'general', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (58, 'psychology', 'general', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (59, 'ride', 'general', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (60, 'geology', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (61, 'chemistry', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (62, 'biology', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (63, 'mathematics', 'science', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (64, 'astronomy', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (65, 'physics', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (66, 'pharmacy', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (67, 'botany', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (68, 'zoology', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (69, 'cryptography', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (70, 'engineering', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (71, 'meteorology', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (72, 'forensic', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (73, 'sleight_of_hand', 'general', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (74, 'spot_hidden', 'general', 25, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (75, 'stealth', 'general', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (76, 'survival', 'general', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (77, 'swim', 'general', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (78, 'throw', 'general', 20, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (79, 'track', 'general', 10, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (80, 'demolitions', 'special', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (81, 'read_lips', 'special', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (82, 'hypnosis', 'special', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (83, 'artillery', 'special', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (84, 'diving', 'special', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (85, 'animal_handling', 'special', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (86, 'lore', 'special', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (87, 'clairvoyance', 'psychic', 0, 0, NULL, 'pulp', NULL, NULL);

INSERT INTO skill_defs VALUES (88, 'divination', 'psychic', 0, 0, NULL, 'pulp', NULL, NULL);

INSERT INTO skill_defs VALUES (89, 'medium', 'psychic', 0, 0, NULL, 'pulp', NULL, NULL);

INSERT INTO skill_defs VALUES (90, 'psychometry', 'psychic', 0, 0, NULL, 'pulp', NULL, NULL);

INSERT INTO skill_defs VALUES (91, 'telekinesis', 'psychic', 0, 0, NULL, 'pulp', NULL, NULL);

INSERT INTO skill_defs VALUES (92, 'art_craft', 'craft', 5, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (93, 'science', 'science', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (94, 'fighting', 'combat', 0, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (95, 'firearms', 'shooting', 0, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_defs VALUES (96, 'custom_skill', 'special', 1, 0, NULL, NULL, NULL, NULL);

INSERT INTO skill_def_i18n VALUES (1, 'en', 'Accounting');

INSERT INTO skill_def_i18n VALUES (2, 'en', 'Anthropology');

INSERT INTO skill_def_i18n VALUES (3, 'en', 'Appraise');

INSERT INTO skill_def_i18n VALUES (4, 'en', 'Archaeology');

INSERT INTO skill_def_i18n VALUES (5, 'en', 'Acting');

INSERT INTO skill_def_i18n VALUES (6, 'en', 'Fine Art');

INSERT INTO skill_def_i18n VALUES (7, 'en', 'Photography');

INSERT INTO skill_def_i18n VALUES (8, 'en', 'Forgery');

INSERT INTO skill_def_i18n VALUES (9, 'en', 'Literature');

INSERT INTO skill_def_i18n VALUES (10, 'en', 'Calligraphy');

INSERT INTO skill_def_i18n VALUES (11, 'en', 'Music Theory');

INSERT INTO skill_def_i18n VALUES (12, 'en', 'Cuisine');

INSERT INTO skill_def_i18n VALUES (13, 'en', 'Charm');

INSERT INTO skill_def_i18n VALUES (14, 'en', 'Climb');

INSERT INTO skill_def_i18n VALUES (15, 'en', 'Computer Use');

INSERT INTO skill_def_i18n VALUES (16, 'en', 'Credit Rating');

INSERT INTO skill_def_i18n VALUES (17, 'en', 'Cthulhu Mythos');

INSERT INTO skill_def_i18n VALUES (18, 'en', 'Disguise');

INSERT INTO skill_def_i18n VALUES (19, 'en', 'Dodge');

INSERT INTO skill_def_i18n VALUES (20, 'en', 'Drive Auto');

INSERT INTO skill_def_i18n VALUES (21, 'en', 'Electrical Repair');

INSERT INTO skill_def_i18n VALUES (22, 'en', 'Electronics');

INSERT INTO skill_def_i18n VALUES (23, 'en', 'Fast Talk');

INSERT INTO skill_def_i18n VALUES (24, 'en', 'Whip');

INSERT INTO skill_def_i18n VALUES (25, 'en', 'Chainsaw');

INSERT INTO skill_def_i18n VALUES (26, 'en', 'Brawl');

INSERT INTO skill_def_i18n VALUES (27, 'en', 'Axe');

INSERT INTO skill_def_i18n VALUES (28, 'en', 'Sword');

INSERT INTO skill_def_i18n VALUES (29, 'en', 'Garrote');

INSERT INTO skill_def_i18n VALUES (30, 'en', 'Flail');

INSERT INTO skill_def_i18n VALUES (31, 'en', 'Spear');

INSERT INTO skill_def_i18n VALUES (32, 'en', 'Rifle/Shotgun');

INSERT INTO skill_def_i18n VALUES (33, 'en', 'Submachine Gun');

INSERT INTO skill_def_i18n VALUES (34, 'en', 'Bow');

INSERT INTO skill_def_i18n VALUES (35, 'en', 'Flamethrower');

INSERT INTO skill_def_i18n VALUES (36, 'en', 'Machine Gun');

INSERT INTO skill_def_i18n VALUES (37, 'en', 'Handgun');

INSERT INTO skill_def_i18n VALUES (38, 'en', 'Heavy Weapon');

INSERT INTO skill_def_i18n VALUES (39, 'en', 'First Aid');

INSERT INTO skill_def_i18n VALUES (40, 'en', 'History');

INSERT INTO skill_def_i18n VALUES (41, 'en', 'Intimidate');

INSERT INTO skill_def_i18n VALUES (42, 'en', 'Jump');

INSERT INTO skill_def_i18n VALUES (43, 'en', 'Language(Foreign)');

INSERT INTO skill_def_i18n VALUES (44, 'en', 'Language(Own)');

INSERT INTO skill_def_i18n VALUES (45, 'en', 'Law');

INSERT INTO skill_def_i18n VALUES (46, 'en', 'Library Use');

INSERT INTO skill_def_i18n VALUES (47, 'en', 'Listen');

INSERT INTO skill_def_i18n VALUES (48, 'en', 'Locksmith');

INSERT INTO skill_def_i18n VALUES (49, 'en', 'Mechanical Repair');

INSERT INTO skill_def_i18n VALUES (50, 'en', 'Medicine');

INSERT INTO skill_def_i18n VALUES (51, 'en', 'Natural World');

INSERT INTO skill_def_i18n VALUES (52, 'en', 'Navigate');

INSERT INTO skill_def_i18n VALUES (53, 'en', 'Occult');

INSERT INTO skill_def_i18n VALUES (54, 'en', 'Operate Heavy Machinery');

INSERT INTO skill_def_i18n VALUES (55, 'en', 'Persuade');

INSERT INTO skill_def_i18n VALUES (56, 'en', 'Pilot');

INSERT INTO skill_def_i18n VALUES (57, 'en', 'Psychoanalysis');

INSERT INTO skill_def_i18n VALUES (58, 'en', 'Psychology');

INSERT INTO skill_def_i18n VALUES (59, 'en', 'Ride');

INSERT INTO skill_def_i18n VALUES (60, 'en', 'Geology');

INSERT INTO skill_def_i18n VALUES (61, 'en', 'Chemistry');

INSERT INTO skill_def_i18n VALUES (62, 'en', 'Biology');

INSERT INTO skill_def_i18n VALUES (63, 'en', 'Mathematics');

INSERT INTO skill_def_i18n VALUES (64, 'en', 'Astronomy');

INSERT INTO skill_def_i18n VALUES (65, 'en', 'Physics');

INSERT INTO skill_def_i18n VALUES (66, 'en', 'Pharmacy');

INSERT INTO skill_def_i18n VALUES (67, 'en', 'Botany');

INSERT INTO skill_def_i18n VALUES (68, 'en', 'Zoology');

INSERT INTO skill_def_i18n VALUES (69, 'en', 'Cryptography');

INSERT INTO skill_def_i18n VALUES (70, 'en', 'Engineering');

INSERT INTO skill_def_i18n VALUES (71, 'en', 'Meteorology');

INSERT INTO skill_def_i18n VALUES (72, 'en', 'Forensic');

INSERT INTO skill_def_i18n VALUES (73, 'en', 'Sleight of Hand');

INSERT INTO skill_def_i18n VALUES (74, 'en', 'Spot Hidden');

INSERT INTO skill_def_i18n VALUES (75, 'en', 'Stealth');

INSERT INTO skill_def_i18n VALUES (76, 'en', 'Survival');

INSERT INTO skill_def_i18n VALUES (77, 'en', 'Swim');

INSERT INTO skill_def_i18n VALUES (78, 'en', 'Throw');

INSERT INTO skill_def_i18n VALUES (79, 'en', 'Track');

INSERT INTO skill_def_i18n VALUES (80, 'en', 'Demolitions');

INSERT INTO skill_def_i18n VALUES (81, 'en', 'Read Lips');

INSERT INTO skill_def_i18n VALUES (82, 'en', 'Hypnosis');

INSERT INTO skill_def_i18n VALUES (83, 'en', 'Artillery');

INSERT INTO skill_def_i18n VALUES (84, 'en', 'Diving');

INSERT INTO skill_def_i18n VALUES (85, 'en', 'Animal Handling');

INSERT INTO skill_def_i18n VALUES (1, 'zh', '会计');

INSERT INTO skill_def_i18n VALUES (2, 'zh', '人类学');

INSERT INTO skill_def_i18n VALUES (3, 'zh', '估价');

INSERT INTO skill_def_i18n VALUES (4, 'zh', '考古学');

INSERT INTO skill_def_i18n VALUES (5, 'zh', '表演');

INSERT INTO skill_def_i18n VALUES (6, 'zh', '美术');

INSERT INTO skill_def_i18n VALUES (7, 'zh', '摄影');

INSERT INTO skill_def_i18n VALUES (8, 'zh', '伪造');

INSERT INTO skill_def_i18n VALUES (9, 'zh', '文学');

INSERT INTO skill_def_i18n VALUES (10, 'zh', '书法');

INSERT INTO skill_def_i18n VALUES (11, 'zh', '乐理');

INSERT INTO skill_def_i18n VALUES (12, 'zh', '料理');

INSERT INTO skill_def_i18n VALUES (13, 'zh', '魅惑');

INSERT INTO skill_def_i18n VALUES (14, 'zh', '攀爬');

INSERT INTO skill_def_i18n VALUES (15, 'zh', '电脑使用');

INSERT INTO skill_def_i18n VALUES (16, 'zh', '信誉');

INSERT INTO skill_def_i18n VALUES (17, 'zh', '克苏鲁神话');

INSERT INTO skill_def_i18n VALUES (18, 'zh', '乔装');

INSERT INTO skill_def_i18n VALUES (19, 'zh', '闪避');

INSERT INTO skill_def_i18n VALUES (20, 'zh', '汽车驾驶');

INSERT INTO skill_def_i18n VALUES (21, 'zh', '电器维修');

INSERT INTO skill_def_i18n VALUES (22, 'zh', '电子学');

INSERT INTO skill_def_i18n VALUES (23, 'zh', '话术');

INSERT INTO skill_def_i18n VALUES (24, 'zh', '鞭子');

INSERT INTO skill_def_i18n VALUES (25, 'zh', '电锯');

INSERT INTO skill_def_i18n VALUES (26, 'zh', '斗殴');

INSERT INTO skill_def_i18n VALUES (27, 'zh', '斧');

INSERT INTO skill_def_i18n VALUES (28, 'zh', '剑');

INSERT INTO skill_def_i18n VALUES (29, 'zh', '绞具');

INSERT INTO skill_def_i18n VALUES (30, 'zh', '链枷');

INSERT INTO skill_def_i18n VALUES (31, 'zh', '矛');

INSERT INTO skill_def_i18n VALUES (32, 'zh', '步枪/霰弹枪');

INSERT INTO skill_def_i18n VALUES (33, 'zh', '冲锋枪');

INSERT INTO skill_def_i18n VALUES (34, 'zh', '弓术');

INSERT INTO skill_def_i18n VALUES (35, 'zh', '火焰喷射器');

INSERT INTO skill_def_i18n VALUES (36, 'zh', '机关枪');

INSERT INTO skill_def_i18n VALUES (37, 'zh', '手枪');

INSERT INTO skill_def_i18n VALUES (38, 'zh', '重武器');

INSERT INTO skill_def_i18n VALUES (39, 'zh', '急救');

INSERT INTO skill_def_i18n VALUES (40, 'zh', '历史');

INSERT INTO skill_def_i18n VALUES (41, 'zh', '恐吓');

INSERT INTO skill_def_i18n VALUES (42, 'zh', '跳跃');

INSERT INTO skill_def_i18n VALUES (43, 'zh', '外语');

INSERT INTO skill_def_i18n VALUES (44, 'zh', '母语');

INSERT INTO skill_def_i18n VALUES (45, 'zh', '法律');

INSERT INTO skill_def_i18n VALUES (46, 'zh', '图书馆使用');

INSERT INTO skill_def_i18n VALUES (47, 'zh', '聆听');

INSERT INTO skill_def_i18n VALUES (48, 'zh', '锁匠');

INSERT INTO skill_def_i18n VALUES (49, 'zh', '机械维修');

INSERT INTO skill_def_i18n VALUES (50, 'zh', '医学');

INSERT INTO skill_def_i18n VALUES (51, 'zh', '自然学');

INSERT INTO skill_def_i18n VALUES (52, 'zh', '领航');

INSERT INTO skill_def_i18n VALUES (53, 'zh', '神秘学');

INSERT INTO skill_def_i18n VALUES (54, 'zh', '操作重型机械');

INSERT INTO skill_def_i18n VALUES (55, 'zh', '说服');

INSERT INTO skill_def_i18n VALUES (56, 'zh', '驾驶');

INSERT INTO skill_def_i18n VALUES (57, 'zh', '精神分析');

INSERT INTO skill_def_i18n VALUES (58, 'zh', '心理学');

INSERT INTO skill_def_i18n VALUES (59, 'zh', '骑术');

INSERT INTO skill_def_i18n VALUES (60, 'zh', '地质学');

INSERT INTO skill_def_i18n VALUES (61, 'zh', '化学');

INSERT INTO skill_def_i18n VALUES (62, 'zh', '生物学');

INSERT INTO skill_def_i18n VALUES (63, 'zh', '数学');

INSERT INTO skill_def_i18n VALUES (64, 'zh', '天文学');

INSERT INTO skill_def_i18n VALUES (65, 'zh', '物理学');

INSERT INTO skill_def_i18n VALUES (66, 'zh', '药剂学');

INSERT INTO skill_def_i18n VALUES (67, 'zh', '植物学');

INSERT INTO skill_def_i18n VALUES (68, 'zh', '动物学');

INSERT INTO skill_def_i18n VALUES (69, 'zh', '密码学');

INSERT INTO skill_def_i18n VALUES (70, 'zh', '工程学');

INSERT INTO skill_def_i18n VALUES (71, 'zh', '气象学');

INSERT INTO skill_def_i18n VALUES (72, 'zh', '物证学');

INSERT INTO skill_def_i18n VALUES (73, 'zh', '妙手');

INSERT INTO skill_def_i18n VALUES (74, 'zh', '侦查');

INSERT INTO skill_def_i18n VALUES (75, 'zh', '潜行');

INSERT INTO skill_def_i18n VALUES (76, 'zh', '生存');

INSERT INTO skill_def_i18n VALUES (77, 'zh', '游泳');

INSERT INTO skill_def_i18n VALUES (78, 'zh', '投掷');

INSERT INTO skill_def_i18n VALUES (79, 'zh', '追踪');

INSERT INTO skill_def_i18n VALUES (80, 'zh', '爆破');

INSERT INTO skill_def_i18n VALUES (81, 'zh', '唇语');

INSERT INTO skill_def_i18n VALUES (82, 'zh', '催眠');

INSERT INTO skill_def_i18n VALUES (83, 'zh', '炮术');

INSERT INTO skill_def_i18n VALUES (84, 'zh', '潜水');

INSERT INTO skill_def_i18n VALUES (85, 'zh', '驯兽');

INSERT INTO skill_def_i18n VALUES (86, 'en', 'Lore');

INSERT INTO skill_def_i18n VALUES (87, 'en', 'Clairvoyance');

INSERT INTO skill_def_i18n VALUES (88, 'en', 'Divination');

INSERT INTO skill_def_i18n VALUES (89, 'en', 'Medium');

INSERT INTO skill_def_i18n VALUES (90, 'en', 'Psychometry');

INSERT INTO skill_def_i18n VALUES (91, 'en', 'Telekinesis');

INSERT INTO skill_def_i18n VALUES (86, 'zh', '学识');

INSERT INTO skill_def_i18n VALUES (87, 'zh', '千里眼');

INSERT INTO skill_def_i18n VALUES (88, 'zh', '占卜');

INSERT INTO skill_def_i18n VALUES (89, 'zh', '灵媒');

INSERT INTO skill_def_i18n VALUES (90, 'zh', '触物感知');

INSERT INTO skill_def_i18n VALUES (91, 'zh', '念动力');

INSERT INTO skill_def_i18n VALUES (92, 'en', 'Art/Craft');

INSERT INTO skill_def_i18n VALUES (92, 'zh', '技艺');

INSERT INTO skill_def_i18n VALUES (93, 'en', 'Science');

INSERT INTO skill_def_i18n VALUES (93, 'zh', '科学');

INSERT INTO skill_def_i18n VALUES (94, 'en', 'Fighting');

INSERT INTO skill_def_i18n VALUES (94, 'zh', '格斗');

INSERT INTO skill_def_i18n VALUES (95, 'en', 'Firearms');

INSERT INTO skill_def_i18n VALUES (95, 'zh', '射击');

INSERT INTO skill_def_i18n VALUES (96, 'en', 'Custom skill');

INSERT INTO skill_def_i18n VALUES (96, 'zh', '自定义技能');

INSERT INTO skill_def_aliases VALUES ('en', 'accounting', 1);

INSERT INTO skill_def_aliases VALUES ('en', 'Accounting', 1);

INSERT INTO skill_def_aliases VALUES ('en', 'anthropology', 2);

INSERT INTO skill_def_aliases VALUES ('en', 'Anthropology', 2);

INSERT INTO skill_def_aliases VALUES ('en', 'Appraise', 3);

INSERT INTO skill_def_aliases VALUES ('en', 'appraise', 3);

INSERT INTO skill_def_aliases VALUES ('en', 'Archaeology', 4);

INSERT INTO skill_def_aliases VALUES ('en', 'archaeology', 4);

INSERT INTO skill_def_aliases VALUES ('en', 'acting', 5);

INSERT INTO skill_def_aliases VALUES ('en', 'Acting', 5);

INSERT INTO skill_def_aliases VALUES ('en', 'fine art', 6);

INSERT INTO skill_def_aliases VALUES ('en', 'Fine Art', 6);

INSERT INTO skill_def_aliases VALUES ('en', 'fine_art', 6);

INSERT INTO skill_def_aliases VALUES ('en', 'Photography', 7);

INSERT INTO skill_def_aliases VALUES ('en', 'photography', 7);

INSERT INTO skill_def_aliases VALUES ('en', 'forgery', 8);

INSERT INTO skill_def_aliases VALUES ('en', 'Forgery', 8);

INSERT INTO skill_def_aliases VALUES ('en', 'literature', 9);

INSERT INTO skill_def_aliases VALUES ('en', 'Literature', 9);

INSERT INTO skill_def_aliases VALUES ('en', 'Calligraphy', 10);

INSERT INTO skill_def_aliases VALUES ('en', 'calligraphy', 10);

INSERT INTO skill_def_aliases VALUES ('en', 'Music Theory', 11);

INSERT INTO skill_def_aliases VALUES ('en', 'music theory', 11);

INSERT INTO skill_def_aliases VALUES ('en', 'music_theory', 11);

INSERT INTO skill_def_aliases VALUES ('en', 'cuisine', 12);

INSERT INTO skill_def_aliases VALUES ('en', 'Cuisine', 12);

INSERT INTO skill_def_aliases VALUES ('en', 'Charm', 13);

INSERT INTO skill_def_aliases VALUES ('en', 'charm', 13);

INSERT INTO skill_def_aliases VALUES ('en', 'climb', 14);

INSERT INTO skill_def_aliases VALUES ('en', 'Climb', 14);

INSERT INTO skill_def_aliases VALUES ('en', 'Computer Use', 15);

INSERT INTO skill_def_aliases VALUES ('en', 'computer use', 15);

INSERT INTO skill_def_aliases VALUES ('en', 'computer_use', 15);

INSERT INTO skill_def_aliases VALUES ('en', 'credit rating', 16);

INSERT INTO skill_def_aliases VALUES ('en', 'Credit Rating', 16);

INSERT INTO skill_def_aliases VALUES ('en', 'credit_rating', 16);

INSERT INTO skill_def_aliases VALUES ('en', 'Cthulhu Mythos', 17);

INSERT INTO skill_def_aliases VALUES ('en', 'cthulhu mythos', 17);

INSERT INTO skill_def_aliases VALUES ('en', 'cthulhu_mythos', 17);

INSERT INTO skill_def_aliases VALUES ('en', 'disguise', 18);

INSERT INTO skill_def_aliases VALUES ('en', 'Disguise', 18);

INSERT INTO skill_def_aliases VALUES ('en', 'dodge', 19);

INSERT INTO skill_def_aliases VALUES ('en', 'Dodge', 19);

INSERT INTO skill_def_aliases VALUES ('en', 'Drive Auto', 20);

INSERT INTO skill_def_aliases VALUES ('en', 'drive auto', 20);

INSERT INTO skill_def_aliases VALUES ('en', 'drive_auto', 20);

INSERT INTO skill_def_aliases VALUES ('en', 'Electrical Repair', 21);

INSERT INTO skill_def_aliases VALUES ('en', 'electrical repair', 21);

INSERT INTO skill_def_aliases VALUES ('en', 'electrical_repair', 21);

INSERT INTO skill_def_aliases VALUES ('en', 'Electronics', 22);

INSERT INTO skill_def_aliases VALUES ('en', 'electronics', 22);

INSERT INTO skill_def_aliases VALUES ('en', 'Fast Talk', 23);

INSERT INTO skill_def_aliases VALUES ('en', 'fast talk', 23);

INSERT INTO skill_def_aliases VALUES ('en', 'fast_talk', 23);

INSERT INTO skill_def_aliases VALUES ('en', 'Whip', 24);

INSERT INTO skill_def_aliases VALUES ('en', 'whip', 24);

INSERT INTO skill_def_aliases VALUES ('en', 'chainsaw', 25);

INSERT INTO skill_def_aliases VALUES ('en', 'Chainsaw', 25);

INSERT INTO skill_def_aliases VALUES ('en', 'brawl', 26);

INSERT INTO skill_def_aliases VALUES ('en', 'Brawl', 26);

INSERT INTO skill_def_aliases VALUES ('en', 'axe', 27);

INSERT INTO skill_def_aliases VALUES ('en', 'Axe', 27);

INSERT INTO skill_def_aliases VALUES ('en', 'Sword', 28);

INSERT INTO skill_def_aliases VALUES ('en', 'sword', 28);

INSERT INTO skill_def_aliases VALUES ('en', 'Garrote', 29);

INSERT INTO skill_def_aliases VALUES ('en', 'garrote', 29);

INSERT INTO skill_def_aliases VALUES ('en', 'flail', 30);

INSERT INTO skill_def_aliases VALUES ('en', 'Flail', 30);

INSERT INTO skill_def_aliases VALUES ('en', 'spear', 31);

INSERT INTO skill_def_aliases VALUES ('en', 'Spear', 31);

INSERT INTO skill_def_aliases VALUES ('en', 'rifle shotgun', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'Rifle/Shotgun', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'rifle/shotgun', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'rifle_shotgun', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'Submachine Gun', 33);

INSERT INTO skill_def_aliases VALUES ('en', 'submachine gun', 33);

INSERT INTO skill_def_aliases VALUES ('en', 'submachine_gun', 33);

INSERT INTO skill_def_aliases VALUES ('en', 'Bow', 34);

INSERT INTO skill_def_aliases VALUES ('en', 'bow', 34);

INSERT INTO skill_def_aliases VALUES ('en', 'flamethrower', 35);

INSERT INTO skill_def_aliases VALUES ('en', 'Flamethrower', 35);

INSERT INTO skill_def_aliases VALUES ('en', 'machine gun', 36);

INSERT INTO skill_def_aliases VALUES ('en', 'Machine Gun', 36);

INSERT INTO skill_def_aliases VALUES ('en', 'machine_gun', 36);

INSERT INTO skill_def_aliases VALUES ('en', 'Handgun', 37);

INSERT INTO skill_def_aliases VALUES ('en', 'handgun', 37);

INSERT INTO skill_def_aliases VALUES ('en', 'Heavy Weapon', 38);

INSERT INTO skill_def_aliases VALUES ('en', 'heavy weapon', 38);

INSERT INTO skill_def_aliases VALUES ('en', 'heavy_weapon', 38);

INSERT INTO skill_def_aliases VALUES ('en', 'First Aid', 39);

INSERT INTO skill_def_aliases VALUES ('en', 'first aid', 39);

INSERT INTO skill_def_aliases VALUES ('en', 'first_aid', 39);

INSERT INTO skill_def_aliases VALUES ('en', 'history', 40);

INSERT INTO skill_def_aliases VALUES ('en', 'History', 40);

INSERT INTO skill_def_aliases VALUES ('en', 'Intimidate', 41);

INSERT INTO skill_def_aliases VALUES ('en', 'intimidate', 41);

INSERT INTO skill_def_aliases VALUES ('en', 'Jump', 42);

INSERT INTO skill_def_aliases VALUES ('en', 'jump', 42);

INSERT INTO skill_def_aliases VALUES ('en', 'language foreign', 43);

INSERT INTO skill_def_aliases VALUES ('en', 'language_foreign', 43);

INSERT INTO skill_def_aliases VALUES ('en', 'Language(Foreign)', 43);

INSERT INTO skill_def_aliases VALUES ('en', 'language(foreign)', 43);

INSERT INTO skill_def_aliases VALUES ('en', 'language own', 44);

INSERT INTO skill_def_aliases VALUES ('en', 'language_own', 44);

INSERT INTO skill_def_aliases VALUES ('en', 'language(own)', 44);

INSERT INTO skill_def_aliases VALUES ('en', 'Language(Own)', 44);

INSERT INTO skill_def_aliases VALUES ('en', 'law', 45);

INSERT INTO skill_def_aliases VALUES ('en', 'Law', 45);

INSERT INTO skill_def_aliases VALUES ('en', 'Library Use', 46);

INSERT INTO skill_def_aliases VALUES ('en', 'library use', 46);

INSERT INTO skill_def_aliases VALUES ('en', 'library_use', 46);

INSERT INTO skill_def_aliases VALUES ('en', 'listen', 47);

INSERT INTO skill_def_aliases VALUES ('en', 'Listen', 47);

INSERT INTO skill_def_aliases VALUES ('en', 'Locksmith', 48);

INSERT INTO skill_def_aliases VALUES ('en', 'locksmith', 48);

INSERT INTO skill_def_aliases VALUES ('en', 'mechanical repair', 49);

INSERT INTO skill_def_aliases VALUES ('en', 'Mechanical Repair', 49);

INSERT INTO skill_def_aliases VALUES ('en', 'mechanical_repair', 49);

INSERT INTO skill_def_aliases VALUES ('en', 'Medicine', 50);

INSERT INTO skill_def_aliases VALUES ('en', 'medicine', 50);

INSERT INTO skill_def_aliases VALUES ('en', 'Natural World', 51);

INSERT INTO skill_def_aliases VALUES ('en', 'natural world', 51);

INSERT INTO skill_def_aliases VALUES ('en', 'natural_world', 51);

INSERT INTO skill_def_aliases VALUES ('en', 'navigate', 52);

INSERT INTO skill_def_aliases VALUES ('en', 'Navigate', 52);

INSERT INTO skill_def_aliases VALUES ('en', 'Occult', 53);

INSERT INTO skill_def_aliases VALUES ('en', 'occult', 53);

INSERT INTO skill_def_aliases VALUES ('en', 'Operate Heave Machinery', 54);

INSERT INTO skill_def_aliases VALUES ('en', 'operate heave machinery', 54);

INSERT INTO skill_def_aliases VALUES ('en', 'Operate Heavy Machinery', 54);

INSERT INTO skill_def_aliases VALUES ('en', 'operate heavy machinery', 54);

INSERT INTO skill_def_aliases VALUES ('en', 'operate_heavy_machinery', 54);

INSERT INTO skill_def_aliases VALUES ('en', 'Persuade', 55);

INSERT INTO skill_def_aliases VALUES ('en', 'persuade', 55);

INSERT INTO skill_def_aliases VALUES ('en', 'Pilot', 56);

INSERT INTO skill_def_aliases VALUES ('en', 'pilot', 56);

INSERT INTO skill_def_aliases VALUES ('en', 'psychoanalysis', 57);

INSERT INTO skill_def_aliases VALUES ('en', 'Psychoanalysis', 57);

INSERT INTO skill_def_aliases VALUES ('en', 'psychology', 58);

INSERT INTO skill_def_aliases VALUES ('en', 'Psychology', 58);

INSERT INTO skill_def_aliases VALUES ('en', 'ride', 59);

INSERT INTO skill_def_aliases VALUES ('en', 'Ride', 59);

INSERT INTO skill_def_aliases VALUES ('en', 'Geology', 60);

INSERT INTO skill_def_aliases VALUES ('en', 'geology', 60);

INSERT INTO skill_def_aliases VALUES ('en', 'chemistry', 61);

INSERT INTO skill_def_aliases VALUES ('en', 'Chemistry', 61);

INSERT INTO skill_def_aliases VALUES ('en', 'Biology', 62);

INSERT INTO skill_def_aliases VALUES ('en', 'biology', 62);

INSERT INTO skill_def_aliases VALUES ('en', 'Mathematics', 63);

INSERT INTO skill_def_aliases VALUES ('en', 'mathematics', 63);

INSERT INTO skill_def_aliases VALUES ('en', 'Astronomy', 64);

INSERT INTO skill_def_aliases VALUES ('en', 'astronomy', 64);

INSERT INTO skill_def_aliases VALUES ('en', 'Physics', 65);

INSERT INTO skill_def_aliases VALUES ('en', 'physics', 65);

INSERT INTO skill_def_aliases VALUES ('en', 'pharmacy', 66);

INSERT INTO skill_def_aliases VALUES ('en', 'Pharmacy', 66);

INSERT INTO skill_def_aliases VALUES ('en', 'Botany', 67);

INSERT INTO skill_def_aliases VALUES ('en', 'botany', 67);

INSERT INTO skill_def_aliases VALUES ('en', 'Zoology', 68);

INSERT INTO skill_def_aliases VALUES ('en', 'zoology', 68);

INSERT INTO skill_def_aliases VALUES ('en', 'Cryptography', 69);

INSERT INTO skill_def_aliases VALUES ('en', 'cryptography', 69);

INSERT INTO skill_def_aliases VALUES ('en', 'engineering', 70);

INSERT INTO skill_def_aliases VALUES ('en', 'Engineering', 70);

INSERT INTO skill_def_aliases VALUES ('en', 'meteorology', 71);

INSERT INTO skill_def_aliases VALUES ('en', 'Meteorology', 71);

INSERT INTO skill_def_aliases VALUES ('en', 'Forensic', 72);

INSERT INTO skill_def_aliases VALUES ('en', 'forensic', 72);

INSERT INTO skill_def_aliases VALUES ('en', 'Sleight of Hand', 73);

INSERT INTO skill_def_aliases VALUES ('en', 'sleight of hand', 73);

INSERT INTO skill_def_aliases VALUES ('en', 'sleight_of_hand', 73);

INSERT INTO skill_def_aliases VALUES ('en', 'spot hidden', 74);

INSERT INTO skill_def_aliases VALUES ('en', 'Spot Hidden', 74);

INSERT INTO skill_def_aliases VALUES ('en', 'spot_hidden', 74);

INSERT INTO skill_def_aliases VALUES ('en', 'stealth', 75);

INSERT INTO skill_def_aliases VALUES ('en', 'Stealth', 75);

INSERT INTO skill_def_aliases VALUES ('en', 'survival', 76);

INSERT INTO skill_def_aliases VALUES ('en', 'Survival', 76);

INSERT INTO skill_def_aliases VALUES ('en', 'Swim', 77);

INSERT INTO skill_def_aliases VALUES ('en', 'swim', 77);

INSERT INTO skill_def_aliases VALUES ('en', 'Throw', 78);

INSERT INTO skill_def_aliases VALUES ('en', 'throw', 78);

INSERT INTO skill_def_aliases VALUES ('en', 'track', 79);

INSERT INTO skill_def_aliases VALUES ('en', 'Track', 79);

INSERT INTO skill_def_aliases VALUES ('en', 'Demolitions', 80);

INSERT INTO skill_def_aliases VALUES ('en', 'demolitions', 80);

INSERT INTO skill_def_aliases VALUES ('en', 'read lips', 81);

INSERT INTO skill_def_aliases VALUES ('en', 'Read Lips', 81);

INSERT INTO skill_def_aliases VALUES ('en', 'read_lips', 81);

INSERT INTO skill_def_aliases VALUES ('en', 'hypnosis', 82);

INSERT INTO skill_def_aliases VALUES ('en', 'Hypnosis', 82);

INSERT INTO skill_def_aliases VALUES ('en', 'Artillery', 83);

INSERT INTO skill_def_aliases VALUES ('en', 'artillery', 83);

INSERT INTO skill_def_aliases VALUES ('en', 'Diving', 84);

INSERT INTO skill_def_aliases VALUES ('en', 'diving', 84);

INSERT INTO skill_def_aliases VALUES ('en', 'animal handling', 85);

INSERT INTO skill_def_aliases VALUES ('en', 'Animal Handling', 85);

INSERT INTO skill_def_aliases VALUES ('en', 'animal_handling', 85);

INSERT INTO skill_def_aliases VALUES ('zh', '会计', 1);

INSERT INTO skill_def_aliases VALUES ('zh', '人类学', 2);

INSERT INTO skill_def_aliases VALUES ('zh', '估价', 3);

INSERT INTO skill_def_aliases VALUES ('zh', '考古学', 4);

INSERT INTO skill_def_aliases VALUES ('zh', '表演', 5);

INSERT INTO skill_def_aliases VALUES ('zh', '美术', 6);

INSERT INTO skill_def_aliases VALUES ('zh', '摄影', 7);

INSERT INTO skill_def_aliases VALUES ('zh', '伪造', 8);

INSERT INTO skill_def_aliases VALUES ('zh', '文学', 9);

INSERT INTO skill_def_aliases VALUES ('zh', '书法', 10);

INSERT INTO skill_def_aliases VALUES ('zh', '乐理', 11);

INSERT INTO skill_def_aliases VALUES ('zh', '料理', 12);

INSERT INTO skill_def_aliases VALUES ('zh', '魅惑', 13);

INSERT INTO skill_def_aliases VALUES ('zh', '攀爬', 14);

INSERT INTO skill_def_aliases VALUES ('zh', '电脑使用', 15);

INSERT INTO skill_def_aliases VALUES ('zh', '信誉', 16);

INSERT INTO skill_def_aliases VALUES ('zh', '克苏鲁神话', 17);

INSERT INTO skill_def_aliases VALUES ('zh', '乔装', 18);

INSERT INTO skill_def_aliases VALUES ('zh', '闪避', 19);

INSERT INTO skill_def_aliases VALUES ('zh', '汽车驾驶', 20);

INSERT INTO skill_def_aliases VALUES ('zh', '电器维修', 21);

INSERT INTO skill_def_aliases VALUES ('zh', '电子学', 22);

INSERT INTO skill_def_aliases VALUES ('zh', '话术', 23);

INSERT INTO skill_def_aliases VALUES ('zh', '鞭子', 24);

INSERT INTO skill_def_aliases VALUES ('zh', '电锯', 25);

INSERT INTO skill_def_aliases VALUES ('zh', '斗殴', 26);

INSERT INTO skill_def_aliases VALUES ('zh', '斧', 27);

INSERT INTO skill_def_aliases VALUES ('zh', '剑', 28);

INSERT INTO skill_def_aliases VALUES ('zh', '绞具', 29);

INSERT INTO skill_def_aliases VALUES ('zh', '链枷', 30);

INSERT INTO skill_def_aliases VALUES ('zh', '矛', 31);

INSERT INTO skill_def_aliases VALUES ('zh', '步枪/霰弹枪', 32);

INSERT INTO skill_def_aliases VALUES ('zh', '冲锋枪', 33);

INSERT INTO skill_def_aliases VALUES ('zh', '弓术', 34);

INSERT INTO skill_def_aliases VALUES ('zh', '火焰喷射器', 35);

INSERT INTO skill_def_aliases VALUES ('zh', '机关枪', 36);

INSERT INTO skill_def_aliases VALUES ('zh', '手枪', 37);

INSERT INTO skill_def_aliases VALUES ('zh', '重武器', 38);

INSERT INTO skill_def_aliases VALUES ('zh', '急救', 39);

INSERT INTO skill_def_aliases VALUES ('zh', '历史', 40);

INSERT INTO skill_def_aliases VALUES ('zh', '恐吓', 41);

INSERT INTO skill_def_aliases VALUES ('zh', '跳跃', 42);

INSERT INTO skill_def_aliases VALUES ('zh', '外语', 43);

INSERT INTO skill_def_aliases VALUES ('zh', '母语', 44);

INSERT INTO skill_def_aliases VALUES ('zh', '法律', 45);

INSERT INTO skill_def_aliases VALUES ('zh', '图书馆使用', 46);

INSERT INTO skill_def_aliases VALUES ('zh', '聆听', 47);

INSERT INTO skill_def_aliases VALUES ('zh', '锁匠', 48);

INSERT INTO skill_def_aliases VALUES ('zh', '机械维修', 49);

INSERT INTO skill_def_aliases VALUES ('zh', '医学', 50);

INSERT INTO skill_def_aliases VALUES ('zh', '自然学', 51);

INSERT INTO skill_def_aliases VALUES ('zh', '领航', 52);

INSERT INTO skill_def_aliases VALUES ('zh', '神秘学', 53);

INSERT INTO skill_def_aliases VALUES ('zh', '操作重型机械', 54);

INSERT INTO skill_def_aliases VALUES ('zh', '说服', 55);

INSERT INTO skill_def_aliases VALUES ('zh', '驾驶', 56);

INSERT INTO skill_def_aliases VALUES ('zh', '精神分析', 57);

INSERT INTO skill_def_aliases VALUES ('zh', '心理学', 58);

INSERT INTO skill_def_aliases VALUES ('zh', '骑术', 59);

INSERT INTO skill_def_aliases VALUES ('zh', '地质学', 60);

INSERT INTO skill_def_aliases VALUES ('zh', '化学', 61);

INSERT INTO skill_def_aliases VALUES ('zh', '生物学', 62);

INSERT INTO skill_def_aliases VALUES ('zh', '数学', 63);

INSERT INTO skill_def_aliases VALUES ('zh', '天文学', 64);

INSERT INTO skill_def_aliases VALUES ('zh', '物理学', 65);

INSERT INTO skill_def_aliases VALUES ('zh', '药剂学', 66);

INSERT INTO skill_def_aliases VALUES ('zh', '植物学', 67);

INSERT INTO skill_def_aliases VALUES ('zh', '动物学', 68);

INSERT INTO skill_def_aliases VALUES ('zh', '密码学', 69);

INSERT INTO skill_def_aliases VALUES ('zh', '工程学', 70);

INSERT INTO skill_def_aliases VALUES ('zh', '气象学', 71);

INSERT INTO skill_def_aliases VALUES ('zh', '物证学', 72);

INSERT INTO skill_def_aliases VALUES ('zh', '妙手', 73);

INSERT INTO skill_def_aliases VALUES ('zh', '侦查', 74);

INSERT INTO skill_def_aliases VALUES ('zh', '潜行', 75);

INSERT INTO skill_def_aliases VALUES ('zh', '生存', 76);

INSERT INTO skill_def_aliases VALUES ('zh', '游泳', 77);

INSERT INTO skill_def_aliases VALUES ('zh', '投掷', 78);

INSERT INTO skill_def_aliases VALUES ('zh', '追踪', 79);

INSERT INTO skill_def_aliases VALUES ('zh', '爆破', 80);

INSERT INTO skill_def_aliases VALUES ('zh', '唇语', 81);

INSERT INTO skill_def_aliases VALUES ('zh', '催眠', 82);

INSERT INTO skill_def_aliases VALUES ('zh', '炮术', 83);

INSERT INTO skill_def_aliases VALUES ('zh', '潜水', 84);

INSERT INTO skill_def_aliases VALUES ('zh', '驯兽', 85);

INSERT INTO skill_def_aliases VALUES ('en', 'Lore', 86);

INSERT INTO skill_def_aliases VALUES ('en', 'lore', 86);

INSERT INTO skill_def_aliases VALUES ('zh', '学识', 86);

INSERT INTO skill_def_aliases VALUES ('en', 'Clairvoyance', 87);

INSERT INTO skill_def_aliases VALUES ('en', 'clairvoyance', 87);

INSERT INTO skill_def_aliases VALUES ('zh', '千里眼', 87);

INSERT INTO skill_def_aliases VALUES ('en', 'Divination', 88);

INSERT INTO skill_def_aliases VALUES ('en', 'divination', 88);

INSERT INTO skill_def_aliases VALUES ('zh', '占卜', 88);

INSERT INTO skill_def_aliases VALUES ('en', 'Medium', 89);

INSERT INTO skill_def_aliases VALUES ('en', 'medium', 89);

INSERT INTO skill_def_aliases VALUES ('zh', '灵媒', 89);

INSERT INTO skill_def_aliases VALUES ('en', 'Psychometry', 90);

INSERT INTO skill_def_aliases VALUES ('en', 'psychometry', 90);

INSERT INTO skill_def_aliases VALUES ('zh', '触物感知', 90);

INSERT INTO skill_def_aliases VALUES ('en', 'Telekinesis', 91);

INSERT INTO skill_def_aliases VALUES ('en', 'telekinesis', 91);

INSERT INTO skill_def_aliases VALUES ('zh', '念动力', 91);

INSERT INTO skill_def_aliases VALUES ('zh', '念力', 91);

INSERT INTO skill_def_aliases VALUES ('en', 'Art/Craft', 92);

INSERT INTO skill_def_aliases VALUES ('en', 'Art and Craft', 92);

INSERT INTO skill_def_aliases VALUES ('zh', '技艺', 92);

INSERT INTO skill_def_aliases VALUES ('en', 'Science', 93);

INSERT INTO skill_def_aliases VALUES ('zh', '科学', 93);

INSERT INTO skill_def_aliases VALUES ('en', 'Fighting', 94);

INSERT INTO skill_def_aliases VALUES ('zh', '格斗', 94);

INSERT INTO skill_def_aliases VALUES ('en', 'Firearms', 95);

INSERT INTO skill_def_aliases VALUES ('zh', '射击', 95);

INSERT INTO skill_def_aliases VALUES ('en', 'Custom skill', 96);

INSERT INTO skill_def_aliases VALUES ('zh', '自定义技能', 96);

INSERT INTO skill_def_aliases VALUES ('en', 'rifle', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'Rifle', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'shotgun', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'Shotgun', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'rifles', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'shotguns', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'carbine', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'Carbine', 32);

INSERT INTO skill_def_aliases VALUES ('zh', '步枪', 32);

INSERT INTO skill_def_aliases VALUES ('zh', '霰弹枪', 32);

INSERT INTO skill_def_aliases VALUES ('zh', '散弹枪', 32);

INSERT INTO skill_def_aliases VALUES ('zh', '猎枪', 32);

INSERT INTO skill_def_aliases VALUES ('zh', '来复枪', 32);

INSERT INTO skill_def_aliases VALUES ('en', 'pistol', 37);

INSERT INTO skill_def_aliases VALUES ('en', 'Pistol', 37);

INSERT INTO skill_def_aliases VALUES ('en', 'revolver', 37);

INSERT INTO skill_def_aliases VALUES ('en', 'Revolver', 37);

INSERT INTO skill_def_aliases VALUES ('en', 'pistols', 37);

INSERT INTO skill_def_aliases VALUES ('en', 'handguns', 37);

INSERT INTO skill_def_aliases VALUES ('zh', '左轮', 37);

INSERT INTO skill_def_aliases VALUES ('zh', '左轮手枪', 37);

INSERT INTO skill_def_aliases VALUES ('zh', '短枪', 37);

INSERT INTO skill_def_aliases VALUES ('en', 'smg', 33);

INSERT INTO skill_def_aliases VALUES ('en', 'SMG', 33);

INSERT INTO skill_def_aliases VALUES ('en', 'sub-machine gun', 33);

INSERT INTO skill_def_aliases VALUES ('en', 'tommy gun', 33);

INSERT INTO skill_def_aliases VALUES ('en', 'Tommy gun', 33);

INSERT INTO skill_def_aliases VALUES ('en', 'machinegun', 36);

INSERT INTO skill_def_aliases VALUES ('en', 'Machinegun', 36);

INSERT INTO skill_def_aliases VALUES ('en', 'mg', 36);

INSERT INTO skill_def_aliases VALUES ('en', 'MG', 36);

INSERT INTO skill_def_aliases VALUES ('zh', '机枪', 36);

INSERT INTO skill_def_aliases VALUES ('en', 'brawling', 26);

INSERT INTO skill_def_aliases VALUES ('en', 'Brawling', 26);

INSERT INTO skill_def_aliases VALUES ('en', 'unarmed', 26);

INSERT INTO skill_def_aliases VALUES ('en', 'Unarmed', 26);

INSERT INTO skill_def_aliases VALUES ('en', 'fists', 26);

INSERT INTO skill_def_aliases VALUES ('en', 'Fists', 26);

INSERT INTO skill_def_aliases VALUES ('en', 'fist fighting', 26);

INSERT INTO skill_def_aliases VALUES ('zh', '徒手', 26);

INSERT INTO skill_def_aliases VALUES ('zh', '拳脚', 26);

INSERT INTO skill_def_aliases VALUES ('zh', '肉搏', 26);

INSERT INTO skill_def_aliases VALUES ('en', 'archery', 34);

INSERT INTO skill_def_aliases VALUES ('en', 'Archery', 34);

INSERT INTO skill_def_aliases VALUES ('en', 'bows', 34);

INSERT INTO skill_def_aliases VALUES ('zh', '弓', 34);

INSERT INTO skill_def_aliases VALUES ('zh', '弓箭', 34);

INSERT INTO skill_def_aliases VALUES ('zh', '射箭', 34);

INSERT INTO skill_def_aliases VALUES ('en', 'heavy weapons', 38);

INSERT INTO skill_def_aliases VALUES ('en', 'Heavy Weapons', 38);

INSERT INTO skill_def_aliases VALUES ('zh', '重型武器', 38);

INSERT INTO skill_def_aliases VALUES ('en', 'flame thrower', 35);

INSERT INTO skill_def_aliases VALUES ('zh', '喷火器', 35);

INSERT INTO skill_def_aliases VALUES ('en', 'Forensics', 72);

INSERT INTO skill_def_aliases VALUES ('en', 'Language (Other)', 43);

DELETE FROM sqlite_sequence;

INSERT INTO sqlite_sequence VALUES ('skill_defs', 96);

INSERT INTO sqlite_sequence VALUES ('campaign_events', 0);

INSERT INTO sqlite_sequence VALUES ('tough_guy_uses', 0);
