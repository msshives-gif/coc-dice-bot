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

## Your lens: play it

play it. Replay the play reproductions from the two reviews (GPT M1, m1 to m7, n1, n4; Opus
M1, m1, n3) through the real commands and buttons with simulated interactions and say what happens
now, in English, Chinese and bilingual mode, personal and in a campaign (public and private rolls; as
a participant, as the Keeper with a personal hero, as an outsider). Then one scene for a hero with
many talents (four shooting talents, an insane talent, Master of Disguise, Scary, Shadow, Handy,
Insane language): rolls with declares, applies and Luck spends mixed, a cancelled Luck prompt, then
`/rolls`, each roll's detail, and the Keeper's history of the same scene. For every message: does it
tell the truth about what was applied and what is still the player's or Keeper's to do; is any line
without its tag; does any line offer a button or a declaration that is not available; are two parts of
one talent told apart; is every message within Discord's limits (content 2000; embed description
4096, field 1024, 25 fields, 6000 total; button label 80; 25 components, 5 rows of 5; autocomplete
name and value 100, 25 choices). Compare a hero with no talents and a standard 7e hero against the
behaviour the two reviews recorded: nothing changed for them.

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
