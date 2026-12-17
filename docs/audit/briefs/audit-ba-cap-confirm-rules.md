# Confirmation A of lane Ha3: a narrow last check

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
- `work-a/`: yours, for scripts, scratch copies and logs. Write nowhere else.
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

1. Y3 and Y2 (rules): `InvestigatorService.create` with a campaign id that has no row, with an
   archived campaign, with an open one; the same through the creation form when the campaign is
   archived or deleted (foreign keys on) between the command and the form's submission; the typed
   values "²", "none", "1", "#1", an exact name, two names differing only by case. No exception,
   no "name already used" answer, and the draft exists with the right campaign or none.
   Y3 moved the check from the form into the service: confirm the form still tells the player the
   campaign was closed, and that `create` is still what tests/test_lane_r.py lists it as.
2. Y1 (messages inside messages): the diff changed how the cap and the ruleset name are passed
   (`skill_cap_msg`, `_rules_msg`). In English, Chinese and bilingual mode read the step footer, the
   Campaign screen (Now line, option descriptions, the saved answer, the ruleset-differs line),
   the created message, the sheet's made-for field, the rules summary of `/keeper rules` and
   `/campaign info`: each language's text appears once and in its own line; nothing shows a Python
   object's repr or a catalogue key.
3. Y4 (talent wording) changed a refusal inside `set_creation_talents` and a warning inside
   `talent_problems`. Show by running that WHAT is accepted or refused is unchanged from the
   closing reviews' results (pure removal accepted whatever the number; adding while over refused;
   swap at the number accepted; a required talent still required at 1 and waived at 0), and that
   Review's warning still clears at the number, for numbers 0, 1, 2 and 3.
4. Y5 (tests): plant again the three mistakes closing review B showed passing (B2 list maximum
   ignores held talents; B3 the first over-cap skill repeated; B8 the Campaign button hidden in a
   direct message for an invited player) and four more of your own in the Ha3 diff's code; report
   which fail a test. Check the changed tests carry hand-written expected values.
5. The whole suite on `src`, and tests/test_lane_r.py whole: counts.

## Report (your final message, plain text)

Start with the line `AUDIT HA3-A`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line; each item of your lens CLOSED / NOT CLOSED with what you ran and what
came out; new findings ranked BLOCKER / MAJOR / MINOR / NOTE with file:line and the exact
sequence; what you did not cover; every denial.
