# Lane R3: last small fix round for out-of-date screens (from the closing review of the combined code)

You are the builder for a small fix round on a Discord dice bot (Call of Cthulhu 7e with a Pulp
Cthulhu ruleset; Python 3.12, discord.py, SQLite). Work area: the git worktree `<repo>` (branch lane-r
at 0afc292, clean; suite there: 955 passed, 9335 subtests, about 265 seconds). Read briefs and
reports in `docs/audit`; change nothing outside
your work area.

Read in full before editing: `reports/audit-as2-gpt.md` (Minor 1 to 3, Note 1 to 3) and
`reports/audit-ar-combined-writers.md` (MINOR-1, MINOR-2, NOTE-1 to NOTE-5). Background: `briefs/lane-r2-stale-fix.md`,
`reports/lane-r2-stale-fix.md`, `reports/lane-ri-integration.md`.

Repair the class behind each finding; write a repair statement per item before editing.

## Items

Z1. An "Edit ... again" button is shown only when pressing it can succeed (GPT Minor 1). This
    button has failed in three review rounds, each time through another path by which the screen
    keeps a specialization's key after its definition is gone. Close it by rule, not by path:
    whenever the interest screen (or any screen offering to edit a named skill again) is drawn, by
    any route including the redraw after an out-of-date refusal, the offer is made only if the
    skill is defined in storage now, or the screen carries the family and label needed to make it
    with the save; otherwise the offer is not drawn and the key is not kept. The label on the button
    and the form's title use the specialization's display name, never its key. Pin: replay every
    sequence named for this button in the reviews (the two in `reports/audit-as2-gpt.md` Minor 1; refused,
    zero and removing saves; Add skill then Back; a definition removed from another panel), and for
    each screen reached assert that pressing every offered edit either saves or gives the
    out-of-date answer, and never answers that the skill is unknown.

Z2. A form sent from an out-of-date screen is told so before its own input is judged (GPT Minor 2).
    Class: a form's submit handler parses or validates what was typed before the revision is
    compared. Every form whose parent screen sends a revision compares it first, through the
    existing read-only comparison, then judges its input. Enumerate the forms (the reviewer lists
    seven paths: occupation points, edit one skill, interest screen edit, interest picker, interest
    naming, archetype points, specialization naming) and any other form in `apps/discord_bot/`, and
    pin each: draw, change elsewhere, submit invalid input: the out-of-date answer, a redrawn screen
    with the current revision, nothing saved.

Z3. `add_talent` takes its arguments as before the merge (GPT Minor 3): the channel keeps its
    position and the revision is passed by keyword only. Check every service function whose
    positional parameters changed order or meaning against commit cffbd65
    (`git -C <repo> show cffbd65:<path>` is allowed for reading) and put each back, revision by
    keyword.

Z4. The guard, closed with stated limits (Opus MINOR-1, MINOR-2, NOTE-1, NOTE-2). Add: a check that
    every entry of the authored WRITERS and HELPERS lists was seen on a recorded write's stack
    during the recorded tests (so an entry nothing exercises fails), with drivers for the entries
    not exercised today (the Mythos Knowledge paths); a one-line reason beside each EXEMPT entry.
    Do not chase further forms of unlisted writer: state in the test module's docstring, and in one
    sentence in docs/PULP.md section 7, the two limits that remain (a writer that no recorded test
    runs is not seen; the recorder checks that the revision update came first in the transaction,
    not which investigator it was for). This item closes on those additions.

Z5. A screen drawn again from an out-of-date sheet editor shows what the current sheet allows (GPT
    Note 2): when the editor, or a screen opened from it, is drawn again, whether the investigator
    is in a campaign in this channel is read from storage, not carried from the old editor, so
    Keeper-managed controls are disabled. Pin the reviewer's sequence (open the editor, join the
    campaign, press the resources button on the old editor).

Z6. Docs: docs/PULP.md "Out-of-date screens" promises only what is true after this round (the
    comparison comes first for every writer a screen reaches and for every form; play and Keeper
    actions send no revision and may check their own input first; being displaced as active means
    replaced in the same selection scope, GPT Note 3); docs/MANUAL_TESTING.md gains the Z1 and Z2
    sequences.

Files other lanes own, to keep later merges clean: do not edit `data/pulp/`,
`cocbot/ui/pulp_text.py`, `cocbot/pulp/roll_talents.py` beyond what Z3 needs,
`apps/discord_bot/roll_views.py`, or the body of `/check` in `apps/discord_bot/main.py`. No new
migration. Keep new i18n strings in one block.

The full suite takes about 265 seconds, close to the single-command limit: run test files singly
while you work, and for the final full run start it detached with its output in a log file and poll
the log in short calls (report it as a long job), or run it as two halves, each under the limit.

## Working rules

- Work only in `<repo>`. Do not commit, push, pull, or switch branches; the dispatcher commits.
  Do not start the bot (`run-bot.cmd`, entry points under `apps/`), do not connect to Discord, do
  not read, print or list any `.env` file.
- Python: `<repo>/.venv/Scripts/python.exe`, run with your work area as
  the working directory; pytest with `-p no:cacheprovider`. Run single test files while you work. The dispatcher runs the full suite again.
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
