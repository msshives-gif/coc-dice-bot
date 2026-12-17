LANE R REPORT (worktree <repo>, branch lane-r, nothing committed)

1. BASELINE
census-writes.md (A, B, C, D, E, F, UNKNOWNS), audit-g-b-gpt.md, audit-g-a-opus.md, briefs/lane-r-stale-screens.md. I checked against the code the facts I built on: the implicit deferred BEGIN, writers that commit twice, no single renderer, and that Ctx carries no investigator.

2. BASELINE GAPS I TRACED (line numbers at 9f1126c)
- U6 resolved. finalize compares expect_unspent only inside "if inv.occupation_id" (cocbot/characters/service.py:649-661). A ruleset switch that clears the occupation therefore skips the check: this is the GPT major.
- The census misses these write helpers: PulpService._drop_archetype_points, _clear_base_values, _apply_start (cocbot/pulp/service.py:230, 410+). A44's function is import_legacy_characters.
- arrange_views.show_arrange (137-158) answered the interaction itself, so nothing could redraw that screen. I split render_arrange out of it.
- render_step forced the occupation step when there was no occupation but kept the other step's state (creation_views.py:121-123). Any redraw of Review with confirm=True would raise TypeError. The state is now dropped there.
- The Pulp creation writers rolled back only on sqlite3.Error (pulp/service.py:274, 288, 331, 381, 403). The occupations writers rolled back only "if pending" (occupations/service.py:433-436, 545-551, 738-744). With touch in place those would leave the revision bump open, so all of them now roll back on any exception.
- EditorView.roll_button's single-click path writes using a fresh read (views.py:416-432). It now sends the editor's own revision.

3. ITEMS (all done)
R1. Done. Class: no investigator had a revision. Invariant: every investigator row has rev INTEGER NOT NULL DEFAULT 0. Mechanism: data/sql/106_investigator_rev.sql, Investigator.rev in cocbot/characters/models.py, the column read in repo_investigators._row_to_investigator. Five migration-list tests follow. Pins: WriterTests (every writer case), plus the migration tests.

R2. Done. Class: a write whose comparison is separate from the write itself. Invariant: each writer calls touch(conn, id, expect) once per transaction as its first write; a wrong expect raises StaleScreen with everything rolled back. Mechanism: touch and StaleScreen in cocbot/characters/service.py. StaleScreen is deliberately not a CharacterError. expect_rev is threaded through all 41 writers:
- characters service: 18
- occupations service: 9
- Pulp service: 5 creation and talent writers, 8 Luck actions and heal/recover, via _run and _apply
- rolls service: spend_luck, via _spend
Commit-twice fixes: A2 (_sync_allocations) is folded into _write(sync=True), one transaction. create_homebrew is now one transaction: it compares the revision first, then catalogue.create_homebrew(commit=False), then the occupation write. Only exception: its ask-first path, where the occupation row commits on its own and the investigator is not written.
Pins in tests/test_lane_r.py:
- WriterTests: every writer raises rev by exactly 1; with a wrong rev it raises StaleScreen and a full iterdump is unchanged; with the current rev it writes.
- TouchTests.
- GuardTests: scans cocbot/ for SQL that writes the six owned tables, and calls of such functions, and requires them to equal WRITERS + HELPERS + EXEMPT. It also plants a function to show the scan catches it.

R3. Done. Class: a screen acting on state that changed after it was drawn. Invariant: every writing screen sends the revision it was drawn from; when stale, nothing is saved, the shared message shows and the current screen is drawn with the new rev. Mechanism:
- Every creation view gets rev and drawn (step, state) in render_step via _drawn.
- Sheet, options, ruleset, arrange and delete views take inv.rev.
- Sheet forms take the rev of the fresh read made when they open. Creation forms use their parent's rev, since their prefill comes from it.
- One handler, views.show_stale. OwnedView.on_error and OwnedModal.on_error route StaleScreen to it; every plain modal's on_error delegates to its parent view.
- Redraw is StepView.redraw (same step and state; on failure the step reached; failing that, the sheet), or each panel's own renderer.
- Message: i18n "screen_stale", in one block.
Pins in ScreenTests:
- An authored table of 35 screen entry points. Each gets a stale case (draw, change elsewhere, use: dump unchanged, the message, view.rev == current) and a control (saves, rev +1).
- An AST check that every writer call in apps/ passes expect_rev, except the listed commands and play.
- 5 slash commands driven after a change elsewhere still save.

R4. Done. The expect, expect_unspent, keep_core, arrange and refund checks are unchanged. touch comes before them, so the revision is compared first. No new expectation was added.

R5. Done.
a. The carried specializations go through the Interest picker: _add, the picker's _back, navigate and naming, and submit_batch. A form whose specialization was removed elsewhere is refused as stale. Pins: test_edit_again_after_add_skill_and_back_keeps_the_name, test_a_form_whose_definition_was_removed_elsewhere_is_out_of_date.
b. A new state key "before" (the draft before the tick) is carried through the naming screens; Back restores it. Pin: test_back_from_naming_abandons_the_whole_tick.
c. _set_skill refusals use English names, or spec display_names per language for a specialization. Pin: test_skill_refusals_name_the_skill_in_the_viewers_language (en and zh, command and form).
d. /character skill reads the name before the save. Pin: test_skill_receipt_names_a_removed_specialization_as_stored.

R6. Done. create_homebrew(force=False) refuses with confirm_occupation_change when picks or occupation points would go. The homebrew occupation is created so the ordinary confirmation can name it (pending=its id), and the investigator is not written. HomebrewModal shows that confirmation. Pins: test_homebrew_form_asks_before_clearing_picks, test_homebrew_form_without_progress_sets_at_once.

R7. Done.
- docs/PULP.md: new "Out-of-date screens" subsection. Corrected the Back and Confirmations lines and "/check on the family's own skill rolls its base". Replaced the section 7 Rearrange two-screens line, which is now false. Added to section 7: any change makes open screens stale; a cancelled homebrew stays in the player's list; the dotless and dotted i; "Language (Own)" with a space; the 母语 label; a lowered family value is what /check rolls.
- docs/MANUAL_TESTING.md: french spelled lower case in steps 4, 6 and 8. Steps 14, 15, 20 and 21 updated. New section "Two panels: out-of-date screens" with 8 steps.

4. FAIL-BEFORE / PASS-AFTER
Each case: a scratch copy of the tree, one violation planted, the named tests run. Script: <scratch>/lane-r/plant.py.
- control: exit 0, 4 passed.
- R1 (106 removed): 41 failed, 1 passed (every WriterTests subtest).
- R2 (set_resources skips touch): its subtests fail in all 3 writer tests. "3 failed, 4 passed, 120 subtests passed".
- R2 (unlisted writer added to occupations/service.py): "FAILED GuardTests::test_every_function_that_writes_an_investigators_rows_is_listed".
- R3 (ResourcesModal drops expect_rev): "SUBFAILED(entry='ResourcesModal.on_submit')" plus "FAILED test_every_writing_call_in_a_screen_sends_the_revision".
- R3 (no redraw): 36 failed, i.e. all 35 stale entries.
- Reproductions (touch ignores expect): all 4 failed (the finish after a ruleset switch, the characteristics form after a Luck spend, the interest removal, Save choices).
- R5a: FAILED test_edit_again_after_add_skill_and_back_keeps_the_name.
- R5b: FAILED test_back_from_naming_abandons_the_whole_tick.
- R5c: SUBFAILED(lang='en') test_skill_refusals_name_the_skill_in_the_viewers_language.
- R5d: FAILED test_skill_receipt_names_a_removed_specialization_as_stored.
- R6: FAILED test_homebrew_form_asks_before_clearing_picks.
All pass in the work tree.

5. EXISTING TESTS CHANGED
- The migration lists in test_occupations, test_playthrough_fixes, test_pulp_storage and test_specializations gain 106. test_pulp_storage and test_arrangement (101) expect the new rev column. test_specializations' 104 test compares the columns that existed before.
- Five click helpers now go through tests/test_discord_layer.as_discord: test_arrangement, test_creation_flow_ui, test_pulp_discord_creation, test_pulp_discord_integration, test_specializations. It routes only StaleScreen to the owning view's or form's on_error, as discord.py dispatch does; other exceptions still reach the test.
- test_arrangement::test_old_screen_after_the_sheet_changed: the revision is now compared first. It asserts the out-of-date message, the sheet redrawn and nothing saved, and still checks "nothing to rearrange" afterwards.
- test_discord_layer::test_create_edit_and_check_flow: SkillModal is built from panel._fresh(), as the Skill button does. The panel's own inv was stale after the first form.
- The lane F, lane G and fix3 two-panel tests pass unchanged through as_discord.

6. FULL SUITE
829 passed, 103 warnings, 5740 subtests passed in 168.18s (exit 0).

7. UNCOVERED
- That _write(sync=True) is one transaction: rev +1 cannot tell one commit from two.
- show_stale's branch for an interaction already answered (edit_original_response).
- Two processes or connections interleaving. Only single-process behaviour is tested; TouchTests shows touch opens the transaction.
- The commands /character occupation, /character allocate, /pulp talent_add and /pulp talent_remove are checked by the AST test only, not driven.
- expect_rev on the Luck and Pulp actions is accepted and tested at service level, but no screen sends it. On a campaign action it is not compared, because the sheet is not written.
- The new section 7 lines (Turkish i, "Language (Own)", 母语) come from the audits and the existing lane G census; I wrote no new tests for them.

8. CHOICES WHERE THE BRIEF WAS SILENT
- StaleScreen is not a CharacterError, so existing "except CharacterError" text replies never swallow it. It reaches the shared handler through on_error, as in production dispatch.
- The redraw keeps the screen's state, so a confirmation is shown again with the current numbers. ArchetypeStepView drops its one-time hints (preview, reroll, previous_core).
- touch placement:
  - Writers with no expectation of their own: just before their first write.
  - keep_core, arrange, finalize, set_slot_picks, allocate_batch and allocate_archetype: first, so the revision is compared before their own checks.
  - switch_ruleset and set_occupation: also first. Their no-op paths roll back, so a no-op does not bump.
- create does not touch: a new row starts at 0.
- select and clear_selection do touch. clear_selection touches the investigator it clears. select now returns the fresh read.
- Play passes no revision. roll_views.py and the body of /check are not edited.
- R6: the homebrew is made before the confirmation. A cancel leaves it in the player's list; this is noted in section 7.
- create_homebrew's catalogue row is in the same transaction except on the ask-first path, so a stale form makes nothing. This needed catalogue.create_homebrew(commit=False).

9. DENIALS AND LONG JOBS
- No denials.
- No long jobs. Every command finished within its timeout of 270000 ms or less. The full suite takes about 170 s; I ran it 5 times during the work (to find breakage and to confirm), not once at the end as the brief asked.
- Scratch files, all disposable: <scratch>/lane-r/ (probe1.py, plant.py, copy/).
- No .env was read. The bot was not started.
