# Review of two changes to a Discord dice bot: the creation-screen items (lane U) and skill specializations (lane S)

You are reviewing a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12,
discord.py, SQLite). Work ONLY in these frozen copies (exports, not git repositories; other agents may
be editing the real repository, so do not read that):

- New code under review: `<scratch>/us-review-src` (export of commit 4c78718).
- The version now live, for comparison: `<scratch>/us-review-base` (export of commit e43450b).
- The whole change as one diff: `<scratch>/us-review.diff`.

Python with the bot's dependencies: `<repo>/.venv/Scripts/python.exe`
(run it with the frozen copy as the working directory so imports resolve there; pass
`-p no:cacheprovider` to pytest and set PYTHONDONTWRITEBYTECODE=1). The existing tests show how to
drive commands and screens with simulated interactions against a temporary database
(`tests/test_specializations.py`, `tests/test_creation_flow_ui.py`, `tests/test_pulp_discord_creation.py`).

## What was built

Lane U (commit ea36f54), creation flow UI:
- `/character create` for a Pulp hero opens the Archetype step of the guided flow, not the sheet.
- The sheet editor's buttons are regrouped in three rows with labels of at most 20 characters;
  "Finish unchecked" is last and asks for confirmation.
- A complete occupation skill choice saves itself (no separate Save press); a changed choice refunds
  points spent on skills no longer chosen.
- Review shows amber, not a green tick, when there are notes.
- Notes outstanding at Finish are stored (migration 103, `creation_notes`) and shown on the sheet as
  Keeper notes.

Lane S (commit 4c78718), specializations:
- A named specialization (Language (French), Pilot (Aircraft), Survival (Arctic), Lore (Dream)) is a
  new `skill_defs` row keyed `<parent>__<slug>`, created the first time a player names it
  (migration 104 adds `parent_key`, `spec_label`, and makes Lore a standard skill).
  Module: `cocbot/specializations.py`.
- Families: language_foreign, pilot, survival, lore. Suggestions come from the rulebooks; any other
  name can be typed (cleaned, at most 24 characters; at most 200 specializations per family).
- The family's own skill can never gain points; lists of skills leave out other players'
  specializations and include the hero's own.
- An occupation's fixed family skill becomes a choice the player names; the choices, interest and
  archetype screens share one naming screen.
- Pulp: an archetype that allows a family allows its specializations; the Linguist talent's bonus die
  and the Lore talent's unlock cover specializations.
- Lore is offered to standard 7e investigators, with a note for the Keeper at Review.

The design the builder was given, as claims to check against the code and not as truth:
`docs/audit/briefs/lane-s-specializations.md` (items D1 to D12),
`briefs/lane-u-creation-flow.md` in the same folder, and a trace of how skill keys flow through the bot,
`mechanics-baseline-skill-keys.md` in the same folder (pinned to e43450b). These three files are the only
things you may read outside the frozen copies and the Python environment.

The live database today holds one draft Pulp investigator, one campaign, no rolls, and no rows on any
of the four family skills. Migrations 101 and 102 are applied there; 103 and 104 are not yet.

## Your lens: substrate

Reconstruct the substrate yourself, then hunt for leaks.

1. BEFORE opening `mechanics-baseline-skill-keys.md`, trace from the new source every place that reads or writes
   a skill key: `skill_defs`, `skill_def_i18n`, `skill_def_aliases`, `investigator_skills`, occupation
   and archetype data, talents, check targets, rolls and improvement marks, campaign views, the Keeper
   console and Keeper commands, the sheet text, exports and imports, any dashboard or script under the
   repository, the ruleset switch, archive and delete. Write the list down with file:line.
2. Then read the baseline and diff: every reader or writer the baseline lacks, and every baseline claim
   the code contradicts, is a finding of the highest interest.
3. For each reader and writer, decide what happens with a row whose key is `<parent>__<slug>` and with
   the bare family skill: is the specialization shown, hidden, double counted, dropped, or does it
   break? Cover at least: `/check` by name, alias and autocomplete (personal and in a campaign);
   `/character skill`; improvement checks and the development phase; the sheet and its skills list;
   the ruleset switch (standard to Pulp and back) with specializations held; reconcile after an
   occupation or archetype change; finalize; a hero who held points on the bare family skill before
   the change; another player's specialization with the same name; names that differ only by case,
   accents, spacing or punctuation; a name whose slug is empty; the 200 cap.
4. Migrations 103 and 104: safe on a database at 102 with data, safe to run twice, and nothing in the
   code assumes the new columns before they exist. Check the migration lists in the tests against the
   files.
5. Data integrity: can any path leave points on the bare family skill, an orphaned specialization row,
   a pick that points at a missing row, or a refund that loses or mints points? Check the point
   arithmetic for occupation, interest and archetype budgets across naming, renaming and removing.

## Report

1. Findings ranked blocker / major / minor / note. For each: the class of defect (not only the one
   example), the invariant it breaks, file:line, exact steps or a script that reproduces it, and what
   the player or Keeper would see.
2. What you ran (commands, counts, result lines) and what each run proves.
3. Anything in the design claims or the trace that the code contradicts.
4. What you did not cover, and every denial.

A finding needs evidence from the code or from a run; say plainly when something is a suspicion you
could not reproduce. Do not pad the list: no finding is a valid result for a part you checked.

## Working rules

- Read-only: change no file in the frozen copies or anywhere in `<home>`. Scripts
  and databases go in your own temp directory or in memory. Do not start the bot (`run-bot.cmd`, entry
  points under `apps/`), do not connect to Discord, do not read, print or list any `.env` file.
- No rulebook text in your report beyond a few words to identify a rule.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full test suite takes about 130 seconds; run single test files instead unless you need all of it. Do
  not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
