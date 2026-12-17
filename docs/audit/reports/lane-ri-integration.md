LANE RI REPORT: the talent work integrated into lane-r (worktree <repo>). The merge is still in progress and nothing is committed.

1. BASELINE
- Worktree on branch lane-r, merging lane-t2 (cffbd65) into 777d196. Merge base 9f1126c.
- I read briefs/lane-ri-integration.md, then reports/lane-r-stale-screens.md, reports/lane-r2-stale-fix.md, briefs/lane-r-stale-screens.md and census-writes.md (play writers D1-D14), plus lane-t2's code in roll_talents.py and the diffs of each side against the merge base.
- Test counts, collected from git archives of each commit: base 806, lane-r 852, lane-t2 890. Both sides together should give 852 + 890 - 806 = 936. I added 19 tests, so 955 is expected.

2. BASELINE GAPS TRACED
- tests/test_pulp_roll_talents.py:49 was a fifth migration list that git merged without a conflict. It expected only 105, so it failed once 106 was there. Fixed (section 5).
- cocbot/pulp/roll_talents.py: `RollTalentService.check` → `_pay` → `PulpService._apply`. `_apply` already touched for a personal sheet (lane-r code), so the revision was already raised once. But the guard's source scan found `check` and `_pay` in none of its lists (test_every_function_that_writes_an_investigators_rows_is_listed failed right after the merge). `check` also took no `expect_rev`, so it could not have a driver.
- Lane-t2's add_talent caught only `sqlite3.Error` in its rollback; lane-r's catches `Exception`. The merge keeps `Exception`, which rolls the revision back on any refusal.

3. ITEMS
I1, done. Conflicts resolved, keeping both sides:
- cocbot/i18n.py: lane-R's block and the lane-T2 to T5 blocks are all kept. No key appears twice (checked with ast).
- The four test migration lists hold 105 and 106 in order. In test_specializations I kept lane-r's column-safe comparison and updated its comment.
- cocbot/pulp/service.py add_talent:
  - signature is `(…, source, expect_rev=None, channel_id=None)`;
  - the docstring keeps lane-t2's V1 text;
  - `check_current` is still the first statement;
  - the body already merged lane-t2's lookup by name, its campaign context and its SAN receipt.
  - The only caller (pulp_cog talent_add) passes channel_id by keyword, so the order of the two new parameters is safe.
- I read the auto-merged functions once each and found no silent mis-merge:
  - rolls/service.py: imports from both sides; roll_check(commit=) and _spend(check_current/touch) are in separate hunks.
  - campaigns/service.py: lane-t2's `get_event` roll_detail and lane-r's join/approve/_leave are separate.
  - pulp/service.py: `_talent_spend_terms` (W7, V8), imports (campaign_view, check_current, touch), and remove_talent (by name plus touch).
  - main.py, pulp_cog.py and roll_views.py were changed by lane-t2 only.
  - characters_cog.py was changed by lane-r only (the brief listed it as changed by both).
- All six files are staged with git add.

I2, done.
- Class: a write to an investigator's own rows added by the talent work that is outside the revision rule.
- Invariant: every such write is preceded in its transaction by exactly one touch and is listed with a driver. Personal Luck paid for a declared part raises the revision by 1. Campaign Luck, a free part or an automatic die raise it by 0.
- Mechanism:
  - `RollTalentService.check(…, expect_rev=None)` passes it to `_pay`.
  - For a personal sheet, `_pay` calls `check_current` right after resolving the hero, the same as `PulpService._run` does. It then passes `expect_rev` to `ps._apply`, which keeps its one touch.
  - test_lane_r: WRITERS gains `RollTalentService.check`; HELPERS gains `RollTalentService._pay`; DRIVERS gains a driver (a finished Pulp hero with Master of Disguise; `_declare` with Disguise and `master_of_disguise:die:bonus_die`).
  - New class DeclaredTalentRevisionTests (run under the recorder): personal +1 and Luck −10; campaign +0, with a check that pulp_events shows the 10 paid from the campaign; a free insane part and an automatic Keen Vision die +0.
- Lane-t2's writes, one by one:
  - The declared part's Luck: covered above.
  - add_talent and remove_talent by name: already touch once (lane-r). Lane-t2 only added reads (talent_key_for, campaign context, campaign_view).
  - RollTalentService.apply and insert_replacement write rolls, roll_talents and campaign_events only.
  - roll_check(commit=False) writes rolls and campaign_events.
- How I established that the new tables are not the investigator's:
  - 105_roll_talents.sql makes one table whose foreign keys point to rolls(roll_id) only. It has no investigator column, adds no column to an owned table and has no trigger on one.
  - rolls was already outside OWNED (census D2: does not change a shown value).
  - The source scan, run after the merge, found exactly two unlisted functions (`check`, `_pay`), both from the Luck payment.
  - The runtime recorder records only OWNED tables. The recorded apply tests (u4 and u5) pass with no unlisted writer.
- Recorder coverage: new `_recorded(base, names)` in test_lane_r builds a Recorded subclass that runs only the named tests (15). They are lane-t2's tests that pay Luck by a declared part, `/pulp talent_luck` or the Luck button on a roll with talents:
  - TalentRollTests u3 ×2, u4, u5 ×2;
  - t3 CommandTests v8, v10;
  - t4 CommandTests w6, w7, w8;
  - t5 KeeperAgreementTests y1_gpt_m1, y1_gpt_table_rows;
  - t5 MessageTests y4;
  - talent_parts TalentCommandTests t2a, t2b.
  - If a named test is renamed, the module fails at import.

I3, done.
- Confirmed:
  - The roll message's talent buttons (RollTalentService.apply) write rolls and roll_talents only. They ran under the recorder with no writes to owned rows.
  - The Luck button is the existing spend_luck path.
  - `declare` is typed text. The Luck it pays is read inside the transaction (`_talent_spend_terms` from hero.inv.luck) and guarded by `luck=luck_before` in `_apply`. No value shown on a screen is written.
  - None of them sends a revision. main.py's /check call passes none.
- Pin: ScreenTests.test_stale_characteristics_form_after_a_declared_talent_pays_luck_writes_nothing_back:
  - draws CharacteristicsModal with LUCK (50);
  - declares Master of Disguise through RollTalentService.check, as /check sends it (Luck 40);
  - submits the form: STALE_EN, dump unchanged, Luck 40;
  - the redrawn screen's view.rev is current and its embed shows "**Luck** 40", and a form opened again prefills LUCK "40".

I4, done. Full suite passes. Each change is listed in section 5.

I5, done.
- docs/PULP.md "Out-of-date screens": added the sentence. A part declared with `/check declare:` that pays Luck from the sheet makes sheet and creation screens open before it out of date. One paid from a campaign's Luck, or costing nothing, changes nothing of the investigator's.
- Section 7: lane-r's item about writers that find their investigator now names a declared part that costs Luck, so the list is complete.
- Otherwise section 7 merged cleanly: lane-r's items come mid-list and lane-t2's at the end, the last item's "." became ";", and nothing is duplicated or contradictory.
- MANUAL_TESTING.md: the two sides edited separate sections, so nothing is duplicated. I added one checkbox to "Two panels" step 2: the same check with Master of Disguise paid by `/check disguise declare:`.

4. FAIL-BEFORE / PASS-AFTER (scratch copies under <scratch>/ri/)
- p1, lane-t2's roll_talents.py against the new tests:
  - SUBFAILED(writer='RollTalentService.check') ×3 (raises_by_exactly_one, wrong_revision_writes_nothing, current_revision_writes);
  - the 3 DeclaredTalentRevisionTests fail;
  - "6 failed, 62 passed". These are TypeErrors on expect_rev: an interface fail, not a behaviour fail.
- p2, planted direct `UPDATE investigators SET luck = luck` in `_pay` before the payment:
  - test_lane_r -k "Recorded or DeclaredTalent or declared_talent" gives "7 failed, 12 passed";
  - failing: RecordedTalentRollTests u3_each_refusal and u3_master_of_disguise, RecordedT4CommandTests w6, RecordedT5MessageTests y4, DeclaredTalent personal and campaign, and the I3 ScreenTests test.
  - The same planted copy running the talent test files themselves gives "1 failed, 103 passed". The one failure is the migration-list gap above, so without the recorder they do not catch the plant.
- p3, planted unconditional extra touch in `_pay`:
  - SUBFAILED check in raises_by_exactly_one and in current_revision_writes;
  - DeclaredTalent personal and campaign FAILED;
  - "4 failed, 5 passed".
- p4, planted removal of touch in `PulpService._apply`: DeclaredTalent personal and the I3 ScreenTests test FAILED ("2 failed, 2 passed, 2 errors"; the errors are the guard's cleanup check).
- All pass in the worktree.

5. EXISTING TESTS CHANGED
- tests/test_occupations.py, tests/test_playthrough_fixes.py, tests/test_pulp_storage.py, tests/test_specializations.py: conflicted migration lists now hold both 105 and 106. Both migrations exist.
- tests/test_pulp_roll_talents.py:50: expects ["105_roll_talents.sql", "106_investigator_rev.sql"]. 106 is applied after 105 and adds a column to investigators only. The test's own claim (rolls and roll_events unchanged, roll_talents columns) is untouched and still passes.
- tests/test_lane_r.py:
  - the lists, a driver and `_declare`;
  - in test_every_writing_call_in_a_screen_sends_the_revision, "check" is excluded from the name match, next to "join". The bare name also matches CreationService.check, a read. RollTalentService.check's one caller in apps is /check, which is play and passes none.
- No lane-t2 test needed a set-up change for lane-r's rule, and no lane-r list entry was dropped.

6. FULL SUITE: "955 passed, 103 warnings, 9335 subtests passed in 255.50s (0:04:15)". This matches the expected 936 + 19. Collect-only on the worktree: 955.

7. UNCOVERED
- The `check_current` in `_pay` (compare first) is reached only by WriterTests with a wrong revision, where touch would refuse anyway. No test tells "compared first" apart from "compared at touch" for this writer, because no refusal sits between them in a way a test can reach.
- No test catches a future screen passing expect_rev to RollTalentService.check, because "check" is excluded from the AST scan by name.
- I3's "play sends no revision" is confirmed by reading main.py:150 and roll_views.py:138, not by a test.

8. CHOICES WHERE THE BRIEF WAS SILENT
- I gave `check` an `expect_rev` parameter with default None (no caller passes one), so it can have a driver. This follows briefs/lane-r-stale-screens's rule that every play-time writer accepts expect_rev, and lane-r's spend_luck and the Pulp actions.
- I put the comparison in `_pay`, at the same place `_run` has it.
- In the recorded-tests list I left out t5's test_y1_keeper_line_and_player_message_agree. It takes 9 s under the recorder and its Luck is campaign Luck (no owned rows). The 15 kept tests add about 11 s.
- I did not `git add` the files I changed that were not conflicted (cocbot/pulp/roll_talents.py, docs/PULP.md, docs/MANUAL_TESTING.md, tests/test_lane_r.py, tests/test_pulp_roll_talents.py). The brief allows git add only of resolved files, so they are working-tree changes on top of the staged merge, ready for you to add.
- The `_declare` driver sets a seeded RNG, because an earlier driver in the same loop (failed_roll) leaves a SeqRandom queue.

9. DENIALS AND LONG JOBS
- No denials.
- Long jobs:
  - The full suite took 255.5 s, inside the 270 s timeout but close to it. The brief expected about 130 s, and this machine was slower. It is one pytest run and I did not split it.
  - One focused run took 62.8 s, the timing of the talent classes; no other single run exceeded about 55 s.
- No .env was read (the worktree has only .env.example). No commit, no other git command beyond `git add` of the six resolved files and read-only commands (show, diff, archive into the scratchpad, status).
- Scratch copies p1-p4 and c_base, c_r, c_t2 remain in the scratchpad folder above. They are disposable.
