REPORT LANE KV

Worktree <repo> (branch lane-r), on 5afbf6a, uncommitted. Nothing committed or pushed; the bot was not started. The repair statement went to main before any edit.

## 1. Items

- V1 done.
  - cocbot/campaigns/checks.py: CheckPlan.private is now hidden only. plan_check refuses hidden when ctx is not None (InvalidState, message kv_hidden_refused) before anything is resolved. Every /check path goes through it: the command, the Keeper-pick press (run_check) and the declare autocomplete.
  - Pulp layer: cocbot/pulp/service.py private_outcome is removed. PulpActionResult.private stays as a field, because it is a stored detail_json key and old rows read it back, but it is never set now. CampaignRecovery.private is removed.
  - apps/discord_bot/pulp_views.py: confirm_then_post loses its private branch; that branch also served /keeper luck_recovery.
  - apps/discord_bot/pulp_cog.py: _table_scope now returns only the context. /pulp table always posts, and its history writer (map B3(c)) is removed. _talent_changed is public for a participant.
  - Readers I ended with:
    - Of the stored roll_visibility: rules.validate/_FIELDS/_UPSTREAM_FIELDS (storage only), CampaignService.set_rules (refuses "private"), and nothing in play.
    - Of plan.private: RollService.roll_check (the visibility column, and the record branch (a), which only a hand-built plan can reach now).
    - Of hidden: plan_check (the refusal), CheckPlan.private and /roll.
    - Of stored rows: Roll.private, which feeds /check ephemeral (main.py), LuckButtonView, the insert_replacement record branch and roll_text tags. All unchanged.
  - Removed readers: private_outcome and its four callers (PulpService._run, recover_luck_campaign, PulpCog._table_scope, PulpCog._talent_changed), the result.private branch in confirm_then_post, settle's "not plan.hidden", KeeperPickView._roll_body's private branch, and the autocomplete's hidden (_asked).
- V2 done. Nothing changed for a Keeper's or assistant's own hidden roll, a non-participant's (member or outsider), anyone's outside a campaign, a DM, or /roll. The table tests pin each case.
- V3 done. PulpCog.heal is public when hero.ctx is not None, and ephemeral outside a campaign as before. The no-dice lookups are untouched. List-it items are in section 7.
- V4 done.
  - apps/discord_bot/campaign_cog.py: VISIBILITY_CHOICES and the roll_visibility option are removed.
  - CampaignService.set_rules refuses an explicit roll_visibility="private" with kv_rules_private_retired, and accepts "public".
  - keeper_text._rules_core always renders rules_vis_public.
  - validate, VISIBILITY_MODES and _UPSTREAM_FIELDS are unchanged. There is no migration and no rewrite of stored rows.
  - Positional callers of /keeper rules that I fixed: tests/test_pulp_discord_play.py:174 (the shared campaign() helper), tests/test_hidden_and_english.py:161, tests/test_roll_discord.py:183, and tests/test_keeper_discord.py:213 (rewritten). Checked and unchanged because the positions still mean the same: test_keeper_discord.py:226 and test_pulp_fix2_discord.py:259.
- V5 done. Every stored-row reader is unchanged: history lines (B7, B8), keeper_record, LuckButtonView, insert_replacement and roll_text. Old-row fixtures come from new helpers in tests/helpers.py, described in section 5.
- V6 done.
  - settle loses "and not plan.hidden".
  - KeeperPickView._roll_body loses its private branch: one await on edit_original_response and one on followup.send are gone.
  - Removed: tk_rolled_private, the hidden handling in _asked, and the doc lines (PULP.md Talents in play, section 7, CAMPAIGNS.md talent_pick row).
  - keeper_request's docstring no longer says "whatever the roll's visibility".
- V7 done.
  - New strings, English and Chinese: kv_hidden_refused and kv_rules_private_retired.
  - Changed: pp_kp_recover_confirm, and the /check hidden description (96 characters).
  - Removed as unused: rules_vis_private, pp_done_private, pp_confirm_footer_campaign, tk_rolled_private. pulp_text.confirm_text now always uses pp_confirm_footer.
  - Docs rewritten: PULP.md (Table outcomes, Talents in play, section 7), CAMPAIGNS.md (a new subsection "Rolls are open to the Keeper; private channels" with the three steps and the plain statement that the bot cannot tell whether a channel is private), MANUAL_TESTING.md (the Rules step, a new two-account section, Multiplayer, and Talents steps 7 and 9), README.md, ROLLS.md.

## 2. Baseline

- Verified at the current code: A2, A4, A5, A6, A7, A8, A10, A12, A14, A16, A17, A20, A21, B1, B3 (all three writers), C2, C3, C6, C7, E1-E5, E7, F1-F13.
- Facts relied upon:
  - Fact 1: one expression, so the fix keeps hidden in the same property.
  - Fact 2: the many fixtures built from hidden rolls, which forced the old-row helpers.
  - Fact 4: the stored field must stay valid.
  - C7: /pulp table works for anyone. My first authored table had this wrong and the test caught it; the map was right.
- Baseline gaps:
  - Line numbers moved, as the brief warned.
  - The F list missed tests that broke only through positional callbacks or inherited fixtures: test_pulp_talents_t3 v7, t4 w4 and w5, t5 y2 (all via play.campaign() at test_pulp_discord_play.py:174), test_lane_r RecordedT5KeeperTests (it inherits the t5 tests), and test_pulp_fix2_discord cx1, cx6, cx9 and cx13.
  - U3 answered: t5's setUp campaign is public. Its 'roll' lines came only from hidden=True.
  - The map does not trace DMs. I verified them through the table.
  - No map error changes the design.

## 3. Design decisions the brief left open

- The pulp layer keeps no decision at all: private_outcome is deleted rather than made to return False, so no dead branch and no unused string is left.
- The refusal sits in plan_check, the one path for every /check, and raises InvalidState with the campaign name. It is shown through reply_error, in the user's language.
- The declare autocomplete no longer reads hidden: a participant with hidden set sees the Keeper-picks entry, and the command then refuses.
- set_rules refuses only an explicit "private". A stored private value is carried into new rule versions unchanged (no rewrite), and setting "public" over it is accepted.
- The summary renders "rolls public" whatever is stored, instead of dropping the segment.
- Old-row test fixtures use a plan built by hand: plan_check without hidden, then dataclasses.replace(hidden=True), rolled through RollTalentService.check exactly as run_check did.
- Matrix and fault cells under "private" visibility in test_lane_tk are kept, now meaning a stored private rule read as public. This keeps coverage of the new rule with fewer cells.

## 4. Invariants, their tests, and planted mistakes

Plants were made in a scratch copy at <scratch>/kv-pins/tree. All pass unplanted.

- Invariant 1: tests/test_lane_kv.py TableTests.test_the_table, 154 authored cells. Plants:
  - P1, heal player-only again: 2 subtests fail.
  - P2, CheckPlan.private honours the stored rule: 78 fail (cascades through invariant 2).
  - P4, the refusal applies to any hidden in a campaign channel: 16 fail.
  - P9, confirm_then_post private again under a stored private rule: 3 fail.
- Invariant 2: the same test asserts zero 'roll' events after every cell. Plant P3, /pulp table writing a 'roll' line for a participant: 149 fail.
- Invariant 3: StoredRowTests.test_an_old_private_roll_keeps_its_private_luck_flow_its_tag_and_its_keeper_line, plus the rewritten old-row tests (test_hidden_and_english luck/log, test_roll_discord private campaign, test_rolls, test_pulp_roll_talents u4, t4 w10, t5 y1, test_lane_tk i6, test_pulp_fix3 every_kind). Plant P8, /rolls drops the private tag: 1 fails.
- Invariant 4: StoredFormatTests (round-trip bytes of a private row, refusal and acceptance, honoured as public), plus the existing test_pulp_fixes UPSTREAM_RAW byte pin. Plant P5, set_rules accepts private: 1 fails.
- Invariant 5: RulesDisplayTests (no option; summary, /keeper rules, /campaign info and the panel footer in en, zh and both). Plant P6, the summary renders the stored visibility: 15 fail.
- Invariant 6: test_lane_tk as updated, all Tk and Tk2 pins passing. Plant P7, settle's "not plan.hidden" restored: 7 subtests fail across test_i2_the_settling_table and test_k4.
- Invariant 7: tests/test_lane_r.py passes whole. Nothing new was needed: no investigator writer, form or view changed.
- Invariant 8: WordsTests (new and changed messages in en, zh and both; retired keys gone from the catalogue and the code; the hidden description at most 100 characters), plus test_lane_tk i10. Plant P10, a dropped {campaign} in the Chinese string: 1 fails.

## 5. Existing tests changed

- Positional /keeper rules callers: the four listed under V4.
- "Private rule makes X private" became "X is public under a stored private rule":
  - test_campaigns test_rules_apply_to_everyone_rolling_in_the_channel; test_versioned_rules now sets public.
  - test_keeper_discord, renamed to test_a_stored_private_rule_makes_checks_public_and_unlogged.
  - test_pulp_fix2_discord private_campaign() and both cx7 tests.
  - test_pulp_fix3: test_no_action_is_private_whatever_the_stored_rule, test_keeper_recovery_has_no_visibility, test_every_kind_in_a_private_campaign, test_campaign_prompts_say_the_result_is_posted, test_keeper_recovery_prompt.
  - test_pulp_fix3_discord: the two made-private/public tests, the recovery test, and test_stored_private_rule_prompt_promises_the_channel.
  - test_lane_tk: rule(), _relink, i7, i8, x5 private roll-without, z4 (the private-result line removed), z5 (the hidden row moved outside the campaign), z6 (the visibility option removed).
- Hidden by a participant is refused now: test_hidden_and_english test_hidden_roll_by_a_campaign_player_is_refused; test_lane_tk BOTH_SETTLED_BY rows set to "refused", i2 settling table, i2 table through the command, k4.
- Old rows made without a command:
  - test_hidden_and_english: the keeper log test and the campaign luck flow.
  - test_roll_discord: the private campaign roll and cancel.
  - test_rolls: test_private_rolls_are_logged_once_with_roll_id.
  - test_pulp_roll_talents: u4 (via a new old_private= flag on roll).
  - test_pulp_talents_t4: w10 (old_private= on CommandTests.roll).
  - test_pulp_talents_t5: y1 and its scenario, plus the gpt_m1 and gpt_table_rows tests. test_lane_r's recorded copies inherit these.
  - test_lane_tk i6: old row with keeper_picked=True.
- Census counts, changed by hand in test_lane_tk:
  - CENSUS: 35 to 33. The (_roll_body, edit_original_response, 2) and (_roll_body, followup.send, 2) entries are removed with the private branch.
  - MATRIX_CELLS: 317 to 300. "private" now behaves as public: the "changed" screen gives 7x7x2x2 = 196, "none" gives 24+20, and "withdrawn Roll without" gives 8 instead of 10. The arithmetic is in the comment.
  - FAILURES: the 2 keys and their 4 scenarios are removed; FAILURE_CASES goes from 49 to 45.
  - _EDIT and _FOLLOW lose "private". In _fault_cases the two private both-ways rows go (4 cases), and the cancelled-at-followup case moves to the withdrawn screen (followup #1), keeping F4 coverage of a followup. FAULT_CASES goes from 44 to 40.
  - StringTests tk_ codes: 30 to 29.
  - ROLLED_PRIVATE is removed.
- How old-row fixtures are made: new helpers in tests/helpers.py.
  - store_rules: writes a rules version row by hand.
  - old_private_roll: plan_check, then replace(hidden=True), then specialization_title, then RollTalentService.check, as run_check did.
  - roll_message: what /check sent for a stored roll.
  - old_private_check: sends that message through a fake interaction.
- Suite: 1123 passed, 10934 subtests, 124.5 s against the 150 s budget. The base had 1113 collected; tests/test_lane_kv.py adds 10.

## 6. Upstream files touched

- cocbot/campaigns/checks.py, +7/-5 (docstring 4 lines, import 2, property 1, refusal 2): the one decision for both causes lives here (fact 1).
- cocbot/campaigns/service.py, +2: the set_rules refusal.
- apps/discord_bot/campaign_cog.py, -6/+3: the option has to go from the choices, the describe, the parameter, the changing test and the call.
- apps/discord_bot/main.py, 7 lines: the hidden description is required; _asked and the autocomplete are lane Tk code.
- cocbot/ui/keeper_text.py, 1 line.
- cocbot/i18n.py: rules_vis_private removed (1 upstream line); the rest is fork blocks.
- roll_views.py: the edits are inside the lane Tk block.

## 7. Uncovered, found, limits, denials

UNCOVERED:
- That a linked channel is actually private: Discord's permissions, which no test sees.
- What a real client shows for ephemeral messages.
- The wording of the docs: no test reads the privacy text.
- The Chinese wording quality: unreviewed by a native speaker.
- A replay of an old pulp_events row whose detail says private True: the replay path is unchanged and no new test covers it.
- A talent applied to an OLD stored private participant roll still writes a new "private roll" history line (insert_replacement, writer (b)). This is the brief's V5 "keeps working", and test_pulp_roll_talents u4 and my StoredRowTests pin it. Invariant 2 holds only for actions on new rows.

V3 list-it (not changed):
- /character skill (and the sheet editor's skill and characteristic edits) by a participant in a campaign channel changes permanent values the campaign view rolls with, and replies only to the player.
- Character creation rolls characteristics in an ephemeral flow, including drafts made for a campaign (lane Ha), before the hero joins.
- /pulp recover stays refused in campaign channels.

Limits written to docs:
- PULP.md section 7: a new entry on retired private rolls and old rows. The private-campaign recovery limit and the hidden-names-its-own-effect limit are removed.
- CAMPAIGNS.md: the bot cannot tell whether a channel is private. The out-of-scope "deliver private rolls by DM" is removed.
- Not edited, outside the brief's doc list: docs/ROADMAP.md:46 still lists "delivering private rolls to Keepers by DM" as open, and ROADMAP:44 mentions public/private rolls as done history.

Denials: none.

Long-running jobs: four full-suite runs of 124-136 s each, all under 4:30. Nothing ran in the background.


addendum: V8 (V1-V7 as in my earlier report, unchanged)

V8 done. Reproduced: yes, as a test pin. With the guard removed, NotFound raised at RollTalentService.check's read after the commit leaves the request open, it is not told about the /rolls warning, and the pin fails for both roll buttons. No code raises a CharacterError there today; the guarantee was what was missing.

Change, in cocbot/pulp/roll_talents.py:
- New class RollStored(Exception). It is not a CharacterError, it is not shown to users, and it adds no catalogue string.
- New helper _after_commit(roll_id, read): runs the read after the commit and re-raises any CharacterError as RollStored (from the original).
- check: `return CheckOutcome(self.rolls._get(roll.id))` now goes through _after_commit.
- apply (the after-roll button path) had the same shape (commit, then _get), so the same rule is applied there.
- CharacterError imported; RollStored added to __all__.
- Before the commit nothing changed: refusals stay CharacterErrors and nothing is written.
- roll_views.py is untouched: its existing failure boundary already closes on a non-CharacterError and sends the /rolls warning.
- Not covered by the rule: the replay read at the top of check (self.rolls.get for a prior request id) happens before this call commits anything. If it raises, the request stays open, but a later press replays the same request id, so no second roll is possible.

Pins:
- tests/test_lane_tk.py fault census, 4 new authored cases; FAULT_CASES goes from 40 to 44.
  - "not found after commit", Roll with it and Roll without, public: _get patched to raise NotFound once, only in the press's task and only outside a transaction (the post-commit read). Expected: 1 roll, closed and finished, the roller told only the /rolls warning, and the census's closed-request checks pass (every later press refused as closed, nothing written).
  - Controls, same error before the commit: "not found in the plan" (plan_check, Roll without) and "not found in resolve" (resolve_declare, Roll with it). Expected: 0 rolls, still open, pick still easier, told "⚠️ No such roll of yours.", then the free line rolls once.
- tests/test_lane_kv.py AfterCommitTests.test_apply_after_its_commit_raises_no_character_error: apply with NotFound at the read after its commit raises RollStored (not a CharacterError, caused by NotFound), and the new roll is stored (2 rows).

Plants, in the scratch copy:
- Guard removed, i.e. the except clause no longer catches CharacterError. The control (unplanted) passes 44/44.
  - Fault census: 2 subtests fail, both "not found after commit" cases.
  - AfterCommitTests: 1 test fails.

Suite: 1124 passed, 10938 subtests, 128.5 s against the 150 s budget. This is 1123 plus 1 new test.

Denials: none. Long-running jobs: none over 4:30.
