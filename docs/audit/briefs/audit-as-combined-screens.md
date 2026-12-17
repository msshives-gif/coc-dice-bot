# Closing review: out-of-date screens (second round) and its integration with the talent work

You are reviewing a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12,
discord.py, SQLite). Work ONLY in these frozen copies (exports, not git repositories; other agents may
be editing the real repository, so do not read that):

- Code under review: `<scratch>/rv8-src` (export of commit 0afc292).
- The talent work alone, already reviewed and closed, for comparison: `<scratch>/rv8-base` (export of cffbd65).
- Diffs: `<scratch>/rv8-lane-r2.diff` (the second round of the out-of-date-screens work on its own
  branch) and `<scratch>/rv8-vs-talents.diff` (everything the code under review adds to the talent
  work: both rounds of out-of-date screens plus the integration).

Python with the bot's dependencies: `<repo>/.venv/Scripts/python.exe`
(run it with the frozen copy as the working directory; `-p no:cacheprovider` for pytest;
PYTHONDONTWRITEBYTECODE=1). `tests/test_lane_r.py` and `tests/test_discord_layer.py` show how to
drive services, views and forms with simulated interactions against a temporary database.

## What was built (claims to check, not truth)

Every investigator has a revision number (migration 106). Every write to an investigator's own rows
raises it first; a screen sends the revision its values were read at; an out-of-date screen saves
nothing, says so, and is redrawn from storage. The first round was reviewed (no escape of a writer;
one major: a screen redrawn during navigation took the newest revision while keeping old unsaved
values). The second round answers that review. Then the talent work (a `declare` option on `/check`
that can pay Luck, apply buttons on rolls, migration 105) was merged in and the revision rule
extended to it.

Papers in `docs/audit` (the only files you may
read outside the frozen copies and the Python environment): `briefs/lane-r2-stale-fix.md` (items X1 to X8),
`reports/lane-r2-stale-fix.md`, the reviews it answers `reports/audit-aq2-gpt.md` (Major 1, Minor 1 to 4) and
`reports/audit-ap-stale-writers.md` (MINOR-1, MINOR-2, NOTE-3 to NOTE-7), `briefs/lane-ri-integration.md` (items I1 to I5) and
`reports/lane-ri-integration.md` (the integration), and for background `briefs/lane-r-stale-screens.md`, `reports/lane-r-stale-screens.md`,
`census-writes.md`.

## The bar

A finding of major or above needs one of: a reproduction named in the two earlier reviews that
still fails; a write to an investigator's own rows that escapes the revision; an out-of-date screen
that saves; a screen in ordinary one-panel use that is refused as out of date or cannot be
completed; data lost, minted or left half-written; behaviour of the talent work that differs from
the comparison copy for a reason other than the revision rule; or a regression. A newly imagined
edge case that would not stop play at the table is a note.

## Your lens: screens

screens, in ordinary use first and then with two panels.
1. One panel, never refused. Play a standard 7e creation and a Pulp creation end to end through the
   real views and forms, the way one player would with one panel: every step forwards and backwards,
   every form and confirmation, the picker and its categories, naming specializations, the interest
   screen, Rearrange, the Pulp options, the ruleset switch, the homebrew occupation, Review and
   Finish; then as a finished hero: the sheet's forms, `/character skill` (set, clear), rolls with
   declared talents that pay Luck, apply buttons, a Luck spend, `/pulp` actions, joining a campaign,
   and back to a sheet screen that was open before each of those. Record every out-of-date message.
   One that appears when the player changed nothing elsewhere is a finding; one that appears
   because the player's own roll or command changed the sheet is expected, but say whether the
   message and the redrawn screen make that clear.
2. Two panels. Replay the earlier review's reproductions exactly (`reports/audit-aq2-gpt.md` Major 1 A and B
   including the retry after the refusal; the six rows of Minor 1's table; Minor 2's deletion
   confirmation; Minor 3 and 4) and say what happens now. Then for every screen that holds unsaved
   values (a draft of choices, a pending arrangement, naming in progress, a confirmation showing
   numbers, carried names): draw it in A, change the investigator in B, navigate within A, then
   save from A. Nothing may be saved; the message must say why; the redrawn screen must show B's
   values with nothing left over from A, and must then work.
3. The talent work through the merge: declare a Luck-paying part, apply a free part, spend Luck on
   the new roll, and read `/rolls` and the Keeper's history, in English and Chinese. Is anything
   different from the comparison copy other than open sheet screens becoming out of date?
4. Every screen you pass stays within Discord's limits (button label 80, select label and value 100,
   25 options, 5 rows of 5, modal title and input label 45, embed description 4096, field 1024,
   total 6000).

## Report

1. For each of X1 to X8 and I1 to I5: CLOSED, PARTLY CLOSED or REOPENED something, with evidence.
2. Findings ranked blocker / major / minor / note, each with the class of defect, file:line and an
   exact reproduction.
3. What you ran (commands, counts, result lines). 4. What you did not cover, and every denial.
No finding is a valid result.

## Working rules

- Read-only: change no file in the frozen copies or anywhere in `<home>`. Scripts
  and databases go in your own temp directory or in memory. Do not start the bot, do not connect to
  Discord, do not read, print or list any `.env` file. Build unusual characters with chr(); avoid
  backticks inside inline Python.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full suite now takes about 260 seconds: run it once at most, with a 270000 ms timeout, or run
  test files singly. Do not check or estimate the clock to pace yourself.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
