PRAGMA foreign_keys = ON;
-- 113: skills the player names (docs/PULP.md "Specializations"; cocbot/specializations.py).
-- Five more families get their "name one" row, as Language (Foreign), Pilot, Survival and Lore have: Art/Craft
-- (05, Keeper Rulebook p. 58), Science (01, p. 73), Fighting and Firearms (varying bases, p. 64: the person naming
-- a new one gives its base; this row's 00 is never a named one's base) and Custom skill (a skill on no list,
-- shown under its own name; base 01 unless one is given). The first four sit in the category of their fixed
-- members, so "any Art/Craft" and the like offer them. investigators.own_language: the name of the
-- investigator's own language ("English"), shown with Language (Own); NULL when not named. Additive only.

BEGIN;

ALTER TABLE investigators ADD COLUMN own_language TEXT;

INSERT OR IGNORE INTO skill_defs(key, category_key, base) VALUES ('art_craft', 'craft', 5);
INSERT OR IGNORE INTO skill_defs(key, category_key, base) VALUES ('science', 'science', 1);
INSERT OR IGNORE INTO skill_defs(key, category_key, base) VALUES ('fighting', 'combat', 0);
INSERT OR IGNORE INTO skill_defs(key, category_key, base) VALUES ('firearms', 'shooting', 0);
INSERT OR IGNORE INTO skill_defs(key, category_key, base) VALUES ('custom_skill', 'special', 1);

INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Art/Craft' FROM skill_defs WHERE key = 'art_craft';
INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '技艺' FROM skill_defs WHERE key = 'art_craft';
INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Science' FROM skill_defs WHERE key = 'science';
INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '科学' FROM skill_defs WHERE key = 'science';
INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Fighting' FROM skill_defs WHERE key = 'fighting';
INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '格斗' FROM skill_defs WHERE key = 'fighting';
INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Firearms' FROM skill_defs WHERE key = 'firearms';
INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '射击' FROM skill_defs WHERE key = 'firearms';
INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'en', 'Custom skill' FROM skill_defs WHERE key = 'custom_skill';
INSERT OR IGNORE INTO skill_def_i18n(skill_id, lang, name) SELECT skill_id, 'zh', '自定义技能' FROM skill_defs WHERE key = 'custom_skill';

INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'en', 'Art/Craft', skill_id FROM skill_defs WHERE key = 'art_craft';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'en', 'Art and Craft', skill_id FROM skill_defs WHERE key = 'art_craft';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'zh', '技艺', skill_id FROM skill_defs WHERE key = 'art_craft';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'en', 'Science', skill_id FROM skill_defs WHERE key = 'science';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'zh', '科学', skill_id FROM skill_defs WHERE key = 'science';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'en', 'Fighting', skill_id FROM skill_defs WHERE key = 'fighting';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'zh', '格斗', skill_id FROM skill_defs WHERE key = 'fighting';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'en', 'Firearms', skill_id FROM skill_defs WHERE key = 'firearms';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'zh', '射击', skill_id FROM skill_defs WHERE key = 'firearms';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'en', 'Custom skill', skill_id FROM skill_defs WHERE key = 'custom_skill';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) SELECT 'zh', '自定义技能', skill_id FROM skill_defs WHERE key = 'custom_skill';

COMMIT;
