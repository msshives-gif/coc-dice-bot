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

## Your lens: screens

Drive the screens as a player and a Keeper would, and try to break them.

1. Play whole creations through the real views and modals with simulated interactions: a standard 7e
   investigator and a Pulp hero, each with an occupation that has a fixed Language, one with a
   language choice slot as well, Pilot or Survival from an occupation or archetype, and a Lore
   specialization (through the Lore talent for Pulp, plainly for 7e). Name specializations from the
   suggestions and by typing. Spend occupation, interest and archetype points on them in both point
   modes, change a choice after spending, rename, go back and forward between steps, reach Review and
   Finish, then use `/check` on the named skill. Record what each screen shows.
2. Check every new or changed screen against Discord's limits in English, Chinese and bilingual mode:
   button label 80, select option label and value 100, at most 25 options and 5 rows of 5 components,
   modal title 45, text-input label 45, embed title 256, description 4096, field name 256, field value
   1024, 25 fields, 6000 characters in total, custom ids 100 and unique within a view.
3. Hostile and awkward names typed into the naming form: markdown, backticks, mentions such as
   @everyone and role or user mentions, links, line breaks and tabs, zero-width and control characters,
   emoji, Chinese and accented text, very long input, only punctuation, names equal to an existing
   skill or to the family, names that differ only by case or accents, SQL metacharacters. Decide for
   each whether what is stored and what is displayed (including in select menus, the fixed-width
   skills table, and any message content that could ping someone) is safe and sensible.
4. Lane U behaviours, each checked by running it: `/character create` for Pulp and for standard 7e;
   every sheet-editor button reachable and in its stated row in every state (draft, finished,
   Keeper-managed, in a campaign); "Finish unchecked" and its confirmation; auto-save of a complete
   choice and the refund when a choice changes, including with a named specialization; amber Review;
   Keeper notes stored at Finish and shown on the sheet, and what happens to them on a later edit.
5. Rules: the family's own skill gains points by no path (every form, both modes, the single-skill
   edit, `/character skill`, Keeper commands); an occupation's fixed family skill counts as exactly
   one occupation skill; the Linguist bonus die appears on a named language and on Own Language; the
   Lore talent unlocks a named Lore; the Review note for Lore on a standard investigator.
6. Compare old and new behaviour on things the change should NOT have altered (use the live-version
   copy): a creation with no family skill anywhere, the skills panel output, point totals.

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
