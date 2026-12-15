LANE A REPORT: Pulp data files

1. BUILD STATEMENT
I built four data files under data/pulp/ (22 archetypes, 40 talents, 4 roll tables, 68 occupations), a pure loader cocbot/pulp/data.py, and tests/test_pulp_data.py.
- Source of truth: the book text <book-text>/pulp-cthulhu-full-text-pypdf.txt (archetypes PDF 16-23, talents PDF 25-27, occupations PDF 25-35, tables PDF 76-79 and 83). Counts come from docs/PULP.md section 6. Skill keys come from skill_defs in a fresh database plus the six B1 keys the brief names.
- Covered: every archetype, talent, occupation and table entry in those page ranges.
- Not covered: archetype prose and traits, occupation Suggested Contacts, and talent or table wording beyond own-words summaries. All were left out on purpose because the repository is public.
- Self-check (main-thread script, not a repository test): I parsed the Credit Rating and formula of all 68 occupations straight from the source text and compared them with my transcription: 0 differences. I did the same for the core characteristics and skill lists of all 22 archetypes: 0 differences apart from a page-break artifact in the parse.

2. BASELINE (docs/audit/mechanics-baseline.md @28dc1fe)
I relied on T3.3 (skill_defs: flat specializations, 6 categories) and T4.8 (sync_builtin upserts by key and retires built-in keys missing from the file; era is free text). I checked both against the code: cocbot/occupations/catalogue.py _validate_entry and sync_builtin.

3. BASELINE GAPS
- T4.8 leaves out something B2 needs: sync_builtin retires every built-in row whose key is not in the file it is given (cocbot/occupations/catalogue.py, the UPDATE ... retired=1 at the end of sync_builtin). Syncing data/pulp/occupations.json on its own would retire all standard 7e occupations. B2 needs to merge the two files or sync by era; my test only runs it on a throwaway in-memory database.
- Not in the baseline: _validate_entry rejects any slot option that is not a skill_defs key, so occupation slots cannot hold group tokens. Following the existing file (and zh_parser.CATEGORY_OPTIONS), "Fighting", "Firearms", "Art/Craft (any)" and "Science" are choose slots that list the category's keys explicitly. Group tokens are used only in archetypes and talents.

4. USAGE EVIDENCE
None exists, and none of my decisions needed it.

5. REGIME COVERAGE
This is data plus a pure loader and does not depend on the regime. It adds no behaviour for coc7e or pulp, inside or outside a campaign. Nothing reads it until lanes B2 and C do.

6. VERIFICATION
.venv/Scripts/python -m pytest tests/test_pulp_data.py -q -> 21 passed, 239 subtests passed.
tests/test_pulp_data.py:
- Counts::test_archetype_count: 22 (PULP.md section 6)
- Counts::test_talent_count_and_tables: 40 talents; the four tables each have rolls 1-10 exactly once (PULP.md section 6, pp. 24-26)
- Counts::test_occupation_count: 68 (PULP.md section 6)
- Counts::test_roll_tables: die and entry count per table (10/10, 1D20 with 19 entries, 20); every table's rolls cover 1..N exactly once. The coverage check is the test's own code, independent of validate()
- Shape::test_archetypes_share_the_creation_rule: 100 points and 2 talents each, 1 or 2 core characteristics (pp. 15-22)
- Shape::test_summary_lengths: talent summaries 140 characters or fewer, table summaries 200 or fewer (brief)
- Shape::test_talent_effect_keys: effect keys are within the brief's five; luck_cost is null, an integer or "1:1"
- Shape::test_occupation_entries_follow_the_catalogue_schema: pulp_ prefix, era pulp, name_zh null, page 24-34, source_zh "", Credit Rating 0-99, verified false only when issues are present
- BookValues::test_archetype_core_characteristics: Cold Blooded INT, Femme Fatale APP/INT, Two-Fisted STR/SIZ, Scholar EDU, Bon Vivant SIZ (pp. 16-22)
- BookValues::test_archetype_talent_rules: Cold Blooded requires hardened; Mystic recommends psychic_power, requires nothing, special set; Dreamer and Grease Monkey recommendations; Scholar special set (pp. 17-21)
- BookValues::test_archetype_skill_lists: Hunter has rifle_shotgun and handgun and 12 printed items; Beefcake's 8 keys in book order (pp. 16, 19)
- BookValues::test_occupation_formulas_and_credit: Dilettante 50-99, Gangster Boss 60-95, Yogi 6-60, Drifter 0-5 with EDU×2+(APP|DEX|STR)×2, Zealot EDU×2+(APP|POW)×2, Author EDU×4 (pp. 26-34)
- BookValues::test_formulas_printed_with_plus: Laborer and Tribe Member transcribed literally as three terms, verified false, issues present (pp. 31, 33)
- BookValues::test_talent_luck_costs: Iron Liver 5, Tough Guy 10, Rapid Attack 10, Resilient "1:1" with sanity_luck, Keen Vision null (pp. 24-25)
- BookValues::test_talent_rolls_and_effects: Psychic Power mental 9, Endurance physical 4, Resourceful miscellaneous 10; Quick Healer 3 a day; Lucky 1D10; Mythos Knowledge cthulhu_mythos 10; Lore unlocks lore
- BookValues::test_bonus_die_versus_reminder: Keen Vision, Endurance, Strong Willed are bonus dice; Sharp Witted, Power Lifter, Scary are reminders
- BookValues::test_table_entries: insane talents 19-20 Insane skill augmentation, 12 Insanely hard to hit; real-time 6 Flee in panic; summary 3 Battered and 7 Institutionalized or apprehended; table pages 77 and 82
- AgainstDatabase::test_validate_reports_only_lane_b1_keys: validate(fresh_db()) reports no problems other than unknown-skill problems for the B1 keys (lore, the five psychic keys, @psychic). Those are allowed only when lore is absent from the fresh database. At this run the only problems were the three that cite lore or @psychic.
- AgainstDatabase::test_validate_catches_bad_entries: with climb deleted from skill_defs, validate reports it for the Adventurer archetype and the Athlete occupation. This is the fail-before pin for the unknown-key class.
- AgainstDatabase::test_expand_skills: @combat expands to the 8 combat keys (skill_defs seed); an unknown token raises ValueError
- AgainstDatabase::test_occupations_load_into_the_catalogue: catalogue.sync_builtin accepts the file (68 rows); Gun Moll is 10-80 with era pulp (p. 30)
UNCOVERED (claims no test of mine reaches):
- The skill-slot structure of most occupations. Only counts, schema and sync acceptance are tested; the lane-B diff is the check for slot content.
- The bonus_die/reminder subject lists of most talents. Only six are pinned.
- Talent and table summaries matching the book's meaning. A human or the diff has to check these.
- The suggested_occupations lists. The main-thread parse compared skill lists and cores, not these.
- validate()'s duplicate-key and tiling messages. They are exercised only on clean data, with no fail-before fixture.

7. CHANGES (all new files; no existing file touched)
- data/pulp/archetypes.json, data/pulp/talents.json, data/pulp/tables.json, data/pulp/occupations.json
- cocbot/pulp/__init__.py:1
- cocbot/pulp/data.py: occupations_path :35, Archetype :41, Talent :58, TableEntry :73, RollTable :81, archetypes/talents/tables :134-144, archetype/talent :146-151, expand_skills :158, validate :202
- tests/test_pulp_data.py: Counts :31, Shape :68, BookValues :113, AgainstDatabase :215

8. ASSUMPTIONS, CALLS, ISSUES, DENIALS, LONG JOBS
Talent calls (bonus_die = unconditional; everything else is a reminder):
- Photographic Memory: bonus_die EDU. In 7e a Know roll is the EDU roll and the bot rolls Know as EDU, so the book's unconditional "bonus die on Know rolls" covers every EDU roll.
- Sharp Witted: reminder INT, not bonus_die. The book excludes Idea rolls and the bot rolls Idea as INT, so an INT roll may be an Idea roll.
- Linguist: bonus_die language_foreign and language_own. "Language rolls" is unconditional and names neither one.
- Endurance: bonus_die CON (the chase example is an "including", not a condition).
- Arcane Insight: reminder POW (the casting roll is a Hard POW roll; it applies only when casting).
- Power Lifter: reminder STR (only for lifting).
- Night Vision: reminder spot_hidden plus the 7 shooting keys (only in darkness).
- Fast Load and Beady Eye: reminder the 7 shooting keys. Rapid Fire: reminder handgun.
- Outmaneuver: reminder the 8 combat keys. Nimble: reminder dodge.
- Scary, Shadow, Handy: reminders (the book says difficulty or bonus die at the Keeper's discretion).
- Master of Disguise: reminder disguise and acting (costs Luck, so not automatic).
- Animal Companion: bonus_die animal_handling.
- Hardened, Heavy Hitter, Quick Draw and the like: no subject. Sanity, damage and DEX order are not skill or characteristic rolls.
- Reminder subjects are written as explicit keys, not group tokens, because the brief defines a subject as a skill key or a characteristic.
Other assumptions:
- talents.json has a top-level "tables" list (key, name, book_table 3-6, d4 order 1-4, page) so the 1D4 order is data, not code.
- Occupation source_row is null (the brief does not say what it should hold).
- "verified" is false only where the transcription itself is in doubt: Laborer and Tribe Member. Specialization mappings (Pilot (Aircraft) -> pilot, Art/Craft (Instrument) -> any Art/Craft, and so on) are recorded in the slot "note" and in issues while verified stays true.
- Occupations are in book order (the book puts Archaeologist after Author).
- Table 12's page is recorded as 77 (it spans 77-78). Archetype page = the page where its heading appears (Cold Blooded 16, Hunter 19).
- Mystic: the "@psychic" token is in its skills, plus a printed item for "psychic skill(s), if the Psychic talent is taken".
- Occultist's Cthulhu Mythos option and Yogi's psychic-skill option are slot notes; keeper_note_zh stays null.
Book irregularities recorded in issues:
- Hunter's suggested occupations are word for word the Hard Boiled list.
- Steadfast and Swashbuckler suggest "Private Detective", which is not an occupation name (the book has Private Investigator).
- Butler and Yogi list 9 skills rather than 8.
- Criminal's interpersonal choice leaves out Persuade.
- Engineer prints "Operate Heavy Machine".
- Butler's and Gun Moll's Credit Ratings carry qualifiers.
- The text extraction breaks "Yogi" across the layout.
Out of scope, not done: a lookup helper such as RollTable.entry_for(roll). It was not asked for; B2 can add one.
Denials: none. Long-running jobs: none (the test run took 0.24 s). No .env file read. I did not commit anything. git status shows other lanes' modified files; mine are all new and untracked.
