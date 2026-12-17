# Closing review A of lane Ha2: the screens, by running them

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py,
SQLite, pytest running unittest-style tests). A round of work, "lane Ha" (a campaign choice at
character creation and a cap on starting skill values), was built, reviewed once by two reviewers,
and then repaired in a fix round, "Ha2". This is the CLOSING review of the repaired code. You are a
fresh reviewer: you did not write either earlier review. Work ONLY in `<scratch>/rv11`:
- `src/`: a frozen copy of the code after the fix round (commit 2b65852; not a git repository);
- `papers/lane-brief.md`: what lane Ha was asked to build (H1-H8, invariants 1-10);
- `papers/review-a.md`, `papers/review-b.md`: the first reviews (review B's findings were made by
  reading, its sandbox could not run the screens);
- `papers/fix-brief.md`: what the fix round was asked to do (items Z1-Z8);
- `papers/lane-ha2.diff`: the fix round's change; `papers/lane-ha-whole.diff`: the whole of lane Ha
  against the commit before it (a44feb6);
- `work-a/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The fix builder's own report is deliberately not given to you. Do not read the real repository or
any other folder under <home> (running the Python interpreter named below is fine).

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first.
- Run Python with `<venv>/Scripts/python.exe`, with `src` (or
  your copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole
  suite takes about 90 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot (apps/discord_bot/main.py) or
  connect to Discord: drive commands and screens the way the tests do (fake interactions; see
  tests/test_lane_ha.py DiscordTests and tests/test_lane_r.py ScreenTests for the pattern).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less); anything
  longer runs in the background with a log, polled, and is reported.
- Do not check or estimate the time to pace yourself. The scope below is the bound: each item
  examined whole, or listed as not covered with the reason.
- No rulebook text in your report.

## The verdict asked of you

This is a closing review after a fix round, so the bar is stated: the gate PASSES when (1) every
finding of the first reviews in your lens is closed when its own sequence is replayed, (2) nothing
that worked before the fix round is broken, and (3) no new BLOCKER or MAJOR is found. A newly
imagined edge case that would not stop play at the table is a MINOR or a NOTE and does not fail the
gate; say so plainly and do not inflate it.

## Report (your final message, plain text)

Start with the line `AUDIT HA2-A`. Then: `THE GATE: PASSED` or `THE GATE:
FAILED` with the reason in one line; a table of the first-round findings in your lens, each CLOSED
/ NOT CLOSED / NOT COVERED with what you ran and what came out; new findings ranked BLOCKER / MAJOR
/ MINOR / NOTE, each with file:line, the exact sequence, what you ran and what the player or Keeper
would see ("by reading" where you could not run it); then what you did not cover, and every denial.
Do not propose designs; say what is wrong.

## Your lens (run every sequence through the fake-interaction layer; quote text exactly as shown)

1. REPLAY REVIEW B. Each of its findings (Major 1-4, Minor 1-7, Note 1-2), by its own sequence,
   on `src`: what happens now. Review B could not run them; you can.
2. REPLAY THE SCREEN POINTS OF REVIEW A (Minor 3, Minor 4, Note 9).
3. TAKING TALENTS AWAY (fix item Z1), beyond the example: with more talents held than the number in
   force, try through the Talents step to remove one, to swap one for another (remove and add in one
   selection), to add; with an archetype that requires a talent; at number 0; then Review and
   Finish. Can a player end with more talents than they held before? Can they get stuck?
4. THE BOUNDED LISTS (Z2): find every place a player or Keeper can be shown skills over a cap
   (search the source yourself; do not rely on the fix brief's list) and drive each with 60 skills
   over the cap, an 80-character campaign name, in English, Chinese and both: within Discord's
   limits, no cut word, the count of the rest stated. Then with 8 and 9 skills.
5. THE CAMPAIGN CONTROL (Z5): the button present or absent on the editor and the Pulp options panel
   for: no campaigns anywhere; one campaign in the server; a draft made for a campaign that was then
   archived; a DM. The select with 30 campaigns for drafts made for the 1st, 25th and 30th. Back
   from each origin, and after the draft's ruleset is switched in another panel. The out-of-date
   answer on this screen still works and the redrawn screen can save.
6. TWO WHOLE DRAFTS (7e, then Pulp) made for a campaign with cap 80 and, for Pulp, 3 talents: from
   `/character create` to Finish and joining the campaign, reading every screen for a line that is
   wrong, missing, in the wrong language, or names an internal key (with "__"). Then the same
   journey for a player in a server with NO campaign: it must read as it did before lane Ha (compare
   with the screens' texts at a44feb6 as far as `papers/lane-ha-whole.diff` lets you).
7. THE MANUAL. Follow the section "Making a character for a campaign" of
   `src/docs/MANUAL_TESTING.md` step by step through the fake-interaction layer and say where the
   bot does something other than what a step states.
8. The whole suite on `src`: counts.
