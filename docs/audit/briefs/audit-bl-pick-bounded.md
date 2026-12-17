# Bounded confirmation B of lane Tk5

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
- `work-b/`: yours, for scripts, scratch copies and logs. Write nowhere else.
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

1. THE CHECKS C1-C7, each against what the fix brief says it is: read it, run it, and for each say
   whether it holds what it claims.
   - C1: do the fakes really fail a call in both ways, and does "applied, then raises" really leave
     the edit on the board with the new buttons not registered, as discord.py's
     `edit_original_response` does (read `interactions.py`)? Are the per-presser records snapshots?
   - C2: the matrix's cell count against your own count; does the reach assertion really prove
     every census point labelled acknowledgement, edit or follow-up was held in some cell (plant:
     remove one screen; does it fail)?
   - C3: do the three-press cases really overlap (instrument a sample of ten)?
   - C4: for a sample of twenty fault-census cases across refused / applied / service / cancelled,
     is the authored expectation right by the rules, and does the planted fault fire at that point
     and only there?
   - C5: the four authored tests against confirmation B's MAJORs 1, 2 and 4.
   - C6: move the acknowledgement before the place in the line, in each callback in turn: does the
     source test fail?
2. THE NINE PLANTS of C7, each in its own copy, the whole of tests/test_lane_tk.py run against it
   (split the run if it would pass 4 minutes 30): the failing count for each. Then five plants of
   your own INSIDE the fault model (for example: a "no longer applies" closing that edits before it
   closes; a withdrawn-pick redraw whose failure does not close; the roller told nothing after a
   failed redraw; a pick installed when the edit was applied but its call raised; the fault census
   skipping the "applied" mode): which survive.
3. EXISTING TESTS CHANGED by the diff: for each, was the expectation changed, and is the new
   expectation what rules R1-R3 require (a failed redraw, a failed Cancel edit and a failed
   closing edit now leave the request closed)? Is any expectation about WHAT is rolled, who may
   press, or what is shown in ordinary use changed?
4. THE DOCS the diff changed in `src/docs/PULP.md`: the rules, the fault model and the known
   limits, each sentence against what you ran.
5. The whole suite on `src`: counts and seconds against the 150-second budget; the time
   tests/test_lane_tk.py takes.

## Report (your final message, plain text)

Start with the line `AUDIT TK5-B`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line (if FAILED: which invariant, inside which of F1-F4). Then each item of
your lens with what you ran and what came out; findings ranked BLOCKER / MAJOR / MINOR / NOTE with
file:line and the exact sequence; KNOWN LIMITS (outside the model); what you did not cover; every
denial.
