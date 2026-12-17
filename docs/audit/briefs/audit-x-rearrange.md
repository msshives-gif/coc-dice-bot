# Audit X: "Rearrange rolls" (free placement of rolled characteristics, with the owner's limit)

You are reviewing an uncommitted change in this repository (a Discord dice bot for Call of Cthulhu 7e
with a Pulp Cthulhu ruleset). Base: commit 05856cb (HEAD). The change is the working tree:
`git status --short`, `git diff HEAD`, plus four new untracked files:
`cocbot/mechanics/arrangement.py`, `apps/discord_bot/arrange_views.py`,
`data/sql/101_characteristic_rolls.sql`, `tests/test_arrangement.py`.

## What the owner asked for (his words)

"I want players to be able to allocate characteristic rolls as they please. They just shouldn't be able
to swap a higher roll from a higher pool into a lower pool slot in a way that replaces a lower roll
there, if that makes sense"

Pools: STR CON DEX APP POW are rolled 3D6x5; SIZ INT EDU are rolled (2D6+6)x5; a Pulp hero's core
characteristic is rolled (1D6+13)x5. Luck is rolled separately.

## What was built (claims to check, not facts)

1. The rule (`cocbot/mechanics/arrangement.py`, described in `docs/PULP.md` "Rearranging rolled
   characteristics"): the finished arrangement is judged, by values only. For each dice rank below
   the top one present, the characteristics on those dice or weaker are compared as a group: rolled
   numbers sorted against held numbers sorted; no held entry may exceed the rolled one beside it. The
   builder found that judging one trade at a time (against whatever sits in the slot at that moment)
   can be walked around in three trades and rejected that design.
2. For Pulp's three ranks the builder chose the cumulative reading (3D6 group; then everything
   below the core dice). Other readings were considered (per-rank matching) and differ only in Pulp
   corner cases, e.g. the cumulative reading forbids a core characteristic ending below its own roll.
   This choice is the builder's interpretation, not the owner's statement.
3. Storage: migration 101 adds `investigators.char_rolls` (JSON of what the bot rolled, with ruleset
   and core). Written by `roll_characteristics`; cleared by `reroll_core` and a ruleset switch.
   `arrangement.live_rolls(inv)` says whether the sheet still holds exactly the rolled numbers under
   the same ruleset and core.
4. Service: `InvestigatorService.arrange_characteristics` (drafts only; owner only; values must be
   the rolled numbers; refuses a forbidden arrangement; writes nothing on refusal).
5. Discord: a "Rearrange rolls" button on the sheet editor (`apps/discord_bot/views.py`) shown
   only for a draft with live rolls; `apps/discord_bot/arrange_views.py` is the screen (one select
   taking exactly two characteristics that trade numbers, Save / As rolled / Back). Roll messages point
   to it.
6. Strings `arr_*` in `cocbot/i18n.py` (English and Chinese). Docs: README bullet, docs/PULP.md
   subsection and two entries under section 7 "Other limits".
7. Accepted and documented limit: players can still type any numbers into the characteristic forms
   and can re-roll a draft freely, as before; the bot does not mark typed sheets.

The live database is at migration 100 and has real rows; the bot runs as a service elsewhere and
will apply 101 at its next start.

## Your lens

Two reviewers, one lens each.

### X1 (Opus)

Correctness of the rule and of the state around it.
(a) The rule against the owner's sentence: construct arrangements (both rulesets, ties included)
    that the code allows but the sentence forbids, or that the code forbids but the sentence clearly
    allows. Assess claim 2 on its merits and say which Pulp cases an owner would most likely be
    surprised by. Check the claim in docs/PULP.md that SIZ, INT and EDU never end below 40.
(b) State: every path that writes characteristics, the core characteristic or the ruleset
    (InvestigatorService, cocbot/pulp/service.py, anything else): can the record be live when it
    should not be, or dead when it should be live? Can a stale or forged screen write an arrangement
    the rule forbids, or another user's sheet? Is anything written on a refusal?
(c) Regression: standard 7e and Pulp creation flows at 05856cb versus now (roll, re-roll,
    core_pending, keep_core, finish, ruleset switch, campaign views of a sheet). The model gained a
    field and the editor a fifth button on row 1.
(d) Migration 101 on a database at version 100 with rows; on a fresh database; idempotence.
(e) Tests in tests/test_arrangement.py: any expected value rebuilt from the code under test, any
    test that cannot fail, any important behaviour with no test.

### X2 (GPT)

General, with fresh eyes, adversarial.
(a) Try to beat the rule: find an arrangement of real dice results (both rulesets, ties, every
    possible Pulp core) that puts a roll from stronger dice into a weaker-dice characteristic in
    place of a lower roll and is accepted, through the service or through any sequence of presses on
    the screen. Also find anything clearly harmless that is refused. Write a brute-force script of your
    own outside the repository if it helps; do not rely on the builder's tests.
(b) What a player would hit in Discord: an interaction answered twice or not at all, a component or
    embed over Discord's limits (5 rows, 5 buttons per row, a select alone on its row, 25 options,
    100-character option text, 80-character button labels, 150-character placeholders, 4096-character
    embed descriptions, 2000-character messages), a select declared for exactly two values, a screen
    left over after the sheet changed, bilingual ("both") rendering of the new strings, an English
    user seeing Chinese.
(c) Whether docs/PULP.md, README.md and the strings describe what the code does, and whether the
    explanation a refused player reads is correct in every case (the Pulp core message in particular:
    `problem_text` in apps/discord_bot/arrange_views.py assumes a POOL_HIGH problem means the core
    holds less than it rolled).
(d) Anything else this change broke.

## What to report

Findings ranked by severity (blocker / major / minor / note), each with file:line evidence and a
concrete scenario (inputs and what goes wrong). Say plainly what you checked and found sound, and
what you did not check. Do not report style preferences. A newly imagined edge case that would not
stop play at the table is a note at most. No rulebook text may appear in the repository: flag any.

## Working rules

- Read-only: change no file in the repository. Do not start the bot (`run-bot.cmd`, `apps/`
  entry points) and do not read, print or list any `.env` file.
- You may run the tests: `.venv/Scripts/python.exe -m pytest -q tests/test_arrangement.py` (seconds)
  or the whole suite `.venv/Scripts/python.exe -m pytest -q` (about 100 seconds; 670 passed at the
  time of writing). You may write throwaway scripts only outside the repository (your temp directory).
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout.
  Do not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
