# Bounded confirmation A of lane Tk5

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py
2.7.1, SQLite, pytest running unittest-style tests). One feature (for three talents a participant
names the talent in `/check`, the bot posts a public request, a Keeper or assistant presses an
effect, the roller rolls with it, rolls without the talent, or cancels: `KeeperPickView` in
`apps/discord_bot/roll_views.py`) has had four review rounds reopen the same part: what a request
does when presses overlap or something fails. The order of presses was fixed by construction in
the round before (both confirmations agreed). The last round, "Tk5", made the request FAIL CLOSED
and wrote down the fault model it is held to. You confirm that round, within stated bounds. You
are a fresh reviewer. Work ONLY in `<scratch>/rv17`:
- `src/`: a frozen copy of the code after Tk5 (commit 5afbf6a; not a git repository);
- `papers/lane-tk5.diff`: the Tk5 change (four files);
- `papers/fix-brief.md`: what Tk5 was asked to do: rules R1-R4, invariants I1-I3, the fault model
  F1-F4, checks C1-C7. THIS IS YOUR YARDSTICK;
- `papers/confirmation-a.md`, `papers/confirmation-b.md`: the confirmations of the round before
  (their findings are what Tk5 answers); `papers/earlier-brief.md`: background;
- `<scratch>/rv16/`: READ-ONLY, the earlier reviewers' own reproduction scripts and logs (written against
  the previous commit; copy what you need into your work folder and adapt it);
- `work-a/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The builder's report is deliberately not given to you. Do not read the real repository or any other
folder under <home>, except: you may run the Python interpreter named below and
read the installed discord.py source under
`<venv>/Lib/site-packages/discord/`.

## Rules

- Do not change anything under `src/`, `papers/` or the earlier reviewers' folders. To plant a
  mistake, copy `src` into your work folder first. Set PYTHONDONTWRITEBYTECODE=1 for your runs.
- Python: `<venv>/Scripts/python.exe`, with `src` (or your
  copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 125 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot or connect to Discord.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound.
- No rulebook text in your report.

## The gate (bounded on purpose)

Four rounds of "find one more failure" have each found one. That bar cannot be met by any code, so
it is not the bar. The bar is the fault model in `papers/fix-brief.md`:
- F1 any interleaving of presses on one request; F2 any awaited call to Discord raising, whether
  or not Discord applied it; F3 any exception from planning, the roll service or the database
  during a roll press; F4 a press's task cancelled at any waiting point.
THE GATE PASSES when, WITHIN that model: the rules R1-R4 are built as written; the invariants
I1-I3 hold in every case you run; and the checks C1-C7 exist, hold what they say, and fail on the
planted mistakes. THE GATE FAILS only on: a case INSIDE the model (say which of F1-F4, alone or
combined) where an invariant I1-I3 is broken, with the exact reproduction; or a rule not built as
written; or a check that does not do what it says in a way that would let such a break through.
Anything OUTSIDE the model (the process dying, Discord reordering presses, a client's display, a
fault injected into the Python runtime or the library's synchronous code that does not surface as
F2-F4) is a KNOWN LIMIT: list it under that heading; it does not fail the gate. A clearer message,
a doc sentence, a test that could be stronger without letting a break through: NOTES.

## Your lens

1. THE RULES AS BUILT. Read `KeeperPickView` whole. For R1, R2, R3, R4 give the lines that
   implement each and say whether any path contradicts it: every place the request is closed,
   every place a pick is installed, every edit of the request's message and what happens on each
   way it can fail, every place old buttons could still be restored.
2. THE EARLIER REPRODUCTIONS, replayed on this code: confirmation B's MAJOR 1 (a failure while
   building the buttons of a redraw, both sequences) and MAJOR 2 (an edit applied whose call
   raised, on Cancel and on a change of pick, each with a press waiting), using its own scripts
   from `<scratch>/rv16/work-b/` (dispatch.py and its cases) adapted as needed; confirmation A's MINOR 1
   (`<scratch>/rv16/work-a/run/tests/test_zc.py`). Each: rolls stored, the final message, what each person
   was told, the request's state. Expected by the rules: no roll with an effect whose display was
   not confirmed; nothing lands after a closing line; the request closed.
3. THE INVARIANTS UNDER THE MODEL, by your own harness (not the repository's tests): for presses
   {first pick, change of pick, roll with it from the current screen, roll with it from the
   previous screen, roll without, cancel, a refused press}, in sequences of two and three, with
   each awaited Discord call of each press failing in both ways (refused; applied then raising),
   with a service or database exception at each point of a roll press, and with each press's task
   cancelled at each waiting point: count the rolls, check I1 (the effect rolled equals the effect
   the roller's button carried AND equals a pick whose edit returned), I2 and I3. Report the
   number of cases and every violation with its exact sequence.
4. The order construction is unchanged: confirm by diff that the first statements of the three
   callbacks and the line's code were not weakened, and run 54 of the earlier overlap cells
   (`<scratch>/rv16/work-a/` has the harness) to show the same outcomes as before.
5. The whole of tests/test_lane_tk.py, tests/test_pulp_talents_t4.py, tests/test_lane_r.py and the
   whole suite on `src`: counts and seconds against the 150-second budget.

## Report (your final message, plain text)

Start with the line `AUDIT TK5-A`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line (if FAILED: which invariant, inside which of F1-F4). Then each item of
your lens with what you ran and what came out; findings ranked BLOCKER / MAJOR / MINOR / NOTE with
file:line and the exact sequence; KNOWN LIMITS (outside the model); what you did not cover; every
denial.
