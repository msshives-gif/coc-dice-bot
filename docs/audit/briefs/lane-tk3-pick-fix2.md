# Lane Tk3: the last narrow fixes after the closing review of "the Keeper picks a talent's effect"

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head fa4a367, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.

## Papers (read-only; never commit them or name their folder in any repo file)

In `docs/audit`:
`reports/audit-be-pick-closing-screens.md` (closing review A: the request as several people; gate passed; one MINOR) and
`reports/audit-bf2-gpt.md` (closing review B: rules, record, tests; one MAJOR, two MINORs). Background:
`briefs/lane-tk-keeper-pick.md`, `briefs/lane-tk2-pick-fix.md`. Reproduce each finding below by running it before you fix
it; one you cannot reproduce is reported with what you ran, not fixed on trust.

Both reviews found the flow right in ordinary use and under every overlap of presses. What is left
is what a request does when something FAILS under it: the database, or Discord's answer. This
round is deliberately narrow: the items below and nothing else. Anything further you notice goes
in your report, not in the code.

## Items (each whole, or untouched and reported)

Y1. One request, one roll, whatever fails (review B Major 1).
    Class: a roll press that ends in an UNEXPECTED failure (anything that is not one of the stated
    refusals) leaves the request open although a roll may already be stored, so a second press
    can store a second roll, or a Cancel can claim nothing was rolled.
    Rule: a roll press ends in exactly one of: a stated refusal that the request survives (as
    today: the talent no longer held, the pick changed, the pick withdrawn, an effect no longer
    possible and the like, all raised before anything is written); a pinned-request closing; or
    the request closed. Any other exception closes the request: no later press on it can roll or
    cancel, and the roller is told that something failed, that the roll may have been recorded,
    and to look at `/rolls` and start a new `/check` if needed. Review B's script (a second
    connection holding the database at the first read after the commit) is the reproduction.
    Pin (authored): for each first press {with, without} x retry {with, without, cancel}, with
    the failure planted after the commit: at most one `rolls` row, the retry is refused as
    closed, and a failure planted BEFORE anything is written (in the plan) also closes the request
    with nothing stored.

Y2. A press is acknowledged at once, so its answer cannot expire while it waits its turn
    (review A Minor 1).
    Class: presses are handled one at a time with the request's lock held across the answer; a
    press waiting behind a slow answer passes Discord's deadline for a first response, and a roll
    press then writes its roll and fails to show it.
    Rule: every press on a request is acknowledged to Discord before it waits for its turn
    (discord.py: the interaction response's deferral for a component press), and everything it
    then shows goes through the ways that remain valid afterwards (editing the request message
    through the interaction's original response; follow-ups for the answers only the presser
    sees). The order rule of Tk2 stays: one press at a time, the roller rolls what their button
    carried, nothing lands on the message after a result or closing line. If showing a roll's
    result fails after the roll was written, the request is closed (Y1) and the roller is told by
    whatever way still works; never a second roll.
    The test fakes have no `edit_original_response`: extend the fakes in the tests (keeping their
    one-first-response-per-interaction assertion) and say so. The source scan that every edit of a
    roll message passes content, embed and view (`tests/test_pulp_talents_t4.py`, the W8 test)
    must cover the new way of editing too.
    Pin: the first press's answer held (as the Tk2 overlap tests do) for longer than a simulated
    first-response deadline that the fake enforces: the second press was acknowledged before
    waiting, its roll is made once and its result is shown; and the same for a second press that
    is refused.

Y3. Small rules.
    - The 30 minutes are counted from when the request's message was sent, not from when its view
      object was built (review B Minor 1).
    - A pick whose message edit did not land is not the pick: the request keeps the pick the
      table can see (review B Minor 2).
    - A pick press on a request whose channel no longer belongs to its campaign closes the request
      like a roll press does (review A Note 2).

Y4. Tests the review showed missing (review B Note 1), each with a hand-written expectation and
    shown failing on the planted mistake: "Roll without the talent" works whoever picked and
    whatever became of them (planted: the old picker's authority demanded for it too); the window
    refuses at exactly 30 minutes and accepts just before (planted: half a second early; choose
    clock values that catch it).

Y5. Docs: `docs/CAMPAIGNS.md` the rule's row (review B Note 2: say "not hidden by the roller", a
    private campaign's roll still asks the Keeper); `docs/PULP.md`: the sentence about result
    buttons stopping after 30 minutes made true (review B Note 3), the sentence "the roller is
    told so" made true (review A Note 1: a press from a screen that has not caught up usually
    gets Discord's own failure message and nothing is rolled), the request's rules as changed
    here, section 7. `docs/MANUAL_TESTING.md` only where a step's stated result changes.

## Checks

- Pins in `tests/test_lane_tk.py` with hand-written expected values; a planted mistake per item
  Y1-Y4 that makes its pin fail (scratch copies under
  `<scratch>/tk3-pins`).
- Every pin of lanes Tk and Tk2 still passes; where Y2 changes HOW a press answers (a deferral
  and an edit of the original response in place of a first-response edit), the existing tests'
  expectations about WHAT is shown stay as they are: change only how the tests read it, and list
  each such change.
- `tests/test_lane_r.py` passes whole. The whole suite passes (about 105 s):
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  from the worktree.

## Stop and report

- An item needs more than the change it names: a table, a stored key for rolls without a declared
  part, a change in `cocbot/` to how a roll is planned, stored or read back, a persistent view.
- Y2 cannot be done with discord.py's documented interaction methods as the fakes can model them:
  report what you found, do not invent a transport.
- You are about to add a check, helper or tool nobody asked for.

## Working rules

- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself; the item list is the bound.
- Python scripts go in files, not through a heredoc or standard input.
- Do not commit. Do not edit anything outside the worktree and your scratch folder.
- You may read the installed discord.py source under
  `<venv>/Lib/site-packages/discord/` to confirm how a
  deferred component interaction is answered. No network.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE TK3`)

Per item Y1-Y5: reproduced or not (how), the repair in one or two lines, files and functions, the
pin and the planted mistake with its failing count. For Y2: exactly which discord.py calls each
kind of press now makes, in order, and the lines of the discord.py source you relied on. Then:
existing tests changed and why; the suite counts and seconds; anything stopped on or noticed and
left alone; every denial.
