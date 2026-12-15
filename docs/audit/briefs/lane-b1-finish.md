# Lane B1-finish: complete the engine lane

Repository: `<repo>`. The previous builder on lane B1 stopped without reporting. Its brief is `docs/audit/briefs/lane-b1-engine.md`; its uncommitted work is in the working tree (`git diff` against 28dc1fe, plus new files `cocbot/rulesets.py`, `data/sql/016_pulp.sql`, `tests/test_pulp_engine.py`, `tests/test_pulp_storage.py`). Read `docs/PULP.md`, `docs/audit/plan.md`, `docs/audit/mechanics-baseline.md` and that brief first. You own the same files that brief names, plus the three test assertions listed below. Lane A (`data/pulp/`, `cocbot/pulp/`, `tests/test_pulp_data.py`) is finished: do not edit it.

Current state, measured by the dispatcher: the full suite gives 363 passed, 2 failed. Both failures are existing tests that pin the exact list of migrations.

## Items

1. Renumber the Pulp migration to `data/sql/100_pulp.sql` (the fork's migrations use 100 and up so they never collide with upstream's next numbers). Confirm the runner in `cocbot/db/migrate.py` accepts it and applies it after 015, and that a database already at 015 applies it. Update every reference (tests, comments, docs under docs/pulp).

2. Skills (item 2 of the original brief, not done): in `100_pulp.sql` add `skill_defs.ruleset TEXT` (NULL means every ruleset) and the six Pulp skills flagged `'pulp'`: `lore` (category special, base 1) and a new category `psychic` with `clairvoyance`, `divination`, `medium`, `psychometry`, `telekinesis` (base 0), with English and Chinese names and aliases in the same tables and style as migrations 002-005. `all_skill_keys(conn, ruleset=None)` in `cocbot/occupations/service.py`: without a ruleset, or for coc7e, the Pulp-only skills are excluded; for 'pulp' all are returned. Name lookup (`resolve_skill`) still finds them for everyone. Check `cocbot/ui/skill_picker.py` and `cocbot/occupations/zh_parser.py` `CATEGORY_OPTIONS` for anything that enumerates categories and would break or mislabel the new `psychic` category, and report what you find (fix only inside your files).

3. Existing-test assertions you may change, and no others: `tests/test_migrations.py` lines 22 and 48 (85 becomes 91); `tests/test_occupations.py` line 341 (append `"100_pulp.sql"` to the expected list). `tests/test_migration_015.py` must pass unmodified. Add a test of your own that names the six new keys exactly and checks that the other 85 keys and their bases are unchanged, and one that a coc7e picker list still has 85 while a Pulp one has 91.

4. As-built check of the original brief's items 1 to 10: for each, state done, partly done (what is missing) or not done, with file:line, by reading the code and the two new test files. Complete whatever is missing. Pay attention to: every caller in baseline trace T1 passing the ruleset; `roll_all` call order for coc7e unchanged; old campaign rule JSON loading; `luck_over_cap` having catalogue entries in both languages; `set_ruleset` clamping stored hit points.

5. Run `tests/test_pulp_engine.py`, `tests/test_pulp_storage.py`, `tests/test_pulp_data.py`, `tests/test_migrations.py`, `tests/test_migration_015.py`, `tests/test_occupations.py`, `tests/test_m2_ux.py`, `tests/test_mechanics.py`, `tests/test_service.py`, `tests/test_rolls.py`, `tests/test_campaigns.py`.

6. Write the lane's report to `docs/audit/reports/lane-b1-engine.md` and send the same text to main.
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
