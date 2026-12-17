REPORT LANE TK2

Worktree <repo> (lane-r, base 5c21b9b). Nothing committed or pushed, and the bot was not started.

1. ITEMS (all done)

Z1. A request is pinned to what it was made for.
- Class: the request plans again at the press and takes whatever campaign, investigator and Keeper authority exist then.
- Rule: run_check takes pin=(campaign id, investigator id) and picker=. It checks both before the roll, in the same connection as the plan:
  - The plan's campaign is not the pinned one: RequestGone("tk_gone_campaign"). This covers unlinked, relinked and archived.
  - The plan has no participant context, or a different investigator: RequestGone("tk_gone_hero"). This covers left, and rejoined with another hero.
  - The picker is no longer a Keeper or assistant there (require_keeper): PickWithdrawn.
- On RequestGone, KeeperPickView._roll edits the public message to the tk_gone line (view None), tells the roller why in an ephemeral follow-up, and closes and stops the view.
- On PickWithdrawn, it clears the pick, redraws to "waiting", and tells the roller (tk_pick_withdrawn).
- The hero's values, the pick rule and the visibility are still read at the press.
- Files: apps/discord_bot/roll_views.py (RequestGone, PickWithdrawn, run_check, KeeperPickView, keeper_request passes investigator_id).
- Reproduced at 5c21b9b: my new pins run against a scratch copy of the base commit. Every one of the 10 cases made a roll instead of closing, including the relink case (B Major 1), the unlink case (B's "private escape") and the rejoin case (B Major 2). The demoted-assistant pin also rolled at base (A Minor 1, A Note 5).

Z2. One press at a time; the roller rolls what they saw.
- Class: two presses on one request interleave; a roll uses an effect the roller's screen did not show; a late edit overwrites the result.
- Rule:
  - Every callback runs inside the view's own asyncio.Lock (FIFO, so arrival order).
  - "Roll with it" binds the pick drawn on that button (_roll(True, shown)). If that differs from the current pick, nothing is rolled and the roller gets tk_pick_changed.
  - closed, and the window, are checked inside the lock, so after a roll, cancel or close no press edits the message.
- Files: roll_views.py KeeperPickView._draw, _pick, _roll, _cancel.
- Reproduced at base: test_z2_a_pick_change_then_a_roll_press. The roller's press from the "easier" screen rolled with the bonus die: it drew a third tens die, and the fed dice ran out (IndexError). The late-overwrite half was reproduced by the no-lock plant: the request edit landed after the result and after the cancel line.

Z3. The window is counted from the posting.
- Rule: posted_at = monotonic() when the view is built. KeeperPickView._ended refuses any press at or after LUCK_WINDOW_SECONDS with tk_expired and writes nothing.
- Docs and the docstring say exactly that.
- Reproduction: by reading discord.py 2.7.1 ui/view.py 595-596 (the timeout is reset for every dispatched press, a refused one included, because our refusals are inside the callback). At base my z3 pin fails only because the patched name does not exist, so the base run is not a semantic reproduction. The "window restarts on every press" plant reproduces review B's case and fails 9.

Z4. Names cannot ping.
- Rule: no message relies on a notification (lists in section 3), so there is one bot-wide default: CocBot passes allowed_mentions=discord.AllowedMentions.none() (apps/discord_bot/main.py).
- discord.py merges this default into every response, edit and follow-up.
- Reproduced at base: the pin builds the payload with discord.py's own interaction_message_response_params. It found no allowed_mentions at all for the request, the pick line, the cancel line and the private-result line, each holding "<@222222222222222222> @everyone".

Z5. What the messages say.
(a) The line on an undeclared held two-effect part.
- Class: text claiming the Keeper picks where the player may.
- The line is the part's data text plus tk_part_declare_first. So I changed the three part texts in data/pulp/talents.json from "(the Keeper picks)" to "(picked before the roll)", and made the same change to the same claim in pp_part_gives_choice (the /pulp talents listing of these parts).
- The docs table rows in PULP.md were changed to match, since the doc test builds them from the data.
- I first wrote a new line that replaced the data text. I dropped it because it broke the existing invariant that a part's own text is on every surface (test_pulp_talent_parts TagInvariantTests), and I did not want to weaken that test.
- Reproduced at base: z5 line pin failed for the Keeper rule, the player rule, hidden and outside.
(b) The request names the dice asked for: tk_request_bonus or tk_request_penalty line in KeeperPickView.content, when not zero. Reproduced at base: the pin failed for +2 and -1.

Z6. The rules summary in bilingual mode.
- Class: text already rendered in both languages passed into a per-language message.
- Fix: the three readers now pass the summary per language ({c: rules_summary(rules, c) for c in ("en", "zh")}):
  - /keeper rules: apps/discord_bot/campaign_cog.py KeeperCog.rules.
  - /campaign info: CampaignCog.info.
  - The Keeper panel footer: cocbot/ui/keeper_text.py roster_screen.
- Same class in the same messages, also fixed: the role (camp_info_body, kp_footer) and the ruleset name (pp_camp_ruleset, pp_camp_other_allowed, pp_kp_rules_other_on/off).
- PULP.md section 7 now lists only the repetitions that remain.
- Reproduced at base: every setting appeared twice in all three places.
- Length, measured with the [:2000] cut removed in scratch copies (bilingual, 80-character name):
  - Review B's set (Pulp, private, other rulesets): 2,100 at base, cut mid-word; 1,225 now.
  - Every option changed: 1,978 at base, already within 2,000; 1,200 now.
  - So the "every option" case named in the brief does NOT overflow at base. The pin runs both sets.

Z7. Tests the reviews showed missing.
- Raw-string difficulty in the declare list: test_z7_the_declare_list_reads_a_raw_difficulty.
- An effect not possible at "Roll with it": test_z7_roll_with_an_effect_no_longer_possible_is_refused, at the service path and through the view.
- The comment in tests/test_lane_r.py now names run_check in roll_views.py as RollTalentService.check's one caller (I grepped: it is the only call).

Z8. Docs and manual.
- docs/PULP.md:
  - the general talent text: one entry per effect except these three; the bonus die "still offered" except these three; after-roll buttons only for one-effect free parts;
  - the request's rules rewritten (pinned, one press at a time, the shown pick, the picker re-checked, the window from posting, the dice shown, names never ping);
  - section 7: the bilingual line and the window line.
- docs/CAMPAIGNS.md: the talent_pick row names its exceptions (a hidden roll; a Keeper's or outsider's own hero).
- docs/MANUAL_TESTING.md:
  - the handgun example now has three buttons (Night Vision included);
  - the two-account section is rewritten into 14 steps that run in order. It fixes the Luck button "when it can be spent", the talent removal done by A away from C and restored, the rule set back after step 13, and adds the unlink and window steps.
  - Every step was walked through the fakes first: scratch script <scratch>/tk2-pins/walk_manual.py, both tests passing. The handgun three buttons were confirmed the same way.

2. PINS AND PLANTED MISTAKES (all pins in tests/test_lane_tk.py; plants in a scratch copy at <scratch>/tk2-pins/wt, run against test_lane_tk.py; counts are failing tests plus subtests; each plant reverted after its run)
- Z1 pins:
  - test_z1_a_request_rolls_only_for_its_campaign_and_investigator: 5 cases x both roll buttons. Checks no row in any table (counts of every table), the public line, the stated reason, closed, and later presses refused.
  - test_z1_a_pick_by_someone_no_longer_a_keeper_is_cleared.
  - test_z1_controls_the_hero_values_and_the_rules_at_the_press: skill 90 is rolled against 90. Rule and visibility controls stay in test_i7.
  - Plant "pin ignored": 11 failed. Plant "picker not re-checked": 1 failed.
- Z2 pins: test_z2_a_pick_change_then_a_roll_press and test_z2_a_roll_press_then_a_pick_change. The fake response's edit is held behind an asyncio.Event (_Landing), and the order edits land in is recorded.
  - Plant "no lock": 2 failed. Plant "roll uses the current pick": 1 failed.
- Z3 pin: test_z3_the_request_ends_thirty_minutes_after_it_was_posted. Patches roll_views.monotonic: a bystander at minute 28, every button at minutes 30 and 31, and a control at 29:59.
  - Plant "no window check": 9 failed. Plant "window restarts on every press": 9 failed.
- Z4 pin: test_z4_a_hero_named_with_mentions_pings_nobody. Plant "no bot-wide allowed_mentions": 4 failed.
- Z5 pins:
  - test_z5_the_line_on_an_undeclared_roll_is_true_whoever_settles (also the /pulp talents listing). Plant "data text back to (the Keeper picks)": 5 failed.
  - test_z5_the_request_names_the_dice_asked_for. Plant "no dice line": 2 failed.
- Z6 pins: test_z6_bilingual_rules_and_info_name_each_setting_once_per_language (/keeper rules, /campaign info, Keeper footer) and test_z6_bilingual_rules_reply_fits_with_a_long_name_and_every_option.
  - Plant "/keeper rules summary rendered in the viewer's languages": 6 failed.
- Z7 pins: test_z7_the_declare_list_reads_a_raw_difficulty and test_z7_roll_with_an_effect_no_longer_possible_is_refused.
  - Plant "raw difficulty ignored" (getattr(difficulty, "value", None)): 4 failed.
  - Plant "keeper_picked returns the effect unchecked" (review A's M14): it SURVIVED my first version. The two impossible cases settle as "one effect" and never reach that branch. I added a both-possible case carrying an effect the part lacks (drop_penalty): 1 failed.
- Base run of the final test file on 5c21b9b: 44 failed. That is every z1, z2-first, z3, z4, z5 and z6 pin, plus the two changed StringTests; z2-second and z7 pass at base, as expected.

3. Z4 LISTS (read from the code)
Public messages carrying a user-chosen name in plain content:
- the /check Keeper request (hero name and display name);
- its pick line (the picker's display name), cancel line, "no longer applies" line and private-result line (roll_views.KeeperPickView);
- Pulp table posts through pulp_views.post_public (confirm_then_post outcomes: Luck spends, healing, wounds, Luck recovery rows, with hero and campaign names);
- /pulp talent_add and talent_remove announcements in a campaign channel (pulp_cog._talent_changed).
- Not on the list: /roll (a dice expression that must parse), /pulp table (data text only), roll results (embeds).

Mentions put in on purpose (keeper_text.mention, and pp_rt_applied's <@actor>):
- campaign_cog invite, remove, assistant and the /campaign info Keeper line (all ephemeral);
- keeper_views request lines and the deny confirmation (embed or ephemeral);
- keeper_text history, roster and detail lines (embeds);
- the roll result's applied-talent line (embed).
None relies on notifying anyone, so there is one default for the whole bot.
Only the four request messages are pinned. The rest are covered by the default, not by their own tests.

4. EXISTING TESTS CHANGED
- tests/test_lane_tk.py StringTests.test_i10_every_string_in_both_languages: 20 to 28 tk_ codes (8 new strings).
- tests/test_lane_tk.py StringTests.test_i10_the_request_and_its_buttons_fit_in_every_language: builds KeeperPickView with the new required investigator_id (the Z1 pin).
- tests/test_lane_r.py: the comment only (Z7).
- test_i7_the_press_follows_the_state_at_the_press is unchanged. Its cases (talent lost, rule to player, visibility) are not ones Z1 refuses.
- Full suite, final run: 1094 passed, 10291 subtests passed, 0 failed, 101.9 s (budget 150 s). test_lane_tk.py now takes 15 s (was 10 s).

5. STOPS, UNCOVERED, LIMITS, JOBS, DENIALS
Stopped on: nothing.

Choices you may want to check:
- Z5 edits data/pulp/talents.json (three part texts) and the pp_part_gives_choice string.
- Z6 also fixes the role and ruleset parameters in the same messages.
- Z1 uses two exceptions inside run_check, not a new table or service.

UNCOVERED:
- Real Discord: after a redraw, discord.py unregisters the old button ids. An old "Roll with it" pressed from a stale screen therefore gets "interaction failed" (no roll, but the roller is not told). Only an in-process overlap reaches tk_pick_changed.
- The lock is held across the HTTP edit, so a slow Discord edit delays the next press on that request.
- Arrival order assumes discord.py starts dispatch tasks in arrival order. asyncio.Lock is FIFO.
- Not in this brief's items, left as found: review B Minor 4 (the bilingual result and Luck controls repeat both languages) and B Note 1 (a latent bilingual specialization label in the request).

Limits written to docs: PULP.md section 7 now gives the window (30 minutes from posting, then refused, or "interaction failed" once the buttons stop) and the restart loss, and corrects the bilingual list. No new limit was added.

Long-running jobs: none over 4:30. The longest commands were the full suite (about 102 s, run three times) and one test_lane_tk run per plant (about 15 s each).

Denials: none.

Scratch files: everything is under <scratch>/tk2-pins: base/ (5c21b9b plus the new test file), wt/ (the plant copy), walk_manual.py, measure_test.py, peek*.py. These are disposable.

Files changed:
- <repo>/apps/discord_bot/roll_views.py
- <repo>/apps/discord_bot/main.py
- <repo>/apps/discord_bot/campaign_cog.py
- <repo>/cocbot/i18n.py
- <repo>/cocbot/ui/keeper_text.py
- <repo>/cocbot/ui/pulp_text.py (comment only)
- <repo>/data/pulp/talents.json
- <repo>/docs/PULP.md
- <repo>/docs/CAMPAIGNS.md
- <repo>/docs/MANUAL_TESTING.md
- <repo>/tests/test_lane_tk.py
- <repo>/tests/test_lane_r.py
