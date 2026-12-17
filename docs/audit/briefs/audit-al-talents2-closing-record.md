# Closing check of a fix round (lane T4) on the talent work of a Discord dice bot

You are checking a fix round on a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset
(Python 3.12, discord.py, SQLite). Work ONLY in the frozen copy `<scratch>/rv6-src` (export of commit
2899f8c; not a git repository; other agents are editing the real repository, so do not read that).
The change under review as a diff: `<scratch>/rv6-lane-t4.diff`.

Python with the bot's dependencies: `<repo>/.venv/Scripts/python.exe`
(run it with the frozen copy as the working directory; `-p no:cacheprovider` for pytest;
PYTHONDONTWRITEBYTECODE=1). `tests/test_pulp_talents_t4.py`, `tests/test_pulp_roll_talents.py` and
`tests/test_pulp_discord_play.py` show how to drive commands, buttons and `/rolls` with simulated
interactions and fixed dice.

## Papers (claims to check, not truth)

In `docs/audit` (with the book text below, the
only files you may read outside the frozen copy and the Python environment): `briefs/lane-t4-talent-fix2.md`
(items W1 to W13 and their invariants), `reports/lane-t4-talent-fix2.md` (the builder's account, choices and
UNCOVERED list), and the two reviews it answers: `reports/audit-aj-talents2-record.md` (M1, m1, m2, n1 to n4) and
`reports/audit-ak2-gpt.md` (M1, m1 to m7, n1 to n4). Background: `briefs/lane-t2-declare-apply.md`, `reports/lane-t2-declare-apply.md`.
The book, the authority for what a talent does:
`<book-text>` (printed page =
PDFPAGE n minus 1; talents pp. 24 to 26, insane talents pp. 77 to 79, Luck p. 62).

## The bar for this check

A finding of major or above needs one of: a reproduction named in the two reviews that still fails;
a regression from what those reviews found working; a path that lets a roller choose among outcomes
with the dice in view; a roll, a Luck payment or a talent record written wrongly or half-written; a
message that tells the player or Keeper something false about what was applied; or a screen or
command that cannot be completed. A newly imagined edge case that would not stop play at the table
is a note.

## Your lens: the record, the rules and the data

the record, the rules and the data. Re-run every reproduction from the two reviews that
concerns dice, the record or data (Opus M1, m1, m2, n3; GPT M1, m2, n2, n3) and say what happens now.
W1: enumerate exhaustively, for every skill value 1 to 99, each required difficulty and net dice from
minus 5 to plus 5, that with the buttons now offered no strategy of pressing or not pressing after
seeing the dice beats always pressing, and that a forced press of an effect not offered is refused
with nothing written; check declare still allows either effect before the roll. W2: the `versus`
judgement at every difficulty and after a Luck spend; the Keeper record's judgement. W10 and W12: the
Keeper record is read from append-only rows and is right for declared, applied and replaced rolls;
the in-transaction re-check cannot be bypassed and rolls back cleanly. W11: run your own comparison
of every user-facing string in `data/pulp/*.json` against the book text and report the longest shared
run of words and where; check each reworded string still means what the book says (pp. as above). W3,
W7: the loader's new rules (labels, versus) refuse what they should and nothing else; a typed talent
name can never resolve to a different talent. Check nothing in `rolls`, `roll_events` or migrations
100 to 104 changed, and that 105 still applies to a database at 104 with rolls, and twice.

## Report

1. For each of W1 to W13: CLOSED, PARTLY CLOSED or REOPENED something, with the evidence.
2. Findings ranked blocker / major / minor / note, each with file:line and exact reproduction.
3. What you ran (commands, counts, result lines). 4. What you did not cover, and every denial.
Keep it short: no finding is a valid result.

## Working rules

- Read-only: change no file in the frozen copy or anywhere in `<home>`. Scripts and
  databases go in your own temp directory or in memory. Do not start the bot, do not connect to
  Discord, do not read, print or list any `.env` file. In scripts, build unusual characters with
  chr() and not with backslash-u escapes; avoid backticks inside inline Python.
- No rulebook text in your report beyond a few words to identify a rule; cite printed pages.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full suite takes about 175 seconds. Do not check or estimate the clock to pace yourself.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
