REPORT LANE TK

Worktree <repo> (lane-r, base e2236ea). Nothing committed, nothing pushed, bot not started.

1. ITEMS
- K1 done. One decision: cocbot/pulp/rules.py keeper_choice(apply) (len(apply) >= 2). Readers: after_roll_effect returns None for such a part, so display/after_roll_choices offer no button (cocbot/pulp/roll_talents.py); RollTalentService.refusal has a new branch tk_apply_before_roll, ahead of the dice checks, so apply refuses at any dice and writes nothing; pulp_text.manual_detail on a /check line gives tk_part_declare_first ("name it in /check declare: next time"); docs/PULP.md status column for the three rows plus test_pulp_talents_t3.doc_status changed together; MANUAL_TESTING.md. One-effect parts unchanged (pinned against an authored table). The refusal branch rt_apply_other_effect could no longer be reached, so I removed it and its three dead T4 strings (rt_apply_other_effect, pp_part_press_one, pp_part_choice_declare).
- K2 done. CampaignRules.talent_pick = "keeper", TALENT_PICK_MODES, validated with its own message tk_rules_talent_pick, and dropped from to_json at its default (cocbot/campaigns/rules.py). /keeper rules talent_pick (last option, two choices, TALENT_PICK_CHOICES) is in apps/discord_bot/campaign_cog.py. The summary goes through pulp_text.rules_pulp_summary as tk_rules_pulp(pulp=Msg, pick=Msg) and shows for Pulp only. Docs: CAMPAIGNS.md rules table and PULP.md.
- K3 done. roll_talents.settle(plan, part, net, difficulty) -> Settling(who, effects), where who is impossible / one / keeper / player. It has no Discord in it and makes no roll. The Keeper settles only when plan.context is set, plan.rules.talent_pick == "keeper" and not plan.hidden. RollTalentService.resolve_declare (new kw net/difficulty/keeper_picked) calls it through _settled. RollTalentService.check reads the roll as asked (before the declared effect and the auto die). When the Keeper settles it returns CheckOutcome(roll=None, ask=KeeperAsk) and writes nothing. Inside the transaction, a KeeperPicks raise becomes pulp_changed.
- K4 done. "scary" and "scary:intimidate" go to settle: one possible effect means that effect; with two and the player settling, rt_choose; with two and the Keeper settling, a request. A typed effect is ignored and the request carries tk_request_typed. Autocomplete uses roll_talents.settle_choices with Choice(keeper=True): the value is "scary:intimidate" and the label tk_choice_keeper. It reads bonus_penalty, difficulty and hidden from the namespace through main._asked.
- K5 done. In apps/discord_bot/roll_views.py:
  - CheckArgs, and run_check: the one /check path. It plans afresh (plan_check + specialization_title), then calls RollTalentService.check. main.check now uses it too.
  - KeeperPickView (timeout LUCK_WINDOW_SECONDS, in memory). Effect buttons use require_keeper on each press. For the roller: Roll with it (only after a pick), Roll without the talent, Cancel. Everyone else gets a short ephemeral answer.
  - keeper_request builds the public message.
  - Every answer goes through the pressing interaction's response/followup, so the fakes needed no extension.
  - Public result: the request message is edited into the roll's result with roll_view. Private result: one line, then an ephemeral followup with embed and view.
  - Both "Roll with" and "Roll without" pass the original interaction id. The declared row carries it, so the service replays. An in-memory closed flag refuses every press after a roll or a cancel.
- K6 done. 20 strings in i18n.py between "BEGIN lane Tk" and "END lane Tk", English and Chinese. Rules summary, effect and difficulty params are passed as Msg or per-language dicts. Docs: PULP.md (the reading of the three talents, the rule, two new section-7 limits), CAMPAIGNS.md, MANUAL_TESTING.md (the talent sections rewritten where they pressed Scary/Shadow/Handy, plus a new 13-step two-account section "Talents: the Keeper picks the effect...").

2. BASELINE
- verified: A1, A3, A4, A6, A10, A11, A12, B4, B5, C1-C3, D1, D2, D4, D5, D7, D8, E7, F3, F4, G1-G6, H1, H3-H7, H9. Each held as written.
- facts relied upon: A4/F3/F4 (context only for a player participant, so the Keeper rolling has none), A10, A11, A12, B4/B5, C2/C3, D1/D2/D5, E7, G1-G6, H4/H5/H6, fact 4 and fact 5.
- baseline gaps:
  - D8 missed tests/test_pulp_talents_t4.py CommandTests.test_w6_declare_refusals_follow_the_language_and_stay_short. Its rt_choose case declared "scary:intimidate" at Regular, which now resolves to the bonus die.
  - D8 missed that tests/test_lane_r.py re-runs several of these tests through subclasses (RecordedT4CommandTests, RecordedTalentRollTests, RecordedT5KeeperTests). They were fixed by fixing the originals.
  - Pre-existing, not fixed: pulp_text.rules_pulp_summary renders on/off/cap/fumble in the viewer's language before passing them into pp_rules_pulp. In bilingual mode each line therefore carries "on / 开启". I wrapped the whole thing in a Msg without changing that.
  - The map had no wrong entry that changed the design.

3. DESIGN DECISIONS THE BRIEF LEFT OPEN
- If the Keeper switches the rule to player between the pick and the press, "Roll with it" rolls with the Keeper's pick, because the stored value names the effect and the player rule accepts it. It is not refused.
- With no effect typed and none possible (only Regular at five dice), the rt_impossible message names the bonus die.
- Where only one effect is possible, the autocomplete entry carries the effect in its value.
- The request text and buttons are in the roller's language, as every roll message is. Refusals are in the presser's language.
- The request shows "<hero> · <display name>", the talent, the skill label and the difficulty. It does not show the dice count.
- "Roll without the talent" uses no declare, so its only double-press guard is the in-memory closed flag. The request id has nothing to replay without a declared row.
- KeeperPicks is an exception internal to resolve_declare; check turns it into CheckOutcome.ask.
- The dead rt_apply_other_effect branch and its three dead strings were removed (above).

4. INVARIANTS AND PINS (tests/test_lane_tk.py)
1. CensusDataTests.test_k1_exactly_three_parts...; KeeperPickTests.test_i1_no_two_effect_part_ever_gets_a_button_and_one_effect_parts_keep_theirs (every difficulty x net -5..+5 x campaign/outside, 462 rolls; service refusal of both effects writes nothing); test_i1_the_roll_message_tells_to_name_it_before_the_roll
2. test_i2_the_settling_table (144 cells); test_i2_the_table_through_the_command
3. test_i3_a_request_rolls_nothing
4. test_i4_who_may_press
5. test_i5_one_roll_and_then_the_request_is_closed
6. test_i6_the_roll_is_the_declared_roll; test_i6_the_keepers_history_line_reads_as_for_a_declared_part
7. test_i7_the_press_follows_the_state_at_the_press
8. test_i8_private_campaign_public_request_private_result
9. RuleTests.test_i9_...; KeeperPickTests.test_i9_the_rule_through_keeper_rules
10. StringTests (3 tests)
11. tests/test_lane_r.py passes whole: no new writer, form or SCREENS entry was needed. The H6 scan holds for the 3 new edit_message calls (t4 test_w8).
- K4: test_k4_declare_list_follows_who_settles; test_k4_an_effect_typed_where_the_keeper_picks_is_not_used

Planted mistakes, each in a scratch copy at <scratch>/tk-pins/wt, run against tests/test_lane_tk.py (failing tests counted including subtests):
- P1, inv1: the old one-button rule back for two-effect parts. 1 failed (census test). The display stays clean because the refusal branch still filters it.
- P2, inv1: refusal branch removed. 1 failed (test_i1).
- P3, inv2: settle ignores hidden. 9 failed.
- P4, inv2: plan.campaign used instead of plan.context. 8 failed.
- P5, inv3: the request writes a roll. 10 failed.
- P6, inv4: no require_keeper. 3 failed.
- P7, inv5: the view is not closed after a roll. 4 failed.
- P8, inv6: the original request id is not passed. 3 failed.
- P9, inv7: a refused press closes the request. 1 failed.
- P10, inv8: the private result's embed shown on the public request. 1 failed.
- P11, inv9: the default talent_pick is kept in to_json. 1 failed.
- P12, inv10: the picked effect is rendered bilingual into a line. 2 failed.
- P13, K4: settle_choices is not applied. 1 failed.
Each plant was reverted in the copy after its run.

5. REGIME COVERAGE
- Participant: yes. Keeper rolling with their own hero in their channel: yes (settle table and command). Outside a campaign: yes. Direct message (no guild channel): not covered.
- Rule keeper and rule player: yes.
- Public: yes. Campaign-private: yes (i6, i7, i8). Roller-hidden: yes (settle, command, autocomplete).
- Regular, Hard, Extreme: yes, plus net 0/5 in the table and -5..+5 in invariant 1.

6. EXISTING TESTS CHANGED (reason: K1 unless stated)
- t4 AFTER_ROLL: every row None.
- t4 test_pressing_after_seeing_the_dice...: now asserts no after-roll effect over 3 difficulties x net -5..+5. The premise of a single button is gone; the odds control is kept.
- t4 test_w1: no button; the line says to name the talent before the roll; both effects are refused with tk_apply_before_roll and nothing is written.
- t4 test_w6: the rt_choose case moved to Hard (K4: at Regular "scary:intimidate" resolves).
- t4 test_w10: Night Vision (spotting in the dark) in place of Shadow, for the applied-replacement history line.
- test_pulp_roll_talents test_u3_each_refusal: the Keeper's-choice case moved to Hard (K4).
- test_pulp_roll_talents test_u3_declare_autocomplete: Regular gives the one bonus-die entry (K4).
- test_pulp_roll_talents test_u4_u6: Night Vision on Spot Hidden in place of Scary's button.
- test_pulp_roll_talents test_u4_negative_net: Handy has no button; Night Vision's easier is pressed instead.
- t5 WALK: scary and shadow free parts become None; the applied count goes from 18 to 12.
- t5 test_y1_gpt_table_rows, intimidating row: now asserts there is no Scary button and the Keeper's consequence line stands.
- t3 doc_status: new status text for keeper_choice parts, matched in docs/PULP.md.
Suite: baseline at e2236ea was 1062 passed, 9551 subtests, 91.2s. Final run: 1081 passed, 10207 subtests passed, 0 failed, 97.3s (budget 150s). New file: 19 tests, about 11s.

7. UNCOVERED, LIMITS, JOBS, DENIALS
UNCOVERED (no test reaches these):
- Real Discord behaviour: edit_message on a public message from a press by a user other than its author, followup.send(ephemeral=True) carrying a LuckButtonView, and the view timeout or a restart killing the buttons.
- The real autocomplete namespace shape for difficulty (a Choice or a raw value). _asked accepts both; only a Choice-like object is tested.
- A bilingual specialization label passed as a plain skill param in the request text.
- A direct-message /check.
- A double press of "Roll without the talent" across a restart: there is no request-id replay for it.
- The MANUAL_TESTING steps were not executed.
Limits written to docs/PULP.md section 7:
- A waiting request is lost at a restart or after 30 minutes.
- A roller's own hidden:true roll names its effect itself.
Long-running jobs: none. The longest single command was the full suite, about 100s.
Denials: none.

Files changed:
- <repo>/cocbot/pulp/rules.py
- <repo>/cocbot/pulp/roll_talents.py
- <repo>/cocbot/campaigns/rules.py
- <repo>/cocbot/ui/pulp_text.py
- <repo>/cocbot/i18n.py
- <repo>/apps/discord_bot/roll_views.py
- <repo>/apps/discord_bot/main.py
- <repo>/apps/discord_bot/campaign_cog.py
- <repo>/docs/PULP.md
- <repo>/docs/CAMPAIGNS.md
- <repo>/docs/MANUAL_TESTING.md
- <repo>/tests/test_pulp_talents_t3.py
- <repo>/tests/test_pulp_talents_t4.py
- <repo>/tests/test_pulp_talents_t5.py
- <repo>/tests/test_pulp_roll_talents.py
- <repo>/tests/test_lane_tk.py (new)
