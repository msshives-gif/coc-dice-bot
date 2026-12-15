# Lane A: Pulp data files

Repository: `<repo>` (a Discord dice bot for Call of Cthulhu 7e; Python). Read `docs/PULP.md` (the rules checklist) and `docs/audit/plan.md` first.

Your job: transcribe the book's data tables into JSON data files, write a small pure loader, and test them. Accuracy is the whole job: a second lane from a different model family is transcribing the same tables independently, and the two results will be diffed by script.

Source text (outside the repository, do not copy it in): `<book-text>/pulp-cthulhu-full-text-pypdf.txt`. Pages are separated by lines `=====PDFPAGE n=====`; the book's printed page number is n minus 1. Table rows sometimes wrap or interleave with picture captions and sidebars; read around a page break before deciding an entry ends. If the text is ambiguous or damaged for an entry, record it in an `issues` list on that entry and in your report rather than guessing.

## Files you own (create; touch nothing else)

- `data/pulp/archetypes.json`
- `data/pulp/talents.json`
- `data/pulp/tables.json`
- `data/pulp/occupations.json`
- `cocbot/pulp/__init__.py`, `cocbot/pulp/data.py`
- `tests/test_pulp_data.py`

## Skill keys

The bot's skills are flat keys in the table `skill_defs` (dump them with a fresh database: `tests/helpers.py::fresh_db`). Specializations are separate skills: Art/Craft ones are the category `craft` (acting, fine_art, photography, forgery, literature, calligraphy, music_theory, cuisine), sciences are category `science`, Fighting ones are category `combat`, Firearms ones are category `shooting`. Language (Other) is `language_foreign`, Language (Own) is `language_own`, Pilot is `pilot`, Survival is `survival`.
Lane B1 is adding six keys in a migration that may not exist yet when you run: `lore` (category special), and category `psychic`: `clairvoyance`, `divination`, `medium`, `psychometry`, `telekinesis`. Use them as if present.

Group tokens you may use in skill lists: `@combat`, `@shooting`, `@craft`, `@science`, `@psychic` mean "any skill of that category". Mapping rules: "Fighting (any)" is `@combat`; "Fighting (Brawl)" is `brawl`; "Firearms (any)" is `@shooting`; "Firearms (Handgun)" is `handgun`; "Art/Craft (any)" is `@craft`; "Art/Craft (Acting)" is `acting`; "Science (any)" is `@science`; "Science (Astronomy)" is `astronomy`; "Language Other (any)" is `language_foreign`; "Pilot (any)" is `pilot`; "Survival (any)" is `survival`; "Navigation" is `navigate`. A specialization the bot has no skill for (Art/Craft (Technical Drawing), (Instrument), (Typing)...) is mapped to its category token and noted in that entry's `issues`.

## Item 1: `data/pulp/archetypes.json` (book pp. 15-22, PDF pages 16-23)

22 archetypes. `{"schema": 1, "archetypes": [...]}`, each:
`{"key", "name", "page", "core": ["DEX","APP"], "bonus_points": 100, "skills": [keys and tokens], "skills_as_printed": ["Climb", "Fighting (any)", ...], "talents": {"count": 2, "required": [talent keys], "recommended": [talent keys]}, "suggested_occupations": [names as printed], "special": null or a short own-words note, "issues": []}`.
Notes: the Hunter entry's skill list starts at the foot of p. 19 and its occupations continue on p. 20. Cold Blooded requires the talent Hardened. The Mystic prose says the Psychic talent must be taken while its bullet says recommended: record it as recommended and put the conflict in `special`. Scholar has a special rule (starts as a non-believer). Do not transcribe the descriptive prose or the suggested traits.

## Item 2: `data/pulp/talents.json` (book pp. 23-26, PDF pages 24-27)

40 talents in four tables of ten (physical, mental, combat, miscellaneous; the 1D4 order of the tables is physical 1, mental 2, combat 3, miscellaneous 4). Each:
`{"key", "name", "table", "roll": 1-10, "page", "summary": own words, at most 140 characters, "bonus_die": [subjects], "reminder": [subjects], "luck_cost": null | integer | "1:1", "effects": {...}, "issues": []}`.
- `bonus_die`: subjects for which the talent gives a bonus die every time, with no condition. A subject is a skill key or one of STR CON SIZ DEX APP INT POW EDU. Use it only where the book's wording is unconditional (for example a bonus die to all rolls of one skill or one characteristic).
- `reminder`: subjects where the talent applies only under a condition, at the Keeper's discretion, or changes difficulty rather than dice. The bot will show the summary as a reminder on those rolls.
- `effects`: machine-readable extras where they exist, with these keys only: `healing_per_day` (integer), `luck_recovery_bonus` (dice string), `starting_skill` ({"skill": key, "value": n}), `unlocks` ([keys or tokens the talent gives access to]), `sanity_luck` (true for the talent that trades Luck for Sanity loss 1 for 1).
Decide `bonus_die` versus `reminder` from the book's wording and explain each non-obvious call in your report (the Know roll, the Idea roll exclusion, and Language rolls need care: the bot rolls Know as EDU and Idea as INT).

## Item 3: `data/pulp/tables.json`

`{"schema": 1, "tables": {"bout_real_time": {...}, "bout_summary": {...}, "insane_talents": {...}, "failed_casting": {...}}}`; each table `{"name", "page", "die": "1D10" or "1D20", "entries": [{"roll": [lo, hi], "name", "summary": own words, at most 200 characters}]}`.
Sources: Table 10 (p. 75), Table 11 (p. 76), Table 12 (pp. 77-78, the last entry covers 19-20), Table 13 (p. 82). The failed-casting entries have no titles in the book: give each a short name of your own.

## Item 4: `data/pulp/occupations.json` (book pp. 24-34, PDF pages 25-35)

68 occupations (docs/PULP.md section 6), from "Actor, Film" to "Zealot". The entries are interleaved with the talent tables and with picture captions; several run across page breaks (Butler, Investigative Journalist, Hunter is not an occupation).
Use exactly the schema of `data/occupations/occupations.json` (read it, `cocbot/occupations/catalogue.py` and `scripts/import_occupations.py` for the conventions: `skill_points` terms, slot kinds fixed / choose / any, how "one interpersonal skill" and "any two other skills" are encoded). Differences: key is `pulp_<slug>`; `"era": "pulp"`; `name_zh` null; `source_zh` empty; add `"page"` and `"skills_as_printed"` (the skill list as the book gives it, item by item); `"verified": true` only for entries you transcribed with no doubt, otherwise false with `issues`.
Record formulas exactly as printed, including the two the book prints with "+" where others have "or" (Laborer, Tribe Member): transcribe what is printed and add an issue note. A skill named without a specialization where the bot needs one ("Fighting", "Firearms", "Science") is a choose slot over that category. The top-level `source` object says the data is structured data from Pulp Cthulhu (Chaosium), names and numbers only.

## Item 5: `cocbot/pulp/data.py`

Pure module, no Discord, no database writes. Frozen dataclasses `Archetype`, `Talent`, `TableEntry`, `RollTable`; cached loaders `archetypes()`, `talents()`, `tables()` returning dicts by key; `archetype(key)`, `talent(key)`; `expand_skills(tokens, conn)` resolving group tokens to skill keys through `skill_defs.category_key`; `occupations_path()`; `validate(conn) -> list[str]` returning problems (unknown skill keys, unknown talent keys in archetypes, roll ranges that do not tile the die, duplicate keys). Paths via `cocbot.config.repo_root()`.

## Item 6: `tests/test_pulp_data.py`

stdlib unittest in the style of the existing tests. Expected values are authored from the book, never recomputed from the files: the counts in docs/PULP.md section 6; every table's rolls tile 1..N exactly; each talent table has rolls 1-10 once; at least twelve spot values typed in by you from the book text across archetypes, talents and occupations (a core characteristic, a Credit Rating range, a formula, a Luck cost, a table entry at a given roll); `validate(fresh_db())` returns no problems apart from the six keys lane B1 adds (the test must pass both before and after that migration lands: compute the allowed-missing set from whether `lore` exists in the fresh database).

## Rules for this lane

- You never commit, push or deploy. Leave your changes in the working tree. Another builder is editing other files in the same tree at the same time: touch only the files named for your lane, use tight edit anchors, and re-read a file before each edit.
- The build skill asks for a statement before editing. This is a synchronous run, so write that statement at the top of your report and proceed without waiting. A policy question this brief does not settle is stated as an explicit assumption in the report, never chosen silently.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If what is denied is the access itself (secrets, network, files outside your area, anything destructive or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure which: treat it as access. List every denial in your report.
- No single tool call or wait may run longer than 4 minutes 30 seconds: pass an explicit timeout of 270000 ms or less. A job that needs longer is started in the background with a log and polled in calls of 4:30 or less. Report every such job: what it was, how long it ran, and why it could not be split.
- There is no time limit on the lane as a whole. Do not check or estimate the clock to pace yourself. The work is bounded by the item list: each item is done whole or left untouched. Stop and report if an item needs a mechanism this brief does not name, if a fix needs a second condition at the same decision point, or if you are about to add a check, helper or tool nobody asked for.
- Never read, print or edit any `.env` file.
- Python: `.venv/Scripts/python -m pytest tests/<file> -q` from the repo root (Windows, Git Bash). Run your own test files and the existing test files your change touches. Do not run the whole suite; the dispatcher does.
- No rulebook text goes into the repository: names, numbers and summaries in your own words only. The repository is public.

## Report (every field; an empty field is stated as empty)

1. Build statement: what you are building, the authored source of truth for each expected value, the population your change covers and any member it does not.
2. Baseline: `docs/audit/mechanics-baseline.md` at 28dc1fe. List the trace ids (T1..T6) you relied on. Treat its entries as claims to challenge, not facts.
3. Baseline gaps: mechanics you needed that it lacked or got wrong, traced file:line.
4. Usage evidence: none exists (the fork has never been deployed). Say if any decision of yours would have needed it.
5. Regime coverage: behaviour for `coc7e` and for `pulp`; inside a campaign and outside one.
6. Verification: each test (file::name), what it pins, where its expected value comes from, and the pytest result with counts. Then an UNCOVERED list of claims no test of yours reaches.
7. Changes: file:line for each.
8. Assumptions, denials, long-running jobs.
