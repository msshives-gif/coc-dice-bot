# Lane R: stale screens. One revision number per investigator

You are the builder for a change to a Discord dice bot (Call of Cthulhu 7e with a Pulp Cthulhu
ruleset; Python 3.12, discord.py, SQLite). Work area: the git worktree `<repo>` (branch lane-r at
9f1126c, clean; suite there: 806 passed, 5536 subtests). Other builders work in other trees: read
briefs and reports in `docs/audit`, change
nothing outside your work area.

## The problem, and why the approach changes

Three review rounds each found another way a screen left open in one panel acts on state that was
changed from another panel or command: a refund confirmation, an interest removal, a finish with
unspent points (each fixed with its own `expect` argument), and now a finish confirmation that still
completes after the ruleset was switched elsewhere, leaving a finished, unchecked character that
cannot be reopened (`audit-g-b-gpt.md`, the major finding; it reproduces on the live version too).
Prefilled forms have the same flaw: they write every field back, so a stale form undoes a change made
elsewhere. Fixing one confirmation at a time does not close the class. This lane closes it with one
mechanism.

## Baseline (claims to challenge; verify what you rely on)

- `census-writes.md`: every service function that writes something belonging to one investigator
  (section A, 44 entries), every Discord entry point that reaches one (section B, a 64-row table),
  how screens are drawn and what they carry (C), play-time writers (D), the existing concurrency
  tools (E), existing two-panel tests and helpers (F), and UNKNOWNS. Traced at 9f1126c. Facts that
  shape the design: connections use Python's implicit deferred BEGIN, so reads and checks run
  before the write transaction opens (section 0); `updated_at` cannot serve as a revision; no
  single renderer covers every screen and `Ctx` carries no investigator; several writers commit
  twice; prefilled modals write untouched fields back.
- `audit-g-b-gpt.md` and `audit-g-a-opus.md`: the closing checks whose open items are below.
- `report-lane-g.md`, `report-lane-f.md`: the `expect` arguments built so far.

## Items

R1. Storage: migration `106_investigator_rev.sql` adds `rev INTEGER NOT NULL DEFAULT 0` to
    `investigators` (105 is taken by another branch; do not create 105). Model, repository and the
    migration lists the tests keep follow.

R2. One function decides. `touch(conn, investigator_id, expect=None)` runs a single UPDATE that
    adds one to `rev`, with `AND rev = ?` when `expect` is given, as the FIRST statement of the
    caller's write (so it opens the write transaction and the comparison and the write cannot be
    separated). When `expect` is given and no row changed for an investigator that exists, it
    raises one exception type, `StaleScreen`, and the caller's transaction is rolled back with
    nothing written. Every writer in census section A, and every play-time writer in section D that
    changes the investigator's own rows, calls it exactly once per transaction, before any other
    write, and accepts `expect_rev` (default None: a command typed fresh, or play, always
    proceeds). A writer that commits twice today either becomes one transaction or touches once and
    is listed in your report with the reason. Writers of campaign-held resources (the campaign's
    own Luck, hit points and so on) do not touch the investigator's revision.

R3. Every screen that can write remembers the revision it was drawn from and sends it. For each row
    of census table B: a view takes the revision from the investigator it was drawn with; a form
    opened from a view takes it when the form is opened (the moment its prefilled values are read);
    a confirmation takes it from the screen that showed the numbers. The callback passes it as
    `expect_rev`. A slash command typed fresh passes none. On `StaleScreen`, one shared handler:
    nothing is saved, the player is told the screen was out of date, and the current version of the
    same screen is drawn (the creation step it was on, the sheet editor, or that screen's own
    renderer), carrying the new revision. Navigation that writes nothing is not checked.

R4. The existing `expect`, `expect_unspent` and choice-refund checks stay as they are (they are
    tested and harmless); add no new ones. Where a screen passes both, the revision is compared
    first.

R5. Three screen items from `audit-g-b-gpt.md` and one from `audit-g-a-opus.md`:
    a. "Edit ... again" after Add skill then Back keeps the name it needs (the carried
       specialization survives a visit to the picker), and the same for a form submitted after its
       definition was removed elsewhere, which R3 now refuses as stale with a redraw;
    b. Back from a naming screen reached by ticking several family skills abandons the whole
       selection: the picker shows nothing selected from that tick and offers no Save for half of it;
    c. a refusal from `/character skill` or the sheet's Skill form names the skill in the viewer's
       language (use `spec_name`);
    d. `/character skill` with a blank value that removes a specialization's last value names it in
       its receipt as stored (read the name before the save).

R6. The homebrew occupation form replaces an occupation without the confirmation that the ordinary
    occupation change asks for (census fact: `set_occupation` with force from `HomebrewModal`): when
    picks or occupation points would be cleared, it asks first, as the ordinary change does.

R7. Docs: docs/PULP.md (a short "Out-of-date screens" entry in our own words; correct the lines the
    closing check says overstate Back and the confirmations; section 7 gains: Turkish dotted and
    dotless i are different names; "Language (Own)" written with a space resolves to nothing; a
    Chinese label meaning native language is accepted under Language; a value lowered on a family's
    own skill is what `/check` rolls against) and docs/MANUAL_TESTING.md (the step that still
    expects a capitalised French after typing it in lower case; a two-panel checklist).

## Checks to build with it (the expected values are authored, not read back from the code)

- An authored list in the tests of every writer (by module and function name) and of every writing
  entry point (by class and callback, or command), taken from the census and corrected where you
  find the census wrong (say where). For every writer: calling it on a draft raises the revision by
  exactly one, and with a wrong `expect_rev` it raises `StaleScreen` and leaves every table
  unchanged (compare a dump before and after). For every entry point: draw the screen, change the
  investigator from elsewhere, use the entry point, and assert nothing was written, the out-of-date
  message, and a redrawn screen; and the control: with no change elsewhere it saves.
- A guard that fails when a new function in the service layer writes an investigator-owned table
  without being in the authored list (scan the source for the SQL that writes those tables and
  compare the set of enclosing functions with the list).
- The four reproductions: the finish after a ruleset switch (GPT major), a stale prefilled
  characteristics form after a Luck spend, a stale interest removal, a stale Save choices.

Files other builders own, to keep the later merges clean: do not edit `data/pulp/`,
`cocbot/ui/pulp_text.py`, `cocbot/pulp/roll_talents.py`, `apps/discord_bot/roll_views.py` beyond the
one Luck-spend call that needs `touch`, or the body of `/check` in `apps/discord_bot/main.py`. In
`cocbot/pulp/service.py` and `cocbot/rolls/service.py` change only what R2 needs (the touch call in
each writer). Keep new i18n strings in one block.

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
