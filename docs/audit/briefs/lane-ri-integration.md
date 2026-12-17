# Lane RI: integrate the talent work into the out-of-date-screens branch

You are the builder for an integration on a Discord dice bot (Call of Cthulhu 7e with a Pulp Cthulhu
ruleset; Python 3.12, discord.py, SQLite). Work area: the git worktree `<repo>` (branch lane-r). A
merge of branch lane-t2 into lane-r is IN PROGRESS there, started by the dispatcher with
`git merge --no-ff lane-t2`: six files have conflict markers (`cocbot/i18n.py`,
`cocbot/pulp/service.py` (two places), `tests/test_occupations.py`, `tests/test_playthrough_fixes.py`,
`tests/test_pulp_storage.py`, `tests/test_specializations.py`); everything else merged
automatically and is staged. Do not abort the merge, do not commit, do not run any other git command
that changes the index beyond `git add` of files you have resolved. The dispatcher commits.

## The two sides (both suites passed before the merge)

- lane-r (777d196; 852 passed): one revision number per investigator (migration 106). Every write to
  an investigator's own rows calls `touch` first; a screen sends the revision its values were read
  at; an out-of-date screen saves nothing and is redrawn. A guard in `tests/test_lane_r.py` records
  every write through SQLite while the writer and screen tests run and checks it against authored
  lists (WRITERS, HELPERS, EXEMPT, DRIVERS, SCREENS). Papers:
  `docs/audit/brief-lane-r.md`,
  `reports/lane-r-stale-screens.md`, `briefs/lane-r2-stale-fix.md`, `reports/lane-r2-stale-fix.md`, `census-writes.md`.
- lane-t2 (cffbd65; 890 passed): talent stage 2 (migration 105, table `roll_talents`): a `declare`
  option on `/check` that can pay Luck and applies a talent part with the roll, apply buttons on the
  roll message that write a new linked roll, talents in `/rolls` and the Keeper's history, plus three
  fix rounds. Papers in the same folder: `brief-lane-t2.md`, `report-lane-t2.md`,
  `report-lane-t3.md`, `report-lane-t4.md`, `report-lane-t5.md`.

## Items

I1. Resolve the six conflicts so that both sides' behaviour is kept. The migration lists in the four
    test files hold 105 and 106 both, in order. In `cocbot/i18n.py` both blocks of strings are kept.
    In `cocbot/pulp/service.py` read both sides' reports for the functions involved before choosing:
    lane-r put the revision comparison and `touch` into the Pulp writers and their rollback
    clauses; lane-t2 changed talent lookup by name, the Luck payment used by a declared part, the
    talent award's Sanity receipt and its campaign context. The result has every change from both.
    Also check the files that merged automatically where both sides changed the same function
    (`cocbot/rolls/service.py`, `cocbot/campaigns/service.py`, `apps/discord_bot/pulp_cog.py`,
    `apps/discord_bot/main.py`, `apps/discord_bot/characters_cog.py`, `docs/PULP.md`,
    `docs/MANUAL_TESTING.md`): read each merged function once for a silent mis-merge.

I2. The revision covers what the talent work added. Enumerate every write to an investigator's own
    rows that lane-t2 introduced or changed (the Luck payment of a declared part, made inside the
    roll's transaction by `cocbot/pulp/roll_talents.py`; adding and removing a talent by name; any
    other) and make each follow lane-r's rule: `touch` first in its transaction, exactly once;
    listed in the guard's authored lists with a driver; a declared roll that pays personal Luck
    raises the investigator's revision, and one that pays campaign Luck or pays nothing does not.
    Writes of roll rows and `roll_talents` rows are not an investigator's own rows and need no
    revision; say in your report how you established that for each new table. Extend the runtime
    recorder's coverage so the talent tests that pay Luck run under it.

I3. Screens. Lane-t2's roll message buttons and the `declare` option are play, not sheet screens:
    they send no revision. Confirm that none of them writes an investigator's own rows from values
    shown on a screen (if one does, it must send the revision; report it). After a declared roll
    pays personal Luck, a sheet or creation screen drawn before it is out of date: pin that with one
    test (draw the sheet's characteristics form, declare a Luck-paying part, submit the form:
    nothing saved, the out-of-date message, the redrawn form shows the new Luck).

I4. Both suites' tests pass together, unchanged in meaning: where a test from one side fails because
    of the other side's rule (for example a talent test that drives a view with a stale revision, or
    a lane-r list that lacks a talent writer), fix the test's set-up or the list, not the rule, and
    list each such change with its reason. Run the full suite at the end.

I5. Docs: `docs/PULP.md` and `docs/MANUAL_TESTING.md` read correctly as one document after the
    merge (no duplicated or contradictory lines where both sides edited section 7 or the checklists);
    add one sentence to "Out-of-date screens" that a declared talent paying Luck from the sheet makes
    open sheet screens out of date.

Stop and report, without building around it, if keeping both behaviours in a conflict needs a design
decision the papers do not settle.

## Working rules

- Work only in `<repo>`. Do not commit, push, pull, or switch branches; the dispatcher commits.
  Do not start the bot (`run-bot.cmd`, entry points under `apps/`), do not connect to Discord, do
  not read, print or list any `.env` file.
- Python: `<repo>/.venv/Scripts/python.exe`, run with your work area as
  the working directory; pytest with `-p no:cacheprovider`. Run single test files while you work. The
  full suite takes about 130 seconds: run it once at the end with an explicit timeout of 270000 ms;
  the dispatcher runs it again.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Start
  anything longer detached with a log and poll it; report any such job (what, how long, why it could
  not be split). Do not check or estimate the clock to pace yourself; the work is bounded by the item
  list: each item is done whole or left untouched and named in your report.
- Stop and report, without building around it, when: an item needs a mechanism this brief did not
  name; a fix needs a second condition at a decision point you already changed, or reopens something
  an earlier item closed; you are about to add a check, helper or tool nobody asked for.
- Repository rules (AGENTS.md in the work area): no rulebook text anywhere (names, numbers, page
  references and summaries in our own words only); every user-facing string in `cocbot/i18n.py` in
  English and Chinese; migrations 100 to 102 are live and must not be edited (103 and 104 are not yet
  live and may be edited); `pulp_events` is append-only and Pulp actions are idempotent by request
  id; keep changes to upstream's files small. Scratch copies and scripts go in
  `<scratch>/<your-own-folder>`, never in the work area.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.

## Report (your final message)

1. baseline: path and what you relied on. 2. baseline gaps you traced (file:line). 3. Each item: done
/ not done, the repair statement you worked to (class, invariant, mechanism), files, and the tests
that pin it. 4. Fail-before / pass-after evidence: for each item, the planted violation or the old
code against the new test, run in a scratch copy, with result lines. 5. Existing tests you changed and
why each change is legitimate. 6. The final full-suite result line. 7. UNCOVERED: claims no test
reaches. 8. Choices you made where the brief was silent. 9. Denials and long jobs.
