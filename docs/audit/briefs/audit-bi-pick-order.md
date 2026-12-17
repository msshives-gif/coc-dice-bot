# Confirmation A of lane Tk4: is the check real, and is anything outside it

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

1. THE CONSTRUCTION. Read `KeeperPickView` whole and the discord.py source that dispatches a press
   (`state.py` interaction create, `ui/view.py` dispatch and the scheduled task, `ui/item.py`).
   State, with lines, every statement that runs between a press arriving and it taking its place,
   and whether any of them can suspend. Then the chain itself: for every exit of every callback
   (normal, a stated refusal, an exception before its turn, during its body, a cancelled task),
   is the place released exactly once, never early, and can a failing or cancelled press ever
   block the line or let a later press run before an earlier one finished?
2. REPLAY confirmation B's MAJOR 1 by its own method (the first press's acknowledgement held while
   the second is dispatched and allowed to run), all six of its pairs, through discord.py's own
   `View._dispatch_item` / ViewStore offline as well as by direct callbacks: the outcome equals the
   two presses in arrival order.
3. BEYOND TWO PRESSES. The matrix holds pairs. Drive three and four presses (different people and
   the same person), with the waiting points of the first and of the second held in every
   combination you can enumerate for at least: pick/roll/cancel, roll/pick/roll, roll/roll/roll,
   pick/pick/roll-from-old-screen, and a refused press in each position: the result equals the
   presses run one after the other in arrival order; one roll at most; nothing lands on the
   message after a result or closing line.
4. FAILURES IN A LINE. A press that fails (its acknowledgement; its edit; inside the service;
   a cancelled task) while one or two presses wait behind it: the presses behind still run, in
   order, each against the state the failure left; never two rolls.
5. Plant in a copy: no line; the line taken after the acknowledgement; the place released before
   the body's last answer; the place not released on an exception; a redraw that does not restore
   on failure; the failure boundary narrowed to the service call. For each, how many matrix
   cells and failure-census cases fail.
6. The whole of tests/test_lane_tk.py, tests/test_pulp_talents_t4.py, tests/test_lane_r.py and the
   whole suite on `src`: counts.

## Report (your final message, plain text)

Start with the line `AUDIT TK4-A`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line; each item of your lens with what you ran and what came out; findings
ranked BLOCKER / MAJOR / MINOR / NOTE with file:line and the exact sequence; what you did not
cover; every denial.
