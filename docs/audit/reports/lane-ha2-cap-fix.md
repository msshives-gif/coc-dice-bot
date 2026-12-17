REPORT LANE HA2

Worktree <repo> (lane-r, base 0113735). Nothing committed, nothing staged; the bot was not started. Final suite: 1054 passed, 9530 subtests, 90.2 s, exit 0, within the 150 s budget. The base had 1028 tests; the +26 are all new tests in tests/test_lane_ha.py.

Before fixing anything, I reproduced every finding by running it. The probes are in <scratch>/ha2-pins (probes_ha2.py, probes2_ha2.py, probe*.log). I could not reproduce none of them. The before → after results are listed per item.

1. ITEMS

Z1 Taking away is always possible. DONE.
- Repair: when the Keeper lowers the number, the hero can still remove talents. A new set that adds nothing to the creation talents already held is accepted whatever the number. A set that adds anything is judged as before.
- Where:
  - cocbot/pulp/service.py set_creation_talents: the removal test sits at the talent_too_many check.
  - apps/discord_bot/pulp_creation_views.py TalentsStepView: each list's max_values is max(n, talents held in that list). A list is disabled only when n == 0 and it holds none, so at 0 with nothing held it is as before.
- B Major 1 reproduced:
  - Service: 3 held, Keeper sets 1, removing one was refused with "At most 1 talents may be chosen."
  - Step: clearing the Physical list was refused the same way.
  - At 0, all four lists were disabled.
  - After the fix: the removal is saved, and at 0 the lists holding talents are enabled.

Z2 Lists of skills over a cap are bounded. DONE.
- Repair: there is now ONE place for these lists, cocbot/occupations/rules.py:
  - over_cap_list names at most 8 skills, then "and N more" (Chinese: "，另有 N 项"). It is built as nested Msgs, so it renders in the reader's language and keys are localized when shown.
  - fit_over_cap_list is for places with a hard length: as many names as fit, then the count, never a cut word.
- Users of it:
  - check_creation: the skills over the cap are now ONE error, ha_over_cap_review, naming the cap, the campaign, up to 8 skills with values and "and N more", then "Lower their points". It still blocks Finish.
  - CampaignService: _cap_over feeds both the join note (_cap_note) and _activate's history reason, which is fitted to 200 characters with the new string ha_join_over_cap_history.
- Reproduced:
  - B Major 2: the history reason was cut at 200 in "First" with no count. Now it is 178 characters and ends "... and 6 more".
  - B Major 3: the request embed description was 4689 > 4096. Now it is 854.
  - B Major 4: 19 separate cap errors; the Review text was clipped at 4000; the bilingual Finish refusal was 5502 characters. Now: 1 error, Review text 764, refusal 461.

Z3 A finished hero is not governed by creation rules. DONE.
- cocbot/campaigns/creation.py talents_in_force: a non-draft returns its own stored creation_talents. This also covers /pulp table random_talents.
- With the number 0, the table says so: new string ha_table_random_zero, in cocbot/ui/pulp_text.py random_talents_groups when wanted == 0.
- cocbot/characters/service.py _finalize: ha_warn_ruleset is stored as ha_note_ruleset. It names the campaign and its ruleset and no control.
- Reproduced:
  - A Minor 2: the finished hero gave 1 with 3 stored. Now 3.
  - A Minor 4 / B Minor 6: the stored note text contained "**Rules**", "**Switch**" and "(**Campaign**)". Now it is the new wording.

Z4 The instructions say the number in force. DONE.
- pc_created_pulp now takes {knacks}, from new strings ha_knacks_0..4. At 2, the text reads as before.
- The archetype preview uses talent_rule_text(n): ha_talent_rule_0 / ha_talent_rule_1 / pc_talent_rule. Its n is the draft's number (talents_number(inv, conn)).
- New helpers talent_rule_text and knacks_text in pulp_creation_views.py; BioModal.created_message in views.py.
- I also made the preview's "Must include" use pulp_rules.required_talents(shown, n), so at 0 it names no required talent. That makes the section 7 line "the archetype preview describes Cold Blooded's required talent even when ... 0" false, so I removed it.
- Reproduced B Minor 1: the created message said "two special knacks" and the preview said "Choose 2 talents." at campaign number 3. Now "three special knacks" and "Choose 3 talents."

Z5 The Campaign control. DONE.
- Choices step (B Minor 2, reproduced: the footer had no campaign line): creation_views._base_embed takes a footer_code. The Choices step passes footer_choices instead of overwriting the footer, so the campaign line stays.
- Select over 24 (B Minor 3 / A Note 9 second half, reproduced: Night30 was not preselected):
  - New campaign_choice_views.shown_campaigns always includes the draft's own campaign when it is choosable.
  - New line ha_campaign_more_hidden gives the number left out.
  - A campaign the player may not choose here is still not in the select; the "unlisted" line covers it, as before. That is my reading of "always".
- Back (B Minor 4, reproduced: "Only Pulp heroes have archetypes and talents."): CampaignChoiceView._back falls back to the sheet editor when render_options refuses.
- No Campaign button (B Note 1 / A Minor 3, reproduced: the button showed with nothing to choose):
  - New campaign_choice_views.campaign_control_shown returns true for a draft made for a live campaign, or when the player has a choosable campaign here.
  - It is used by EditorView (a DB read in __init__, so it holds for every constructor) and by render_options/PulpOptionsView (new campaign_button parameter).
  - tests/test_creation_flow_ui.py is restored to a44feb6 exactly. The case with a campaign is authored in test_lane_ha.
- Typed name (A Note 9, reproduced: "alpha" was refused): plan_creation accepts a case-insensitive exact match of exactly one choosable name, after the id lookup.

Z6 Small rules. DONE.
- Mythos (A Note 5, reproduced: "Cthulhu Mythos 85" was listed): _cap_over excepts CTHULHU_MYTHOS.
- Campaign gone or archived at submit (A Note 6 / B Note 2, reproduced: Conflict "You already have an investigator named 'Ghost'"):
  - BioModal.apply checks campaign_for_creation first. If it is gone or archived, the draft is created with no campaign.
  - created_message then says so, with new string ha_created_gone. The create command passes campaign_name to the form for this.
- allocation_error (A Note 8): I removed the lowering condition and the old_points parameter, and its two callers in occupations/service.py reconcile no longer pass it.
  - Unreachability is the first builder's and review A's finding. My evidence: removing it changed no test.
  - Converting over the cap stays refused (existing test_7e_converting_a_hand_entered_value_follows_the_cap).
- /character allocate in Chinese (B Minor 5): reproduced with the cap input and with a44feb6-style input (Library Use 99 occupation points, no campaign). Both answered in English.
  - Cause: BatchRejected joins several errors into English text in its constructor, and the command passed that to reply_error. The forms render result.errors one by one.
  - Fix, local to the command: apps/discord_bot/characters_cog.py allocate catches BatchRejected with more than one error and renders each in the reader's language. Nothing was added to section 7.

Z7 Tests for what the first review showed untested. DONE. All 8 planted mistakes fail a new pin (section 2).

Z8 Docs. DONE.
- docs/PULP.md "Making a character for a campaign":
  - typed name; campaign closed before the form comes back;
  - when the Campaign button shows; the select always holds the draft's own; the hidden count; Back's fallback;
  - one bounded Review error; the 8+count lists and the 200-character history line; Mythos excepted;
  - the stored ruleset note's wording; a finished hero's own talent number, and 0 saying so;
  - the number in the instructions; talent removal down to a lowered number.
- docs/PULP.md section 7:
  - the 24-campaign line now notes the hidden count and that the draft's own campaign is always shown;
  - new line (A Note 7): once a cap other than 80 is set, older code cannot read that campaign's rules, so rolling back needs the caps set back to 80 first (earlier rules versions keep the setting);
  - two talent lines removed because they are no longer true: "the archetype preview describes Cold Blooded's required talent even when ... 0" and "lowering a hero's talents setting to 0 keeps talents already chosen; remove them while the setting still allows the menu".
- docs/CAMPAIGNS.md: Mythos exception, the bounded list and history, the typed name.
- docs/MANUAL_TESTING.md, section rewritten (B Minor 7):
  - every step that views or edits names its investigator (Bea, Cal, Dee, Eve, Fay, Hal, Ian, Plain);
  - new steps for: no Campaign button before campaigns exist, typed name, Choices footer, the bounded Review error, Back after a switch, talent removal at 1 and 0, the finished hero's random talents, and the join note bounded on every path;
  - a closed-campaign step was not reproducible in Discord (there is no archive or delete command), so the manual says the suite covers it.
- No rulebook wording.

New strings, all in the lane Ha block of cocbot/i18n.py with English and Chinese: ha_list_item, ha_list_join, ha_list_more, ha_list_count, ha_join_over_cap_history, ha_note_ruleset, ha_knacks_0..4, ha_talent_rule_0/1, ha_campaign_more_hidden, ha_created_gone, ha_table_random_zero. ha_over_cap_review has new wording. pc_created_pulp gains {knacks} in both languages.

2. PINS AND PLANTED MISTAKES
Scratch copy: .../scratchpad/ha2-pins/copy. One mutation at a time, then tests/test_lane_ha.py -k <item>, then the file restored. Every planted mistake made its pin fail.

Z1:
- Pins: DiscordTests.test_z1_three_talents_come_down_to_a_lowered_one_through_the_step, test_z1_..._lowered_zero_through_the_step, Ha2ServiceTests.test_z1_a_pure_removal_is_accepted_whatever_the_number.
- Plant: removal exception dropped in the service → 3 failed.
- Plant: step back to max_values = n and disabled = (n == 0) → 1 failed (the zero test).

Z2:
- Pins: DiscordTests.test_z2_a_long_join_note_fits_every_place_it_goes; test_z2_review_and_the_finish_refusal_are_bounded; Ha2ListTests (nine names eight and "and 1 more"; eight are all named; hard length).
- The long-note pin: 60 Language specializations at 85, cap 80, 80-character campaign names, bilingual. It covers the direct-join reply, the request reply, the request screen through check_embed_limits, the approve reply, the /keeper invite reply and all three history lines: at most 200 characters, whole names, ending "and N more", names + N = 60.
- The Review pin: 20 authored skills at 31 under a cap lowered to 30. It checks one error with 8 named and 12 more, the Review screen in en/zh/both through the limit checks, Finish disabled, and a bilingual refusal of at most 2000 characters.
- Plant: list unbounded → 4 failed.
- Plant: history cut at 200 → 2 failed.
- Plant: Review error names all skills → 1 failed.

Z3:
- Pins: DiscordTests.test_z3_random_talents_take_the_number_in_force (through PulpCog /pulp table, as the acting hero); test_z3_the_stored_ruleset_note_names_no_draft_control (sheet field, en and zh, exact text, no **Rules**, **Campaign**, **Switch**); Ha2ServiceTests.test_z3_a_finished_heroes_number_is_its_own.
- Plant: status check removed from talents_in_force → 2 failed.
- Plant: note stored in the draft wording → 1 failed.
- Plant: zero shows only the heading → 1 failed.

Z4:
- Pin: DiscordTests.test_z4_the_created_message_and_the_preview_say_this_drafts_number, with subtests for n = 3, 1, 0 in en and zh, plus no campaign = "two special knacks".
- Plant: preview uses the archetype's count → 3 subtests failed.
- Plant: created message always says 2 → 3 subtests failed.

Z5:
- Pins: test_z5_the_choices_step_keeps_the_campaign_line; test_z5_the_select_always_holds_the_drafts_campaign (30 campaigns; Night30, Night01 and Night25 each preselected; "6 more ..."; limits); test_z5_back_goes_to_the_editor_when_pulp_options_are_gone; test_z5_no_campaign_to_choose_no_campaign_button (authored rows with and without a campaign; Finish last); test_z5_a_campaign_typed_by_name.
- Plant: Choices footer overwritten → 2 subtests failed.
- Plant: current campaign not kept in the select → 2 subtests failed.
- Plant: hidden count dropped → 3 subtests failed.
- Plant: Back with no fallback → 1 failed.
- Plant: button always shown → 1 failed.
- Plant: typed name always refused → 1 failed.
- Plant: typed name takes the first of several → 1 failed.

Z6:
- Pins: Ha2ServiceTests.test_z6_the_join_note_leaves_out_cthulhu_mythos; DiscordTests.test_z6_a_campaign_closed_before_the_form_comes_back (archived and gone); test_z6_allocate_with_two_errors_answers_in_the_readers_language (with the cap and a44feb6-style; exact Chinese text).
- Plant: Mythos counted → 1 failed.
- Plant: no check at submit → 2 subtests failed.
- Plant: allocate joins the errors in English → 2 subtests failed.
- Plant: cap check removed from allocation_error → 1 failed (existing test_7e_converting_a_hand_entered_value_follows_the_cap).

Z7, the 8 untested mistakes of review A:
- Note dropped on the approve and invite paths:
  - Pin: Ha2ServiceTests.test_z7_the_join_note_is_kept_on_the_approve_and_invite_paths, exact history text.
  - Planted (note only when actor == player) → 2 subtests failed, plus test_z2_a_long_join_note_fits_every_place_it_goes.
- random_talents reading the own number for a draft made for a campaign:
  - Pin: test_z3_random_talents_take_the_number_in_force.
  - Planted (inv.creation_talents in pulp_cog) → 1 failed.
- Finish WITH an occupation not storing the number:
  - Pin: test_z7_finish_with_an_occupation_stores_the_campaigns_number.
  - Planted (**talents removed on the occupation path) → 1 failed.
- Ruleset warning dropped from the notes at Finish:
  - Pin: test_z3_the_stored_ruleset_note_names_no_draft_control.
  - Planted (filtered out) → 1 failed.
- "Unlisted" line never shown:
  - Pin: DiscordTests.test_z7_the_unlisted_line (another server and a direct message).
  - Planted → 2 subtests failed.
- Review ignoring archetype points:
  - Pin: test_z7_review_counts_archetype_points_as_points (climb base 20 + 70 archetype points → ('climb', 90, 80)).
  - Planted → 1 failed.
- Note listing a skill over the cap only through its base:
  - Pin: test_z7_the_join_note_skips_a_skill_over_the_cap_only_through_its_base (Language (Own) 85 = EDU).
  - Planted → 1 failed.
- ON DELETE SET NULL removed from 107:
  - Pin: test_z7_a_deleted_campaign_row_leaves_no_campaign (real DELETE with foreign_keys ON; the investigator's rev is unchanged).
  - Planted in data/sql/107 of the copy → 1 failed.
- 107 itself is unchanged, and 100-106 are untouched.

3. EXISTING TESTS CHANGED
- tests/test_creation_flow_ui.py: restored byte for byte to a44feb6 (the brief's Z5). git diff against a44feb6 is empty.
- tests/test_lane_ha.py (lane Ha's own tests):
  - cap_errors now reads the single bounded cap error through a new helper, listed(), which walks the message's parts. The hand-written expectations are unchanged.
  - JoinNoteTests compares str(skills) instead of skills["en"], because the list is now a Msg.
  - Everything else in the file is new.
- No other test file changed. tests/test_lane_r.py needed nothing: I added no writer, screen or form, and its tests are green.
- Suite: 1054 passed, 9530 subtests, 90.2 s.

4. STOPS, UNCOVERED, LIMITS, JOBS, DENIALS
- Stopped on nothing.
- No new table, column, command or play-side read.
- Helpers added (each is an implementation of a rule the brief names, not an extra check):
  - over_cap_list and fit_over_cap_list (the Z2 "one place");
  - campaign_control_shown and shown_campaigns (Z5);
  - talent_rule_text and knacks_text (Z4).
- Judgment calls:
  - Z5 "always contains the draft's current campaign" applies when that campaign is choosable here. An unchoosable current campaign is still left out of the select and explained by the unlisted line, as before.
  - The Z1 step also enables a list holding a talent at n=0 while the other lists stay disabled.
- UNCOVERED, no test reaches these:
  - the Chinese meaning of the new strings, beyond the catalogue scans and the exact-text Chinese assertions in the Z3, Z4 and Z6 pins;
  - a real Discord client, with select-default behaviour on a re-pick;
  - the manual checklist, which was not walked.
- Limits written to docs: the PULP.md section 7 rollback line. Two section 7 talent lines were removed as no longer true.
- Long-running jobs: none. Each full run took about 90 s, and every call stayed under 270 s.
- Denials: none.
- Scratch files kept in .../scratchpad/ha2-pins: the probes, the copy and logs. Nothing in them needs keeping.
- For the dispatcher: commit the worktree, then run the closing review.
