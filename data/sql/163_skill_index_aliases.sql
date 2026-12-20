-- Keeper Rulebook p. 56, Investigator Handbook p. 98.
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id)
SELECT 'en', 'Forensics', skill_id FROM skill_defs WHERE key = 'forensic';
INSERT OR IGNORE INTO skill_def_aliases(lang, alias, skill_id)
SELECT 'en', 'Language (Other)', skill_id FROM skill_defs WHERE key = 'language_foreign';
