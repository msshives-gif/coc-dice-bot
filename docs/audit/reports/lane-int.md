# Lane INT report: integration pass (fix round 1 on the Discord layer)

Builder: lane INT (synchronous run). Base: 9ef17ab (main). Nothing committed. The only builder in the tree.
Review thread read first: docs/audit/reports/fix-round-1.md; then lane-fix1.md "For the Discord layer", lane-c2-play-ui.md section 8,
lane-c1-creation-ui.md A1-A4, docs/PULP.md. Functions were read before being called.

**Status:** items 1-15 done. Items 2 and 10 were finished after the dispatcher's two grants (section 9): characters/service.py for a
switch preview, and the pulp_events.kind CHECK in data/sql/100_pulp.sql for 'heal'. No other item needed a preview-style split of an
existing service method.
**Tests:** final run over the 15 named files plus test_service.py and test_migrations.py: 395 passed, 2414 subtests, 0 failed.
The dispatcher's red test is fixed by updating its expectation (section 6, updated in section 9).

## 1. Build statement (written before editing)

What: put the fix round's service results on screen and remove the presentation layer's own rule logic. Per item:

| Item | Class | Population | Repair | Authored source of the expected value |
|---|---|---|---|---|
| 1 FX1 | A screen that decides core provenance itself | every set_archetype caller in apps (ArchetypeStepView.take; the editor's Archetype button opens the same step), the re-roll button, the archetype step on re-entry, Review | take() uses core_unrolled/core_reroll/previous_core; re-roll calls InvestigatorService.reroll_core; the step also offers the re-roll while rules.core_problem is not None; Review shows core_below_range (built from CreationCheck.core_problem) | PULP.md 1.3 ((1D6+13)x5, 70-95; 3D6x5 standard) |
| 2 FX2 | Switch screens that describe the old (keeping) behaviour | RulesetView confirm text, its result | switch_ruleset; result lists the returned codes; confirmation lists the service's documented cleared set (A1) | RulesetSwitch docstring (the service's contract) |
| 3 FX3 | Ruleset gate invisible or unreadable | /keeper rules, /campaign info, /campaign join, the Keeper's request screen and Approve, /keeper invite (approves a pending request), error_text for the three ruleset messages | other_rulesets option; info line; join_warnings shown at all four places; ruleset codes rendered as names (readable_rulesets) | review thread FX3 |
| 4 FX6 | Rules screen that guessed Luck spending | /keeper rules | note when Luck spending came on without the Keeper setting it; C2 hint removed | book p. 60 via PULP.md 2.1 |
| 5 FX7 | Sequence not offered; refusal decided in the view | stay_conscious result; scratch confirmation | NextRoundView (same confirm/request-id flow); scratch refusal comes from PulpService.preview | PULP.md 2.6 (1, 2, 4) |
| 6 FX8/FX9 | Per-hero settings not reachable; talent count from the archetype | Pulp options, talents step (save, Roll randomly, select limits, resume), /pulp table random talents | options hold low-pulp switch and talents 0-4 (drafts; finished: disabled/hidden + reason); talents_number = inv.creation_talents; no allowed=; random rolls the open places, excluding held talents; /pulp table uses the acting hero's number, else 2 | PULP.md 1.8, 1.20 |
| 7 FX4/5/10/11 | New codes shown without a next step | reconcile_first (archetype points, talents), below_base_arch (reconcile), skill_not_in_ruleset (/character skill), pulp_age_range (BioModal), warn_psychic_* (Review) | catalogue texts say what to do; each shown where it arises (they already reached the screen through reply_error/review_text) | review thread |
| 8 FX15 | Basic sheet finishes silently | EditorView finish for a Pulp draft without an occupation | second click required, text names what is not checked and how to run the full steps; the finished message repeats it | review thread FX15 |
| 9 C2 A1 | Rule logic duplicated in pulp_text | six Luck actions | PulpService.preview + shared _*_terms used by both preview and action; confirm_text renders the preview | the action's own terms |
| 10 C2 A3 | Healing arithmetic in apps | /pulp heal | NOT DONE (A2) | |
| 11 C2 A7 | apps calls private names | PulpService._resolve, dice._rng, pulp_data._raw (in apps) | PulpService.acting_hero, dice.current_rng, rules.talent_table_order | |
| 12 C2 A5 | Wrong wording for read-only commands | /pulp wound, /pulp talents | pp_readonly_campaign_channel | |
| 13 FX16 | Doc statuses and stale paths | PULP.md table; committed files naming docs/audit/ | rows corrected, mixing section, p. 60 line; 5 references replaced | review thread FX16 |
| 14 | Manual test order | MANUAL_TESTING.md Pulp section | one session in order with expected results | |

Members not covered: the two upstream CampaignService._campaign calls in apps (A5); pulp_text (cocbot/ui) still reads data._raw for table names (not apps).

## 2. Baseline

docs/audit/mechanics-baseline.md at 28dc1fe. I relied on lane reports and the code more than on the baseline; traces used: T3 (investigator fields, set_skill source), T4 (creation flow, check_for, finalize), T6 (CampaignRules, set_rules). Not re-verified individually.

## 3. Baseline gaps

- **G1.** reconcile's below_base_arch cannot be reached by any current writer: allocate_archetype refuses over an unreconciled value (occupations/service.py:614-617) and set_skill refuses during occupation creation (characters/service.py:467). Only legacy data reaches it; my test plants it with SQL, as test_pulp_fixes.py:296 does.
- **G2.** The ruleset messages carry raw codes ('pulp', 'coc7e') as parameters (campaigns/service.py _ruleset_gate, join_warnings, set_rules), so every screen rendered "plays pulp". Fixed in presentation (cocbot/ui/pulp_text.py readable_rulesets, used by apps/discord_bot/views.py error_text and notes_text).
- **G3.** A luck_cap set on a standard 7e campaign applied to rolls (rolls/rules.py:103) but rules_summary hid it (keeper_text.py rules_summary returned only the core for 7e). Fixed with one line (pp_rules_cap_house), since PULP.md 2.20 now states it.
- **G4.** The talents step used the archetype's talent_count (pulp_creation_views.talents_number) while the service uses Investigator.creation_talents; with a setting other than 2 the step and the service disagreed. Fixed (item 6).

## 4. Usage evidence

None exists. Would have informed: A1 (whether players need a per-hero preview of a switch), item 8's two-click confirmation, and whether the next-round button belongs on the private message (chosen) or the public post.

## 5. Regime coverage

- **coc7e outside a campaign:** the switch confirmation (to Pulp) and its result; skill_not_in_ruleset text; basic-sheet finish unchanged (one click, no Pulp line). Pulp commands still refuse politely.
- **pulp outside a campaign:** archetype/core re-roll, options (talents 0-4, low-pulp), talents step, Roll randomly, previews of the six spends, next-round button, read-only wording does not apply (no campaign), basic-sheet two-click finish.
- **Inside a campaign:** /keeper rules other_rulesets and FX6 note; /campaign info; join (refusal and notes), Keeper request screen and Approve, /keeper invite approving a request; previews use the campaign values and profile (acting_hero is the actions' own resolution); read-only wording for a Keeper or non-member in the campaign channel; the 7e house-rule cap line.

## 6. Verification

Command (repo root): `.venv/Scripts/python -m pytest tests/test_pulp_actions.py tests/test_pulp_creation.py tests/test_pulp_data.py tests/test_pulp_discord_creation.py tests/test_pulp_discord_play.py tests/test_pulp_discord_integration.py tests/test_pulp_engine.py tests/test_pulp_fixes.py tests/test_pulp_storage.py tests/test_discord_layer.py tests/test_creation_ux.py tests/test_roll_discord.py tests/test_keeper_discord.py tests/test_m2_ux.py tests/test_campaigns.py -q`
Result: **348 passed, 2384 subtests passed, 0 failed** (about 60 s). The new file alone: 22 passed, 53 subtests.

**Fail-before.** tests/test_pulp_discord_integration.py run against `git archive HEAD` in a scratch copy: 32 failures (tests and subtests). Passing at base: test_fx7_scratch_at_full_hp_is_refused_with_the_service_answer (C2 had already adapted; characterization pin), and the reconcile_first, below_base_arch and zh age subtests (those texts already reached the screen).
**Mutations** (scratch copy of the working tree, one at a time, -k on the named test): take() ignoring core_reroll; Roll randomly without exclude; error_text without readable_rulesets; FX6 note removed; next-round view dropped; FX15 confirmation removed; read-only branch removed; preview cost +1 in _scratch_terms. Every one failed its test.

**tests/test_pulp_discord_integration.py (new)**

| Test | Pins | Expected value from |
|---|---|---|
| test_fx1_moving_the_core_offers_a_core_only_reroll_of_both | DEX flagged; core moved to APP offers "Re-roll APP and DEX"; dice 2 then 3,3,3 give APP 75, DEX 45, nothing else moves; same core again offers nothing | PULP.md 1.3 |
| test_fx1_reroll_is_the_service_not_the_view | no roll_characteristic( in pulp_creation_views; _reroll calls reroll_core | C1 A3 |
| test_fx1_core_value_no_core_roll_gives_is_shown_on_the_step_and_in_review | STR 60 for Beefcake: step text and re-roll button; Review text with 70 and 95 (en, zh), finish disabled; control STR 80 | PULP.md 1.3 |
| test_fx2_switch_result_lists_what_was_cleared | "Cleared: characteristics, Luck, archetype and core characteristic, talents"; state cleared | switch_ruleset codes |
| test_fx2_confirmation_names_every_code_the_service_documents | CLEARED_CODES equals the RulesetSwitch docstring list; each has text | service contract |
| test_luck_cap_house_rule_shows_in_a_standard_campaign | "(house rule)" with cap 10; none with 0 | PULP.md 2.20 |
| test_fx3_keeper_rules_shows_and_sets_other_rulesets_and_info_says_so | shown, set on and off, info line | FX3 |
| test_fx3_join_refusal_reads_clearly_and_warnings_reach_player_and_keeper | refusal with names and the command (en, zh), no raw code; notes on join, request screen, Approve, /keeper invite; rules_ruleset_mixed readable and nothing changed | FX3, FX9 |
| test_fx6_switching_to_pulp_says_luck_spending_is_on | note on the move; none on later edits or with explicit luck_spending; old hint gone | p. 60 |
| test_fx7_stay_conscious_offers_the_next_round_at_the_service_cost | 2 Luck then 4; other user refused; prompt "Luck 49 − 2 = 47"; replay changes nothing | PULP.md 2.6 |
| test_fx7_scratch_at_full_hp_is_refused_with_the_service_answer | no buttons, "maximum hit points (24)", no event | PULP.md 2.2, FX7 |
| test_fx8_fx9_options_hold_both_draft_settings | 0-4 select, default 2, set 3, 5 refused; finished: no select, switch disabled, reason | PULP.md 1.19, 1.20 |
| test_fx9_talent_step_uses_the_hero_setting_and_rolls_only_open_talents | setting 3 shown; button counts open places; held Keen Vision and Alert re-rolled; result keen_vision, hardened, resilient; full: disabled + message | PULP.md 1.8, 1.20; talents.json (table, roll) |
| test_fx9_table_random_talents_follow_the_acting_hero | 3 rolled for a hero set to 3, held talent skipped; 2 without a hero | C2 A9 |
| test_new_warnings_and_refusals_are_shown_where_they_arise_in_both_languages | warn_psychic_many/route in Review; reconcile_first via archetype-point form and talents; below_base_arch via reconcile; skill_not_in_ruleset via /character skill; pulp_age_range via create; en and zh | catalogue text (actionable part) |
| test_fx15_basic_sheet_finish_says_what_is_not_checked | first click warns and keeps draft; second finishes with the line; 7e control one click | FX15 |
| test_preview_is_the_plan_the_action_executes_and_writes_nothing | for all six kinds preview cost/Luck after = action's; no rows, Luck unchanged; refusal codes equal for scratch and avoid_death | C2 A1 |
| test_confirmation_text_holds_no_rule_logic | no raise/R. in confirm_text; _need/_hp gone | C2 A1 |
| test_apps_call_no_private_name_of_another_module | regex scan of apps/discord_bot; only the two upstream _campaign calls allowed | C2 A7 |
| test_read_only_commands_get_read_only_wording_in_a_campaign_channel | wound, talents read-only text; scratch control | C2 A5 |
| test_no_file_refers_to_docs_pulp | no .py/.sql/.md/.json under apps, cocbot, data, tests, docs (except docs/pulp) names docs/audit/ | FX16 brief |
| test_every_lane_key_renders_in_both_languages | every key in the lane block: same placeholders, Chinese present, renders in en/zh/both | i18n rule of test_m2_ux |

**Edits to existing Pulp tests (behaviour changed on purpose):**
- tests/test_pulp_discord_creation.py test_ruleset_switch_confirmation_says_what_changes (the dispatcher's red test): no longer expects "HP max 12 → 24" or "kept but ignored" (FX2 clears the characteristics and the Pulp state); now expects the rule lines, "The switch clears", "Cleared: characteristics, Luck" after confirming, and nothing listed on the way back.
- same file, test_talent_screen_tables_required_talent_and_random_roll: the replace-with-confirmation flow is gone; with two of two chosen the button is disabled, cleared first, then rolled (FX9).
- same file, test_low_pulp_switch_shows_the_rule_and_its_arithmetic: the disabled case is now a finished hero (FX8: drafts only), not a draft in a campaign.
- same file, test_every_new_screen_within_limits_in_every_language: reroll=True became reroll=("DEX",) and a moved-core screen; the confirm_random screen no longer exists.
- tests/test_pulp_discord_play.py test_keeper_rules_and_campaign_info: the C2 hint is removed (FX6), so it asserts its absence.
- Docstrings only: tests/test_pulp_actions.py:3, tests/test_pulp_discord_play.py:3, tests/test_pulp_fixes.py:1 (docs/pulp references, item 13).
- No non-Pulp test edited; no whole-catalogue total changed in a non-Pulp test.

**UNCOVERED:**
- archetype_step when core_reroll holds only the old core (new core without a value): no re-roll offered; not pinned.
- NextRoundView on a replayed press (the private message shows no button on a replay): not pinned.
- `/keeper invite` approving a request when the pending investigator was archived meanwhile (notes skipped): not pinned.
- Discord limits of NextRoundView and of the request screen with notes: not checked by a limits test (single button; text clipped to 2000).
- The talents select disabled when the setting is 0: not pinned.
- 'both' language rendering of readable_rulesets in error_text: rendered through localize, not pinned separately.

## 7. Changes

- apps/discord_bot/pulp_creation_views.py: :61 talents_number (hero setting); :74 resume uses it; :127 archetype_step (reroll, previous_core, core_problem); :247 take; :266 _reroll via reroll_core; :316 _tables via rules.talent_table_order; :325 talents_step; :352 TalentsStepView (open places, held); :406 set_creation_talents without allowed; :415 _random; Pulp options :572-640 (render_options reason line, PulpOptionsView talents select, drafts only, set_talents); :674 CLEARED_CODES, CONDITIONAL_CODES; :679 cleared_text; :684 render_ruleset; :721 _confirm via switch_ruleset. _hp_max_under and the dataclasses import removed.
- apps/discord_bot/pulp_views.py: :28 rng via dice.current_rng; :44 confirm_then_post after=; :78 start_spend (preview); :118 NextRoundView.
- apps/discord_bot/pulp_cog.py: :16 imports; :85 acting_hero; :92 _refuse (read-only wording); :104 _spend delegates; :180 wound; :235 table random talents; :257 talents.
- apps/discord_bot/views.py: :93 error_text readable rulesets; :308 finish confirm label; :409-426 basic-sheet finish.
- apps/discord_bot/campaign_cog.py: :23 import; :123 info line; :146-156 join notes; :243-262 invite notes; :330/:345/:350 other_rulesets; :357 before; :370-377 rules text (other-rulesets line, FX6 note, old hint removed).
- apps/discord_bot/keeper_views.py: :201-211 request screen notes; :230-241 Approve notes.
- cocbot/pulp/service.py: :115 ActingHero (`_Hero` alias); :126 PulpPreview; :385 acting_hero; :498-556 _*_terms and _outcome; :559 PREVIEW_KINDS; :561 preview; :606 _resilient_points; actions rewritten on the terms; :753 random_talents(exclude); __all__.
- cocbot/pulp/rules.py: :189 talent_table_order (was _talent_table_order); __all__.
- cocbot/mechanics/dice.py: :20 current_rng.
- cocbot/ui/pulp_text.py: docstring; :69 RULESET_PARAMS; :73 readable_rulesets; :86 notes_text; :136 confirm_text(preview); _need/_hp and the per-kind rule logic deleted.
- cocbot/ui/keeper_text.py: :28-29 7e house-rule cap.
- cocbot/i18n.py: block "BEGIN/END lane INT" :1101-1174 (42 keys); edited: pc_ruleset_to_pulp :661, pc_ruleset_to_coc7e :673, core_below_range :1053, skill_not_in_ruleset :1059, join_ruleset_mismatch :1066, join_ruleset_mixed :1071, rules_ruleset_mixed :1077, warn_psychic_many :1088, pulp_age_range :1095; removed: pp_kp_rules_luck_hint, pc_btn_random, pc_btn_random_confirm, pc_random_confirm.
- docs/PULP.md: status legend; rows 1.3, 1.4, 1.14, 1.17, 1.18, 1.19, 1.20, 2.1, 2.2, 2.6, 2.15, 2.20, 2.23; new "Mixing rulesets in one campaign".
- docs/MANUAL_TESTING.md: the Pulp section replaced by "Pulp Cthulhu: one full session" (7 steps and other checks).
- docs/pulp references: cocbot/occupations/catalogue.py:30, data/sql/100_pulp.sql:2, tests/test_pulp_actions.py:3, tests/test_pulp_discord_play.py:3, tests/test_pulp_fixes.py:1.
- tests/test_pulp_discord_integration.py (new); test edits listed in section 6.

## 8. Assumptions, denials, long-running jobs

**Assumptions needing a decision:**
- **A1 (item 2).** No preview of switch_ruleset exists and characters/service.py is outside my grant; computing this hero's list in apps would duplicate the switch's decisions (the class item 9 removes). So the confirmation lists the service's documented set (always: characteristics, Luck, current values, archetype, low-pulp switch, talents setting, talents, archetype points; conditionally: occupation, skills the new rules lack), says only what the hero has is cleared, and the result lists exactly what was cleared. A test pins the list to the RulesetSwitch docstring. The HP numbers were dropped from the confirmation because the switch clears CON and SIZ. Recommended: an InvestigatorService.preview_switch_ruleset (plan step split from the write) so the confirmation can list exactly this hero's items. I asked main for the grant; no answer arrived during the run.
- **A2 (item 10, not done).** PulpService.heal needs a pulp_events row, and pulp_events.kind has a CHECK list without 'heal' (data/sql/100_pulp.sql:122-124), outside my grant; the CHECK sits in CREATE TABLE IF NOT EXISTS, so existing databases would also need a rebuild or a migration. Item left untouched (healing arithmetic still in pulp_cog.heal). Asked main; no answer.
- **A3 (item 1).** Besides the set_archetype result, the archetype step offers the core-only re-roll whenever rules.core_problem reports the core value impossible (below 70), so Review's "re-roll on the Archetype step" has a button behind it.
- **A4 (item 6).** "Roll randomly" adds to the talents already chosen (fills the open places) and no longer replaces them, so C1's replace-confirmation is gone. /pulp table random talents rolls the acting Pulp hero's creation_talents number (the full number, not the open places), skipping talents it holds; 2 for no hero or a 7e hero.
- **A5 (item 11).** apps/campaign_cog.py:146 and apps/roll_views.py:53 call CampaignService._campaign (upstream code, before the fork). A public lookup would be a change to cocbot/campaigns/service.py, outside my grant; the test allows exactly these two.
- **A6 (item 8).** A Pulp basic-sheet finish takes a second click (the warning comes before finishing, so the player can still choose the full steps); the finished message repeats what was not checked.
- **A7 (item 5).** The next-round button sits on the player's private "done" message, not on the public post (the public post is everyone's; the button is owner-only).
- **A8.** The FX6 note fires when Luck spending went from off to on without the Keeper setting it in that command; only the service's move-to-Pulp rule does that.
- **A9.** /keeper rules option name: `other_rulesets` (bool). Its reply always shows the setting.
- **A10.** The 7e house-rule cap line on the rules summary (G3) is a one-line display change beyond the items, made so PULP.md 2.20 is true on screen.

**Other changes in the tree, not mine:** data/pulp/occupations.json and tests/test_pulp_data.py (Laborer and Tribe Member read as "or"; appeared during my run). My test run includes test_pulp_data.py and it passes.

**Denials:** none. No .env file was read, printed or edited.
**Long-running jobs:** none; the longest call was the 15-file pytest run (about 60 s).
**Scratch:** the fail-before copy and the mutation copy were deleted; nothing of value left there.

## 9. After the grants (second part of the run)

**Grants used:** cocbot/characters/service.py (item 2); data/sql/100_pulp.sql, the pulp_events.kind CHECK only (item 10). A1 and A2 above
are resolved by this section; the rest of sections 1-8 stands.

**Item 2.** switch_ruleset is split into a read-only plan (`_switch_plan`, characters/service.py:361) and the write
(switch_ruleset :418, same signature and behaviour; set_ruleset unchanged). New `preview_switch_ruleset(actor, id, ruleset)` (:354)
returns the same cleared codes without writing, with the same refusals (ruleset_draft_only, unknown ruleset, pulp_age_range).
_SwitchPlan :86 and the shared other-ruleset skill query :95. The plan reads with SELECTs exactly what the old code learned from
DELETE/UPDATE row counts; when the occupation goes, only investigator_skills is counted for ruleset_skills, as before (the occupation's
picks and points are deleted first). The confirmation (pulp_creation_views.py:683 render_ruleset) now lists this hero's codes from the
preview, or "clears nothing"; a refusal (e.g. age 12 when switching to Pulp) comes before any button. Keys: pc_ruleset_will_clear
(reworded) and pc_ruleset_clears_nothing (new), i18n.py:1147-1148. CONDITIONAL_CODES removed.

**Item 10.** PulpService.heal (pulp/service.py:688): First Aid, Medicine, natural; personal sheet gets the new HP; in a campaign nothing
changes and the result carries the number (applied False); one pulp_events row; idempotent on request_id; runs through the actions'
_run (hero resolution, Pulp rules required, Luck must be known). New result fields :96-100 (heal_kind, heal_amount, quick_healer,
medicine_success, applied). _apply :463-467: a not-applied heal touches no campaign values and records the sheet's HP as hp_after.
heal_text (pulp_text.py:262) renders the result; /pulp heal (pulp_cog.py:208) calls the service; no healing arithmetic in apps.
data/sql/100_pulp.sql:124 adds 'heal' to the CHECK (CREATE TABLE edited in place, per the dispatcher).

**New and changed tests:**
- tests/test_pulp_discord_integration.py::SwitchPreviewTests::test_preview_equals_what_the_switch_clears: five draft states (7e with
  Accountant kept on the move to Pulp; full Pulp draft with archetype, talents, archetype points, Pulp occupation dropped and Lore points;
  only the two per-hero settings; Pulp draft keeping Accountant with Lore points; same ruleset). For each: the preview writes nothing
  (total_changes and a row snapshot of five tables unchanged, no open transaction), equals the typed expected codes, and equals what
  switch_ruleset then returns. Refusal parity for pulp_age_range and ruleset_draft_only. Expected codes typed from the RulesetSwitch
  contract and the state each case builds.
- tests/test_pulp_discord_integration.py::IntegrationTests::test_fx2_confirmation_lists_exactly_what_this_hero_loses: this hero's list,
  "clears nothing" for a bare draft, pulp_age_range before any button.
- tests/test_pulp_discord_integration.py::IntegrationTests::test_heal_is_the_service_personal_applies_campaign_returns_the_number:
  First Aid die 3: 10 + 3 = 13, one row ('heal', Luck 50/50, HP 10/13), replay changes nothing; natural with Quick Healer and Medicine
  3 + 1 = 4 capped at 24; in a campaign "HP 10 + 2 = 12", campaign HP stays 10, row hp_after 10; no healing(, min( or set_resources in
  the /pulp heal callback. Values: docs/PULP.md 2.15 (and its stated reading of Quick Healer plus Medicine).
- tests/test_pulp_storage.py::PulpEventKindTests::test_every_kind_the_service_writes_is_accepted: the kinds read from the service source
  (_run calls, the per-participant _apply, CAMPAIGN_RECOVERY_KIND) equal the typed set of nine; each inserts; 'cure' is rejected.
- The red test (test_pulp_discord_creation.py::test_ruleset_switch_confirmation_says_what_changes) now expects "**The switch clears:**
  characteristics, Luck" (from the preview), no occupation line, and "clears nothing" on the way back.
- test_fx2_confirmation_names_every_code_the_service_documents no longer checks CONDITIONAL_CODES.

**Mutations (scratch copy, reverted, deleted):** preview not counting talents: caught. heal applied in a campaign: caught. 'heal'
removed from the CHECK: caught. Counting only investigator_skills even when the occupation stays: **not caught** (UNCOVERED below).

**UNCOVERED (additions):**
- The ruleset_skills distinction between "occupation dropped" and "kept" in _switch_plan: in every reachable state a pick or points on a
  skill also has an investigator_skills row (sync_allocated_skills writes it), so the two branches give the same answer; the plan mirrors
  the write anyway.
- heal when the hero's Luck is unknown is refused (pulp_luck_unknown), as every action is; not pinned. Assumption A11 below.
- heal with `extreme` for natural healing is ignored by rules.healing; not pinned.

**Assumptions (additions):**
- **A11.** heal goes through _run, so a hero with no Luck value is refused (pulp_luck_unknown); the row's Luck columns must be non-NULL
  under the existing CHECK, and the grant was for the kind list only.
- **A12.** In a campaign the heal row records hp_after = hp_before (the sheet did not change); the suggested value is in detail_json
  (hp_after field of the result).
- **A13.** preview_switch_ruleset returns the codes only (Tuple[str, ...]), not a RulesetSwitch.

**Denials:** none. **Long-running jobs:** none (longest: the 17-file run, about 60 s).
