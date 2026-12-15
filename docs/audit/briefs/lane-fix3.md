# Lane FIX3: fix round 3 (small, after the closing read)

Work in the git worktree `<fix3-worktree>` (branch fix3, at commit d6057d1). Do NOT edit anything under `<repo>` except your report file named below: the live bot runs from that tree. You are the only builder in the worktree. The review thread is `<repo>/docs/audit/reports/fix-round-3.md`: read it first, then the two reports beside it for the reviewers' own words and failing inputs (`audit-t1-closing.md`, `audit-t2-gpt.md`), then `docs/PULP.md` in the worktree. The previous builder's report (`lane-fix2.md`, same reports folder) describes the code you are changing; it is a set of claims, read the code. The book text, the authority for rules, is at `<book-text>/pulp-cthulhu-full-text-pypdf.txt` (outside the repository).

Your job: items DX1 to DX10, nothing else. Each is a class; the reviewers' inputs are members of it. Your repair statement (top of the report, written before editing) names for each item the class, the population (every writer and reader), the mechanism-level repair and the catching check, with one planted violation per item that is not one of the reviewers' inputs. The "queued as known limits" list is NOT to be fixed: DX10 only documents it.

## Files you own (in the worktree)

Everything under `apps/discord_bot/`, `cocbot/`, `docs/PULP.md`, and the Pulp test files (`tests/test_pulp_*.py`). Non-Pulp tests pass unmodified. Do not touch `README.md`, anything under `data/`, or any non-Pulp test.

`data/sql/100_pulp.sql` is FROZEN: the bot has been started and a database exists. No item needs a schema change; if you find one does, stop and report instead of editing a migration.

## Notes on particular items

- DX1: one decision point, in the service. The preview already returns the investigator, campaign, Luck and cost (`PulpService.preview`, `PulpPreview`); the action compares what it resolved with what the prompt showed and refuses before writing. Do not add a state-version column. A replay (same prompt key, already executed) still answers with the stored result as now. Pin it for every spend kind with: active hero switched between prompt and press; campaign fumble cost changed 10 to 25; Luck changed; campaign visibility switched to private (outcome private) and to public (outcome public).
- DX2: read how the Keeper's history lines are rendered (`cocbot/ui/keeper_text.py` history_text, the `ev_pulp_*` strings, `campaign_events.ref_id`) before choosing where the detail comes from. No new column, no new table.
- DX4: for a coc7e ruleset in force the result must be byte-identical to today's; pin Computer Use at 05 for 7e with and without a sheet and 00 for Pulp with and without one.
- DX6: reuse the mechanism CX4 introduced (`pulp_text.data_lang`, `split_message`); for an embed field, which cannot be split, show what fits and say how many more.
- DX9: no new test harness; fix the two assertions and the docstrings.

Run every `tests/test_pulp_*.py` plus `tests/test_discord_layer.py`, `tests/test_creation_ux.py`, `tests/test_roll_discord.py`, `tests/test_keeper_discord.py`, `tests/test_m2_ux.py`, `tests/test_campaigns.py`, `tests/test_check_target.py`, `tests/test_service.py`, `tests/test_migrations.py`. Not the whole suite; the dispatcher runs it.

## Rules for this lane

- You never commit, push or deploy. Leave your changes uncommitted in the worktree. Touch only the files named for your lane.
- The build skill asks for a statement before editing. This is a synchronous run, so write that statement at the top of your report and proceed without waiting. A policy question this brief does not settle is stated as an explicit assumption in the report, never chosen silently.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If what is denied is the access itself (secrets, network, files outside your area, anything destructive or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure which: treat it as access. List every denial in your report.
- No single tool call or wait may run longer than 4 minutes 30 seconds: pass an explicit timeout of 270000 ms or less. A job that needs longer is started in the background with a log and polled in calls of 4:30 or less. Report every such job: what it was, how long it ran, and why it could not be split.
- There is no time limit on the lane as a whole. Do not check or estimate the clock to pace yourself. The work is bounded by the item list: each item is done whole or left untouched. Stop and report if an item needs a mechanism this brief does not name, if a fix needs a second condition at the same decision point, or if you are about to add a check, helper or tool nobody asked for.
- Never read, print or edit any `.env` file. Never start the bot.
- Python: the worktree has no virtual environment of its own. From the worktree root run `<repo>/.venv/Scripts/python -m pytest tests/<file> -q` (Windows, Git Bash). First confirm the tests import the worktree's code, not the main tree's: `<repo>/.venv/Scripts/python -c "import cocbot; print(cocbot.__file__)"` run from the worktree root must print a path under the worktree; if it does not, stop and report.
- No rulebook text goes into the repository: names, numbers and summaries in your own words only. The repository is public.

## Report (every field; an empty field is stated as empty)

Write the full report to `<repo>/docs/audit/reports/lane-fix3.md`. Then send main a summary of at most 30 lines: what is done, what is not, test counts, assumptions that need a decision, denials.

1. Build statement and repair statement (per item: class, population, repair, catching check, planted violation).
2. Baseline gaps: mechanics you needed that the earlier reports lacked or got wrong, traced file:line.
3. Regime coverage: behaviour for `coc7e` and for `pulp`; inside a campaign and outside one.
4. Verification: each test (file::name), what it pins, where its expected value comes from, the pytest result with counts before and after, and fail-before evidence. Then an UNCOVERED list.
5. Changes: file:line for each.
6. Assumptions, denials, long-running jobs.
