# Lane G: second fix round for specializations (closing the first round's open items)

You are the builder for a small fix round on a Discord dice bot (Call of Cthulhu 7e with a Pulp
Cthulhu ruleset; Python 3.12, discord.py, SQLite). Work area: `<repo>`
(branch main, HEAD 4dd6adc, clean tree; suite at HEAD: 792 passed, 5373 subtests). Another builder is
working on talents in a separate worktree: do not touch talent files (list at the end).

Two fresh reviewers read the first fix round (lane F). Read both reports in full before editing; they
carry file:line and reproduction steps. Only the specialization and creation-screen findings are
yours; the talent findings (T-M1 and so on, notes n5 to n10) belong to another lane.

- `docs/audit/reports/audit-ae-closing-data.md` (m1 to m4, notes n1 to n4)
- `docs/audit/reports/audit-af2-gpt.md` (F-M1, F-M2, F-m1 to F-m4, the lane F closure table)
- Background: `briefs/lane-f-spec-fix.md` and `reports/lane-f-spec-fix.md` in the same folder (what lane F built).

Repair the class behind each finding. Before editing an item, write its repair statement (class,
invariant, authored source of truth, affected population, mechanism, catching check); it goes in your
report.

## Items

G1. One identity rule, used at every decision point (lane F item F4, second pass).
    The rule lives in one function (`normal_form`). Change it and use it as follows:
    a. Accents fold only on Latin, Greek and Cyrillic base letters; combining marks on any other
       script are kept, so two words that differ by a mark there stay different (Opus n1: Japanese
       voiced marks, Thai vowels, Devanagari).
    b. The stored label is the player's spelling, trimmed, with runs of spaces collapsed and nothing
       else changed: no change of case (the first-letter upper-casing is removed; GPT F-M1, the
       dotless i).
    c. A label is refused when its normal form equals the normal form of the label part of any name
       or alias of another skill in the same family context, or when any name or alias it would
       create has the same normal form as an existing name or alias of another skill, in either
       language, with or without the space (Opus m1, GPT F-M1: "Ówn", "Own.", full-width "Foreign").
       Compare normal forms in Python, not with SQL `lower()`.
    d. A label is refused when it has no visible letter or digit. Besides categories Cc and Cf,
       these code points are refused wherever they appear: U+115F, U+1160, U+3164, U+FFA0, and the
       blank braille pattern U+2800 (Opus m3, GPT F-m4). A tab or other white space inside a label
       collapses to one space, as today.
    e. Every resolver finds a specialization from any spelling with the same normal form, and no
       spelling of a specialization resolves to another skill.
    The gate for this item is an authored census, and it closes with it: put one table of authored
    cases in the tests (same / different / refused / resolves-to, at least: every pair and string
    named in the four review reports of both rounds, plus the cases in a. to d.), make it pass, and
    list in docs/PULP.md section 7 as an accepted limit that other unusual Unicode (letters that
    render blank in some fonts, look-alike letters from different scripts) is not screened. Do not
    go looking for further Unicode classes: a new one is a note for the list, not a fix.

G2. A confirmation that showed numbers applies only those numbers (lane F item F5, second pass).
    Enumerate every confirmation in the creation screens that displays an amount of points and then
    writes (the interest screen's "Confirm remove" is the known one; list the others you find and
    say for each whether it shows numbers). For each that does: the confirm carries what was shown,
    the service call recomputes inside its transaction, and on a mismatch nothing is saved and the
    confirmation is shown again with the current numbers. Mechanism named for this item: an
    `expect` argument on `allocate_batch` (and on any other writer the enumeration needs), in the
    manner of `set_slot_picks`. Pin with the two-panel sequence from GPT F-M2.

G3. A view never holds a specialization key it cannot save (regression from lane F's cleanup).
    Class: a view or button keeps a key across a save that may have removed the definition (GPT
    F-m1: "Edit ... again" after a refused, zero or removing save answers "Unknown skill"). Every
    such view carries the (key, family, label) it needs, so the edit re-makes the definition with
    its save. Enumerate the views that can outlive a definition and pin each.

G4. While several family skills ticked in one choice are being named, the group cannot be saved
    part-way: "Save choices" is disabled or absent on the naming screens until the last one is
    named (GPT F-m2). Back still abandons the whole selection with nothing written.

G5. A specialization's name is shown the same way everywhere (lane F item F10, second pass).
    One function returns a specialization's display name for a viewer's language: the family's name
    in that language, then the stored label in brackets. Every screen, receipt and title uses it:
    a. names for a receipt are read before the save that may remove the definition (Opus m2: the
       module-level `submit_batch`; GPT F-m3: the archetype-change "points removed" list and the
       `/character allocate` receipt); enumerate every receipt that follows a save;
    b. the family part follows the viewer's language on the sheet, in `/check` titles and in
       `/character skill` receipts, whatever language the name was typed in (GPT F-m3).

G6. A value already on a family's own skill can be lowered or cleared; only raising it is refused
    (Opus n4: today any value above base is refused, so 40 cannot become 30).

G7. Small: the comment in `data/sql/104_specializations.sql` says a definition is added the first
    time a player names it; say instead that it is added with the first save that uses it (104 is
    not live and may be edited; change the comment only). `docs/MANUAL_TESTING.md` covers the four
    accepted limits lane F listed; `docs/PULP.md`'s specialization text matches what the code now
    does (identity rule as in G1, confirmations as in G2).

Not yours: anything about talents. Do not edit `data/pulp/`, `cocbot/pulp/`, `cocbot/ui/pulp_text.py`,
`cocbot/ui/sheet_text.py` (except the one call G5b needs for a specialization's name),
`apps/discord_bot/pulp_cog.py`, `apps/discord_bot/roll_views.py`, `cocbot/rolls/`, or the body of
`/check` in `apps/discord_bot/main.py` beyond its title's name (G5b). Keep new i18n strings in one
block.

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
