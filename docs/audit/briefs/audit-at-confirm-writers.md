# Narrow closing confirmation of a small fix round (lane R3) on a Discord dice bot

Work ONLY in the frozen copy `<scratch>/rv9-src` (export of commit 515b222 of a Discord dice bot for Call of
Cthulhu 7e with a Pulp Cthulhu ruleset; Python 3.12, discord.py, SQLite; not a git repository; do not
read the real repository). The change as a diff: `<scratch>/rv9-lane-r3.diff`.

Python: `<repo>/.venv/Scripts/python.exe` (run with the frozen copy as
the working directory; `-p no:cacheprovider` for pytest; PYTHONDONTWRITEBYTECODE=1).
`tests/test_lane_r.py` shows how to drive screens and forms with simulated interactions against a
temporary database.

Papers (claims to check), in `docs/audit`:
`briefs/lane-r3-stale-fix2.md` (items Z1 to Z6), `reports/lane-r3-stale-fix2.md`, and the two closing reviews it answers,
`reports/audit-as2-gpt.md` (Minor 1 to 3, Note 1 to 3) and `reports/audit-ar-combined-writers.md` (MINOR-1, MINOR-2, NOTE-1
to NOTE-5). These and the frozen copy are all you may read.

Context: every investigator has a revision number; a screen sends the revision its values were read
at; an out-of-date screen saves nothing and is redrawn. This is the fourth look at that work and it
closes on the gate below.

## The gate

With your own scripts, not only the builder's tests:
1. `add_talent` called with the channel as its sixth positional argument in a Pulp campaign works as
   the Minor 3 reproduction requires, and no service function takes a revision before another
   positional parameter (check from source).
2. The guard: in a scratch copy, remove the drivers that exercise one WRITERS entry and one HELPERS
   entry and show the coverage check fails; add a new writer nothing calls and say what happens
   (the stated limit); confirm the two limits are written in the test module and in docs/PULP.md
   section 7. Are the new tests' expectations authored?
3. Writers and transactions were not changed for the worse: for the functions this diff touched
   (`cocbot/pulp/service.py` add_talent; the callbacks in `apps/discord_bot/views.py`,
   `creation_views.py`, `pulp_creation_views.py` that now compare first), a wrong revision changes
   nothing in any table and the right one saves and raises the revision by exactly one; the
   read-only comparison writes nothing and leaves no transaction open.
4. Run the whole test suite in halves and report the totals.

A finding above a note needs: one of those reproductions still failing; an out-of-date screen that
saves; a screen in ordinary one-panel use refused as out of date or impossible to complete; a
regression in what the earlier reviews found working; or a new test whose expectation is read back
from the code instead of authored. Anything else is a note. No finding is a valid result.

## Report (short)

1. The gate: PASSED or FAILED, with the evidence for each reproduction.
2. Z1 to Z6: closed or not, one line each. 3. Findings, if any, with file:line and reproduction.
4. What you ran, what you did not cover, every denial.

## Working rules

- Read-only: change no file in the frozen copy or anywhere in `<home>`. Scripts and
  databases go in your own temp directory or in memory. Do not start the bot, do not connect to
  Discord, do not read, print or list any `.env` file. Build unusual characters with chr(); avoid
  backticks inside inline Python.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full suite takes about 270 seconds: do not run it as one command; run test files singly or in
  halves. Do not check or estimate the clock to pace yourself.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
