# Confirmation B of lane Tk3: a narrow last check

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
- `work-b/`: yours, for scripts, scratch copies and logs. Write nowhere else.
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

1. Y2 (every press acknowledged at once). Read the Tk3 diff of `apps/discord_bot/roll_views.py`
   and the installed discord.py 2.7.1 source it relies on (`interactions.py`: the response's
   `defer`, `Interaction.edit_original_response`, `followup`; `ui/view.py`: how a press is
   dispatched, how a view is stored and refreshed when its message is edited, the view's timeout).
   For each kind of press (a Keeper's pick, a change of pick, roll with it, roll without, cancel,
   each refusal, a request that closes itself, an unexpected failure) write the exact sequence of
   calls to Discord and say, from the library's source, whether each is valid in that order for a
   button press and what it does to the message and to the view the library keeps for it. In
   particular: after an edit through the original response with a redrawn view (new button ids),
   which buttons does the library still route, and can a gateway update of the message change the
   view's buttons under it? Say what is certain from the source and what only a real client shows.
2. Replay closing review A's Minor 1 by its own method (the first press's answer held past a
   first-response deadline that the fake enforces, a second press waiting behind it), for a
   second press that rolls with, rolls without, cancels, picks, and is refused: the second press
   was acknowledged before it waited; a roll is made once and its result is shown to the table
   (or to the roller when the campaign's rolls are private); nothing lands on the message after
   a result or closing line. Then every overlap closing review A ran (pick/pick, pick/roll,
   roll/roll, roll/cancel, cancel/pick, a bystander's refused press with a roll, two requests by
   the same roller): same outcomes as before the Tk3 change.
3. The ordinary flow as people see it, in English, Chinese and both, for one of the three talents
   on a Hard roll: request, pick, change of pick, roll with it; roll without; cancel; each wrong
   person's press. Every answer only the presser sees is still shown only to them; the public
   message never shows a private campaign's dice or result; within Discord's limits.
4. The test fakes the Tk3 diff extended (`tests/test_lane_tk.py`): do they model the library
   faithfully for what the tests claim (an acknowledgement must come first; one first response per
   interaction; an edit of the original response edits the message the button is on)? Did any
   existing test's expectation of WHAT is shown change, or only how the test reads it? The source
   scan that every edit of a roll message passes content, embed and view: does it cover the new
   way of editing, and would it catch an edit that omits one?
5. The docs the Tk3 diff changed (`src/docs/PULP.md`, `src/docs/CAMPAIGNS.md`,
   `src/docs/MANUAL_TESTING.md`): each changed sentence against what you ran.
6. The whole suite on `src`: counts.

## Report (your final message, plain text)

Start with the line `AUDIT TK3-B`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line; each item of your lens CLOSED / NOT CLOSED with what you ran and what
came out; new findings ranked BLOCKER / MAJOR / MINOR / NOTE with file:line and the exact
sequence; what you did not cover; every denial.
