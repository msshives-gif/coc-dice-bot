AUDIT HA2-B

THE GATE: FAILED — Review A Note 6 still reproduces through its original service call. The Discord journey is fixed. No new BLOCKER or MAJOR, and no regression found in the tested creation paths.

FIRST-ROUND FINDINGS

| Finding | Verdict | Replay and result |
|---|---|---|
| A Major 1 — missing test coverage | CLOSED | Eight applicable mistakes now fail tests. M1's unreachable exception was deliberately removed. Full mutation results below. |
| A Minor 2 — finished hero's talent number | CLOSED | Finished an occupation-based hero with three talents, changed the campaign to one. Stored number 3, talents_in_force 3, random command 3 results. Revision stayed 7. |
| A Minor 3 — editor layout | CLOSED | Original layout restored without eligible campaigns. With an eligible campaign, Campaign precedes Archive and Finish remains last, as accepted in Z5. |
| A Minor 4 / B Minor 6 — finished ruleset warning | CLOSED | Finished a 7e investigator made for Pulp-only Beta. Keeper notes retain the mismatch and name no unavailable control. Joining Beta is still refused. |
| A Note 5 — Mythos in join note | CLOSED | Replayed Mythos 85, Spot Hidden 90, Credit Rating 95 and Language (Own) 85. Request followed by invite-approval. Both note and history contain only “Spot Hidden 90”. |
| A Note 6 — nonexistent campaign reported as duplicate investigator | NOT CLOSED | create(ALICE, "Ghost", creation_campaign_id=9999) still raises Conflict “You already have an investigator named 'Ghost'.” The database contains zero investigators named Ghost. |
| A Note 7 — rollback compatibility | CLOSED | Reconstructed the earlier rules reader from the supplied diff. It rejects non-default caps with rules_unknown. PULP.md section 7 now documents the limitation. Historical roll snapshots retain it too. |
| A Note 8 — unreachable conversion exception | CLOSED | Removed branch and parameter confirmed. Compared reachable conversions against reconstructed pre-Ha2 code on both rulesets. Identical results. |
| A Note 9 / B Minor 3 — typed names and long campaign lists | CLOSED | Ordinary case-insensitive names work. Night27 and Night30 each appear preselected in a 25-option select with “6 more campaigns” disclosed. Numeric-name exceptions below. |
| B Major 1 — removing talents | CLOSED | Physical, Mental and Combat selections cleared successively from three to one and three to zero. Each save raised revision by one. Warning disappeared at the requested count. |
| B Major 2 — truncated history | CLOSED | All 14 original skills at 85, through direct join, approval and invite-approval. Each reason was 175 characters and ended “Drive Auto 85 and 6 more”. |
| B Major 3 — unusable approval screen | CLOSED | Sixty 24-character Language labels, 80-character campaign names, bilingual. Request embed description 858 characters. Approval succeeded. All three history reasons 188 characters, ending “and 57 more”. |
| B Major 4 — live cap change during Finish | CLOSED | Original 20-skill Government Officials sequence, including Dodge and DEX 60. Pressed Finish, lowered cap to 30, confirmed. Bilingual refusal 311 characters for Alpha, 461 for an 80-character name. Review showed eight names and 12 more, Finish disabled, draft preserved. |
| B Minor 1 — talent instructions | CLOSED | Authored Discord tests passed for 0, 1 and 3 in both languages. Additional Chinese creation probes showed the correct two and four. |
| B Minor 2 — Choices footer | CLOSED | Both rulesets retained the campaign footer. Reopening after lowering to 75 showed 75. |
| B Minor 4 — Back after ruleset switch | CLOSED | The stale-selection and redrawn Back callback test passed, returning EditorView. |
| B Minor 5 — Chinese allocation errors | CLOSED | Actual callback returned both Library Use errors in Chinese. The authored test also passed for the two-error case without a campaign. |
| B Minor 7 — manual selects wrong investigator | CLOSED | With Bea active, unnamed view showed Beta and explicit view of Cal showed Alpha. The revised manual names Cal. |
| B Note 1 — unnecessary Campaign button | CLOSED | Neither editor nor Pulp options displayed it with no eligible or current campaign. |
| B Note 2 — deleted campaign during creation | CLOSED | Real deletion with foreign keys enabled between opening and submitting the form created Ada as a draft with no campaign and an explanatory message. Archived campaign behaved likewise. |

The distinction between A Note 6 and B Note 2 is material to the requested gate. Z6's form behavior is working. The original service-level finding remains reproducible. I have applied the requirement to replay each finding's own sequence.

REVIEW A'S NINE MUTATIONS

Ran each separately in work-b/mut against tests/test_lane_ha.py. Baseline 77 passed, 37 subtests. M11 also ran the migration and Pulp storage tests.

| Mutation | Result | Failing test |
|---|---|---|
| M1 — remove conversion lowering comparison | SURVIVED, 77 passed | None. Reinstated the old parameter and callers without the comparison. This is behaviorally equivalent to Ha2's intentional removal. |
| M2 — suppress join reason when actor differs from player | 3 failures | test_z2_a_long_join_note_fits_every_place_it_goes and both approve/invite subtests of test_z7_the_join_note_is_kept_on_the_approve_and_invite_paths |
| M3 — random talents uses draft's stored number | 1 failure | test_z3_random_talents_take_the_number_in_force |
| M4 — omit talent number at occupation Finish | 1 failure | test_z7_finish_with_an_occupation_stores_the_campaigns_number |
| M5 — discard ruleset warning at Finish | 1 failure | test_z3_the_stored_ruleset_note_names_no_draft_control |
| M7 — suppress unlisted campaign line | 2 failures | test_z7_the_unlisted_line, server and DM subtests |
| M8 — ignore archetype points in Review's points predicate | 1 failure | test_z7_review_counts_archetype_points_as_points |
| M9 — omit comparison with skill base in join note | 1 failure | test_z7_the_join_note_skips_a_skill_over_the_cap_only_through_its_base |
| M11 — remove ON DELETE SET NULL | 1 failure | test_z7_a_deleted_campaign_row_leaves_no_campaign, FOREIGN KEY constraint failed |

The mutation copy's Python and SQL files were compared with src after restoration. Both difference lists were empty.

NEW FINDINGS

MINOR 1 — Some exact campaign names silently select another campaign.

cocbot/campaigns/creation.py:139–148
docs/PULP.md:183–184
docs/CAMPAIGNS.md:88

Ran screens.py, names().

Created Alpha as campaign 1, a campaign named “1” as campaign 4, one named “#1” as campaign 5 and one named “None” as campaign 9.

Typed the following into the actual create callback and submitted each form.

| Typed | Campaign saved |
|---|---|
| aLPHa | Alpha, ID 1 |
| Twin or twin, with both present | Refused as ambiguous |
| 1 | Alpha, ID 1 |
| #1 | Alpha, ID 1 |
| ##1 | Alpha, ID 1 |
| 404, with a campaign of that name and no such ID | Campaign named 404 |
| #404 | Campaign named #404 |
| #Alpha | Campaign named #Alpha |
| none | No campaign |

The numeric ID and reserved no-campaign value take precedence over an exact unique name. A player can create a draft under a different campaign's rules. The creation reply identifies the actual choice and the draft remains editable.

A campaign named “²” also produced an uncaught ValueError when typed. The digit test accepts that character, but integer conversion rejects it. No form opened in the probe.

These are new edge findings under the stated closing bar.

MINOR 2 — The archetype form still cuts a bilingual list of cap refusals.

cocbot/occupations/rules.py:626–627
cocbot/ui/creation_text.py:205–210, 273–274
apps/discord_bot/pulp_creation_views.py:575–605

Ran compare.py against both src and the reconstructed pre-Ha2 production code.

1. Create a Pulp Adventurer for an 80-character campaign name, cap 30.
2. Give ten different Language specializations with 24-character labels one archetype point each.
3. Open a page containing five of these skills in bilingual mode.
4. Set all five to 30 archetype points, making each total 31.

Both versions produced the same result.

“5 names 2000 5 4”

There were five English cap messages, four complete Chinese cap messages and a fifth Chinese message ending midway through the campaign name with an ellipsis. No points were saved.

Review and join use the shared bounded-list functions. Entry refusals still build individual messages and concatenate them. The ordinary five-skill bilingual occupation form fit at 1,771 characters in my probe.

This predates Ha2. It does not prevent the player from correcting the entries.

MINOR 3 — A duplicate-filled Review list passes the new tests.

tests/test_lane_ha.py:34–55, 963–966
cocbot/occupations/rules.py:339–341

Planted a change that supplies the first over-cap skill repeatedly, retaining the original number of entries.

All 77 lane Ha tests and 37 subtests passed.

The 20-skill case would display the first skill eight times and report 12 more. Seven distinct skills that should have been named disappear.

The helper listed() reads the actual message structure. Its extraction is legitimate. The weakness is the subsequent comparison. Eight entries, a remainder of 12, values of 31 and membership in the allowed set all remain true with eight copies of one skill.

The real implementation produced eight different skills in my replay. This is a coverage defect.

NOTE 1 — The hard-length helper can return more than its supplied room.

cocbot/occupations/rules.py:66–73
cocbot/i18n.py:1561
tests/test_lane_ha.py:1237–1242

Ran services.py, lists(), with 0, 1, 8 and 9 entries, Chinese names and bilingual rendering.

With room 20 and one long name, the fallback was “1 skills / 1 项技能”, length 16. With room 3 it returned that same 16-character string. Zero-entry and nine-entry fallbacks also exceeded room 3.

The existing hard-length test explicitly expects “Over: 60 skills” in room 10, a 15-character result.

The actual 200-character history destination had sufficient room for the count in every replay. No production overflow was observed there.

NOTE 2 — Some test expectations share their implementation with the output.

tests/test_lane_ha.py:308, 725–727, 741–742, 1296–1298

By reading the complete test file and running its tests.

- The archived-campaign result is compared with another call to creation_rules on a different investigator. A shared wrong result can satisfy that equality. The neighboring allocation and missing-campaign probes provide independent coverage.
- The common footer is expected using render("footer_saves", "en"), the same catalogue entry used to produce it. The field lookup similarly uses render("alloc_how_field", "en"). A wrong shared label or footer can pass.
- The approval-history expectation reads the investigator name back through self.get(i). The remaining wording, cap and skill are handwritten.

The new eight- and nine-entry list strings are independently authored. The 60-entry history check uses an authored total and checks whole names. It does not establish exactly which names were preserved.

NOTE 3 — Creation checks can still report a cap error on a finished investigator when called directly.

cocbot/occupations/service.py:282–286, 616–644
cocbot/campaigns/creation.py:90–98

Ran more.py, docs().

Finished an investigator with Listen 90 under cap 120, lowered the campaign to 80, then called check_for on the ready investigator.

“Over 80, the cap on starting skills of campaign **Alpha**: Listen 90. Lower their points.”

The actual finished sheet showed only the campaign name. Opening Review raised InvalidState because the investigator was no longer a draft. No player-facing creation restriction or change to the finished skill was observed.

CAP AND LIVE-READ RESULTS

Ran services.py, screens.py, more.py and compare.py.

| Check | 7e | Pulp |
|---|---|---|
| Listen base 20 plus 60 | 80 saved | 80 saved |
| Plus 61 at cap 80 | ha_over_cap | ha_over_cap |
| Save 81 uncapped, then lower cap | Review names Listen 81 | Review names Listen 81 |
| Language (Own), EDU 85, zero points | Accepted | Accepted |
| Same with one interest point | Refused | Refused |
| Credit Rating 90 | Saved | Saved |
| French specialization at 80 / 81 | Saved / refused | Saved / refused |
| Chinese-named Language specialization at 80 / 81 | Saved / refused | Saved / refused |
| Cap zero or no campaign | 99 accepted, 100 refused | 200 accepted, 201 refused |

Pulp Climb with base 20 and 40 occupation points accepted 20 archetype points and refused 21. Archetype-only points also generated the correct Review error after a live reduction.

DEX 70 to 80 with 45 interest points changed Dodge to 85 and generated a Review error under each ruleset.

I drove 20 independent command or form combinations, covering occupation batch, interest batch, single-skill edit, Other skill, slash allocation and Pulp archetype points, including SET and ADD wherever offered.

All 20 matched the independently written sequence. Each tuple below is requested total, stored total, revision movement.

“(80,80,+1), (81,80,0), (90,90,+1), (91,90,0), (85,85,+1), (91,85,0), (80,80,+1)”

The 90 was saved with the cap off. The first 91 form was opened before the Keeper restored cap 80. It read the new cap on submission. All 20 Reviews still blocked at 85 and cleared at 80.

The Keeper's changes left the investigator revision unchanged. Examples were 7 → 7 for 7e, 8 → 8 for Pulp and 5 → 5 for the live talent-number change.

Conversion was compared with a scratch reconstruction made by reversing the supplied Ha2 production Python diff.

For both rulesets and both versions:

- Manual 85 followed by choosing an occupation. Slash allocation and batch refused with reconcile_first. Another manual edit refused with set_skill_during_creation.
- Convert under cap 80 returned convert_failed containing ha_over_cap. The manual value remained 85 and the points map remained empty.
- Convert with cap zero saved 65 occupation points.
- Manual 80 converted to 60 occupation points.
- Manual 20, equal to base, was removed when the batch successfully saved 60 points. A later conversion returned no_manual_value.

The compared service outputs were identical apart from the intended Review wording change.

TALENT REMOVAL AND FINISH

Ran services.py, talents(), plus the Discord removal, same-table and required-talent probes.

- At a live limit of one, saving the same three talents succeeded and raised revision 5 → 6.
- A stale removal returned StaleScreen. Another player's removal returned NotFound. Neither changed the revision or talents.
- Replacing a held talent with a different one while still above the limit returned talent_too_many. Duplicate entries returned talent_duplicate.
- A pure removal from three to two succeeded, raising revision 6 → 7. Adding to those two failed.
- Two talents can remain at Finish when the number is one. Review reports warn_talents_over, and Finish stores the number one while retaining the two talent rows. This is the existing warning-only rule.
- An ordinary swap entirely within the allowed count succeeded.
- A Cold Blooded hero missing Hardened at number one received talent_required_missing and could not complete occupation-based Finish. At number zero the requirement was waived and Finish succeeded.
- The explicitly unchecked, no-occupation Finish still bypasses required-talent validation. That path identifies itself as unchecked.
- A finished hero refused removal with not_draft.
- The explicit service override allowed=2 accepted two under campaign number one. The production Talents callback supplies no such override.
- Three talents in the same Combat list could be removed at number zero. Its maximum selections followed 3 → 2 → 1.
- The random-talents command returned three results before and after Finish in the three-to-one campaign sequence. At zero it explained that nothing was rolled.

BOUNDED LISTS AND JOIN

The ordinary list cases produced zero names with a count for zero, one name for one, all eight names for eight, and eight plus “and 1 more” / “另有 1 项” for nine.

The bilingual 60-specialization probes produced:

| Destination | Characters |
|---|---:|
| Direct join reply | 1,053 |
| Request reply | 1,002 |
| Keeper request description | 858 |
| Approval reply | 799 |
| Invite-approval reply | 1,032 |
| Stored join reason, each route | 188 |

Each visible note counted 52 omitted names in both languages. Each reason contained three complete names followed by “and 57 more”. The request embed and view passed the supplied limits checks.

Review, Finish and join use the common list mechanism. The remaining separate cap-message construction at entry is covered by Minor 2.

CAMPAIGN CONTROL AND REVISION

Ran screens.py, close() and locks(), plus receipt.py.

The original 7e Alpha deletion journey produced:

“Campaign **Alpha** is no longer open, so this investigator is made for no campaign.”

Stored result was ('Ada', None, 'draft', 1). Foreign keys were on.

The first created Pulp draft had revision one because it was also automatically selected. Subsequent drafts from closed campaigns had revision zero. In each case the returned view carried the database revision. An edit with that revision succeeded and replaying it stale failed.

campaign_control_shown was measured with SQLite statement tracing and a second connection using zero busy timeout.

| State | Shown | Statements | in_transaction after |
|---|---|---|---|
| Current active campaign | Yes | Two SELECTs | False |
| Campaign row deleted, stale investigator object retained | No | Two SELECTs | False |
| Invited campaign in DM | Yes | Four SELECTs | False |

Both the editor and Pulp options agreed. The second connection obtained BEGIN EXCLUSIVE and committed a write in all three cases. No retained database lock was observed.

STORAGE

Ran services.py, migrate_old() and snapshots().

- Built a disk database from all 22 migration files through 106, with an investigator, campaign and old rules row.
- First upgrade returned ['107_creation_campaign.sql'].
- Second upgrade returned [].
- Reopening the database and migrating returned [].
- foreign_keys was 1. foreign_key_check returned [].
- The foreign key recorded SET NULL.
- Existing Ada retained revision zero and initially had no creation campaign.
- Assigned the campaign and deleted it with foreign keys enabled. Ada remained, creation_campaign_id became NULL, revision remained zero and foreign_key_check was empty.
- The old rules row read cap 80.
- CampaignRules().to_json() matched the exact UPSTREAM_RAW string at tests/test_pulp_fixes.py:543.
- The validation tests passed for accepted 0, 30, 80 and 200, and refused 29, 201, True, "80", 1 and -1.

Actual campaign rolls and rules versions were stored at caps 80, 0, 50 and 80 again.

| Cap | Stored skill_cap | Current reader | Earlier reader reconstructed from diff |
|---|---|---:|---|
| 80 | Absent | 80 | Accepted |
| 0 | 0 | 0 | rules_unknown |
| 50 | 50 | 50 | rules_unknown |
| 80 restored | Absent | 80 | Accepted |

Roll targets stayed 25 throughout. Resetting the current cap does not rewrite earlier campaign versions or saved rolls.

OUT-OF-DATE SCREENS

tests/test_lane_r.py ran whole.

“81 passed, 1 warning, 495 subtests passed in 21.70s”

I intersected the changed function ranges in both supplied diffs with the writer scan and inspected their Discord callers.

| Touched investigator-writing function | Lane R classification |
|---|---|
| CampaignService.set_creation_campaign | WRITERS, DRIVERS and CampaignChoiceView SCREENS entry |
| InvestigatorService.create | EXEMPT, new row |
| InvestigatorService._finalize | HELPERS under finalize |
| CreationService.reconcile | WRITERS and DRIVERS |
| PulpService.set_creation_talents | WRITERS and DRIVERS |

The census returned 47 writers, 47 drivers, 31 helpers, four exemptions and 38 screen entries. Writer/driver difference and unlisted writer sets were empty.

CampaignChoiceView.choose passes expect_rev. BioModal's edit passes its revision. Its automatic first selection and the freshly typed allocation command match the authored exceptions. CampaignService._activate writes campaign-owned rows under the existing join and approval writers.

EIGHT ADDITIONAL PLANTED MISTAKES

Each was run independently against the entire lane Ha test file.

| Mutation | Result |
|---|---|
| B1 — require a strict subset for removal, refusing an unchanged over-limit set | CAUGHT, 1 failure, test_z1_a_pure_removal_is_accepted_whatever_the_number |
| B2 — ignore held selections when computing a talent list's maximum | SURVIVED, 77 passed |
| B3 — repeat the first over-cap skill throughout Review | SURVIVED, 77 passed |
| B4 — omit the list from the English Review message | CAUGHT, 1 failure, test_z2_review_and_the_finish_refusal_are_bounded |
| B5 — archetype preview always recommends two talents | CAUGHT, 3 subtest failures, test_z4_the_created_message_and_the_preview_say_this_drafts_number |
| B6 — creation form checks deletion but ignores archival | CAUGHT, 1 subtest failure, test_z6_a_campaign_closed_before_the_form_comes_back |
| B7 — typed campaign names require matching case | CAUGHT, 1 failure, test_z5_a_campaign_typed_by_name |
| B8 — hide Campaign in a DM for an unassigned draft despite an invitation | SURVIVED, 77 passed |

B2 concerns apps/discord_bot/pulp_creation_views.py:403–408. At a lowered number of zero, a Combat list holding three talents would allow only one selection, preventing the ordinary three-to-two edit.

B8 concerns apps/discord_bot/campaign_choice_views.py:57–62. An invited player editing an unassigned draft in a DM would lose the Campaign control.

Both real behaviors passed my direct probes. These are test gaps. Together with B3 they leave three of eight additional mistakes undetected.

DOCUMENTATION CHECK

The cap calculation, exemptions, live reads, removal rule, stored talent number, join-note bounds and rollback warning matched the tested behavior.

The following statements are wider than the implementation.

- docs/PULP.md:183–184 and docs/CAMPAIGNS.md:88. Exact typed names have the reserved-name and numeric-ID exceptions in Minor 1.
- docs/PULP.md:192 and 613–615. The list does not always contain the draft's current campaign. On opening Night30 in an ineligible DM, the only option was No campaign, with nothing selected. The current campaign and the reason for its absence were correctly explained.
- docs/PULP.md:228. With a 7e campaign cap of 120 the footer showed 120 and allocation help still said “Max 99 per skill”. Section 7 correctly describes the effective maximum.
- docs/PULP.md:603–604. Chinese-mode 7e creation still begins with an English creation paragraph. The new ruleset and campaign lines were Chinese.
- docs/PULP.md:679–681. An unchanged points form returned “No changes” with revision 2 → 2. Selecting the existing campaign likewise left revisions 1 → 1 and 0 → 0. The general statement that unchanged saves move the revision has exceptions.
- docs/PULP.md:620–623. The rollback warning correctly covers prior rules versions. Old roll snapshots also retain the incompatible field after the current cap is reset.
- docs/CAMPAIGNS.md:9–10, 59 and 74. The historical description of default-only checks, role checks on every campaign read, server sharing granting nothing and the absence of a Luck spending toggle is stale. A nonmember could read the creation campaign choice. The Keeper command enabled Luck spending and changed the critical range. A controlled roll of 05 then yielded CRITICAL under that profile for both the participant and Keeper.
- docs/CAMPAIGNS.md:94. The stored join reason stays English in bilingual mode, as documented more precisely in PULP.md.

SUITE AND RECEIPTS

Frozen src, specified interpreter, pytest cache disabled, bytecode disabled, dotenv loading disabled, isolated temporary storage under work-b.

“1054 passed, 103 warnings, 9530 subtests passed in 97.50s (0:01:37)”

Exit 0. The warnings were deprecation warnings.

Scripts and receipts remain under work-b, including suite.log, lane_r.log, services.log, screens.log, more.log, census.log, receipt.log and the individual mutation logs. The pre-Ha2 comparison used a scratch copy reconstructed from the supplied diff. No background job remains running.

NOT COVERED

- Live Discord transport and real Discord servers, as instructed. Commands and screens used fake interactions.
- The complete earlier bot running against a downgraded database. The compatibility replay used the earlier rules reader reconstructed from the supplied whole-lane diff.
- Exhaustive simultaneous database races. The lock probe used two real SQLite connections and an immediate exclusive-write attempt.
- Independent linguistic certification of every Chinese catalogue entry. The specified bilingual and Chinese behavior was exercised.

DENIALS

None. Three initial ripgrep invocations used Windows-incompatible wildcard path arguments and were repeated with explicit paths or glob filters. The initial pre-Ha2 comparison imported a helper unavailable before Ha2. The probe import was corrected and both comparisons completed. These were command or probe errors, not withheld access.
