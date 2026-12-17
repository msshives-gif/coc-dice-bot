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

## Your lens: data and rules

data and rules. Re-run every reproduction from the two reviews that concerns data (Opus m1,
m3, m4, n1, n4; GPT F-M1, F-M2, F-m4) and say what happens now. Read the new identity code
(`normal_form`, `clean_label`, the collision check, `lookup`) and the census in the tests: is the
census authored (expectations written by hand from the reviews) or rebuilt from the code's own output;
does any row assert something wrong. Check the collision check cannot refuse an ordinary name it
should accept (try the rulebook suggestions for every family, common language names in English and
Chinese, and names another player already uses). Check the new `expect` arguments: every writer
compares inside its transaction and writes nothing on a mismatch. Check definitions are still created
and removed with their uses after this change (no orphan, no use without a definition) across the
paths the change touched, and that the migration files other than the comment in 104 are unchanged.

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
