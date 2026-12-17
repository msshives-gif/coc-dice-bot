AUDIT TK-A

Verdict: no BLOCKER or MAJOR. Lane Tk does what K1-K6 ask in every cell I could drive. The only defects I can show are small: a stale comment, two test gaps, one place where the docs don't match what discord.py does, and a pick that is not checked again at the roll.

FINDINGS

MINOR-1. The Keeper's pick is not re-checked when the roller rolls, so a demoted assistant's pick still applies.
- Where: apps/discord_bot/roll_views.py, `KeeperPickView._pick` (calls require_keeper) and `_roll` (does not).
- Class: an authorisation is checked when the effect is picked but not when it is used. The rule this breaks: "a Keeper or assistant of this campaign settles the effect" should still hold at the moment of the roll.
- Sequence: request in TABLE → CAROL (assistant) picks "easier" → KEEPER runs set_assistant(CAROL, False) → ALICE presses "Roll with it".
- Ran: work-a/test_probe1.py, test_fresh case "demote".
- Result: the roll is made at Regular with Scary declared "easier" (rolls +1). A later pick press by CAROL is refused only because the request is closed.
- What the table sees: a roll made with an effect chosen by someone who is no longer a Keeper. No wrong dice, and only the roller can trigger it.

MINOR-2. Nothing tests that the declare list reads a difficulty passed as a raw string.
- Where: apps/discord_bot/main.py:111-112 (`_asked`).
- The code is correct. My probe with namespace difficulty="hard" and "Hard" (raw strings, which is what discord.py passes for a choice option) got the single "the Keeper picks" entry in TABLE and both effects in LOUNGE.
- But planted mutation M13 (`getattr(difficulty, "value", None)`, which ignores raw strings) survives all 7 related test files. Every test passes a Choice object.

MINOR-3. The docs say a request expires 30 minutes after it was posted. In discord.py 2.7.1 the window restarts on every press and every edit.
- Where: docs/PULP.md section 7 (new bullet), the KeeperPickView docstring, docs/MANUAL_TESTING.md step 12.
- By reading discord/ui/view.py: `_scheduled_task` lines 595-596 and `_start_listening_from_store`, which runs on every edit_message(view=...).
- What happens: the request stays live 30 minutes after the LAST press or edit. A Keeper's pick extends it.
- Nothing is lost or doubled; the docs just overstate how short the window is.

NOTE-1. A comment in tests/test_lane_r.py:1281-1282 is out of date. It says RollTalentService.check's "one caller is /check in main.py". The caller is now run_check in apps/discord_bot/roll_views.py, used by /check and by both roll buttons. The test is still right, because run_check is play and passes no expect_rev. Only the stated reason is wrong.

NOTE-2. "Roll with it" accepts the effect whatever settle now allows.
- Where: cocbot/pulp/roll_talents.py `_settled`, the keeper_picked branch.
- Planted M14 (with keeper_picked, return the effect without checking `effect in s.effects`) survives. It is harmless today: the stored net dice and difficulty never change, so the effects possible at the press are the ones offered at the request. The check that `effect in s.effects` stays untested.

NOTE-3. The request does not show the asked bonus/penalty dice. It shows hero, talent, skill and difficulty, as K5 lists. The Keeper picks without seeing them, even though they decide which effects are possible. This is a design remark, not a defect.

NOTE-4. The request is plain message content (not an embed) containing the hero name and display names. No allowed_mentions is set anywhere in apps/. A hero named "@everyone" could ping the channel. Existing public Pulp posts carry names in content the same way, so this class is not new.

NOTE-5. If the hero leaves the campaign, the campaign is archived, or the channel is unlinked before "Roll with it", the roll is made outside the campaign (public) with the Keeper's pick. The same happens if the roller rejoins with another hero: the roll is made on the new hero if it holds the talent. This is consistent with "state at the press" and nothing is half-written.

NOT FOUND (checked, holds)

1. WHO SETTLES. I drove /check through the real command callback for 720 cells:
   - parts: Scary, Shadow, Handy;
   - difficulty: regular, hard, extreme;
   - net dice: -5, 0, +4, +5;
   - rollers: participant under the keeper rule; participant under the player rule; the Keeper's own Pulp hero in TABLE; outside a campaign (LOUNGE); a direct message (guild_id None, channel None);
   - hidden: false, true;
   - visibility: public, private.
   I compared each cell with my own hand-written rule: easier possible only above Regular; a bonus die only below 5; none → refused; one → that effect; two → a request only for a participant under the keeper rule with hidden false, otherwise rt_choose. Result: 0 mismatches. A direct message refuses every declare with rt_not_pulp, as at e2236ea (same plan_check path). Every request was non-ephemeral, including in a private campaign. No cell rolls with an effect nobody chose. No request starts without a Keeper who can answer: context() needs role player and an active campaign, and Keepers/assistants cannot be participants (join refuses keepers_do_not_join; set_assistant refuses assistant_is_player).
   For contrast: the one-effect parts and the Luck-paid declared part never reach settle (keeper_choice is len(apply)>=2). The census from data has exactly three two-effect parts; Shadow's second part is not declarable, so `declare:shadow::easier` cannot slip past settle.
2. NO BUTTON, NO BACK DOOR. RollTalentService.apply is the only after-roll entry (grep of with_effect, applied_tens and after_roll_choices across cocbot/ and apps/). It refuses with tk_apply_before_roll. For one-effect parts, reconstructing the old after_roll_effect and refusal from the diff gives the same results: the removed rt_apply_other_effect branch could only fire for two-effect parts. Test edits I reviewed: Scary, Shadow and Handy were replaced by Night Vision in test_pulp_roll_talents and t4 w10. t5 WALK applied goes 18→12. Bonus-die-after-roll coverage remains through Power Lifter and Arcane Insight (test_pulp_roll_talents 447-600; t5 WALK keeps both).
3. THE ROLL IS RIGHT. For each effect, at net 0, -2 and +4, public and private: a roll through the request vs `/check declare:scary:intimidate:<effect>` under the player rule, with the same dice. The rolls rows are equal except rules_json/rules_version (talent_pick "player" is in the second's snapshot, as expected). The roll_talents rows are equal except request_id/timestamps. The embed text is identical, both have the same Luck button, private is ephemeral in both, and one Keeper roll event is written.
4. ONE ROLL, NOTHING BEFORE IT. A full dump of every table before and after a request plus picks by KEEPER, CAROL, DAVE and ALICE: no difference.
   - Two requests open at once by the same roller: two rolls, with request ids 10220 and 10221.
   - A second "Roll with it" press: "This request is closed".
   - The service called with the same request id and a different effect: replays the stored roll.
   - BOB using ALICE's request id: pulp_request_reused.
   - "Roll without the talent" pressed twice on one view: 1 roll. The guard is in memory only, but the callback has no await between the closed check and closed=True. In discord.py, `_run_checks` and interaction_check do not suspend, so two presses cannot interleave.
   - A second KeeperPickView built by hand for the same request id CAN roll "without" a second time. Nothing in the bot makes a second view, so I am not ranking it.
5. FRESH AT THE PRESS:
   - talent lost → ephemeral "does not have Scary", nothing written, still open;
   - rule → player → rolls with the pick;
   - private → public line plus ephemeral result and a Keeper event;
   - ruleset coc7e → rt_not_pulp, nothing written;
   - skill 90 → rolled against 90;
   - leave, archive, unlink, demote → see NOTE-5 and MINOR-1.
6. RULE STORAGE. A rules row from before the field reads keeper. player stores and reads. "Keeper", "both", "", None, 1, True and ["keeper"] are refused (test_i9). test_pulp_fixes pinned strings pass; M11, which serialises the default, fails 3 tests.
7. test_lane_r passes whole. Its scan covers only cocbot/, run_check is in apps/, and no new cocbot function calls .check(.
8. Planted mistakes, 20 in total, each in its own copy under work-a/m<N>. Each run used test_lane_tk, test_pulp_roll_talents, test_pulp_talents_t3/t4/t5, test_pulp_fixes and test_lane_r. 18 were caught:
   - M1 hidden ignored in settle (9 failed)
   - M2 rule ignored (10)
   - M3 no require_keeper on pick (3)
   - M4 no roller check on roll (7)
   - M5 closed flag ignored (3)
   - M6 request id dropped (3)
   - M7 old after-roll button restored (42)
   - M8 apply refusal removed (28)
   - M9 private follow-up not ephemeral (2)
   - M10 typed effect honoured (1)
   - M11 default serialised (3)
   - M12 validation dropped (2)
   - M15 autocomplete ignores hidden (1)
   - M16 anyone can cancel (7)
   - M17 "without" passes None, so the stored declare is used (1)
   - M18 closed ignored for "Roll without" only (2)
   - M19 pick allowed after close (2)
   - M20 private public line carries the embed (1)
   Survived: M13 (MINOR-2) and M14 (NOTE-2). In test_lane_tk, expected values are written out by hand. Only the effect phrases come from the string catalogue via render().
9. Full suite on src: 1081 passed, 10207 subtests passed, 0 failed, 99.9 s, within its 150 s budget.

Brief's priority targets:
- Direct message: tested above (rt_not_pulp, never a request).
- Raw autocomplete value: correct, untested (MINOR-2).
- Specialization in bilingual mode: cannot happen with the current data. names_for returns {} for intimidate, stealth, mechanical_repair, electrical_repair and operate_heavy_machinery in en, zh and both, so no request skill label is a specialization. In zh and both, the request shows "Intimidate"/"Scary" in English, the same as the zh /check embed does today, and each language appears once per line.
- "Roll without" twice: holds (item 4).
- Real Discord client (by reading, discord.py 2.7.1):
  - each _draw makes new random custom_ids, and edit_message(view=self) registers them again;
  - old Button objects still close over the same view, so `closed` is shared;
  - after a restart or timeout the buttons stay visible but fail;
  - the private result relies on followup.send(ephemeral=True) after edit_message, which Discord allows;
  - the 30-minute window restarts on each press and edit (MINOR-3).

Not covered:
- the live Discord client;
- concurrency across processes (the bot runs one process);
- docs prose beyond the lines quoted above;
- who may change talent_pick (an existing /keeper rules permission I did not re-check).

Denials: none.

Files (all under <scratch>/rv13/work-a/):
- probes: test_probe1.py to test_probe4.py, with their .log files;
- full suite log: full.log;
- mutation tool: mutate.py and spec<N>.json;
- each mutant's copy: m<N>/, with its log m<N>.log.
