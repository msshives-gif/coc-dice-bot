Papers written before 2026-12-20 use the old test file names. The table maps each old name to its new name in `tests/`.

| Old name | New name |
| --- | --- |
| `test_closing_c.py` | `test_combat_talents.py` |
| `test_closing_k.py` | `test_campaign_join_leave.py` |
| `test_closing_s.py` | `test_sanity_and_healing.py` |
| `test_fx13s.py` | `test_sanity_bout_triggers.py` |
| `test_lane_ag.py` | `test_age_adjustments.py` |
| `test_lane_am.py` | `test_amnesia_and_psychoanalysis.py` |
| `test_lane_b1.py` | `test_finances_and_weapons.py` |
| `test_lane_b14m.py` | `test_campaign_condition_transfer.py` |
| `test_lane_b14s.py` | `test_sanity_during_bouts.py` |
| `test_lane_b15c.py` | `test_quick_fire_skills.py` |
| `test_lane_b15r.py` | `test_party_roll_prompts.py` |
| `test_lane_b16b.py` | `test_buttons_after_restart.py` |
| `test_lane_b16c1.py` | `test_weapon_selection_ammunition.py` |
| `test_lane_b16c2.py` | `test_weapon_damage_posts.py` |
| `test_lane_b16d.py` | `test_weapon_firing_rules.py` |
| `test_lane_b16i.py` | `test_character_sheet_import.py` |
| `test_lane_b16n.py` | `test_awards_magic_points_and_mythos_hardened.py` |
| `test_lane_b16r.py` | `test_combined_rolls.py` |
| `test_lane_b16s.py` | `test_augmentation_and_battered.py` |
| `test_lane_b16t.py` | `test_insane_talent_runs.py` |
| `test_lane_b2.py` | `test_player_named_skills.py` |
| `test_lane_b3.py` | `test_skill_development.py` |
| `test_lane_cb.py` | `test_weapon_combat.py` |
| `test_lane_f.py` | `test_specialization_identity.py` |
| `test_lane_g.py` | `test_specialization_edits.py` |
| `test_lane_ha.py` | `test_campaign_creation_limits.py` |
| `test_lane_hc.py` | `test_talent_choices.py` |
| `test_lane_hr.py` | `test_campaign_ruleset_override.py` |
| `test_lane_in.py` | `test_repeated_horrors.py` |
| `test_lane_ks.py` | `test_keeper_concealed_checks.py` |
| `test_lane_kv.py` | `test_campaign_roll_visibility.py` |
| `test_lane_nb.py` | `test_roll_followups.py` |
| `test_lane_np.py` | `test_psychic_power_costs.py` |
| `test_lane_nt.py` | `test_pulp_table_results.py` |
| `test_lane_p.py` | `test_pdf_skill_slots.py` |
| `test_lane_po.py` | `test_opposed_rolls.py` |
| `test_lane_pp.py` | `test_pushed_rolls.py` |
| `test_lane_r.py` | `test_stale_screens.py` |
| `test_lane_rd.py` | `test_roll_terms.py` |
| `test_lane_rs.py` | `test_keeper_adjust.py` |
| `test_lane_rs2.py` | `test_pulp_campaign_actions.py` |
| `test_lane_rs3.py` | `test_sanity_loss_buttons.py` |
| `test_lane_s1.py` | `test_pulp_wound_states.py` |
| `test_lane_s2.py` | `test_daily_sanity.py` |
| `test_lane_s3.py` | `test_standard_wound_states.py` |
| `test_lane_tk.py` | `test_keeper_talent_choices.py` |
| `test_lane_u3.py` | `test_occupation_choices_form.py` |
| `test_lane_u5.py` | `test_creation_review.py` |
| `test_lane_un.py` | `test_campaign_investigators.py` |
| `test_lane_w.py` | `test_check_results.py` |
| `test_lane_wn.py` | `test_luck_healing_warnings.py` |
| `test_lane_x.py` | `test_experience_packages.py` |
| `test_m2_ux.py` | `test_skill_allocation_picker_and_language.py` |
| `test_playthrough_fixes.py` | `test_pulp_creation_bases_and_messages.py` |
| `test_pulp_fix2.py` | `test_pulp_skills_and_talents.py` |
| `test_pulp_fix2_discord.py` | `test_pulp_discord_prompts.py` |
| `test_pulp_fix3.py` | `test_pulp_luck_confirmations.py` |
| `test_pulp_fix3_discord.py` | `test_stale_pulp_prompts.py` |
| `test_pulp_fixes.py` | `test_pulp_ruleset_changes.py` |
| `test_pulp_talents_t3.py` | `test_talent_effect_text.py` |
| `test_pulp_talents_t4.py` | `test_talent_roll_options.py` |
| `test_pulp_talents_t5.py` | `test_talent_consequences.py` |
| `test_sweep_k.py` | `test_keeper_changes_self_help_and_campaign_end.py` |
| `test_sweep_p.py` | `test_character_creation_rules.py` |
| `test_sweep_s.py` | `test_sanity_loss_reductions.py` |
| `test_sweep_w.py` | `test_wound_recovery.py` |

## Test function names

Papers written before 2026-12-21 also name test functions with the label of the work that added them (`test_fx7_...`, `test_w2_...`). Those labels were removed; the rest of each name is unchanged. A leading `p` and a number (`test_p61_...`) is a page of the Pulp Cthulhu rulebook and stays. The class `ReviewFixTests` in `test_creation_review.py` is now `CreationReviewTests`.

| File | Old name | New name |
| --- | --- | --- |
| `test_campaign_creation_limits.py` | `test_b15c_the_campaigns_number_is_exact` | `test_the_campaigns_number_is_exact` |
| `test_campaign_creation_limits.py` | `test_z1_three_talents_come_down_to_a_lowered_one_through_the_step` | `test_three_talents_come_down_to_a_lowered_one_through_the_step` |
| `test_campaign_creation_limits.py` | `test_z6_allocate_with_two_errors_answers_in_the_readers_language` | `test_allocate_with_two_errors_answers_in_the_readers_language` |
| `test_campaign_creation_limits.py` | `test_ha3_y1_a_bilingual_line_holds_each_languages_cap_text_once` | `test_a_bilingual_line_holds_each_languages_cap_text_once` |
| `test_campaign_creation_limits.py` | `test_ha3_y4_one_talent_reads_in_the_singular` | `test_one_talent_reads_in_the_singular` |
| `test_campaign_creation_limits.py` | `test_z6_the_join_note_leaves_out_cthulhu_mythos` | `test_the_join_note_leaves_out_cthulhu_mythos` |
| `test_campaign_ruleset_override.py` | `test_hr1_campaign_ruleset_through_the_command_and_the_form` | `test_campaign_ruleset_through_the_command_and_the_form` |
| `test_campaign_ruleset_override.py` | `test_hr3_campaign_gone_after_an_override` | `test_campaign_gone_after_an_override` |
| `test_campaign_ruleset_override.py` | `test_hr4_the_ruleset_option_says_the_campaign_wins` | `test_the_ruleset_option_says_the_campaign_wins` |
| `test_character_sheet_import.py` | `test_fx15x_an_imported_occupation_and_quick_fire_hero_review_and_finish` | `test_an_imported_occupation_and_quick_fire_hero_review_and_finish` |
| `test_check_results.py` | `test_w1_hard_check_on_70_rolling_96_is_a_fumble` | `test_hard_check_on_70_rolling_96_is_a_fumble` |
| `test_check_results.py` | `test_w2_bonus_die_and_two_skills_earn_no_improvement_check` | `test_bonus_die_and_two_skills_earn_no_improvement_check` |
| `test_check_results.py` | `test_w3_typed_dice_refused_before_sanity_and_luck` | `test_typed_dice_refused_before_sanity_and_luck` |
| `test_check_results.py` | `test_w4_missed_required_level_is_headed_as_a_failure` | `test_missed_required_level_is_headed_as_a_failure` |
| `test_check_results.py` | `test_w5b_skill_typed_with_its_group` | `test_skill_typed_with_its_group` |
| `test_check_results.py` | `test_w5c_no_investigator_is_told_a_number_works_for_a_skill` | `test_no_investigator_is_told_a_number_works_for_a_skill` |
| `test_check_results.py` | `test_w4_w5a_headline_and_luck_footer` | `test_headline_and_luck_footer` |
| `test_check_results.py` | `test_w5d_leave_confirmation_asks` | `test_leave_confirmation_asks` |
| `test_creation_flow_ui.py` | `test_u1_create_pulp_hero_opens_the_archetype_step` | `test_create_pulp_hero_opens_the_archetype_step` |
| `test_creation_flow_ui.py` | `test_u1_standard_7e_investigator_still_lands_on_the_sheet_editor` | `test_standard_7e_investigator_still_lands_on_the_sheet_editor` |
| `test_creation_flow_ui.py` | `test_u3_full_group_without_refund_saves_at_once` | `test_full_group_without_refund_saves_at_once` |
| `test_creation_flow_ui.py` | `test_u3_partial_group_and_refunding_change_wait_for_save` | `test_partial_group_and_refunding_change_wait_for_save` |
| `test_creation_flow_ui.py` | `test_u4_review_line_is_amber_with_notes_and_lists_what_stops_finish` | `test_review_line_is_amber_with_notes_and_lists_what_stops_finish` |
| `test_creation_flow_ui.py` | `test_u5_finished_sheet_shows_the_notes_except_unspent_points` | `test_finished_sheet_shows_the_notes_except_unspent_points` |
| `test_creation_flow_ui.py` | `test_u5_notes_render_in_any_language_with_their_parameters` | `test_notes_render_in_any_language_with_their_parameters` |
| `test_keeper_changes_self_help_and_campaign_end.py` | `test_fx13x_a_revert_above_0_takes_the_permanent_mark_its_line_set` | `test_a_revert_above_0_takes_the_permanent_mark_its_line_set` |
| `test_keeper_talent_choices.py` | `test_i1_the_roll_message_tells_to_name_it_before_the_roll` | `test_the_roll_message_tells_to_name_it_before_the_roll` |
| `test_keeper_talent_choices.py` | `test_i3_a_request_rolls_nothing` | `test_a_request_rolls_nothing` |
| `test_keeper_talent_choices.py` | `test_i4_who_may_press` | `test_who_may_press` |
| `test_keeper_talent_choices.py` | `test_i5_one_roll_and_then_the_request_is_closed` | `test_one_roll_and_then_the_request_is_closed` |
| `test_keeper_talent_choices.py` | `test_i6_the_roll_is_the_declared_roll` | `test_the_roll_is_the_declared_roll` |
| `test_keeper_talent_choices.py` | `test_i9_the_rule_through_keeper_rules` | `test_the_rule_through_keeper_rules` |
| `test_keeper_talent_choices.py` | `test_z3_the_request_ends_thirty_minutes_after_it_was_posted` | `test_the_request_ends_thirty_minutes_after_it_was_posted` |
| `test_keeper_talent_choices.py` | `test_z4_a_hero_named_with_mentions_pings_nobody` | `test_a_hero_named_with_mentions_pings_nobody` |
| `test_occupations.py` | `test_m1_database_upgrades_without_losing_investigators` | `test_database_upgrades_without_losing_investigators` |
| `test_occupations.py` | `test_m1_ready_investigators_untouched` | `test_ready_investigators_untouched` |
| `test_psychic_power_costs.py` | `test_b14l_luck_on_the_cost_con_roll_settles_it_as_a_success` | `test_luck_on_the_cost_con_roll_settles_it_as_a_success` |
| `test_pulp_discord_creation.py` | `test_cx15_talents_step_shows_a_required_talent_only_when_one_is_allowed` | `test_talents_step_shows_a_required_talent_only_when_one_is_allowed` |
| `test_pulp_discord_integration.py` | `test_fx1_moving_the_core_offers_a_core_only_reroll_of_both` | `test_moving_the_core_offers_a_core_only_reroll_of_both` |
| `test_pulp_discord_integration.py` | `test_cx12_pending_core_blocks_review_and_an_unusual_value_only_warns` | `test_pending_core_blocks_review_and_an_unusual_value_only_warns` |
| `test_pulp_discord_integration.py` | `test_fx2_confirmation_lists_exactly_what_this_hero_loses` | `test_confirmation_lists_exactly_what_this_hero_loses` |
| `test_pulp_discord_integration.py` | `test_fx3_keeper_rules_shows_and_sets_other_rulesets_and_info_says_so` | `test_keeper_rules_shows_and_sets_other_rulesets_and_info_says_so` |
| `test_pulp_discord_integration.py` | `test_fx3_join_refusal_reads_clearly_and_warnings_reach_player_and_keeper` | `test_join_refusal_reads_clearly_and_warnings_reach_player_and_keeper` |
| `test_pulp_discord_integration.py` | `test_fx7_stay_conscious_offers_the_next_round_at_the_service_cost` | `test_stay_conscious_offers_the_next_round_at_the_service_cost` |
| `test_pulp_discord_integration.py` | `test_fx7_scratch_at_full_hp_is_refused_with_the_service_answer` | `test_scratch_at_full_hp_is_refused_with_the_service_answer` |
| `test_pulp_discord_integration.py` | `test_fx9_talent_step_uses_the_hero_setting_and_rolls_only_open_talents` | `test_talent_step_uses_the_hero_setting_and_rolls_only_open_talents` |
| `test_pulp_discord_integration.py` | `test_fx9_table_random_talents_follow_the_acting_hero` | `test_table_random_talents_follow_the_acting_hero` |
| `test_pulp_discord_integration.py` | `test_fx15_basic_sheet_finish_says_what_is_not_checked` | `test_basic_sheet_finish_says_what_is_not_checked` |
| `test_pulp_discord_prompts.py` | `test_cx1_second_press_of_any_luck_prompt_changes_nothing` | `test_second_press_of_any_luck_prompt_changes_nothing` |
| `test_pulp_discord_prompts.py` | `test_cx1_keeper_recovery_pressed_twice_rolls_once` | `test_keeper_recovery_pressed_twice_rolls_once` |
| `test_pulp_discord_prompts.py` | `test_cx4_talent_list_is_sent_whole_in_bilingual_mode` | `test_talent_list_is_sent_whole_in_bilingual_mode` |
| `test_pulp_discord_prompts.py` | `test_cx6_draft_refused_and_campaign_change_announced_and_logged` | `test_draft_refused_and_campaign_change_announced_and_logged` |
| `test_pulp_discord_prompts.py` | `test_cx7_private_campaign_spend_goes_to_the_player_and_history` | `test_private_campaign_spend_goes_to_the_player_and_history` |
| `test_pulp_discord_prompts.py` | `test_cx9_wound_above_the_maximum` | `test_wound_above_the_maximum` |
| `test_pulp_discord_prompts.py` | `test_cx10_check_and_autocomplete_follow_the_ruleset` | `test_check_and_autocomplete_follow_the_ruleset` |
| `test_pulp_discord_prompts.py` | `test_cx11_other_rulesets_line_only_for_pulp_or_when_on` | `test_other_rulesets_line_only_for_pulp_or_when_on` |
| `test_pulp_discord_prompts.py` | `test_cx13_refused_post_shows_the_outcome_privately` | `test_refused_post_shows_the_outcome_privately` |
| `test_pulp_roll_talents.py` | `test_u2_automatic_die_is_recorded_and_the_message_is_built_from_the_rows` | `test_automatic_die_is_recorded_and_the_message_is_built_from_the_rows` |
| `test_pulp_roll_talents.py` | `test_u3_master_of_disguise_pays_luck_adds_the_die_and_withholds_improvement` | `test_master_of_disguise_pays_luck_adds_the_die_and_withholds_improvement` |
| `test_pulp_roll_talents.py` | `test_u3_insane_declared_failure_line_for_the_keeper_and_none_on_success` | `test_insane_declared_failure_line_for_the_keeper_and_none_on_success` |
| `test_pulp_roll_talents.py` | `test_u3_declared_die_adds_to_the_automatic_one_within_the_limit` | `test_declared_die_adds_to_the_automatic_one_within_the_limit` |
| `test_pulp_roll_talents.py` | `test_u4_bonus_die_after_the_roll_writes_a_new_roll_and_the_message_follows_it` | `test_bonus_die_after_the_roll_writes_a_new_roll_and_the_message_follows_it` |
| `test_pulp_roll_talents.py` | `test_u4_u6_replaced_skill_roll_earns_no_improvement_and_the_replacement_is_judged_on_its_dice` | `test_replaced_skill_roll_earns_no_improvement_and_the_replacement_is_judged_on_its_dice` |
| `test_pulp_roll_talents.py` | `test_u4_press_is_idempotent_and_only_the_roller_may_press` | `test_press_is_idempotent_and_only_the_roller_may_press` |
| `test_pulp_roll_talents.py` | `test_u4_luck_can_be_spent_on_the_new_roll` | `test_luck_can_be_spent_on_the_new_roll` |
| `test_pulp_roll_talents.py` | `test_u5_luck_and_apply_buttons_share_the_view_and_lines_match_the_buttons` | `test_luck_and_apply_buttons_share_the_view_and_lines_match_the_buttons` |
| `test_pulp_roll_talents.py` | `test_u5_after_luck_the_message_has_no_apply_wording` | `test_after_luck_the_message_has_no_apply_wording` |
| `test_pulp_roll_talents.py` | `test_u7_sharp_witted_on_int_not_on_idea` | `test_sharp_witted_on_int_not_on_idea` |
| `test_pulp_talent_parts.py` | `test_t3_insane_talent_shows_at_its_roll_and_the_failure_is_emphasised` | `test_insane_talent_shows_at_its_roll_and_the_failure_is_emphasised` |
| `test_pulp_talent_parts.py` | `test_t4_talents_false_keeps_every_line` | `test_talents_false_keeps_every_line` |
| `test_pulp_talent_parts.py` | `test_t5_at_the_dice_limit_one_line_says_not_added` | `test_at_the_dice_limit_one_line_says_not_added` |
| `test_pulp_talent_parts.py` | `test_t2a_luck_re_render_keeps_the_tagged_lines` | `test_luck_re_render_keeps_the_tagged_lines` |
| `test_pulp_talent_parts.py` | `test_t2a_check_san_shows_hardened_and_points_resilient_to_pulp_sanity` | `test_check_san_shows_hardened_and_points_resilient_to_pulp_sanity` |
| `test_pulp_talent_parts.py` | `test_t2b_talent_luck_says_what_the_bot_did_and_what_stays_yours` | `test_talent_luck_says_what_the_bot_did_and_what_stays_yours` |
| `test_pulp_talent_parts.py` | `test_t2c_wound_lists_damage_talents` | `test_wound_lists_damage_talents` |
| `test_pulp_talent_parts.py` | `test_t2d_heal_sanity_and_recovery_tag_the_automatic_effects` | `test_heal_sanity_and_recovery_tag_the_automatic_effects` |
| `test_pulp_talent_parts.py` | `test_t2e_mythos_knowledge_receipt_says_what_the_bot_changed` | `test_mythos_knowledge_receipt_says_what_the_bot_changed` |
| `test_roll_followups.py` | `test_n1_fumble_ignored_once` | `test_fumble_ignored_once` |
| `test_roll_followups.py` | `test_n2_first_aid_heals_another_participant_once` | `test_first_aid_heals_another_participant_once` |
| `test_roll_followups.py` | `test_n3_roll_con_once` | `test_roll_con_once` |
| `test_roll_followups.py` | `test_n4_cheat_death_offers_sanity_roll` | `test_cheat_death_offers_sanity_roll` |
| `test_roll_followups.py` | `test_j1_a_fumble_is_ignored_once_per_chain` | `test_a_fumble_is_ignored_once_per_chain` |
| `test_roll_followups.py` | `test_j2_a_follow_up_acts_on_the_investigator_it_was_about` | `test_a_follow_up_acts_on_the_investigator_it_was_about` |
| `test_roll_followups.py` | `test_n6_luck_spend_on_an_uneditable_message_is_posted` | `test_luck_spend_on_an_uneditable_message_is_posted` |
| `test_sanity_during_bouts.py` | `test_fx14l_still_in_the_bout_enters_the_rest_quietly` | `test_still_in_the_bout_enters_the_rest_quietly` |
| `test_sanity_during_bouts.py` | `test_fx14l_a_late_answer_does_not_change_the_next_investigator` | `test_a_late_answer_does_not_change_the_next_investigator` |
| `test_sanity_loss_buttons.py` | `test_fx13x_old_posts_of_an_ended_campaign_change_nothing` | `test_old_posts_of_an_ended_campaign_change_nothing` |
| `test_sanity_loss_buttons.py` | `test_fx13z_the_bout_question_comes_before_the_loss_and_one_horror_gets_one_bout` | `test_the_bout_question_comes_before_the_loss_and_one_horror_gets_one_bout` |
| `test_stale_screens.py` | `test_z3_gpt_minor_3_add_talent_takes_the_channel_where_it_did` | `test_gpt_minor_3_add_talent_takes_the_channel_where_it_did` |
| `test_stale_screens.py` | `test_z4_mythos_knowledge_at_creation_over_a_hand_entered_base_value` | `test_mythos_knowledge_at_creation_over_a_hand_entered_base_value` |
| `test_stale_screens.py` | `test_z4_mythos_knowledge_awarded_raises_the_skill` | `test_mythos_knowledge_awarded_raises_the_skill` |
| `test_stale_screens.py` | `test_z1_gpt_minor_1_zero_points_add_skill_back_after_a_change_elsewhere` | `test_gpt_minor_1_zero_points_add_skill_back_after_a_change_elsewhere` |
| `test_stale_screens.py` | `test_z5_gpt_note_2_resources_on_the_editor_drawn_before_joining` | `test_resources_on_the_editor_drawn_before_joining` |
| `test_standard_wound_states.py` | `test_fx14x_a_carried_major_wound_owes_its_con_roll_once` | `test_a_carried_major_wound_owes_its_con_roll_once` |
| `test_talent_consequences.py` | `test_y6_beady_eye_summary_keeps_the_aimed_condition` | `test_beady_eye_summary_keeps_the_aimed_condition` |
| `test_talent_consequences.py` | `test_y6_label_length_is_bounded` | `test_label_length_is_bounded` |
| `test_talent_consequences.py` | `test_y6_versus_is_refused_beside_an_effect_the_bot_applies` | `test_versus_is_refused_beside_an_effect_the_bot_applies` |
| `test_talent_consequences.py` | `test_y1_gpt_m1_language_after_luck` | `test_language_after_luck` |
| `test_talent_consequences.py` | `test_y2_undeclared_versus_part_is_judged_against_its_number` | `test_undeclared_versus_part_is_judged_against_its_number` |
| `test_talent_consequences.py` | `test_y3_gpt_m1_beady_eye_applied_lines_name_the_part` | `test_beady_eye_applied_lines_name_the_part` |
| `test_talent_consequences.py` | `test_y4_improvement_line_says_each_thing_once_and_tags_the_talent` | `test_improvement_line_says_each_thing_once_and_tags_the_talent` |
| `test_talent_effect_text.py` | `test_v4_declare_without_apply_is_allowed_and_offered` | `test_declare_without_apply_is_allowed_and_offered` |
| `test_talent_effect_text.py` | `test_v5_insane_language_line_keeps_the_context` | `test_insane_language_line_keeps_the_context` |
| `test_talent_effect_text.py` | `test_v7_who_changes_a_resource` | `test_who_changes_a_resource` |
| `test_talent_effect_text.py` | `test_v8_held_insane_talent_has_no_fixed_cost` | `test_held_insane_talent_has_no_fixed_cost` |
| `test_talent_effect_text.py` | `test_v9_talents_list_splits_between_talents` | `test_talents_list_splits_between_talents` |
| `test_talent_effect_text.py` | `test_v12_numbers_in_part_texts_agree_with_the_data` | `test_numbers_in_part_texts_agree_with_the_data` |
| `test_talent_effect_text.py` | `test_v1_a_never_edited_sanity_is_reported` | `test_a_never_edited_sanity_is_reported` |
| `test_talent_effect_text.py` | `test_v3_insane_recall_on_any_skill_and_hardened_at_the_sanity_loss` | `test_insane_recall_on_any_skill_and_hardened_at_the_sanity_loss` |
| `test_talent_effect_text.py` | `test_v4_declaring_a_part_with_no_effect_records_it_and_shows_the_consequence` | `test_declaring_a_part_with_no_effect_records_it_and_shows_the_consequence` |
| `test_talent_effect_text.py` | `test_v8_talent_luck_with_a_held_insane_talent` | `test_talent_luck_with_a_held_insane_talent` |
| `test_talent_effect_text.py` | `test_v9_talents_command_splits_between_talents` | `test_talents_command_splits_between_talents` |
| `test_talent_effect_text.py` | `test_v10_luck_turning_a_failure_into_a_success_drops_the_failure_emphasis` | `test_luck_turning_a_failure_into_a_success_drops_the_failure_emphasis` |
| `test_talent_effect_text.py` | `test_v7_check_in_a_campaign_names_the_keeper` | `test_check_in_a_campaign_names_the_keeper` |
| `test_talent_roll_options.py` | `test_w2_versus_is_data_validated_by_the_loader` | `test_versus_is_data_validated_by_the_loader` |
| `test_talent_roll_options.py` | `test_w3_labels_are_required_where_a_player_chooses_between_parts` | `test_labels_are_required_where_a_player_chooses_between_parts` |
| `test_talent_roll_options.py` | `test_w1_no_roll_message_offers_two_effects_of_one_part` | `test_no_roll_message_offers_two_effects_of_one_part` |
| `test_talent_roll_options.py` | `test_w2_insane_language_consequence_follows_75` | `test_insane_language_consequence_follows_75` |
| `test_talent_roll_options.py` | `test_w2_constitution_and_sense_of_direction_keep_their_part_line` | `test_constitution_and_sense_of_direction_keep_their_part_line` |
| `test_talent_roll_options.py` | `test_w3_beady_eye_buttons_name_the_part` | `test_beady_eye_buttons_name_the_part` |
| `test_talent_roll_options.py` | `test_w4_who_applies_follows_participation` | `test_who_applies_follows_participation` |
| `test_talent_roll_options.py` | `test_w5_offers_follow_the_rules_in_force` | `test_offers_follow_the_rules_in_force` |
| `test_talent_roll_options.py` | `test_w7_a_held_talent_is_found_by_key_or_name` | `test_a_held_talent_is_found_by_key_or_name` |
| `test_talent_roll_options.py` | `test_w8_apply_after_a_cancelled_luck_prompt_clears_the_text` | `test_apply_after_a_cancelled_luck_prompt_clears_the_text` |
| `test_talent_roll_options.py` | `test_w10_keeper_record_names_declared_parts_and_replacements` | `test_keeper_record_names_declared_parts_and_replacements` |
| `test_wound_recovery.py` | `test_b14l_a_keepers_press_is_the_players_roll_and_7e_stays_conscious_with_luck` | `test_a_keepers_press_is_the_players_roll_and_7e_stays_conscious_with_luck` |
| `test_wound_recovery.py` | `test_b14l_luck_on_the_weeks_recovery_roll_heals_by_its_final_result` | `test_luck_on_the_weeks_recovery_roll_heals_by_its_final_result` |
| `test_wound_recovery.py` | `test_b15j_an_augmented_use_is_compared_twice_and_costs_a_sane_hero_one_sanity_once` | `test_an_augmented_use_is_compared_twice_and_costs_a_sane_hero_one_sanity_once` |
| `test_wound_recovery.py` | `test_fx15c_an_augmented_use_fails_on_neither_number_and_its_sanity_is_written_before_the_post` | `test_an_augmented_use_fails_on_neither_number_and_its_sanity_is_written_before_the_post` |
| `test_pulp_data.py` | `test_validate_reports_only_lane_b1_keys` | `test_validate_reports_only_pulp_skill_keys` |
