# Confirmation B of lane Ha3: a narrow last check

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py,
SQLite, pytest running unittest-style tests). A feature (a campaign choice at character creation
and a cap on starting skill values) was built, reviewed, repaired, and reviewed again; the closing
reviews found no blocker or major and listed small items. A last narrow fix round, "Ha3", addressed
those. You confirm that round, and only that. You are a fresh reviewer. Work ONLY in `<scratch>/rv12`:
- `src/`: a frozen copy of the code after Ha3 (commit a0b5019; not a git repository);
- `papers/lane-ha3.diff`: the Ha3 change (13 files);
- `papers/fix-brief.md`: what Ha3 was asked to do (items Y1-Y6);
- `papers/closing-review-a.md`, `papers/closing-review-b.md`: the closing reviews it answers;
- `work-b/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The builder's report is deliberately not given to you. Do not read the real repository or any other
folder under <home> (running the Python interpreter named below is fine).

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first. Set PYTHONDONTWRITEBYTECODE=1 for your runs.
- Python: `<venv>/Scripts/python.exe`, with `src` (or your
  copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 95 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot or connect to Discord: drive
  commands and screens the way the tests do (see tests/test_lane_ha.py DiscordTests).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound.
- No rulebook text in your report.

## The gate

PASSED when (1) each item in your lens is closed when the closing review's own sequence is
replayed, (2) the Ha3 diff breaks nothing that the closing reviews found working, and (3) you find
no BLOCKER or MAJOR in the Ha3 diff. Stay inside the diff: an older or newly imagined edge case
that would not stop play at the table is a NOTE, listed and not inflated. This is the third review
of this feature; the bar is deliberately stated so that it can close.

## Your lens

1. Y1 by running the screens in English, Chinese and bilingual mode for a 7e draft and a Pulp
   draft made for a campaign with a cap, and for a player with no campaign: the step footers
   (every step), the Campaign screen, the created message, the sheet, Pulp options. Each language's
   line is wholly in that language, once; a player with no campaign sees no campaign or cap text.
2. Y4 by running the Talents step at numbers 0, 1 and 3 with 0, 1 and 3 talents held: the intro
   line, the setting line on Pulp options, the refusal when adding while over the number, the
   Review warning: singular at one, no instruction to choose from disabled lists at 0, the
   take-away wording when it applies. Quote each text in English and Chinese.
3. Y6, the manual: follow the section "Making a character for a campaign" of
   `src/docs/MANUAL_TESTING.md` from its setup to its end, in order, through the fake-interaction
   layer, and report every step where the bot does something other than the step states (closing
   review A found two such steps; both were rewritten).
4. Y6, the docs: each sentence the Ha3 diff added or changed in `src/docs/PULP.md` and
   `src/docs/CAMPAIGNS.md`: run what it claims and say where the code contradicts it.
5. The whole suite on `src`: counts.

## Report (your final message, plain text)

Start with the line `AUDIT HA3-B`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line; each item of your lens CLOSED / NOT CLOSED with what you ran and what
came out; new findings ranked BLOCKER / MAJOR / MINOR / NOTE with file:line and the exact
sequence; what you did not cover; every denial.
