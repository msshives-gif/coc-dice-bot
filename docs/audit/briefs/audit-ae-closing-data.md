# Closing review of a fix round, and first review of talent marking, on a Discord dice bot

You are reviewing a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12,
discord.py, SQLite). Work ONLY in these frozen copies (exports, not git repositories; other agents are
editing the real repository, so do not read that):

- Code under review: `<scratch>/rv2-src` (export of commit 4dd6adc).
- Before both changes: `<scratch>/rv2-base` (export of commit 4c78718).
- The two changes as diffs: `<scratch>/rv2-lane-f.diff` (lane F, a fix round) and
  `<scratch>/rv2-lane-t1.diff` (lane T1, talent marking).

Python with the bot's dependencies: `<repo>/.venv/Scripts/python.exe`
(run it with the frozen copy as the working directory; `-p no:cacheprovider` for pytest;
PYTHONDONTWRITEBYTECODE=1). Existing tests show how to drive commands and screens with simulated
interactions against a temporary database (`tests/test_lane_f.py`, `tests/test_pulp_talent_parts.py`,
`tests/test_pulp_discord_play.py`, `tests/test_specializations.py`).

## What changed, and the papers (claims to check, not truth)

All in `docs/audit` (the only files you may read
outside the frozen copies, the Python environment, and the book text named below):

- Lane F fixed the findings of two reviews of skill specializations and the creation screens:
  `reports/audit-ac-spec-substrate.md` and `reports/audit-ad2-gpt.md` (the findings), `briefs/lane-f-spec-fix.md` (items F1 to F12
  with their invariants), `reports/lane-f-spec-fix.md` (what the builder says it did, its choices, and what it
  left UNCOVERED, including a stale-confirmation case on the interest screen's "Confirm remove").
- Lane T1 split every pulp and insane talent into parts in the data and put an automatic or manual
  tag on every line that shows a talent's effect in play: `reports/audit-ai1-talents.md` and `reports/audit-ai2-gpt.md`
  (the audit that started it), `briefs/lane-t1-talent-tags.md` (items T1 to T7), `reports/lane-t1-talent-tags.md` (the
  builder's report: 86 parts, the merges it made, its choices, T6 not done, UNCOVERED).
  The owner's requirement, in his words: "check that all the talents are really wired into the bot
  to work mechanically during play, clearly showing an automatic tag during play, or if they should
  not be, that the talent text is available to the player during play with a manual tag ... a manual
  and automatic part ... should be flagged separately."
- The book is the authority for what a talent does: Pulp Cthulhu text from the owner's copy at
  `<book-text>` (pages
  separated by `=====PDFPAGE n=====`; printed page = n minus 1; talents pp. 24 to 26, insane talents
  pp. 77 to 79, Luck p. 62, gadgets p. 86).
- Not built yet, so not a finding: apply buttons on the roll message, a declare-before-rolling option
  on `/check`, talent attribution in roll history (stage 2).

## Your lens: data and transactions

data and transactions.

1. Lane F, the lifetime of a specialization definition (F2) and the writers around it (F1, F3, F5):
   reconstruct from the new source every writer that can add or remove a use of a skill key (picks,
   points, values, deletion, ruleset switch, archetype change, reconcile, finalize) and check each
   against the invariants in the brief: nothing written before its use, removed with its last use in
   the same transaction, no path that commits half a change or leaves a definition with no use or a
   use with no definition. Look hard at transaction boundaries (who commits, who rolls back, what a
   refused save leaves behind, what another connection sees in between) and at a finished
   investigator's rows. Re-run every reproduction from the two original reviews that touches data
   (Opus M1, M2, m1, m3, m4, m5; GPT M1, M2, M3, M4, m6) and say what happens now.
2. Lane F, the identity rule (F4): try to find two labels a player would call different that get one
   key, two a player would call the same that get two, a label that is accepted but cannot be found
   again by `/check`, and a key or stored label outside the bounds. Check the migration files
   (103, 104) still apply cleanly to a database at 102 with data and that nothing live-frozen
   (100 to 102) was edited.
3. Lane T1, the data against the book: read all 86 parts (40 pulp talents in
   `data/pulp/talents.json`, the insane talents in `data/pulp/tables.json`) against the book, part
   by part. For each talent: is every effect in the book covered by a part; is each part's mode
   (auto, manual, creation) what the code really does (an auto part the bot does not apply, or a
   manual part it does, is a major); are the moments right; are `apply`, `declare`, `luck`,
   `on_fail` and `no_improvement` right; does any part text say something the book does not, or copy
   the book's wording closely (the repository must carry our own words only). Check the builder's
   merges and the ten details it says it added. Check that the loader's derived lists give the same
   automatic dice as before the change for every talent and subject (compare old and new copies).
4. `docs/PULP.md` "Talents in play" against the data: any row that disagrees.

## Report

1. Findings ranked blocker / major / minor / note. For each: the class of defect (not only the one
   example), the invariant it breaks, file:line, exact steps or a script that reproduces it, and what
   the player or Keeper would see. Say for each lane F item whether it is CLOSED, PARTLY CLOSED or
   REOPENED something.
2. What you ran (commands, counts, result lines) and what each run proves.
3. What you did not cover, and every denial.

A finding needs evidence from the code or from a run; say plainly when something is a suspicion you
could not reproduce. Do not pad: no finding is a valid result for a part you checked. A newly imagined
edge case that would not stop play at the table is a note, not a major.

## Working rules

- Read-only: change no file in the frozen copies or anywhere in `<home>`. Scripts
  and databases go in your own temp directory or in memory. Do not start the bot (`run-bot.cmd`, entry
  points under `apps/`), do not connect to Discord, do not read, print or list any `.env` file.
- No rulebook text in your report beyond a few words to identify a rule; cite printed pages.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full test suite takes about 150 seconds; run single test files unless you need all of it. Do not
  check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
