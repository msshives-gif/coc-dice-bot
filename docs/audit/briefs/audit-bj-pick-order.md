# Confirmation B of lane Tk4: is the check real, and is anything outside it

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py
2.7.1, SQLite, pytest running unittest-style tests). A feature (for three talents the player names
the talent before the roll, a Keeper or assistant presses the effect on a public request, the
roller then rolls with it, rolls without the talent, or cancels: `KeeperPickView` in
`apps/discord_bot/roll_views.py`) passed every review of its ordinary behaviour. Three review
rounds in a row then reopened one thing: how a request handles presses that overlap or fail, each
on something the round before had introduced. So the last round, "Tk4", changed the approach (the
order of presses is fixed by construction) and changed the check (a schedule matrix, a census of
every waiting point, a failure planted at each). You confirm that round. You are a fresh reviewer.
Work ONLY in `<scratch>/rv16`:
- `src/`: a frozen copy of the code after Tk4 (commit 66e1222; not a git repository);
- `papers/lane-tk4.diff`: the Tk4 change (three files);
- `papers/fix-brief.md`: what Tk4 was asked to do (Q1-Q4) and why the approach changed;
- `papers/confirmation-a.md`, `papers/confirmation-b.md`: the reviews of the round before (B's
  MAJOR 1 is the defect Tk4 answers);
- `papers/lane-brief.md`, `papers/fix-brief-2.md`, `papers/fix-brief-3.md`: background;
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
  takes about 115 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot or connect to Discord.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound.
- No rulebook text in your report.

## The gate (changed on purpose: read it)

Hunting for one more example has reopened this three times. The question now is whether the CLASS
is closed. The gate PASSES when:
(1) the construction makes arrival order hold: nothing can wait between a press being dispatched
    by discord.py and the press taking its place in the request's line, and a place is released on
    every exit;
(2) the schedule matrix, the census of waiting points and the failure census in
    `tests/test_lane_tk.py` are REAL (they hold what they say they hold, compare what they say they
    compare, and fail on the historical defects) and COMPLETE for the press kinds and waiting
    points the view has;
(3) you cannot produce, by any schedule or failure through the view's real callbacks (driven by
    the fakes or by discord.py's own dispatcher offline), a wrong roll, a lost or duplicate roll,
    a press served to the wrong person, or a private result shown to the table.
A schedule or failure outside the matrix that produces one of those FAILS the gate: give the exact
reproduction. A schedule or failure that produces none of those (a message that could be clearer,
a button that stops answering, a doc sentence) is a NOTE: list it; it goes to the known-limits
section of the docs and does not fail the gate. What only a real Discord client could show is
listed under "not covered" with what the code assumes; the owner will try it with two accounts.

## Your lens

1. THE MATRIX IS REAL. Read the schedule matrix test and its fakes in `tests/test_lane_tk.py`.
   For a sample of at least twenty cells you choose across kinds, waiting points and both
   visibilities, instrument a run (in your copy) to show: the first press really is suspended at
   the stated waiting point when the second press is dispatched; the second press really runs as
   far as it can before the first is released; the reference run really is the two presses one
   after the other from the same starting database, dice and interaction ids; and the comparison
   really includes the rows, the final message, what each presser was told and the request's
   state. Say what the comparison leaves out (columns, fields) and whether anything left out
   could hide a wrong roll.
2. THE MATRIX IS COMPLETE for what the view has. From the source, list the view's press kinds
   (every button, every person who can press it, every state the request can be in: no pick, a
   pick, a changed pick, closed, expired, pinned campaign or investigator gone, picker withdrawn)
   and its waiting points. Which (kind, state, waiting point) combinations are not in the matrix?
   For each one missing, run it yourself against the one-after-the-other reference.
3. THE CENSUS. The authored list of waiting points against your own parse of the file: does the
   source test really fail when an `await` is added, removed or moved (try each in a copy)? Does
   it cover awaits reached through helpers the view calls? Is `run_check`'s path free of waiting
   points as claimed?
4. THE FAILURE CENSUS. For each listed waiting point, does the planted failure really fire at
   that point and only there? Are the authored expectations (rolls written, closed or open,
   buttons answered equal buttons shown) right for each case: check at least fifteen by your own
   run. Plant confirmation A's surviving mistake (the request reopened when showing the result
   fails): which cases fail.
5. THE REFERENCE. The matrix compares an overlapped run with a one-after-the-other run of the same
   code, so a mistake that changes both the same way passes it. The builder says such mistakes
   are caught by the earlier authored tests. Test that claim: plant five mistakes that change
   WHAT is rolled or shown without changing order (the roll uses the current pick and not the
   one the button carried; a private result put in the public message; the pinned investigator
   not checked; the picker's authority not re-checked; the window ignored) and report which
   tests fail for each.
6. The docs sentences the diff changed in `src/docs/PULP.md` against what you ran. The whole suite
   on `src`: counts and seconds against its 150 s budget.

## Report (your final message, plain text)

Start with the line `AUDIT TK4-B`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line; each item of your lens with what you ran and what came out; findings
ranked BLOCKER / MAJOR / MINOR / NOTE with file:line and the exact sequence; what you did not
cover; every denial.
