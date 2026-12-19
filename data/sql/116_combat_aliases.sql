PRAGMA foreign_keys = ON;
-- 116 (fix run B6): everyday other names for the catalogue's fighting and firearms skills, English and Chinese, so
-- that naming "Firearms (Rifle)" or "Fighting (Brawling)" leads to the existing skill (cocbot.specializations
-- existing_skill) and `/check rifle` finds it. Additive only: rows in skill_def_aliases; an alias some skill
-- already has is left as it is (INSERT OR IGNORE on the (lang, alias) key).

BEGIN;

INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'rifle', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Rifle', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'shotgun', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Shotgun', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'rifles', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'shotguns', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'carbine', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Carbine', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '步枪', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '霰弹枪', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '散弹枪', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '猎枪', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '来复枪', (SELECT skill_id FROM skill_defs WHERE key = 'rifle_shotgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'pistol', (SELECT skill_id FROM skill_defs WHERE key = 'handgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Pistol', (SELECT skill_id FROM skill_defs WHERE key = 'handgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'revolver', (SELECT skill_id FROM skill_defs WHERE key = 'handgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Revolver', (SELECT skill_id FROM skill_defs WHERE key = 'handgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'pistols', (SELECT skill_id FROM skill_defs WHERE key = 'handgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'handguns', (SELECT skill_id FROM skill_defs WHERE key = 'handgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '左轮', (SELECT skill_id FROM skill_defs WHERE key = 'handgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '左轮手枪', (SELECT skill_id FROM skill_defs WHERE key = 'handgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '短枪', (SELECT skill_id FROM skill_defs WHERE key = 'handgun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'smg', (SELECT skill_id FROM skill_defs WHERE key = 'submachine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'SMG', (SELECT skill_id FROM skill_defs WHERE key = 'submachine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'sub-machine gun', (SELECT skill_id FROM skill_defs WHERE key = 'submachine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'tommy gun', (SELECT skill_id FROM skill_defs WHERE key = 'submachine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Tommy gun', (SELECT skill_id FROM skill_defs WHERE key = 'submachine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'machinegun', (SELECT skill_id FROM skill_defs WHERE key = 'machine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Machinegun', (SELECT skill_id FROM skill_defs WHERE key = 'machine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'mg', (SELECT skill_id FROM skill_defs WHERE key = 'machine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'MG', (SELECT skill_id FROM skill_defs WHERE key = 'machine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '机枪', (SELECT skill_id FROM skill_defs WHERE key = 'machine_gun'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'brawling', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Brawling', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'unarmed', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Unarmed', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'fists', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Fists', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'fist fighting', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '徒手', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '拳脚', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '肉搏', (SELECT skill_id FROM skill_defs WHERE key = 'brawl'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'archery', (SELECT skill_id FROM skill_defs WHERE key = 'bow'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Archery', (SELECT skill_id FROM skill_defs WHERE key = 'bow'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'bows', (SELECT skill_id FROM skill_defs WHERE key = 'bow'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '弓', (SELECT skill_id FROM skill_defs WHERE key = 'bow'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '弓箭', (SELECT skill_id FROM skill_defs WHERE key = 'bow'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '射箭', (SELECT skill_id FROM skill_defs WHERE key = 'bow'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'heavy weapons', (SELECT skill_id FROM skill_defs WHERE key = 'heavy_weapon'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'Heavy Weapons', (SELECT skill_id FROM skill_defs WHERE key = 'heavy_weapon'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '重型武器', (SELECT skill_id FROM skill_defs WHERE key = 'heavy_weapon'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('en', 'flame thrower', (SELECT skill_id FROM skill_defs WHERE key = 'flamethrower'));
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id) VALUES ('zh', '喷火器', (SELECT skill_id FROM skill_defs WHERE key = 'flamethrower'));

COMMIT;
