# Lane FIX1: service-side fix round

Repository: `<repo>`, base for this round: commit 0f0aeaf. The review thread is `docs/audit/reports/fix-round-1.md`: read it first, then the three audit reports beside it for the reviewers' own words and failing inputs (`audit-r1-rules.md`, `audit-r2-code.md`, `audit-r3-gpt.md`), then `docs/PULP.md` and `docs/audit/reports/lane-b2.md`. The book text, the authority for rules, is at `<book-text>/pulp-cthulhu-full-text-pypdf.txt` (outside the repository; pages separated by `=====PDFPAGE n=====`, printed page = n minus 1).

Your job: items FX1 to FX14 of the review thread, service side only. Each item is a class; the reviewers' failing inputs are members of it. Your repair statement names, for each item, the class, the population (every writer and reader of the state), the mechanism-level repair and the catching check, and includes one planted violation per item that is NOT one of the reviewers' listed inputs. FX15 and FX16 and all Discord screens are not yours.

Two other builders are editing `apps/` and `cocbot/ui/` in this same working tree right now and are calling the current service functions. Therefore:
- Do not edit anything under `apps/` or `cocbot/ui/`. Tests of theirs may be red while they work; that is not yours to fix.
- Keep every existing public function callable exactly as it is called today (same name, same positional parameters). New behaviour arrives through new functions, added optional keyword parameters, added result fields, and new error codes. Where a fix makes an existing call fail that used to succeed (for example the low-pulp switch on a finished hero), that is intended: list it.
- End your report with a section "For the Discord layer": every new function, parameter, result field, error code and changed behaviour a screen has to reflect (FX1 re-roll offer, FX2 what was cleared, FX3 join refusal and the new rule field, FX7 next-round cost, FX9 the per-hero talents setting and the join warning, FX10 warnings).

## Files you own

`cocbot/characters/service.py`, `cocbot/characters/models.py`, `cocbot/db/repo_investigators.py`, `cocbot/occupations/rules.py`, `cocbot/occupations/service.py`, `cocbot/campaigns/rules.py`, `cocbot/campaigns/service.py`, `cocbot/campaigns/checks.py`, `cocbot/pulp/rules.py`, `cocbot/pulp/service.py`, `cocbot/pulp/data.py`, `data/pulp/talents.json` (only if FX10 needs an effect field), `data/sql/100_pulp.sql` (no database with it applied exists outside tests, so edit it in place; no new migration file), `cocbot/i18n.py` (new keys only, in one marked block; two other builders append to the same file, so re-read before each edit), and the test files `tests/test_pulp_engine.py`, `tests/test_pulp_storage.py`, `tests/test_pulp_creation.py`, `tests/test_pulp_actions.py`, plus a new `tests/test_pulp_fixes.py` for the pins. Existing non-Pulp tests pass unmodified, with the standing exception: an assertion that pins a whole-catalogue total or list may be updated when you legitimately extend that catalogue; list each such edit.

## Notes on particular items

- FX1: the creation check exposes the state as data (which characteristic, its value, why it is flagged), not only as a message.
- FX3: `allow_other_ruleset` joins the rule profile with the same validation and JSON treatment as the other fork fields; see FX14 for how defaults are stored.
- FX9: a new column on `investigators` in 100_pulp.sql; the model, repository and service follow the pattern of `low_pulp_hp`.
- FX12: SQLite cannot add a CHECK to an existing column; use BEFORE INSERT and BEFORE UPDATE OF ruleset triggers.
- FX14: old JSON without the keys already loads with defaults; the change is on the writing side. A profile whose fork fields are all at their defaults must serialize exactly as upstream's `CampaignRules.to_json` at 28dc1fe did (check with `git show 28dc1fe:cocbot/campaigns/rules.py`); pin that with a test whose expected string is typed from that upstream code.

Run your five Pulp test files plus `tests/test_service.py`, `tests/test_occupations.py`, `tests/test_campaigns.py`, `tests/test_rolls.py`, `tests/test_migrations.py`, `tests/test_migration_015.py`, `tests/test_m2_ux.py`. Not the whole suite.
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

Write the full report to `docs/audit/reports/lane-fix1.md`. Then send main a summary of at most 40 lines: what is done, what is not, test counts, assumptions that need a decision, denials. The dispatcher reads the file for the rest.


1. Build statement: what you are building, the authored source of truth for each expected value, the population your change covers and any member it does not.
2. Baseline: `docs/audit/mechanics-baseline.md` at 28dc1fe. List the trace ids (T1..T6) you relied on. Treat its entries as claims to challenge, not facts.
3. Baseline gaps: mechanics you needed that it lacked or got wrong, traced file:line.
4. Usage evidence: none exists (the fork has never been deployed). Say if any decision of yours would have needed it.
5. Regime coverage: behaviour for `coc7e` and for `pulp`; inside a campaign and outside one.
6. Verification: each test (file::name), what it pins, where its expected value comes from, and the pytest result with counts. Then an UNCOVERED list of claims no test of yours reaches.
7. Changes: file:line for each.
8. Assumptions, denials, long-running jobs.
