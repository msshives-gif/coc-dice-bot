# Confirmation A of lane Tk3: a narrow last check

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py
2.7.1, SQLite, pytest running unittest-style tests). A feature (for three talents, the player names
the talent before the roll, a Keeper or assistant presses the effect on a public request, the
roller then rolls with it, rolls without the talent, or cancels) was built, reviewed, repaired and
reviewed again. The closing reviews found the flow right in ordinary use and under overlapping
presses, and each found one thing that happens when something FAILS under a request. A last narrow
fix round, "Tk3", addressed those. You confirm that round, and only that. You are a fresh
reviewer. Work ONLY in `<scratch>/rv15`:
- `src/`: a frozen copy of the code after Tk3 (commit 59c9876; not a git repository);
- `papers/lane-tk3.diff`: the Tk3 change (8 files);
- `papers/fix-brief.md`: what Tk3 was asked to do (items Y1-Y5);
- `papers/closing-review-a.md`, `papers/closing-review-b.md`: the closing reviews it answers;
- `papers/lane-brief.md`, `papers/earlier-fix-brief.md`: background, if you need it;
- `work-a/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The builder's report is deliberately not given to you. Do not read the real repository or any other
folder under <home>, except: you may run the Python interpreter named below and
read the installed discord.py source under
`<venv>/Lib/site-packages/discord/`.

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first. Set PYTHONDONTWRITEBYTECODE=1 for your runs.
- Python: `<venv>/Scripts/python.exe`, with `src` (or your
  copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 110 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot or connect to Discord: drive
  commands and views the way the tests do (fake interactions; see tests/test_lane_tk.py).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound.
- No rulebook text in your report.

## The gate

PASSED when (1) each item in your lens is closed when the closing review's own sequence is
replayed, (2) the Tk3 diff breaks nothing that the closing reviews found working, and (3) you find
no BLOCKER or MAJOR in the Tk3 diff. A BLOCKER or MAJOR is something that gives a wrong roll, loses
or duplicates a roll, lets the wrong person act, rolls for the wrong investigator or campaign,
shows a hidden result to the table, or stops play. Stay inside the diff: an older or newly
imagined edge case that does none of those is a NOTE, listed and not inflated. This is the third
review of this feature; the bar is stated so that it can close. What only a real Discord client
could show is listed under "not covered", with what the code assumes: it does not fail the gate.

## Your lens

1. Y1 (one request, one roll, whatever fails). Replay closing review B's Major 1 by its own method
   (a second connection holding the database at the first read after the commit): first press
   {with, without} x retry {with, without, cancel}: rows in `rolls` and `roll_talents`, what each
   press is told, the request's state. Then plant a failure at other points of a roll press (in
   the plan; inside the service before anything is written; between the roll row and the talent
   row; at the commit; while building the result message; while sending it): never two rolls,
   never a request left able to roll after a roll was stored, and the stated refusals (talent no
   longer held, pick changed, pick withdrawn, effect no longer possible) still leave the request
   open with nothing written.
2. The record after a failure: when a roll was stored and the press failed, is the stored roll
   whole (its talent row, the Keeper's history row for a private campaign), readable in `/rolls`,
   and never replayed or doubled by a later ordinary `/check`?
3. Y3 and Y4: the window counted from the sending (a send that takes time; the exact boundary);
   a pick whose edit failed (the pick the table sees is the pick; the roller's old button still
   rolls that pick; a later pick works); a pick press after the channel left the campaign
   (unlinked, relinked, archived) closes the request and writes nothing. Plant the two mistakes
   closing review B showed surviving (the old picker's authority demanded for "Roll without";
   the window half a second early) and six of your own in the Tk3 diff's code: which fail a test.
4. Nothing reopened: run the whole of tests/test_lane_tk.py, tests/test_pulp_talents_t4.py,
   tests/test_lane_r.py and the whole suite; and by your own run, for one Hard roll per effect,
   the roll made through a request still equals the roll `/check declare:talent:part:effect` makes
   under the player rule (the `rolls` row, the talent row, the message).

## Report (your final message, plain text)

Start with the line `AUDIT TK3-A`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line; each item of your lens CLOSED / NOT CLOSED with what you ran and what
came out; new findings ranked BLOCKER / MAJOR / MINOR / NOTE with file:line and the exact
sequence; what you did not cover; every denial.
