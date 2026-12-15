# Lane FIX2: closing fix round

Repository: `<repo>`, base commit 5ed0fd5 (plus an uncommitted README.md edit by the dispatcher: leave README.md alone). You are the only builder in the tree. The review thread is `docs/audit/reports/fix-round-2.md`: read it first, then the three audit reports beside it for the reviewers' own words and failing inputs (`audit-s1-fixes.md`, `audit-s2-discord.md`, `audit-s3-gpt.md`), then `docs/PULP.md`. Earlier builder reports in the same folder (`lane-fix1.md`, `lane-int.md`) describe the code you are changing; they are claims, read the code. The book text, the authority for rules, is at `<book-text>/pulp-cthulhu-full-text-pypdf.txt` (outside the repository; pages separated by `=====PDFPAGE n=====`, printed page = n minus 1).

Your job: items CX1 to CX16. Each is a class; the reviewers' inputs are members of it. Your repair statement (top of the report, written before editing) names for each item the class, the population (every writer and reader), the mechanism-level repair and the catching check, with one planted violation per item that is not one of the reviewers' inputs.

## Files you own

Everything under `apps/discord_bot/`, `cocbot/`, `data/pulp/talents.json` and `data/pulp/tables.json` (CX8 wording only: change no key, number, roll or effect), `data/sql/100_pulp.sql` (edit in place: no database exists yet, the bot has never been started; after this round the file is frozen), `docs/PULP.md`, and the Pulp test files (`tests/test_pulp_*.py`). Non-Pulp tests pass unmodified, with the standing exception for assertions that pin a whole-catalogue total or list (list each such edit). Do not touch `README.md`, `data/pulp/occupations.json` or `data/pulp/archetypes.json`.

## Notes on particular items

- CX10: the standard-7e behaviour to restore is the one at 28dc1fe (`git show 28dc1fe:cocbot/characters/check_target.py`): an unknown-skill answer for a name that is not one of the 85 standard skills. Pin it with tests whose expected values come from that commit's behaviour, for both languages, and keep a Pulp hero able to roll all 91.
- CX12: one new column on `investigators` in 100_pulp.sql; model, repository and service follow the pattern of the other fork columns. Every writer of a characteristic value is in the population (roll all, core re-roll, entry forms, quick entry, ruleset switch, archetype set, change and clear). Remove the below-70 error and its tests in favour of the pending gate and the value warning; say so in the report.
- CX8: after rewording, confirm with a 5-word-window comparison against the book text that none of the four entries shares a 5-word sequence with it, and keep each within the length limits the data tests enforce.
- CX1: the existing 7e Luck flow guards the same class with a state version (`apps/discord_bot/roll_views.py`); read how before choosing the mechanism.
- CX4: measure, do not assume: build the longest case from the repository's data for each message and assert its rendered length in both single-language and bilingual mode.
- Also update `docs/PULP.md` where behaviour changes (CX6, CX7, CX11, CX12) and add a short "Known limits" section for the accepted standard-7e surface differences.

Run every `tests/test_pulp_*.py` plus `tests/test_discord_layer.py`, `tests/test_creation_ux.py`, `tests/test_roll_discord.py`, `tests/test_keeper_discord.py`, `tests/test_m2_ux.py`, `tests/test_campaigns.py`, `tests/test_check_target.py`, `tests/test_service.py`, `tests/test_migrations.py`. Not the whole suite.
## Rules for this lane

- You never commit, push or deploy. Leave your changes in the working tree. Touch only the files named for your lane.
- The build skill asks for a statement before editing. This is a synchronous run, so write that statement at the top of your report and proceed without waiting. A policy question this brief does not settle is stated as an explicit assumption in the report, never chosen silently.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If what is denied is the access itself (secrets, network, files outside your area, anything destructive or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure which: treat it as access. List every denial in your report.
- No single tool call or wait may run longer than 4 minutes 30 seconds: pass an explicit timeout of 270000 ms or less. A job that needs longer is started in the background with a log and polled in calls of 4:30 or less. Report every such job: what it was, how long it ran, and why it could not be split.
- There is no time limit on the lane as a whole. Do not check or estimate the clock to pace yourself. The work is bounded by the item list: each item is done whole or left untouched. Stop and report if an item needs a mechanism this brief does not name, if a fix needs a second condition at the same decision point, or if you are about to add a check, helper or tool nobody asked for.
- Never read, print or edit any `.env` file.
- Python: `.venv/Scripts/python -m pytest tests/<file> -q` from the repo root (Windows, Git Bash). Run your own test files and the existing test files your change touches. Do not run the whole suite; the dispatcher does.
- No rulebook text goes into the repository: names, numbers and summaries in your own words only. The repository is public.

## Report (every field; an empty field is stated as empty)

Write the full report to `docs/audit/reports/lane-fix2.md`. Then send main a summary of at most 40 lines: what is done, what is not, test counts, assumptions that need a decision, denials. The dispatcher reads the file for the rest.


1. Build statement: what you are building, the authored source of truth for each expected value, the population your change covers and any member it does not.
2. Baseline: `docs/audit/mechanics-baseline.md` at 28dc1fe. List the trace ids (T1..T6) you relied on. Treat its entries as claims to challenge, not facts.
3. Baseline gaps: mechanics you needed that it lacked or got wrong, traced file:line.
4. Usage evidence: none exists (the fork has never been deployed). Say if any decision of yours would have needed it.
5. Regime coverage: behaviour for `coc7e` and for `pulp`; inside a campaign and outside one.
6. Verification: each test (file::name), what it pins, where its expected value comes from, and the pytest result with counts. Then an UNCOVERED list of claims no test of yours reaches.
7. Changes: file:line for each.
8. Assumptions, denials, long-running jobs.
