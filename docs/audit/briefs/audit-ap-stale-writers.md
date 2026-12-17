# Review of "out-of-date screens" (lane R) on a Discord dice bot

You are reviewing a change to a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset
(Python 3.12, discord.py, SQLite). Work ONLY in these frozen copies (exports, not git repositories;
other agents are editing the real repository, so do not read that):

- Code under review: `<scratch>/rv5-src` (export of commit fb39810).
- Before the change: `<scratch>/rv5-base` (export of commit 9f1126c).
- The change as a diff: `<scratch>/rv5-lane-r.diff`.

Python with the bot's dependencies: `<repo>/.venv/Scripts/python.exe`
(run it with the frozen copy as the working directory; `-p no:cacheprovider` for pytest;
PYTHONDONTWRITEBYTECODE=1). `tests/test_lane_r.py` and `tests/test_discord_layer.py` show how to
drive services, views and forms with simulated interactions against a temporary database.

## What was built (claims to check, not truth)

Three earlier review rounds each found another way a screen left open in one panel acts on state
changed from another panel or command. This change replaces spot fixes with one mechanism: every
investigator has a revision number (migration 106); every write to an investigator's own rows adds
one to it as the first statement of its transaction (`touch`); every screen that can write sends the
revision it was drawn from; when the two differ, nothing is saved, the player is told the screen was
out of date, and the current screen is drawn. Commands typed fresh and play-time actions send no
revision and always proceed. It also fixes four small screen items and makes the homebrew occupation
form ask before clearing picks and points.

Papers in `docs/audit` (the only files you may
read outside the frozen copies and the Python environment): `briefs/lane-r-stale-screens.md` (items R1 to R7 and the
checks that had to be built), `reports/lane-r-stale-screens.md` (the builder's account, its choices, its UNCOVERED
list), `census-writes.md` (a count of writers and entry points made before the build), and the
reviews that led here, `audit-g-b-gpt.md` and `audit-g-a-opus.md`.

## Your lens: writers and transactions

writers and transactions. Do this BEFORE reading `census-writes.md` or the builder's lists:
from the new source alone, find every statement that writes a row belonging to one investigator (the
investigators row; skills; skill points; occupation picks; talents; and anything else keyed by an
investigator id), by reading every INSERT, UPDATE, DELETE and REPLACE in `cocbot/`, `apps/` and
`scripts/`, and trace each to the service function and transaction it runs in. Then:
1. Diff your list against the builder's (the WRITERS, HELPERS and EXEMPT lists in
   `tests/test_lane_r.py`) and against the census. A writer that never touches the revision, or a
   path through a writer that writes before or without the touch, is a major. Is each EXEMPT entry
   right to be exempt? Does the guard test really fail for a new writer (try your own planted cases
   in a scratch copy, in forms the scan might miss: SQL built from pieces, executemany, a helper in
   another module, a repo function)?
2. Transactions. For every writer: the touch is the first write; an exception anywhere after it
   rolls everything back, the revision included; nothing commits between the touch and the last
   write; no path leaves a transaction open or commits another caller's half-done work. The builder
   merged writers that used to commit twice and changed several rollback clauses: check each one
   against the before copy for a changed outcome (a save that used to keep a partial result and now
   keeps none, or the reverse).
3. The comparison. With a wrong revision each writer changes nothing at all (dump every table
   before and after); with the right one it saves and the revision rises by exactly one; with none
   it saves. A no-op save does not raise the revision, or if it does, that never refuses the
   player's own next step on the same screen (follow the flows that save twice from one screen).
4. Play and other actors. List every write that happens to an investigator's own rows during play
   or from the Keeper (Luck, hit points, Sanity, talents, conditions, the active flag, joining a
   campaign) and say for each whether it raises the revision and whether it should, given that a
   sheet or creation screen may be open and displays that value.
5. Migration 106 on a database at 104 with investigators in it, and twice; the model and
   repository read and write the column correctly; nothing can set the revision backwards.

## Report

1. Findings ranked blocker / major / minor / note. For each: the class of defect (not only the one
   example), the invariant it breaks, file:line, exact steps or a script that reproduces it, and what
   the player or Keeper would see.
2. For each item R1 to R7: done as claimed, partly, or not.
3. What you ran (commands, counts, result lines) and what each run proves.
4. What you did not cover, and every denial.

A finding needs evidence from the code or from a run; say plainly when something is a suspicion you
could not reproduce. Do not pad: no finding is a valid result. A newly imagined edge case that would
not stop play at the table is a note, not a major. A major needs: a write that escapes the revision;
an out-of-date screen that saves; a screen in ordinary one-panel use that is refused as out of date
or cannot be completed; data lost, minted or left half-written; or a regression from the before copy.

## Working rules

- Read-only: change no file in the frozen copies or anywhere in `<home>`. Scripts
  and databases go in your own temp directory or in memory. Do not start the bot, do not connect to
  Discord, do not read, print or list any `.env` file. In scripts, build unusual characters with
  chr() and not with backslash-u escapes.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full suite takes about 165 seconds; run single test files unless you need all of it. Do not check
  or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
