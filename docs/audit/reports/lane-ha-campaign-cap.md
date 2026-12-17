REPORT LANE HA

Worktree <repo> (branch lane-r, base a44feb6). Nothing is committed. The suite passes: 1028 passed, 9476 subtests, 86.6 s (baseline at a44feb6: 977 passed, 9390 subtests, 83.3 s). That is +51 tests, all in tests/test_lane_ha.py, plus new subtests in the lane R lists.

1. ITEMS
- H1 done.
  - data/sql/107_creation_campaign.sql: investigators.creation_campaign_id, a foreign key to campaigns that becomes NULL when the campaign row goes.
  - Model field added: Investigator.creation_campaign_id (cocbot/characters/models.py).
  - repo_investigators: added to _UPDATABLE and to the row mapping.
  - CampaignRules.skill_cap = 80, added to _FIELDS. validate accepts 0 or 30..200 and refuses anything else with ha_rules_skill_cap (cocbot/campaigns/rules.py).
  - to_json is unchanged, so the C3 pin stays green.
- H2 done. New read-only module cocbot/campaigns/creation.py. It imports no service, so occupations.service can use it.
  - choosable_campaigns: active campaigns with a channel in the server, plus those where the player is an invited or active member. Ordered by name, each once.
  - campaign_for_creation (the read for non-members): returns a CreationCampaign with name, ruleset, allow_other_ruleset, skill_cap and pulp_talents, or None when the campaign is archived or gone.
  - creation_rules(conn, inv) is the one function. It returns CreationRules(campaign, cap, talents); no campaign, archived, or gone gives NO_CAMPAIGN, and a cap of 0 gives cap None.
  - talents_in_force is in the same module.
  - latest_rules: CampaignService._rules now delegates to it, so there is one reader.
  - Public wrappers on CampaignService: creation_campaigns, creation_view.
- H3 done.
  - CharacterCog.create(interaction, ruleset, campaign), with the new option last, plus campaign_autocomplete ("No campaign" first).
  - The order and the ruleset mismatch refusal are in creation.plan_creation. It runs before send_modal; a refusal sends a message and opens no form.
  - BioModal carries campaign_id and campaign_choices. InvestigatorService.create(..., *, creation_campaign_id=None) stores the campaign at insert; it stays EXEMPT.
  - The created message adds a line from campaign_choice_views.created_campaign_line.
- H4 done. All in cocbot/occupations/rules.py:
  - SkillCap, the one rule over_cap(), and cap_msg.
  - The cap parameter is threaded through check_creation, allocation_error (cap plus old_points), evaluate_batch and evaluate_archetype_batch. It is an elif after the existing 99/200 check; _over_code is not touched.
  - CreationService.creation_cap(inv) supplies it in preview_batch, preview_archetype_batch, check_for (both rulesets) and reconcile. allocate gets it through allocate_batch.
  - New codes: ha_over_cap (entry) and ha_over_cap_review (Review, blocks Finish).
  - Ruleset mismatch: _campaign_warnings adds the warning ha_warn_ruleset.
- H5 done.
  - Writer: CampaignService.set_creation_campaign(actor, iid, campaign_id, guild_id=None, expect_rev=None). It goes through investigators.writing(), refuses non-drafts (not_draft) and campaigns outside the list (ha_campaign_not_choosable), and writes nothing when the campaign is the one it has already.
  - Screen: new apps/discord_bot/campaign_choice_views.py with render_campaign_choice, CampaignChoiceView (select of "No campaign" plus up to 24 campaigns, choose() sends expect_rev, Back to the editor or to the options panel, redraw) and show_campaign_choice.
  - The screen names Rules / Switch when the campaign's ruleset differs.
  - Buttons: the EditorView campaign button (drafts only) and the PulpOptionsView campaign button (drafts only).
  - tests/test_lane_r.py: WRITERS entry, DRIVER (Fixtures.creation_draft), SCREENS entry "CampaignChoiceView choose (campaign select)" with fixture kind "campaigns".
- H6 done.
  - creation.talents_in_force is used by: pulp_creation_views.talents_number(inv, conn) (pulp_next_step and the Talents step), PulpService.set_creation_talents (allowed=None), CreationService._pulp_checks (talents_allowed=None, so Review and Finish), and also /pulp table random_talents (pulp_cog.py).
  - The options panel shows ha_options_talents_campaign, and its select is disabled with placeholder ha_talents_ph_campaign.
  - InvestigatorService._finalize writes the number in force to creation_talents for a Pulp hero, on both Finish paths.
- H7 done.
  - Footer line in creation_views._base_embed via campaign_choice_views.header_line.
  - The allocation help uses ha_alloc_how_common_cap when a cap is in force.
  - Sheet: views.made_for_field in sheet_embed, in any channel; drafts show the cap too.
  - /keeper rules: new last option skill_cap (Range 0-200). keeper_text.rules_summary appends skill_cap_text for both rulesets, so /campaign info and the roster footer show it as well.
  - CampaignService._cap_note: the note goes into join_warnings, and _activate records its English text in the join event's reason (≤200), for both join and approve.
- H8 done.
  - i18n block "BEGIN lane Ha" / "END lane Ha", English and Chinese, in cocbot/i18n.py.
  - docs/PULP.md: new section "### Making a character for a campaign" (Keeper Rulebook p. 48; 80 is the owner's choice; the exemptions are marked as our readings), plus a section 7 limit.
  - docs/CAMPAIGNS.md: rules table row and section 7.
  - docs/MANUAL_TESTING.md: new section "Making a character for a campaign" with Discord steps for H3, H4, H5 and H6.

2. BASELINE
Map: docs/audit/mechanics-baseline-campaign-rules.md.
- Verified by reading the code: A1-A6, A9, B2, B4, B6, B7, C1-C9, C11, D2, D3, D5, D6, D8, D10, D11, E3, E4, F1, F2, G1-G6, H1-H6, H8, H9.
- Facts relied upon: A2, A3, A5, A7, B2, B4, B7, C3, C4, C7, C8, C9, C11, D3, D5, D10, D11, D12, E3, E4, F2, G2, G4, G5, H2, H3, H4, H8, H9, plus fact 1.
- Baseline gaps (none changes the design):
  (a) H2 missed two more exact column-set pins, both of which needed the new column: tests/test_arrangement.py:464 (listed in the map as "order or position only") and tests/test_pulp_storage.py:71-77.
  (b) H8 says rows 3-4 of the editor are free. They are free in capacity, but tests/test_creation_flow_ui.py:179-219 and 276 pin the owner's rule that Finish unchecked is last. A row-3 button breaks that.
  (c) C10 and E4 did not list apps/discord_bot/pulp_cog.py:248 (/pulp table random_talents), which also reads the hero's talents number.
  (d) Discord adds decorated buttons before _lay_out runs, so a 6th decorator on row 2 overflows at construction. The Campaign decorator is therefore row 3, and LAYOUT moves it to row 2.

3. DESIGN DECISIONS THE BRIEF LEFT OPEN
- The one function lives in a new read-only module, cocbot/campaigns/creation.py; plan_creation holds the H3 order.
- The cap error comes after the 99/200 maximum (elif), so a skill gets one error, not two. Cthulhu Mythos is excluded from over_cap.
- "Lowers that skill's points" means occupation + interest is strictly lower (archetype batch: archetype points strictly lower).
- The writer lives on CampaignService because it needs the H2 list. Choosing the campaign it already has writes nothing and does not move rev.
- The editor's Campaign button sits in row 2 before Archive, not row 3, so Finish stays last. A draft shows Rules or Pulp options, never both, so row 2 holds at most 5.
- The header line goes in the step footer, below footer_saves.
- The created message adds nothing when the player has no campaign to choose and chose none, so a44feb6 output is unchanged for players without campaigns.
- The join note is computed in _activate, so it is recorded for approve as well as for a direct join. It is stored in English in campaign_events.reason.
- Finish writes the talents number in force on the basic-finish path too.
- /pulp table random_talents uses the number in force.
- The 7e help text keeps "Max 99" when a cap ≥ 99 is in force.
- The choosable list includes campaigns where the player is an active Keeper or assistant, reading "invited or active member" literally.
- Step (2) uses the channel's campaign even if the channel row has no guild_id.
- The mismatch check applies only when the ruleset option is given.
- The /keeper rules option is named skill_cap.

4. INVARIANTS → TESTS (tests/test_lane_ha.py unless named)
1. Whole existing suite green; changes listed in 6. Also DiscordTests.test_create_with_no_campaign_to_choose_says_nothing_new.
2. RuleTests: test_a_rules_row_from_before_the_cap_reads_80, test_the_default_profile_stores_as_before, test_zero_stores_and_reads_as_off, test_out_of_range_and_wrong_types_are_refused. The C3 byte pin in test_pulp_fixes is unchanged.
3. CapTableTests (all 13).
4. LoweringTests: test_a_keeper_lowering_the_cap_leaves_the_player_able_to_spend_down, test_archetype_points_can_be_lowered_too.
5. LiveTests.test_the_keepers_change_shows_on_the_next_review_and_changes_no_investigator_row, LiveTests.test_an_archived_or_gone_campaign_means_no_campaign, DiscordTests.test_the_header_line_and_the_help_text_follow_the_keeper_live.
6. DiscordTests.test_create_1_the_option, test_create_1_no_campaign_option, test_create_2_the_channels_campaign, test_create_3_the_servers_only_campaign, test_create_4_none_with_two_campaigns, test_create_in_a_direct_message, test_create_takes_the_campaigns_ruleset, test_create_refuses_a_ruleset_the_campaign_does_not_take, test_create_option_autocomplete; CreateServiceTests.test_create_stores_the_campaign_at_insert.
7. CampaignControlTests (5 tests). tests/test_lane_r.py WriterTests (DRIVER) and ScreenTests (SCREENS entry: stale and fresh). DiscordTests.test_the_campaign_screen_from_the_editor, test_a_finished_investigator_has_no_campaign_button_and_its_screen_refuses.
8. TalentsTests (3 tests), DiscordTests.test_the_campaign_screen_from_pulp_options_and_the_campaigns_talents.
9. JoinNoteTests (3 tests).
10. DiscordTests.test_every_new_screen_within_limits_in_every_language (en/zh/both, 30 campaigns → 25 options). The catalogue scans ran green.

Planted mistakes, each in a scratch copy (<scratch>/ha-pins) and restored afterwards:
- P1, over_cap ignores the points condition: 7 failed.
- P2, lowering exception removed in evaluate_batch: 1 failed.
- P3, rules read at version 1 instead of the latest: 16 failed.
- P4, create skips the channel's campaign: 1 failed.
- P5, writer skips the list check: 1 failed.
- P6, talents_in_force returns the hero's own setting: 3 failed.
- P7, join note counts Credit Rating: 1 failed.
- P8, to_json keeps skill_cap at its default: 3 failed (including test_pulp_fixes ×2).
- P9, mismatch check removed: 1 failed.
- P10, screen omits expect_rev: 2 failed in test_lane_r.
- P11, Pulp Review ignores the cap: at first 0 failed. I added CapTableTests.test_pulp_over_the_cap_is_an_error_at_review, and it then failed 1.
- P12, archetype lowering exception removed: 1 failed (test_archetype_points_can_be_lowered_too).

5. REGIME COVERAGE
- 7e and Pulp: both, for the cap table, lowering and the cap-off/no-campaign maxima. Talents is Pulp only by nature. The join note is tested on 7e only.
- No campaign, cap on, cap off: all three on both rulesets.
- Server with 0 campaigns (test_create_with_no_campaign_to_choose_says_nothing_new), 1 (create_3), several (create_1, create_4, and the screen with 30); direct message (test_create_in_a_direct_message).
- Draft and finished: the control refuses finished investigators, the sheet is checked for both, and hand-entered values on a finished hero are not capped.

6. EXISTING TESTS CHANGED, AND THE SUITE
- Migration lists, adding 107 (H2): tests/test_occupations.py:348, tests/test_playthrough_fixes.py:69, tests/test_pulp_roll_talents.py:50, tests/test_pulp_storage.py:64-67, tests/test_specializations.py:405-408.
- Column-set pins that needed the new column (map gap a): tests/test_arrangement.py:464 and tests/test_pulp_storage.py:71-78.
- tests/test_pulp_discord_play.py test_standard_rules_summary_unchanged: the C9 pin. Hand-written suffix " · starting skills capped at 80" / " · 起始技能上限 80".
- tests/test_creation_flow_ui.py test_u2_draft_layouts_put_the_creation_path_first: draft row 2 gains "Campaign" before "Archive". Finish stays last, so the other two u2 tests are unchanged.
- tests/test_lane_r.py (the lane R lists): WRITERS, DRIVERS, Fixtures.creation_draft, the SCREENS entry, the fixture kind "campaigns" and the campaign_choice helper.
- Suite: 1028 passed, 9476 subtests passed, 86.6 s, within the 150 s budget.

7. UNCOVERED, LIMITS, JOBS, DENIALS
UNCOVERED (no test reaches these):
- allocation_error's lowering exception (old_points). It is reachable only through reconcile convert, where a manual value forbids points.
- The join note recorded on the approve path (only a direct join is tested).
- /pulp table random_talents using talents_in_force.
- The talents number written on the occupation Finish path (only basic Finish is tested).
- ha_warn_ruleset kept in creation_notes at Finish.
- The "unlisted" line on the Campaign screen.
- Autocomplete truncation past 24 campaigns.
- A real ON DELETE SET NULL (the test simulates a gone campaign with foreign keys off).
- Chinese wording beyond the limits and catalogue scans.
- The Pulp options Campaign button being absent on finished heroes.
Accepted limits (written to docs/PULP.md section 7):
- 24-campaign lists.
- A campaign with no linked channel is offered only to its members.
- A characteristic change can push a base over the cap after points were spent (a Review error; lower the points).
- A 7e cap above 99 leaves 99 in force.
- The cap and talents follow only the campaign the draft was made for.
- The join note in the campaign history is stored in English.
Long-running jobs: none (each full run about 87 s, every call under 270 s).
Denials: none.
