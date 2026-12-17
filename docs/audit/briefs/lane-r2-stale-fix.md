# Lane R2: fix round for "out-of-date screens" (from its first two reviews)

You are the builder for a fix round on a Discord dice bot (Call of Cthulhu 7e with a Pulp Cthulhu
ruleset; Python 3.12, discord.py, SQLite). Work area: the git worktree
`<repo>` (branch lane-r at fb39810, clean; suite there: 829 passed, 5740 subtests). Other builders
work in other trees: read briefs and reports in
`docs/audit`, change nothing outside your area.

Read in full before editing (they carry file:line and reproductions):
- `reports/audit-aq2-gpt.md`: Major 1, Minor 1 to 4, the screen census section.
- `reports/audit-ap-stale-writers.md`: MINOR-1, MINOR-2, NOTE-3 to NOTE-7.
- `briefs/lane-r-stale-screens.md`, `reports/lane-r-stale-screens.md`, `census-writes.md`: what was built and on what.

Repair the class behind each finding. Before editing an item, write its repair statement (class,
invariant, authored source of truth, affected population, mechanism, catching check).

## Items

X1. The revision a screen sends is the revision its editable values came from (GPT Major 1).
    Class: a screen holds values the player has not saved (a draft of ticked choices, a pending
    arrangement, carried names, a selection awaiting confirmation) and is drawn again during
    navigation; today the redraw takes the investigator's newest revision while keeping the old
    values, so a later save writes old values over a change made elsewhere without any refusal.
    Invariant: the revision sent with a save is the one current when the values being saved were
    read from storage. Mechanism: the origin revision travels in the screen's state with the
    values; a redraw during navigation keeps it; only a redraw that rebuilds the values from
    storage takes the new one. After an out-of-date refusal the screen is rebuilt from storage: no
    draft, pending arrangement or carried selection from the stale screen survives into the
    redrawn one. Enumerate every screen that carries unsaved values across a redraw (census section
    C lists the state keys; the reviewer names the Choices draft and Rearrange; check the interest
    screen, naming screens, archetype and archetype-points pages, talents, the allocation step's
    carried names, Review's confirmation) and pin each with the sequence: draw in A, change in B,
    navigate in A, then save from A; nothing saved, the out-of-date message, and a redrawn screen
    that shows B's values and no leftover from A. Pin the reviewer's two reproductions exactly,
    including the retry after the refusal.

X2. An out-of-date screen is told so before anything else (GPT Minor 1). Class: a writer, or a
    callback, validates the investigator's present state before the revision is compared, so the
    player gets an unrelated error from a screen that no longer applies. Invariant: when a
    revision is sent, comparing it is the first thing a writer does, before any validation; a
    refusal after it rolls the revision back. Mechanism: `touch` moves to the first statement of
    each writer (not merely its first write), and a callback that checks state itself before
    calling a writer compares the revision first through the same function's read-only form (one
    function, two entry points; no second definition of "out of date"). Pin the reviewer's table
    of six cases and rerun its twenty-one-case matrix as an authored table.

X3. The redrawn confirmation for a permanent deletion shows whom it will delete (GPT Minor 2): the
    investigator's current name and the original warning. Class: every redraw after an out-of-date
    refusal shows the complete current screen, not only the message and the buttons; check each
    renderer the shared handler can reach.

X4. `/character skill` can clear a value (GPT Minor 3): its value option becomes optional, and
    leaving it out clears the skill's value (for a specialization, with the receipt R5d built).
    Its number refusals name the skill in the viewer's language, like its other refusals (GPT
    Minor 4): find every refusal in the skill writers and forms that names a skill.

X5. A cancelled homebrew occupation leaves nothing behind (Opus MINOR-2): nothing is written
    before the player confirms; the confirmation carries what the form held and names the
    occupation from it; confirming creates it and sets it in one transaction. Remove the accepted
    limit about leftovers from docs/PULP.md section 7.

X6. The guard finds writers by what they do, not by how the source is spelled (Opus MINOR-1).
    While the writer and screen tests run, record every write to an investigator-owned table
    through SQLite itself (an authorizer or a trace on the test connection) together with the
    service function on the stack; the guard asserts that every such function is in the authored
    lists and that each write was preceded in its transaction by the revision update. Every entry
    of the HELPERS list is checked to be reached only through a listed writer. Keep the source scan
    only as a second, cheap tripwire. Show the new guard catching the ten planted forms the
    reviewer lists (run them in a scratch copy).

X7. Two small consistency points: making another investigator active raises the revision of the
    one displaced as well as the one selected (Opus NOTE-3); joining or leaving a campaign raises
    the investigator's revision, because the sheet's buttons depend on it (Opus NOTE-6). Add them
    to the authored writer list.

X8. Docs: docs/PULP.md "Out-of-date screens" says what is true after this round (the origin
    revision, the comparison first, the full redraw) and no more; section 7 lists: a revision is a
    bare number per investigator, so a screen is never sent to another investigator's writer (say
    which callers hold this); a save that changes nothing can still make other open screens out of
    date. docs/MANUAL_TESTING.md: the two-panel checklist gains the navigate-then-save and
    rearrange sequences.

Files other builders own, to keep the later merges clean: do not edit `data/pulp/`,
`cocbot/ui/pulp_text.py`, `cocbot/pulp/roll_talents.py`, `apps/discord_bot/roll_views.py`, or the
body of `/check` in `apps/discord_bot/main.py`. In `cocbot/pulp/service.py` and
`cocbot/rolls/service.py` change only what X2 needs. Do not create migration 105 (taken); edit 106
only if an item needs it (it is not live). Keep new i18n strings in one block.

## Working rules

- Work only in `<repo>`. Do not commit, push, pull, or switch branches; the dispatcher commits.
  Do not start the bot (`run-bot.cmd`, entry points under `apps/`), do not connect to Discord, do
  not read, print or list any `.env` file.
- Python: `<repo>/.venv/Scripts/python.exe`, run with your work area as
  the working directory; pytest with `-p no:cacheprovider`. Run single test files while you work. The
  full suite takes about 130 seconds: run it once at the end with an explicit timeout of 270000 ms;
  the dispatcher runs it again.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Start
  anything longer detached with a log and poll it; report any such job (what, how long, why it could
  not be split). Do not check or estimate the clock to pace yourself; the work is bounded by the item
  list: each item is done whole or left untouched and named in your report.
- Stop and report, without building around it, when: an item needs a mechanism this brief did not
  name; a fix needs a second condition at a decision point you already changed, or reopens something
  an earlier item closed; you are about to add a check, helper or tool nobody asked for.
- Repository rules (AGENTS.md in the work area): no rulebook text anywhere (names, numbers, page
  references and summaries in our own words only); every user-facing string in `cocbot/i18n.py` in
  English and Chinese; migrations 100 to 102 are live and must not be edited (103 and 104 are not yet
  live and may be edited); `pulp_events` is append-only and Pulp actions are idempotent by request
  id; keep changes to upstream's files small. Scratch copies and scripts go in
  `<scratch>/<your-own-folder>`, never in the work area.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.

## Report (your final message)

1. baseline: path and what you relied on. 2. baseline gaps you traced (file:line). 3. Each item: done
/ not done, the repair statement you worked to (class, invariant, mechanism), files, and the tests
that pin it. 4. Fail-before / pass-after evidence: for each item, the planted violation or the old
code against the new test, run in a scratch copy, with result lines. 5. Existing tests you changed and
why each change is legitimate. 6. The final full-suite result line. 7. UNCOVERED: claims no test
reaches. 8. Choices you made where the brief was silent. 9. Denials and long jobs.
