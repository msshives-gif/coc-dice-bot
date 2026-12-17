# Lane Tk4: the request's presses, by construction (a change of approach after three review rounds)

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head 59c9876, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.

## Papers (read-only; never commit them or name their folder in any repo file)

In `docs/audit`:
`reports/audit-bh2-gpt.md` (confirmation B: gate FAILED, one MAJOR, reproduced through discord.py's own
dispatcher) and `reports/audit-bg-pick-confirm.md` (confirmation A: failures and the record; gate passed; three
NOTEs). Background: `briefs/lane-tk-keeper-pick.md`, `briefs/lane-tk2-pick-fix.md`, `briefs/lane-tk3-pick-fix2.md`.

## Why the approach changes

The feature: for three talents a participant names the talent in `/check`, the bot posts a public
request, a Keeper or assistant presses an effect, the roller rolls with it, rolls without the
talent, or cancels (`KeeperPickView` in `apps/discord_bot/roll_views.py`). Its ordinary behaviour
has passed every review. Three rounds in a row then reopened ONE thing, how a request handles
presses that overlap or fail, each on something the round before introduced or exposed:
- round 1: a pick change racing the roll press rolled an effect the roller had not seen;
- round 2 (after a lock was added): a failure after the commit left the request open (two rolls),
  and a press waiting behind a slow answer lost its own answer;
- round 3 (after every press was acknowledged before taking the lock): the acknowledgement is
  itself a wait, so a later press can take the lock first and the wrong roll is made
  (confirmation B, MAJOR 1: read its reproduction).
Each fix was correct for its example and added a new waiting point with a new order hazard. So
this round does not patch the example. It fixes the order BY CONSTRUCTION and replaces the hunt
for examples with a check that covers the class.

## What to build

### Q1. Arrival order is fixed before anything can wait
The first statements of every press callback (pick, roll, cancel), before any `await`, give the
press its place in the request's line. Then, independently: its acknowledgement to Discord is
started at once (it does not wait for the line), and its body runs when every earlier press on
this request has completely finished (answers included), in the order of the places taken. A
press's place is released on every exit, including an exception anywhere, so one failing press
can never block the line. No waiting point may come before the place is taken. The line belongs
to the one request (the view object): no global lock, no table, no thread. Choose the simplest
construction that makes this true (a chain of futures, or a queue with one consumer) and say which.

### Q2. One failure boundary around the whole body of a press
- Roll presses: everything from the first read to the last answer is inside the boundary lane Tk3
  defined (an unexpected failure closes the request and the roller is pointed to `/rolls`; the
  stated refusals leave it open with nothing written). Today the roller check, the window check
  and the language read run before it (confirmation B Note 1, confirmation A Note 2).
- Every redraw of the request (a pick, a withdrawn pick, any other) that fails to reach Discord
  leaves the buttons the bot will answer equal to the buttons on the message as the table last
  saw it (lane Tk3 did this for a Keeper's pick only; confirmation B Note 2 is the withdrawn
  pick).
- If the acknowledgement itself fails, the press does nothing further: nothing rolled, nothing
  changed, its place released.

### Q3. The check that replaces the hunt (this is the gate)
Build these in `tests/test_lane_tk.py`; they are the main deliverable.
(a) The fakes model waiting faithfully: the acknowledgement is awaitable and can be held like the
    edit and the follow-up; a follow-up or an edit of the original response before the
    acknowledgement completed is an assertion failure; one first response per interaction.
(b) THE SCHEDULE MATRIX. Press kinds, at least: a Keeper's first pick; a change of pick; "Roll
    with it" from the current screen; "Roll with it" from a screen showing the previous pick;
    "Roll without"; "Cancel"; a bystander's refused press; another campaign's Keeper's refused
    press. For EVERY ordered pair (first, second) dispatched in that order through the view's
    real callbacks, for EVERY waiting point of the first press (its acknowledgement; its message
    edit; its private follow-up when it has one) held until the second press has gone as far as
    it can, in a public and in a private campaign: the rows in `rolls`, `roll_talents` and
    `campaign_events`, the final public message (content, embed present or not, buttons), what
    each presser was told, and the request's state are EQUAL to those of the same two presses run
    one after the other. The run one-after-the-other is the reference; its own correctness is
    already pinned by the authored tests of lanes Tk-Tk3, which must keep passing unchanged in
    what they expect. Count the cells and assert the count (an authored number), so a kind or a
    waiting point cannot silently drop out.
(c) THE WAITING-POINT CENSUS. An authored list of every `await` in `KeeperPickView` and in
    `run_check`'s path as called from it (file, function, what is awaited). A source test parses
    the file and fails when the `await`s it finds differ from the list, so a new waiting point
    cannot be added without joining (b) and (d).
(d) THE FAILURE CENSUS. For every waiting point on the list, a failure planted there: for a roll
    press, at most one `rolls` row, and afterwards no press on the request can roll or cancel
    (or, for a stated refusal, the request is open and nothing was written); for a pick or a
    cancel, nothing rolled, and the buttons answered equal the buttons shown. Include the two
    planted mistakes confirmation A showed your predecessors' tests missing (the request reopened
    when showing the result fails).
(e) Show the matrix catches the three historical defects: in a scratch copy, plant each (no
    line at all; the line taken after the acknowledgement, as at 59c9876; "Roll with it" using
    the current pick and not the one its button carried) and report the failing cell counts.

### Q4. Docs
`docs/PULP.md`: the sentences confirmation B marked not closed (the order of presses; "any roll
press that fails otherwise closes the request"; what leftover buttons do after a request closes:
Discord's own failure message, nothing rolled) and section 7, made true for what you built.
No rulebook wording.

## What does not change
What is rolled, who may press what, the pin to campaign and investigator, the window, the
messages, the record, the mentions default, every string. If a test of lanes Tk-Tk3 needs a
different EXPECTATION (not just a different way of reading the fakes), stop and report.

## Stop and report
- Q1 cannot be made true with the simple constructions named, or needs anything outside the view.
- The matrix shows a cell where the one-after-the-other reference itself is wrong.
- An item needs a change in `cocbot/`, a table, a persistent view, or a new string beyond docs.
- You are about to add a check, helper or tool nobody asked for.

## Working rules
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less). The
  whole suite takes about 110 s and has a budget of 150 s: if the matrix would take it past the
  budget, say so and report the timing by test; do not shrink the matrix to fit.
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
- Do not check or estimate the time to pace yourself; the item list is the bound.
- Python scripts go in files, not through a heredoc or standard input. Scratch copies go under
  `<scratch>/tk4-pins`.
- You may read the installed discord.py source under
  `<venv>/Lib/site-packages/discord/` (how a press is
  dispatched: each as its own task, in arrival order; what runs before the callback). No network.
- Do not commit. Do not edit anything outside the worktree and your scratch folder.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE TK4`)
1. Q1: the construction, the exact first statements of each callback, and the discord.py lines
   showing nothing can wait between a press's dispatch and those statements.
2. Q2: what moved inside the boundary; each redraw and how it restores.
3. Q3: the fakes; the matrix (kinds, waiting points, the authored cell count, seconds it takes);
   the census list; the failure census; the three historical plants with their failing counts.
4. Existing tests changed, each with the reason (reading only, or an expectation). Suite counts
   and seconds.
5. Anything stopped on, what no test reaches (real Discord), every denial.
