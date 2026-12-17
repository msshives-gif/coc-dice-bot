LANE G — SECOND FIX ROUND, REPORT (work area <repo>, base 4dd6adc, nothing committed)

Bottom line: G1 to G7 are all done. The full suite passes: "806 passed, 103 warnings, 5536 subtests passed in 158.26s" (792 + 14 new tests). Every new test fails against the old code or against a planted revert of its fix, and passes again once the fix is restored. Files changed: the 14 modified files under §3 plus one new file, tests/test_lane_g.py.

1. BASELINE
- I read both closing reviews in full: reports/audit-ae-closing-data.md and reports/audit-af2-gpt.md. I also read briefs/lane-f-spec-fix.md and reports/lane-f-spec-fix.md.
- For the census I used the round-1 reports reports/audit-ac-spec-substrate.md and reports/audit-ad2-gpt.md, for their identity strings.
- I checked the code against what the reports say before editing.

2. BASELINE GAPS I TRACED
- cocbot/specializations.py prepare (old lines 155-163): the collision check compared exact spellings using SQL lower(). The key, by contrast, comes from normal_form.
- clean_label upper-cased the first letter, which is the root of the dotless-i problem.
- normal_form removed Mn/Me marks on every script.
- The family names that collide are "Language(Own)" (language_own) and "Language(Foreign)" (language_foreign). Their aliases are "language own", "language_own", "language(own)", "Language(Own)" and 母语, plus the Foreign equivalents and 外语. There is no "Language (Own)" alias with a space.
- Receipts read names after the save in these places:
  - creation_views.py, module-level submit_batch (old ~1237)
  - ReviewStepView.apply_reconcile (old 1662): a discard can remove the definition. Neither review named this one.
  - pulp_creation_views.py take (251) and ArchetypePointsView.submit (nbl, 567)
  - characters_cog.py allocate (318-320)
- Wrong language:
  - The sheet's names come from views.py:68 skill_display_names, which is always English. The fix needed no change to sheet_text.py.
  - The /check title is the stored roll label, which is CheckTarget.label from plan_check. I replaced it in main.py.
  - /character skill used sd.display_name, which is in the language guessed from what was typed.
- G3: InterestScreenView carried only the keys `last` and `selected`. Its own submit_batch passed no pending.
- G2: ReviewStepView's "Confirm: finish and lose N points" also shows a number, and finalize did not re-check it.

3. ITEMS (all done)

G1. One identity rule
- Class: a decision point that does not use normal_form, and an identity rule that folds too much or too little.
- Invariant: the brief's G1 a to e.
- Source of truth: the brief's rule, and the catalogue names above.
- Mechanism (all in cocbot/specializations.py):
  a. normal_form drops Mn/Me only when the base letter's Unicode name starts with LATIN, GREEK or CYRILLIC. Marks on other scripts are kept, and NFC recomposes them.
  b. clean_label no longer changes case. It still trims and collapses runs of spaces; a tab collapses to one space.
  c. New _refuse_taken compares normal forms in Python against every other skill's i18n names, aliases and keys. It refuses when a name or alias the label would create has the normal form of one of those. It also refuses when the label part of another skill's name or alias (split_name) matches the label's normal form and its family part is one of this family's names or aliases.
  d. _BLANK = {U+115F, U+1160, U+3164, U+FFA0, U+2800} is refused anywhere in a label (spec_label_invisible), alongside Cc/Cf.
  e. lookup keeps the bracketed parse, then falls back to matching normal_form(text) against every specialization's names and aliases. resolve_skill already calls lookup last.
- New: spec_name(conn, family, label, lang), the one display-name function (G5). display_names, carried and names_for are built on it.
- Gate: an authored census in tests/test_lane_g.py, CENSUS, one table. It holds 10 same, 14 different, 5 stored, 29 refused and 25 resolves rows, covering every pair and string in the four reports plus the a-d cases.
  - CensusTests ×3 run every row as a subtest, so all failures are collected.
  - test_resolves goes through resolve_skill and resolve_check_target, after setting values with set_skill.
- docs/PULP.md section 7 now lists the accepted limit: other unusual Unicode (letters that show blank in some fonts, look-alike letters from different scripts) is not screened.

G2. A confirmation applies only the numbers it showed
- Class: a stale confirmation.
- Enumeration of creation-screen confirmations that write:
  - Save choices with refunds: shows numbers. It already had expect (F5); unchanged.
  - Interest Confirm remove: shows numbers. Fixed.
  - Review "Confirm: finish and lose N points": shows a number. Fixed.
  - Occupation change confirm: no numbers.
  - Pulp ruleset switch: lists what it clears, no numbers.
  - Archetype Take: dropped points are shown after the save, not before.
  - Finish unchecked (basic sheet) and sheet Re-roll: no point numbers.
  - Review reconcile select: one click, not a confirmation; its label shows a skill value. Not changed.
- Mechanism:
  - allocate_batch takes expect={key: (occ|None, int|None)}. It checks the saved points inside its try, before any write. On a mismatch it raises ChoicesChanged(Msg points_stale) and writes nothing.
  - finalize takes expect_unspent: (occ, int[, arch]). When confirm_unspent is set and the tuple differs, it raises ChoicesChanged(Msg finish_stale).
  - The views catch ChoicesChanged and show the confirmation again with the current numbers.
- Files: cocbot/occupations/service.py, cocbot/characters/service.py, apps/discord_bot/creation_views.py, and cocbot/i18n.py (one block, "BEGIN/END lane G", EN+ZH).
- Pins:
  - ExpectTests (service)
  - test_confirm_remove_applies_only_the_points_it_showed: GPT F-M2's two-panel sequence. Panel A shows 10, panel B sets 33. A's confirm says "Nothing was saved" and shows 33, the points stay (0,33), and a second confirm removes them.
  - test_finish_confirmation_applies_only_the_number_it_showed

G3. A view never holds a key it cannot save
- Class: a key carried across a save that may remove its definition.
- Views that can outlive a definition:
  - InterestScreenView: Edit, Edit … again (last) and Remove (selected).
  - The module submit_batch's next screen: InterestSpecView, InterestPickerView and AllocationStepView feed it.
  - ArchetypePointsView: keys in `named`.
  - Not affected: ChoicesStepView/ChoiceSpecView, which already carry pending and whose saved picks keep their definition. AllocationStepView forms and the edit select are rebuilt from the DB after every save.
- Mechanism:
  - _carry(conn, keys, named_specs) reads (key, family, label) before each save. It is passed as pending= (filtered to the proposals, so a removed definition is made again) and carried in state as named_specs into the next screen.
  - _with_pending then names a removed one there.
  - InterestScreenView gains named_specs. ArchetypePointsView.submit carries the page's specs.
- Pins:
  - test_edit_again_remakes_the_definition_it_carries: "abc", "0" and "999", then Edit again 12; after a removing save, again 7.
  - test_archetype_screen_remakes_a_named_specialization_set_to_zero: a regression pin; it also passes on the base copy, see §4.

G4. No part-way save while naming
- Mechanism: ChoiceSpecView's Save choices is disabled when the naming screen was opened by ticking (back=True). Back is unchanged.
- Pin: test_save_is_disabled_until_every_family_ticked_is_named. It covers both naming screens, then Back: no picks and no definitions.

G5. One display name
- spec_name, as above.
- a. Receipts read names before the save:
  - creation_views module submit_batch and InterestScreenView.submit_batch (via _receipt_names, with carried names)
  - ReviewStepView.apply_reconcile
  - pulp take
  - ArchetypePointsView.submit
  - characters_cog allocate
  - All receipts that follow a save, enumerated: these six, plus ChoicesStepView.save_group (its keys are in use after the save) and the occupation and ruleset receipts (no skill names).
- b. The family part follows the viewer's language:
  - The sheet: views.py overlays names_for(lang).
  - The /check title: main.py specialization_title replaces plan.target.label before roll_check. Only the title changed.
  - /character skill: names_for(ctx.lang).
- Pins:
  - test_receipts_name_the_specialization_a_save_removed: Lore (Dream) and Lore (梦境) × en/zh × overview/picker/interest-screen paths.
  - test_archetype_change_receipt_names_what_it_removed: Pilot (Aircraft) 30 and Language (中文) 20.
  - test_allocate_command_receipt_names_what_it_removed
  - test_family_part_follows_the_viewer: the sheet and /check in en/zh, typed in the other language; /character skill both ways.

G6. A family value can be lowered or cleared
- set_skill refuses only n > max(base, current value).
- Pin: FamilyValueTests. For all 4 families: 40→30 allowed, 35 refused, clear allowed, then 30 refused.

G7. Docs
- The 104 comment now says "with the first save that uses it (and removes with its last use)". Comment only.
- docs/PULP.md "Specializations": the identity rule as in G1, refused names including blanks and the normal-form collisions, the Save-choices-off note, a new "Confirmations" bullet, viewer-language names and receipts.
- docs/PULP.md section 7: the Unicode limit added, and the /check label line amended.
- docs/MANUAL_TESTING.md:
  - step 2 changed to the as-typed spelling
  - steps 13 and 14 extended
  - new steps 20-22 (G2, G3, G5)
  - step 23 covers the four lane F limits: the 200-limit lock, the 25-item selector, the bare domain, wide-character alignment.

4. FAIL-BEFORE / PASS-AFTER
- Base: git archive of HEAD at <scratch>/lane-g/base, with tests/test_lane_g.py added. Result: "49 failed, 7 passed, 115 subtests passed".
  - G1 rows that fail before:
    - the 5 "different" mark pairs
    - 4 "stored" rows
    - 13 "refused" rows: the blanks plus Own./Ówn/Ｏｗｎ/Fóreign/Ｆｏｒｅｉｇｎ/foreign!
    - resolves: ıstanbul, Istanbul, ガ, "Language Français", "language - francais"
  - Also failing before: FamilyValue ×4; ExpectTests; confirm-remove; finish; edit-again ×3; save-disabled; receipts ×8 (overview and picker); archetype-change receipt; allocate receipt; viewer language.
  - Passing before, as expected: the census "same" rows (lane F), the interest-screen receipt path (Opus said it already read names first), and the archetype-screen G3 test. In that last case a named spec stays in the view's named_specs, so it was not a defect.
- Planted violations in a copy of the new code (scratchpad/lane-g/planted, script plants.py). Each run below is planted → restored:

| Plant | Planted run | Restored run |
|---|---|---|
| G1a fold marks on every script | 5 failed | passed |
| G1b upper-case the first letter | 4 failed | passed |
| G1c collide by exact spelling | 6 failed | passed |
| G1d _BLANK empty | 7 failed | passed |
| G1e no normal-form lookup | 2 failed | passed |
| G2 remove without expect | 1 failed | passed |
| G2 allocate_batch ignores expect | 1 failed | passed |
| G2 finish without expect | 1 failed | passed |
| G3 interest screen carries nothing | 3 failed | passed |
| G4 Save enabled on naming screens | 1 failed | passed |
| G5a submit_batch names read after the save | 12 failed | passed |
| G5a take names read after the save | 1 failed | passed |
| G5a allocate names read after the save | 1 failed | passed |
| G5b sheet in English | 1 failed | passed |
| G5b /check title as typed | 2 failed | passed |
| G5b /character skill as typed | 1 failed | passed |
| G6 any value above base refused | 4 failed | passed |

5. EXISTING TESTS CHANGED (all G1b: the label is now stored as typed, with no case change)
- test_specializations.py LabelTests:
  - clean_label("y"*24) == "y"*24 (was "Y"+…)
  - "  old   norse " → "old norse" (was "Old norse")
- ScreenTests.test_choices_names_the_fixed_language_and_saves_it: typed "french" now gives "Saved: Language (french)" and the menu option "french".
- test_lane_f.py IdentityTests: "ufo" is stored as "ufo" (was "Ufo").
- test_lane_f's check-title test (resolve_check_target guesses the language from the family part) is unchanged and still passes. The viewer-language title is applied in main.py, which that test does not reach.

6. FULL SUITE (once, timeout 270000 ms): "806 passed, 103 warnings, 5536 subtests passed in 158.26s (0:02:38)"

7. UNCOVERED (claims no test reaches)
- G3 across panels: a definition removed by another panel between render and submit, for the AllocationStepView forms, InterestPickerView or a ChoicesStepView draft holding a saved spec. Carry is read at submit time, so these still answer "Unknown skill". I treated this as the stale-panel class, not G3's same-panel class.
- G5a apply_reconcile and ArchetypePointsView.submit: names are now read first, but no test fails before for either.
- Sheet and /check names in "both" mode: spec_name gives "Language (X) · 外语 (X)". Not pinned.
- Discord rendering of refused or kept glyphs.
- _refuse_taken cost: it scans every name, alias and key (~2000 rows) per new name. The suite shows no slowdown, but nothing measures it.

8. CHOICES WHERE THE BRIEF WAS SILENT
- G4: Save is disabled on every naming screen opened by ticking, including a single family ticked with other skills. Saving there would also drop the ticked family.
- G1c: other skills' keys count as names in the comparison, so the resolver's key path can never reach another skill from a spec spelling. Existing names are listed before aliases, so the refusal message quotes "Language(Own)".
- "Language (Own)" with a space now resolves to nothing. It is not a catalogue alias, and no specialization can take it now. The census records it as None.
- An lru_cache (8192 entries) on normal_form, to keep the comparison scan cheap. It changes no behaviour.
- The stored i18n names of specs are written by display_names, which uses spec_name, so skill_names stays consistent with the one function without changing i18n.skill_names.
- G2 Review: the stale finish reuses ChoicesChanged with a new message (finish_stale) rather than adding a new exception.
- New i18n strings: points_stale and finish_stale, in one "lane G" block.

9. DENIALS AND LONG JOBS
- One script was refused before it ran: auto mode cannot check backslash-u escapes. I rewrote it using chr() in the Python and real characters elsewhere. Nothing was skipped.
- No .env was read, the bot was not started, nothing was committed.
- No long jobs: the longest command was the full suite at 158 s.
- Scratch files: <scratch>/lane-g/ (base copy, planted copy, plants.py, probes).
