# Closing check of a small fix round (lane G) on a Discord dice bot

You are checking a fix round on a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset
(Python 3.12, discord.py, SQLite). Work ONLY in the frozen copy `<scratch>/rv3-src` (export of commit
e504c27; not a git repository; other agents are editing the real repository, so do not read that).
The change under review as a diff: `<scratch>/rv3-lane-g.diff`.

Python with the bot's dependencies: `<repo>/.venv/Scripts/python.exe`
(run it with the frozen copy as the working directory; `-p no:cacheprovider` for pytest;
PYTHONDONTWRITEBYTECODE=1). `tests/test_lane_g.py` and `tests/test_lane_f.py` show how to drive
services and screens with simulated interactions against a temporary database.

## Papers (claims to check, not truth)

In `docs/audit` (the only files you may read
outside the frozen copy and the Python environment): `briefs/lane-g-spec-fix2.md` (items G1 to G7 and their
invariants), `reports/lane-g-spec-fix2.md` (what the builder says it did, its choices, its UNCOVERED list), and
the two reviews it answers, `reports/audit-ae-closing-data.md` (m1 to m4, n1 to n4) and `reports/audit-af2-gpt.md`
(F-M1, F-M2, F-m1 to F-m4). Talent findings in those reviews are another lane's and are not in this
change.

## The gate for this check

This is the third look at the same subsystem. The name-identity item (G1) closes on an authored
census, not on "no unusual input can be constructed": the owner has accepted that unusual Unicode
beyond the listed classes is not screened (docs/PULP.md section 7). So for G1, a new exotic input
that is merely odd is a NOTE. A finding of major or above needs one of: a reproduction named in the
earlier reviews that still fails; a regression (something that worked at the earlier commits and
does not now); points, picks or definitions lost, minted or orphaned; a command that rolls against
the wrong skill for an ordinary name; a screen that cannot be completed.

## Your lens: screens

screens. Replay the screen reproductions (GPT F-M1, F-M2, F-m1, F-m2, F-m3; Opus m2) through
the real views with simulated interactions and say what happens now. Then one standard 7e and one Pulp
creation end to end with named specializations in English and in Chinese mode: name from the
suggestions and by typing (lower case, accented, Chinese), spend points, set some to zero and use the
"edit again" control, rename a choice after spending with two panels open, tick two family skills in
one choice and try to save part-way, change the archetype, finish with unspent points with two panels
open, then `/character skill` and `/check` by several spellings. Record every receipt and title: is
the specialization named the same way everywhere, with the family part in the viewer's language. Check
every screen you pass against Discord's limits (button label 80, select label and value 100, 25
options, 5 rows of 5, modal title and input label 45, embed description 4096, field 1024, total 6000).
Compare a creation with no family skill against the diff's intent: nothing else changed.

## Report

1. For each of G1 to G7: CLOSED, PARTLY CLOSED or REOPENED something, with the evidence.
2. Findings ranked blocker / major / minor / note, each with file:line and exact reproduction.
3. What you ran (commands, counts, result lines). 4. What you did not cover, and every denial.
Keep it short: no finding is a valid result.

## Working rules

- Read-only: change no file in the frozen copy or anywhere in `<home>`. Scripts and
  databases go in your own temp directory or in memory. Do not start the bot, do not connect to
  Discord, do not read, print or list any `.env` file. In scripts, build unusual characters with
  chr() and not with backslash-u escapes.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full suite takes about 150 seconds. Do not check or estimate the clock to pace yourself.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
