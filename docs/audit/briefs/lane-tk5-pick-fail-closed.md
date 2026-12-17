# Lane Tk5: fail closed, with a written fault model (a bounded round)

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head 66e1222, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.

## Papers (read-only; never commit them or name their folder in any repo file)

In `docs/audit`: `reports/audit-bj2-gpt.md` and
`reports/audit-bi-pick-order.md` (the two confirmations of lane Tk4), `briefs/lane-tk4-pick-order.md` (what Tk4 built and
why). The reviewers' own reproduction scripts and logs are kept, read-only, in
`<scratch>/rv16/work-a/` and `<scratch>/rv16/work-b/` (their frozen copy of the code is `<scratch>/rv16/src`): use them to
reproduce each finding before you fix it; you may copy them into your scratch folder and adapt
them; do not edit them in place.

## Where this stands

The feature: for three talents a participant names the talent in `/check`, the bot posts a public
request, a Keeper or assistant presses an effect, the roller rolls with it, rolls without the
talent, or cancels (`KeeperPickView` in `apps/discord_bot/roll_views.py`). Lane Tk4 fixed the order
of presses by construction; both confirmations found that part holds (about 120,000 and 2,800
overlapped runs of their own, no mismatch). What they still found is one class:
THE REQUEST'S STATE DEPENDS ON WHETHER A MESSAGE EDIT LANDED, and the code guesses.
- A redraw changes the stored pick and rebuilds the buttons before its protected block; a failure
  there leaves a pick that never reached the table (B MAJOR 1).
- An edit that Discord applies but whose call still raises is treated as not made: a Cancel that
  the table saw does not close the request and a waiting press rolls; a pick the table saw is
  rolled back and a waiting press rolls the old effect (B MAJOR 2, A MINOR 1).
And the checks claim more than they hold (A MAJOR 1, B MAJOR 3, B MAJOR 4, B MINORs 1-2,
A MINORs 2-3).

## The rules (replace the restore logic with these; simpler, not cleverer)

R1. Decisions that end a request take effect BEFORE any message edit: a roll (already so), a
    cancel, and a "no longer applies" closing set the request closed first, then edit. If the edit
    fails, the request is closed all the same.
R2. A pick is installed only AFTER its edit is known to have landed (the awaited edit returned).
    Until then the installed pick is what it was.
R3. ANY failure while redrawing the request, from the first change to the stored state through
    building the buttons to the awaited edit, whatever was raised and whether or not Discord
    applied it, CLOSES the request: nothing rolled; the presser is told by a private follow-up
    when that still works (a new catalogue string, English and Chinese, in the lane Tk block:
    the request could not be updated and is closed, nothing was rolled, start a new `/check`).
    The same for the withdrawn-pick redraw. There is no restoring of old buttons any more: remove
    that code.
R4. Unchanged from Tk3/Tk4: a roll press's unexpected failure closes the request and points the
    roller to `/rolls`; the stated refusals leave the request open with nothing written; presses
    take their place in the line before anything can wait.
From these, three invariants, which the tests state in these words:
I1. A roll is made only by a roll press on an open request, and "Roll with it" rolls only the
    effect its button carried when that equals the installed pick (so: an effect whose display
    was confirmed).
I2. Once a request is closed, no press on it rolls, cancels or edits its message.
I3. After any failed edit of the request's message, the request is closed.

## The fault model (write it into `docs/PULP.md` section 7 and into the test module's docstring)

In scope, and the invariants must hold under every one: F1 any interleaving of presses on one
request (any number, any people); F2 any awaited call to Discord (acknowledgement, edit,
follow-up) raising, both when Discord did not apply it and when it did; F3 any exception from
planning, the roll service or the database, at any point of a roll press; F4 a press's task
cancelled at any waiting point.
Out of scope, stated as known limits: the process dying or restarting; Discord delivering presses
in a different order than they were made; what a real client displays. (A failure inside
synchronous library or runtime code is covered in passing by R3's "whatever was raised".)

## The checks (extend `tests/test_lane_tk.py`; these are the gate)

C1. The fakes can fail each Discord call in BOTH ways: "refused" (raises, nothing applied) and
    "applied, then raises" (the message board shows the edit, the view was NOT registered for the
    new buttons, the call raises). Each presser's record of what landed is a snapshot taken when
    it landed, not a live view (B MINOR 1).
C2. The schedule matrix reaches every waiting point the census labels acknowledgement, edit or
    follow-up: add the screens it lacks (the campaign gone; the picker withdrawn; a roll press
    that failed after the commit) and assert, from recorded call sites, that every such census
    point is held in at least one cell (A MAJOR 1). Keep the authored cell count, updated by hand.
C3. Three presses: for a middle press that fails its acknowledgement, fails while waiting for its
    turn, or is cancelled while waiting, with a third press behind it, the outcome equals the
    presses run one after the other (B MAJOR 3: plant "the place released at once, not when the
    press before it finishes" and show it fails).
C4. The failure census plants every Discord call's failure in both ways of C1, plus F3 and F4
    points, and asserts I1-I3 in authored terms for each case: the number of rolls; closed or
    open; that no later press rolls, cancels or edits when closed; and what the presser was told
    (for a roll stored and the request closed: the `/rolls` warning, A MINOR 2; for R3: the new
    string). Every wait in these tests has a time limit, so a leaked place fails and does not
    hang (A MINOR 3).
C5. Authored tests the confirmations showed missing: a private campaign's "Roll without the
    talent" never puts the result in the public message (B MAJOR 4); an edit applied-then-raised
    on Cancel, with a roll press waiting: no roll, nothing lands after the withdrawal line (B
    MAJOR 2a); the same on a change of pick with "Roll with it" from the old screen waiting: no
    roll (B MAJOR 2b); a failure while building the buttons of a redraw, in both of B MAJOR 1's
    sequences: no roll with an effect whose display was not confirmed.
C6. The source test also checks ORDER: in each press callback the statement that takes the place
    in the line comes before any `await`, and the acknowledgement is the first `await` (B MINOR
    2: moving the acknowledgement before the place passed the old test).
C7. Planted mistakes, each in a scratch copy, with the failing counts reported: the place taken
    after the acknowledgement; the place released early; the place not released on an exception;
    Cancel closing after its edit; a pick installed before its edit; a redraw failure that does
    not close; the failure boundary narrowed to the service call; a private "Roll without" result
    shown publicly; "Roll with it" using the installed pick and not the one its button carried.
    Every one must fail at least one test.

## Docs
`docs/PULP.md` "Talents in play" and section 7: the rules R1-R4 in plain words, the fault model,
and confirmation A's Note 1 made true (a press on buttons that are being replaced is dropped by
Discord with its own failure message; the bot answers only presses that arrived before the
change began) and Note 2. `docs/MANUAL_TESTING.md` only where a step's stated result changes.
No rulebook wording.

## What does not change
What is rolled, who may press what, the pin to campaign and investigator, the window, the order
construction, the mentions default, every existing string. If a test of lanes Tk-Tk4 needs a
different EXPECTATION other than "a failed redraw now closes the request" (which replaces the
restore tests of Tk3/Tk4: list each one changed), stop and report.

## Stop and report
- A rule cannot be implemented as written, or two rules conflict in a case: describe the case.
- An item needs a change in `cocbot/` beyond the one new string, a table, or a persistent view.
- A check in C1-C7 cannot be built with fakes that model the library faithfully.
- The suite would pass its 150-second budget: report timings by test; do not shrink the checks.
- You are about to add a check, helper or tool nobody asked for.

## Working rules
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  from the worktree (about 115 s).
- Do not check or estimate the time to pace yourself; the item list is the bound.
- Python scripts go in files, not through a heredoc or standard input. Scratch copies go under
  `<scratch>/tk5-pins`.
- You may read the installed discord.py source under
  `<venv>/Lib/site-packages/discord/`. No network.
- Do not commit. Do not edit anything outside the worktree and your scratch folder.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE TK5`)
1. Each confirmation finding (B MAJOR 1-4, B MINOR 1-2, A MAJOR 1, A MINOR 1-3): reproduced or
   not and how (which reviewer script), and what closes it.
2. R1-R4 as built: the functions, and the code that was removed.
3. C1-C7: what each test is called, its authored counts, the seconds it takes; the nine plants of
   C7 with their failing counts.
4. Existing tests changed, each with the reason. Suite counts and seconds against the budget.
5. Anything stopped on; what stays outside the fault model; every denial.
