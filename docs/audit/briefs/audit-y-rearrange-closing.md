# Audit Y: closing read of "Rearrange rolls" after the fix round

The change
under review is the uncommitted working tree against HEAD (05856cb): `git status --short`,
`git diff HEAD`, plus the untracked files `cocbot/mechanics/arrangement.py`,
`apps/discord_bot/arrange_views.py`, `data/sql/101_characteristic_rolls.sql`,
`tests/test_arrangement.py`. Background and the first-round brief: `docs/audit/briefs/audit-x-rearrange.md`.

## What the first round found, and what was done (claims to check, not facts)

Two reviewers found the code sound for a rule that judges groups of values, and found the wording
describing it wrong: docs and screen promised a slot-level property ("a stronger-dice roll moves down
only in place of a roll at least as high"; "SIZ's 55 cannot replace a 3D6 roll of 30") that the code
does not enforce, since which slot of a group holds which number never matters.

Fix round:
1. Wording rewritten in group and trade terms: module docstring of `cocbot/mechanics/arrangement.py`;
   strings `arr_intro`, `arr_bad_low`, `arr_bad_core`, `arr_no_rolls`, `arr_refused` in
   `cocbot/i18n.py` (English and Chinese); `docs/PULP.md` subsection "Rearranging rolled
   characteristics" and two entries under section 7 "Other limits"; the README bullet.
2. The rule is now also stated as trades: same-dice characteristics trade freely; across dice the
   characteristic on the weaker dice must give up a number at least as high as it gets; an arrangement
   is allowed exactly when such trades reach it. New test
   `test_agrees_with_what_single_trades_can_reach` compares that closure with the code over every
   arrangement of three sets of rolls.
3. Tests: policy cases pinned in `test_two_pools_by_hand`; the loose `assertRaises(Exception)`
   now asserts the refusal code; a duplicate-key case added.
4. `arrange_characteristics` refuses a mapping whose keys collapse when upper-cased.
5. Recorded as accepted limits in docs/PULP.md section 7, not fixed: two open screens overwrite each
   other's saved arrangement; a core moved away and back makes the rolls live again while
   `core_pending` stays set. The migration runner's commit-before-record window is inherited and
   not addressed.

## Your task

(a) Every sentence shown to a player or reader about the limit (the five strings in both languages
    as far as you can read them, the docstring, docs/PULP.md, README.md): is it true for every
    arrangement the service accepts and refuses? Construct counterexamples to any sentence that is
    not. Pay attention to "Any arrangement such trades can reach is allowed", to the refusal texts,
    to "SIZ, INT and EDU never end below 40", and to the chained Pulp example in docs/PULP.md (3D6
    roll 90, SIZ 40, core roll 70).
(b) Is the trade statement in item 2 really equivalent to the code (`arrangement.problems`)? Check
    the new test is a fair, independent comparison that can fail, and probe beyond its three sets if
    you can (your own script, outside the repository).
(c) Are items 3 and 4 done as claimed, and did the fix round break anything? Full suite:
    `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider` (about 100 seconds; 671 passed at
    the time of writing).
(d) Do the English and Chinese versions of the changed strings say the same thing, with the same
    placeholders?

Report findings ranked blocker / major / minor / note with file:line evidence and a concrete
scenario; say what you checked and found sound and what you did not check. No style preferences. A
newly imagined edge case that would not stop play at the table is a note at most.

## Working rules

- Read-only: change no file in the repository. Do not start the bot and do not read, print or list
  any `.env` file. Throwaway scripts go outside the repository (your temp directory).
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Do
  not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.

Return the full report as your final message.
