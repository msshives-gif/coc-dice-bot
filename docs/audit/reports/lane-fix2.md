# Lane FIX2: closing fix round (CX1-CX16)

Base 5ed0fd5 (README.md edit by the dispatcher left alone). Review thread: docs/audit/reports/fix-round-2.md.

## 0. Repair statement (written before any edit)

For each item: class / population (writers and readers) / mechanism-level repair / catching check / planted violation (not a reviewer input).

| Item | Class | Population | Repair | Catching check | Planted |
|---|---|---|---|---|---|
| CX1 | An idempotency key taken from the button press instead of the prompt, so one prompt can make two changes | confirm_then_post (six Luck spends, Keeper Luck recovery); NextRoundView (a button that opens a prompt: two presses open two prompts); /pulp heal and /pulp recover (keyed on the command interaction, which is the prompt); /pulp talent_add/remove (no key; a repeat is refused by state) | The key is the prompt's: the id of the interaction that opened the prompt (start_spend and keeper_luck_recovery take it from the opening interaction, never from the press). The next-round prompt's key is derived from the prompt that produced it plus the round, so every press of that button reopens the same key. ConfirmView is disabled and stopped on its first press in the Pulp flows; NextRoundView is stopped on its first press | Every confirmation kind: two presses with different interaction ids on one prompt change Luck once; the second press answers with the stored result | halve_sanity with Resilient, ignore_fumble, talent_spend, and two presses of the next-round button |
| CX2 | The Keeper is told an uncapped heal | heal_text (pp_heal_keeper, pp_heal_hp lines); PulpService.heal (the value) | The Keeper line takes the service's capped gain (res.heal); the service's gain is never negative (stored HP above the maximum gains 0) | Campaign heal near the maximum: the Keeper line names hp_max - hp | Stored campaign HP above the maximum: the Keeper line says 0, not a negative number |
| CX3 | Pulp talent-count note applied to a non-Pulp campaign | CampaignService.join_warnings (all activation paths call it) | Count talents only when the campaign's ruleset is Pulp | 7e campaign allowing other rulesets: no talents note; Pulp campaign control: note | Keeper approve path (request, then approve) |
| CX4 | A message silently cut, or English-only data doubled in bilingual mode | /pulp talents, /pulp table, random talents, the talent-spend confirmation and outcome, talent change text, /check bonus and reminder lines, the Keeper recovery table; transports: pulp_cog._send, post_public, confirm_then_post (each sliced [:2000]) | One splitter (pulp_text.split_message: line boundaries, never a cut) used by every Pulp send; lines carrying English-only data render with the English template in bilingual mode (the precedent of the Talents step) | Longest case built from the repository's data for each message, in en and both: every part within the limit, the text whole when the parts are joined, the summary present exactly once | A hero holding all 40 pulp talents and all 19 insane talents, bilingual |
| CX5 | Keeper recovery row whose formula and dice disagree | recovery_table row | Show the Lucky die as its own term in the formula and the dice, and the flat part in the dice, so the terms add up to the gain | For every row the numbers in the dice add up to the gain | A Lucky hero on the 1D10+5 branch |
| CX6 | A talent change after creation with no record | PulpService.add_talent / remove_talent (the only writers after creation); /pulp talent_add, talent_remove | Service refuses drafts (the Talents step owns creation talents); after a change the service writes an audited campaign event in every active campaign the hero plays in; the cog posts the change publicly (under CX7 visibility) when used in a campaign channel | Draft refused; finished hero in a campaign: one campaign event per participation and a post | remove_talent on a draft; a change made from outside the campaign channel still lands in the campaign history |
| CX7 | A Pulp outcome posted publicly in a private-visibility campaign | confirm_then_post (spends, Keeper recovery), /pulp table, talent change announcement | One decision (the campaign's roll_visibility for the acting context) chooses the private reply instead of the public post; history: the existing campaign events, and a 'roll' event for a participant's table roll | Private campaign: no non-ephemeral send; the outcome is in the private reply; campaign history has the event | /pulp table in a private campaign; Keeper recovery in a private campaign |
| CX8 | Summaries too close to the book | talents.json Tough Guy, Fleet Footed; tables.json Hallucination (failed casting), Insane driver | Reworded in our own words, numbers kept | 5-word-window comparison with the book text: no shared 5-word sequence; data length tests | (the four entries are the whole population named) |
| CX9 | /pulp wound fails on stored HP above the maximum; recovery table cut | rules.wound_outcome (every caller); recovery_table send | wound_outcome treats HP above the maximum as the maximum; the recovery table is split (CX4 splitter) | wound with HP above max answers; 30-hero recovery table, bilingual, every part within 2000 | rules.wound_outcome(10, 15, 3) directly |
| CX10 | A skill resolved without the ruleset in force | resolve_check_target (via plan_check: personal, participant, Keeper/non-member in a campaign channel); /check autocomplete; other readers listed in the report | resolve_check_target takes the ruleset in force (the investigator's; without one, the campaign's in a campaign channel, else the default) and answers the 28dc1fe unknown-skill message for a skill that ruleset does not offer; the autocomplete uses the same ruleset function | /check lore, /check 学识 for a 7e hero: the 28dc1fe message; a Pulp hero rolls all 91 skills | Alias 念力 (telekinesis); no investigator in a 7e campaign channel; autocomplete |
| CX11 | "Other rulesets" line shown in a plain 7e campaign | /keeper rules (show and change) | Line only when the campaign is Pulp or the rule is on | 7e: absent; 7e with the rule on: present; Pulp: present | A 7e change (critical_max) |
| CX12 | Core characteristic accepted though not rolled as the core | Writers of a characteristic value or of the core: roll all, core re-roll, entry forms (set_characteristics), ruleset switch, archetype set, change and clear, and the new keep choice; reader: the validated creation check | Stored flag core_pending: set when an archetype/core is chosen or moved over a filled core value; cleared by roll all, core re-roll, an entry that writes the core value, keep, clear archetype, ruleset switch. Validated finishing is refused while pending. A core value outside 70-95 step 5 is a warning naming the dice and quick-fire 90. The below-70 error (core_problem, core_below_range) and its tests are removed | Each writer's effect on the flag; finish refused while pending and allowed after each clearing path; warning for values outside the set | Core moved to a characteristic entered by hand as 95 (a legal value, still pending); 72 is a warning only |
| CX13 | A failed public post reported as posted | confirm_then_post / post_public (every Pulp public post) | On HTTPException the private reply is replaced with a "could not post" notice and the outcome | followup.send raising: the private message says the change was made and holds the outcome, never "posted" | Keeper recovery with a failing post |
| CX14 | Random talent selection that cannot terminate | rules.random_talents (cog /pulp table, Talents step random) | Draw only while talents not held remain; return fewer when fewer remain | 39 held, 2 asked: 1 returned | 40 held: none, no dice drawn; 38 held, 4 asked: 2 |
| CX15 | A required talent shown when none is allowed | talents_step; rules.talent_problems | One rule function (rules.required_talents) used by the check and the screen | Cold Blooded with 0 allowed: no "must include"; with 1: shown | Cold Blooded with 0 after having 2 |
| CX16 | pulp_events accepts half-NULL Luck pairs | 100_pulp.sql CHECK | CHECK: Luck values both NULL or both set, and NULL only for recover_luck_campaign; header note: frozen from first start | Raw inserts: half-NULL refused for every kind; NULL pair refused for an ordinary kind; accepted for the campaign row | luck_before NULL, luck_after 50 for 'scratch'; NULL pair for 'heal' |

## 1. Build statement

What was built: the sixteen closing items, each as a class repair (statement in section 0). Authored sources of truth for expected values:

- Rules and numbers: the book via docs/PULP.md (Luck costs 2.2-2.6, recovery 2.9, healing 2.15, wounds 2.16, core dice 1.3, quick-fire 90 1.18, required talents 1.9, Lore base 01 1.16).
- Behaviour to restore (CX10): cocbot/characters/check_target.py at 28dc1fe, which answers ``Unknown skill or characteristic: `<text>`.`` for a name not among the 85 standard skills (read with `git show 28dc1fe:...`; the line is unchanged at HEAD and the pins type it out).
- Longest cases (CX4, CX9): data/pulp/talents.json and tables.json (40 talents, longest summary 115; 19 insane talents; table entries up to 165 characters), NAME_MAX 64.
- Repair wording: the review thread's items.

Population covered and not covered: see section 0 per item. Not covered on purpose: the creation screens' own clipping (pulp_creation_views `_clip` to 2000/4096) is outside the CX4 population as the thread names it; the archetype preview still describes Cold Blooded's rule ("must take Hardened") because it describes the archetype, not the hero's setting (CX15 covers the hero's Talents step); /pulp heal and /pulp wound replies were private before and stay private.

## 2. Baseline

docs/audit/mechanics-baseline.md (the file is not in commit 28dc1fe itself; read from the working tree). Relied on: T2 (characteristic writers: roll_characteristics as the only roller at the pin), T3 (row mapping and _UPDATABLE in repo_investigators), T5 (/check -> plan_check -> resolve_check_target; the Luck flow), T6 (CampaignRules fields incl. roll_visibility; campaign_view; append-only campaign_events). T7 (skill catalogue 85 -> 91) for the CX10 count.

## 3. Baseline gaps

- T5 does not record the Luck flow's stale-confirmation guard: roll_views.py:132 (`self.version = status.roll.state_version`) and :157-158 (`request_id=interaction.id, expected_version=self.version`). The 7e flow keys on the press too, and relies on the state version to refuse a second charge. For Pulp the thread asks for a prompt key, so CX1 uses the prompt's interaction id (and a derived key for the next-round prompt) rather than adding a state version; same effect (one confirmed prompt, one change) without a new column.
- T5.1 says resolve_check_target takes the base from skill_defs.base; at 5ed0fd5 it also resolved every skill_defs row with no ruleset filter (check_target.py:112), the CX10 defect.
- T6.3 (campaign_view) omits that Investigator.hp caps the stored value at the maximum (models.py:83 `_current`), so /pulp wound through the cog could not receive HP above the maximum; the reported crash was reachable only by calling rules.wound_outcome directly. The class pin is therefore at the rule (tests/test_pulp_fix2.py::WoundTests); the Discord test is a regression guard (it passes at base too).
- T6 lists roll_visibility but not its only consumer, CheckPlan.private (campaigns/checks.py:37); none of the Pulp flows read it (CX7).
- The baseline does not cover the investigators fork columns added by 100_pulp.sql (archetype_key, core_characteristic, low_pulp_hp, creation_talents); CX12 adds core_pending beside them.

## 4. Usage evidence

None exists. No decision needed it; the Keeper-visible choices (A2, A3 below) would be the ones to revisit with real use.

## 5. Regime coverage

- coc7e outside a campaign: /check resolves only the 85 standard skills (CX10); autocomplete lists only them; /pulp commands refuse politely as before.
- coc7e inside a campaign: same skill rule for a 7e participant even in a Pulp campaign that allows other rulesets; a Keeper with no hero rolls under the campaign's ruleset; /keeper rules has no "Other rulesets" line unless the rule is on (CX11); join notes have no talents note (CX3).
- pulp outside a campaign: all 91 skills; Luck prompts keyed on the prompt (CX1); outcomes public as before; talent changes on finished heroes only, private reply, no campaign event.
- pulp inside a campaign: CX1 keys; outcomes follow roll visibility (CX7); talent changes logged in every active campaign and announced in the campaign channel (CX6); Keeper recovery rows add up (CX5) and split (CX9); heal tells the Keeper the capped gain (CX2).

## 6. Verification

Run (Windows, Git Bash): `.venv/Scripts/python -m pytest tests/test_pulp_*.py tests/test_discord_layer.py tests/test_creation_ux.py tests/test_roll_discord.py tests/test_keeper_discord.py tests/test_m2_ux.py tests/test_campaigns.py tests/test_check_target.py tests/test_service.py tests/test_migrations.py -q`

- Before any edit (5ed0fd5 + README): 403 passed, 2414 subtests passed.
- After: **446 passed, 2554 subtests passed, 0 failed** (no subtest failures). +43 = 29 in tests/test_pulp_fix2.py, 13 in tests/test_pulp_fix2_discord.py, 1 added to tests/test_pulp_discord_creation.py; one integration test replaced (below).

Fail-before: the two new files were run against a `git archive 5ed0fd5` copy in the scratchpad. Every catching check failed there (49 tests failed; the subTest-driven ones failed per subtest: every half-NULL insert, every Luck kind's second press, `lore`). Passing at base, as intended: `test_pulp_hero_rolls_all_91` (the keep-91 guard), `test_cx7_control_public_campaign_posts` (control), `test_cx9_wound_above_the_maximum` (regression guard, see section 3). `RandomTalentTests` hung at base (the CX14 infinite loop) and was killed; it passes after.

New tests (expected value source in brackets):

tests/test_pulp_fix2.py
- HealCapTests::test_campaign_heal_reports_the_gap_never_the_roll: campaign HP 23/24, First Aid 3 -> heal 1, Keeper line "add 1 HP" en and zh [2.15; CX2]
- HealCapTests::test_planted_stored_hp_above_the_maximum_gains_nothing: stored 30/24 -> 0, never negative [CX2]
- JoinWarningTests::test_talents_note_only_in_a_pulp_campaign; ::test_planted_keeper_approved_request_in_a_7e_campaign [CX3]
- RecoveryRowTests::test_row_terms_add_up_on_both_branches_with_lucky: 1D10+5 + Lucky (4 + 5 + 7) = +16; 2D10+10 + Lucky = +18; numbers in the dice sum to the gain in en, zh, both [2.9; CX5]
- TalentChangeTests::test_drafts_are_refused_both_ways; ::test_every_active_campaign_gets_an_audited_event (two campaigns, add and remove, history lines en/zh); ::test_control_no_campaign_no_event [CX6]
- WoundTests::test_above_the_maximum_counts_as_the_maximum: wound_outcome(10, 15, 3) -> hurt 10 -> 7; (24, 40, 12) con_roll; (24, 40, 24) dead [2.16; CX9]
- SkillRulesetTests::test_standard_7e_hero_gets_the_28dc1fe_answer (lore, 学识, Lore, 念力, 念动力, clairvoyance, 千里眼, psychometry; control computer use 5) [28dc1fe]; ::test_pulp_hero_rolls_all_91 [T7: 85 + 6]; ::test_no_investigator_uses_the_campaign_then_the_default (default env, 7e campaign, Pulp campaign Lore 01, env pulp) [CX10, 1.16]; ::test_participant_rolls_under_their_own_ruleset [CX10]
- CorePendingTests::test_each_writer (archetype set over filled, same core, entry of another value, entry of the core, move, re-roll, keep, roll all, clear, ruleset switch); ::test_core_chosen_before_characteristics_is_never_pending; ::test_pending_blocks_validated_finishing_whatever_the_value (planted APP 95 typed first); ::test_value_outside_the_core_dice_is_a_warning_only (72, 65, 99 warn; 70, 90, 95 clean; core_problem gone); ::test_keep_needs_a_pulp_draft_with_a_core_value [1.3, 1.18; CX12]
- RandomTalentTests::test_fewer_remain_fewer_returned (39 held -> 1; 40 held -> none, no dice; 38 held, 4 asked -> 2; "Only 2 of the 4") [1.8; CX14]
- RequiredTalentTests::test_required_only_when_a_talent_is_allowed [1.9, FX9; CX15]
- EventCheckTests::test_luck_pairs (half-NULL refused for four kinds, NULL pair refused for heal, values refused for the campaign row); ::test_header_note_says_frozen [CX16]
- MessageSizeTests (en, zh, both): talents list with all 59 talents split, nothing cut, each summary once in both; every table entry one message and summary once; four longest random talents; talent-spend confirmation within 4000 with 64-char hero and 100-char campaign, summary and name once; /check talent lines for every skill <= 1500; 30-hero recovery table split; planted 4500-character line [data/pulp; CX4, CX9]

tests/test_pulp_fix2_discord.py
- test_cx1_second_press_of_any_luck_prompt_changes_nothing: scratch 20, fumble 10, sanity 4 + Resilient 1 = 9, Tough Guy 10, round 1 = 1, cheat death all 60; second press with a new interaction id: "already done", no post; view finished, buttons disabled [2.2-2.6; CX1]
- test_cx1_next_round_button_pressed_twice_charges_once: 60 -> 59 -> 57 (round 2 costs 2, once) [2.6]
- test_cx1_keeper_recovery_pressed_twice_rolls_once: 40 + (5 + 5 + 10) = 60 once [2.9]
- test_cx4_talent_list_is_sent_whole_in_bilingual_mode: 59 talents, several messages, each <= 2000, every summary once [CX4]
- test_cx6_draft_refused_and_campaign_change_announced_and_logged [CX6]
- test_cx7_private_campaign_spend_goes_to_the_player_and_history ("Luck 50 − 20 = 30; 1D6 rolled 4, HP 10 + 4 = 14" privately, one pulp_scratch event); test_cx7_control_public_campaign_posts; test_cx7_planted_table_and_keeper_recovery_in_a_private_campaign (participant roll logged, Keeper roll not, recovery shown only to the Keeper, outside campaigns still public) [CX7]
- test_cx9_wound_above_the_maximum (HP 30 stored, max 24) [CX9 guard]
- test_cx10_check_and_autocomplete_follow_the_ruleset [28dc1fe message; CX10]
- test_cx11_other_rulesets_line_only_for_pulp_or_when_on [CX11]
- test_cx13_refused_post_shows_the_outcome_privately; test_cx13_planted_keeper_recovery_post_refused (Luck 50 + 20 = 70) [CX13]

Added or replaced in existing Pulp files:
- tests/test_pulp_discord_creation.py::PulpDiscordTests::test_cx15_talents_step_shows_a_required_talent_only_when_one_is_allowed [CX15]
- tests/test_pulp_discord_integration.py::IntegrationTests::test_cx12_pending_core_blocks_review_and_an_unusual_value_only_warns (replaces test_fx1_core_value_no_core_roll_gives_is_shown_on_the_step_and_in_review, the below-70 error) [CX12]

Edits to existing tests (all Pulp files; no non-Pulp test was touched, no whole-catalogue total changed):
- tests/test_pulp_fixes.py: CoreProvenanceTests: the below-70 assertions (`core_problem`, `core_below_range`) removed, replaced by pending assertions (CX12, as the brief asks); ManualGateTests award path on a draft now expects `pulp_talent_draft` (CX6).
- tests/test_pulp_creation.py::test_mythos_knowledge_during_creation: remove_talent on a draft now expects the refusal (CX6).
- tests/test_pulp_discord_creation.py::test_sheet_with_four_talents...; tests/test_pulp_discord_integration.py fx9 tests: talents a draft "already holds" are seeded with repo.add_talent (drafts refuse add_talent since CX6).
- tests/test_pulp_discord_play.py: heal at 24/24 now "add 0 HP" (CX2); recovery row "(3 + 7 + 10)" (CX5).
- tests/test_pulp_storage.py: upgrade defaults include `core_pending: 0`.

CX8 check (script, not a test, because the book is outside the repository): 5-word windows of each reworded summary against the whole book text (lower-cased words, apostrophes dropped): Tough Guy 0 shared (106 chars), Fleet Footed 0 (116), Insane driver 0 (151), Hallucination 0 (113); control: the old Tough Guy wording shares 10 windows. Limits 140 / 200 held (test_pulp_data passes).

UNCOVERED (claims no test of mine reaches):
- CX8 has no repository test (book text outside the repo).
- CX14 terminates with probability 1 under real dice (rejection sampling over the remaining talents); the tests use a seeded Random, not an adversarial one.
- That discord.py stops dispatching to a stopped view (CX1 "disabled on the first press") is the library's behaviour; tests call callbacks directly and check is_finished() and disabled flags.
- edit_original_response against real Discord (CX13) is faked.
- Accuracy of the new Chinese strings.
- /check embed total length is bounded by measuring the talent lines (<= 1500), not by building the full embed.

## 7. Changes

- data/sql/100_pulp.sql:8-11 frozen header (CX16); :25-30 `core_pending` column (CX12); :142-144 Luck pair CHECK (CX16)
- cocbot/characters/models.py:49 `core_pending`; cocbot/db/repo_investigators.py:20, :55 mapping
- cocbot/characters/service.py:296-298 entry clears pending; :319 roll all; :350 re-roll; :354-368 `keep_core`; :408 ruleset switch; :572 finalize docstring
- cocbot/pulp/service.py:73 TalentChange.campaigns; :231-239 set_archetype sets pending; :253 clear; :305-322 `_after_creation`, `_log_talent_change`; add_talent :324-351 and remove_talent :353-374 (draft refusal, events); :735 heal gain never negative
- cocbot/pulp/rules.py:11 imports; :130-135 wound clamp; :198-208 random_talents bound; :235-250 talents_in_force, required_talents; :275-281 CORE_VALUES, core_value_unusual (core_problem, CoreProblem removed)
- cocbot/occupations/service.py:27 import; :520 docstring; :548-555 pending error and value warning; cocbot/occupations/rules.py:16, :170 CreationCheck.core_problem removed
- cocbot/campaigns/service.py:417, :422 (CX3)
- cocbot/campaigns/checks.py:20-25, :68-108 `_scope`, `check_ruleset`, `plan_check` (CX10)
- cocbot/characters/check_target.py:17-22 docstring, :33 import, :86 ruleset param, :118-122 ruleset filter (CX10)
- apps/discord_bot/main.py:175-199 autocomplete filtered by check_ruleset (CX10)
- cocbot/ui/pulp_text.py:27-66 MESSAGE_LIMIT, EMBED_LIMIT, split_message, data_lang; data_lang in check lines, talent confirmation, talent outcome, table, random talents, talents list, talent change; :276-290 recovery row terms (CX5); :343-353 random talents "fewer" note; heal Keeper line (CX2)
- apps/discord_bot/pulp_views.py: rewritten top part: :43 private_outcome, :49 send_private, :55 post_public (all parts, returns False on refusal), :67 _close, :75-128 confirm_then_post (prompt key, close on first press, private path, refused-post path), :132-172 start_spend (request_key), :175-195 NextRoundView (derived key, closes), :198-219 keeper_luck_recovery (prompt key, visibility)
- apps/discord_bot/pulp_cog.py:90-108 _send splits, _table_scope; :238-258 table (visibility, history, fewer); :262-282 _pulp_hero returns the acting hero, _talent_changed; talents/talent_add/talent_remove
- apps/discord_bot/pulp_creation_views.py:69 resume at Archetype while pending; :127-170 offer from core_pending (core_problem branch removed); :215-217, :282-292 Keep button calls keep_core; :336 required_talents (CX15)
- apps/discord_bot/campaign_cog.py:372 (CX11)
- cocbot/i18n.py:1052-1080 lane FIX2 strings (core_pending, warn_core_value, core_keep_empty, pc_core_kept, pulp_talent_draft, ev_pulp_talent_add/remove, pp_done_private, pp_post_failed, pp_table_random_fewer, pp_recover_lucky_term); core_below_range and pc_arch_core_problem removed
- data/pulp/talents.json:148 Tough Guy, :460 Fleet Footed; data/pulp/tables.json:245 Hallucination, :380 Insane driver (wording only)
- docs/PULP.md:22 item 1.3; :49-69 mixing note (CX11), skills under each ruleset (CX10), table outcomes (CX1, CX4, CX7, CX13); :93 item 2.19 (CX6); section 7 Known limits (section 6 kept as the counts the tests cite)
- tests: two new files and the edits listed in section 6

## 8. Assumptions, denials, long-running jobs

Assumptions needing a decision:
- A1 (CX12) "written by entry" means the stored core value changes. The entry forms re-submit every prefilled field, so re-submitting the same value does not clear pending; the player uses Keep (or types a new value). Otherwise editing STR on the same form would silently settle a pending DEX core.
- A2 (CX6) The audited event goes to every active campaign the hero plays in, wherever the command is used; the public announcement happens only in a campaign channel. Drafts are refused at the service (both commands, insane talents included).
- A3 (CX7) /pulp table in a private campaign channel is private for everyone there; a history row ('roll', as a private /check) is written only for a participant. Keeper recovery in a private campaign is shown only to the Keeper; the history has each hero's pulp_recover_luck event (none for a hero whose Luck did not change, as before).
- A4 (CX4) In bilingual mode a line carrying English-only data is rendered entirely in English (the Talents step's existing precedent), rather than translating the frame and showing the data once.
- A5 (CX14) The book's dice are kept (duplicates re-rolled), bounded by the number of unheld talents.
- A6 (CX1) The confirmation closes before the service runs, so a refused confirmation (e.g. Luck changed meanwhile) is not retried from the same prompt; the player runs the command again.
- A7 (CX13) /pulp table and talent announcements are the command's own response, not follow-ups; a refused response is Discord's own error and nothing reports it as posted.
- A8 (outside the list, not changed) Avoiding Certain Death with stored campaign HP above the maximum computes min(max, hp + 1D6 + 1), which can lower that stored value to the maximum. Queued as a known-limit candidate, not fixed.

Denials: none.

Long-running jobs: one, unintended. The fail-before run of tests/test_pulp_fix2.py in the scratch copy of 5ed0fd5 hung in RandomTalentTests (the CX14 infinite loop at base), passed the REPL's 30-second mark and was moved to the background, then killed with taskkill (PID 27680) after roughly one to two minutes. Re-run with that class deselected: 21 s. It needed no splitting; the hang was the defect under test.

Scratch: the 5ed0fd5 archive, the measuring and 5-word scripts are in the session scratchpad; their results are recorded above, nothing else of value is there.
