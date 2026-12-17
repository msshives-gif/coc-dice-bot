REPORT LANE TK3

Worktree <repo> (branch lane-r, base fa4a367). Nothing was committed or pushed, and the bot was not started.
Changed files: apps/discord_bot/roll_views.py, apps/discord_bot/main.py (1 line), cocbot/i18n.py (1 string), tests/test_lane_tk.py, tests/test_pulp_talents_t4.py (W8 scan), docs/PULP.md, docs/CAMPAIGNS.md, docs/MANUAL_TESTING.md.
Scratch folder: <scratch>/tk3-pins/ holds:
- repro/repro_tk3.py with repro/repro_before.log (runs on base/, a copy of fa4a367);
- repro/repro_after.py with repro/repro_after.log (B Major 1 replayed with the real lock on the fixed worktree);
- plant/ (the planted copies), plants_after.log, plants_more.log and suite.log.

Y1. One request, one roll, whatever fails (review B Major 1)
- Reproduced on fa4a367 with review B's method: a second connection takes BEGIN EXCLUSIVE at the first read after the commit, and busy_timeout is set to 100 ms.
  - Each first press raised OperationalError and left the request open (closed=False).
  - without/without, without/with and with/without each stored two rolls: [(1,56),(2,25)].
  - without/cancel stored one roll, and the cancel line said "Nothing was rolled."
  - After the fix, the same script gives every case one roll [(1,56)], closed=True after the first press, and the retry answers "This request is closed."
- Repair, in roll_views.py KeeperPickView._roll: a new last "except Exception" after the stated refusals logs the error, closes the request (_close: closed=True plus stop()) and calls _failed, which sends the new ephemeral follow-up tk_failed.
  - The tk_failed text: "Something failed during the roll, and the roll may have been recorded: look at `/rolls`, and start a new `/check` if needed. This request is closed." It is in English and Chinese in cocbot/i18n.py.
  - The "cannot happen" out.roll None path now also closes the request and gives tk_failed.
  - The stated refusals are unchanged: CheckTargetError and CharacterError keep the request open, RequestGone closes it, PickWithdrawn clears the pick.
- Pin: test_y1_a_roll_press_that_fails_closes_the_request covers first press {with, without} x retry {with, without, cancel}, each with the failure planted two ways (12 cases).
  - After the commit: RollTalentService.check runs for real, then raises OperationalError. Expected: rolls == [(56,)], the first press gets FAILED and no edit, the view is closed and finished, the retry gets "This request is closed." with no edit, and no second roll.
  - In the plan: cocbot.campaigns.checks.plan_check raises. Expected: the same answers, no rolls, and every table unchanged.
  - assertLogs checks that the error was logged.
- Planted mistake: the Y1 "except Exception" changed to "except ZeroDivisionError" (the old behaviour). test_lane_tk.py: 1 failed.

Y2. A press is acknowledged at once (review A Minor 1)
- Reproduced on fa4a367. Ken's pick edit was held; Alice's roll-without was queued behind it with a fake that refuses any first response after its deadline, and the deadline passed while the edit was held.
  - Her callback raised NotFound 10062, one roll was stored and the view was closed.
  - Alice got no response and no follow-up, and the message still showed Ken's request.
- Repair: each of the three callbacks (_pick, _roll, _cancel) now calls interaction.response.defer() before taking the lock. After that:
  - every message edit goes through interaction.edit_original_response(content=, embed=, view=);
  - every answer only the presser sees goes through interaction.followup.send(..., ephemeral=True). This is the existing _reply, which already sends a follow-up once the response is done.
  - If showing the result fails after the roll was written, the request stays closed, the error is logged and the roller is told through _failed (a follow-up). There is never a second roll.
- Calls made by each kind of press, in order:
  - Refused at any check (not the roller, closed, expired, not a Keeper, pick changed, a stated refusal): response.defer(), then followup.send(text, ephemeral=True).
  - Pick: response.defer(), then edit_original_response(content, embed=None, view=self). If the channel left the campaign: response.defer(), edit_original_response(tk_gone, embed=None, view=None), then followup.send(reason, ephemeral=True).
  - Cancel: response.defer(), then edit_original_response(tk_cancelled, embed=None, view=None).
  - Public roll: response.defer(), then edit_original_response(content=None, embed=result, view=Luck/talent view).
  - Private roll: response.defer(), edit_original_response(tk_rolled_private, embed=None, view=None), then followup.send(embed=result[, view], ephemeral=True).
  - RequestGone: response.defer(), edit_original_response(tk_gone, None, None), then followup.send(reason, ephemeral=True).
  - PickWithdrawn: response.defer(), edit_original_response(waiting content, None, view=self), then followup.send(reason, ephemeral=True).
  - Unexpected failure: response.defer(), then followup.send(tk_failed, ephemeral=True), plus whatever edits had already landed.
- discord.py 2.7.1 source I relied on:
  - interactions.py:823-898 InteractionResponse.defer. Lines 875-880: for InteractionType.component without thinking it sends deferred_message_update (type 6). Line 869: a second response raises InteractionResponded.
  - interactions.py:512-619 Interaction.edit_original_response. It PATCHes the original response, which for a component interaction after a deferred update is the message the button is on. Lines 617-618: after success, store_view(view, message.id) when the view is not finished.
  - interactions.py:408 Interaction.followup, the webhook used for follow-ups after a response.
  - interactions.py:811 is_done.
  - ui/view.py:587-600 and 622-626: each press is dispatched as its own task, and exceptions go to View.on_error.
- Test fakes extended in tests/test_lane_tk.py, with tests/test_discord_layer.py's FakeResponse untouched:
  - _it(uid, channel, landed=None, gate=None, response=None) wraps play.it and adds interaction.edit_original_response. It asserts that response.is_done() (acknowledged first), records into p.edits, and can be gated, recording the order of landing. It replaces _Landing.
  - _Deadline(FakeResponse) raises discord.NotFound(404, code 10062) on any first response once expired is set.
  - Both keep FakeResponse's "responded to twice" assertion.
  - W8 source scan (tests/test_pulp_talents_t4.py test_w8_every_edit_of_the_roll_message_sets_its_content) now also collects edit_original_response calls.
- Pin: test_y2_a_press_waiting_its_turn_was_acknowledged_before_it_waited uses _overlap(..., past_deadline=True): the second press's deadline passes while the first press's edit is held.
  - Pick change held, then Alice's roll-without: her response calls are [("defer",(),{})], rolls are [(0,"hard",25)], the edits landed [KEEPER, ALICE], and the last edit has content None and an embed with `25`.
  - Refused cases: a pick change held with Alice's stale roll-with gives "The Keeper's pick changed…" and no roll; Alice's roll held with Ken's pick gives "This request is closed." and one roll. Each answer is a follow-up, and the second press has no edit.
- Planted mistake: _roll's defer moved inside the lock. test_lane_tk.py: 1 failed.

Y3. Small rules
- (a) Window counted from the sending (review B Minor 1)
  - Reproduced: the fake send advances the clock 2 s. A press at 1798.5 s after the send finished was refused "This request has ended", with 0 rolls.
  - Repair: new KeeperPickView.sent() resets posted_at. main.py's /check calls request.sent() right after send_message.
  - Pin: test_y3_the_window_counts_from_when_the_message_was_sent. The send takes 2 s; a press at 29:59 after sending (30:01 after construction) rolls.
  - Planted (the sent() call removed): 1 failed.
- (b) A failed pick edit is not the pick (review B Minor 2)
  - Reproduced: the change's edit raised NotFound, yet view.pick became bonus_die. The roller's press on the visible "easier" screen was refused "pick changed".
  - Repair in _pick: the pick fields, the children and the button attributes are saved before _draw. If edit_original_response raises, they are restored, the very same Button objects are re-added (so the buttons on the message still route), and the exception is re-raised so it is logged.
  - Pin: test_y3_a_pick_whose_edit_did_not_land_is_not_the_pick checks that the pick is "easier", the request is not closed, the children are identical objects, and the roller's press from the old screen rolls easier (0, "regular", 25).
  - Planted (no restore): 1 failed.
- (c) Pick press in a channel that left the campaign (review A Note 2)
  - Reproduced: after a relink, Ken's pick re-edited the request ("A Keeper of this campaign picks …") and closed=False.
  - Repair in _pick, after the Keeper check: CampaignService.campaign_for_channel(channel) (active campaigns only). If it is None or not the request's campaign, the request closes like a roll press: the tk_gone edit with no buttons, plus the tk_gone_campaign follow-up to the presser.
  - Order: a non-Keeper still gets "Only a Keeper…" and does not close it. require_keeper does not check archived status, so the Keeper reaches this check in the archived case too.
  - Pin: test_y3_a_pick_where_the_channel_left_the_campaign_closes_the_request covers unlinked, relinked and archived. It checks the GONE line, the WHY_CAMPAIGN follow-up, closed and finished, nothing written, and both roll buttons then answering "closed".
  - Planted ("if False:"): 3 subtests failed.

Y4. Missing tests (review B Note 1)
- Reproduced: on a copy of fa4a367 the existing tests/test_lane_tk.py passed whole (32 passed, 764 subtests) under both planted mistakes, 03 and 07.
- test_y4_roll_without_the_talent_whoever_picked_and_whatever_became_of_them covers four cases: no pick, the Keeper picked, Carol picked, and Carol picked then was demoted.
  - Each gives a result embed with `25`, no follow-up, rolls [(0,"hard",25)], no roll_talents row, and the request closed.
  - Planted (picker passed for roll-without too): 1 subtest failed, "the assistant picked and was demoted".
- test_y4_the_window_refuses_at_exactly_thirty_minutes_and_accepts_just_before: posted at 1000.0, a press at +1799.75 rolls. A second request posted at 5000.0 is refused at exactly +1800.0 with "This request has ended…", with no change to any table.
  - Planted (">= LUCK_WINDOW_SECONDS - 0.5"): 1 failed.

Y5. Docs
- docs/CAMPAIGNS.md, talent_pick row: "only a participant's roll not hidden by the roller asks the Keeper, and a campaign whose rolls are private by its own rule still asks".
- docs/PULP.md "Talents in play":
  - each press is acknowledged at once;
  - the closing now names a Keeper's pick as well as the roll buttons, and the presser is told why;
  - a pick whose edit does not reach Discord is not made;
  - "Roll with it" after a changed pick: usually Discord's own failure message, and the bot's "pick changed" answer only when the press arrives while the change is being made;
  - new bullet: an unexpected failure of a roll press closes the request, with tk_failed's advice and never a second roll;
  - the window counts from when the message was sent.
- docs/PULP.md section 7:
  - the result-buttons sentence now says the buttons work for 30 minutes. After that the bot refuses while they still answer (each press keeps them answering a while longer), or Discord says the interaction failed once they have stopped or after a restart;
  - the request ends 30 minutes after its message was sent;
  - new limit: an unforeseen roll-press failure closes the request and points to /rolls, while the message can still show buttons, which refuse.
- docs/MANUAL_TESTING.md step 7 of the talents section (line 532): it adds "(or, if a button under the roll was pressed meanwhile, the bot refuses: within 30 minutes of the roll only)". The code did not change here; I changed the step because its stated result had the same error as the corrected PULP.md sentence (review B Note 3). Revert it if you read the brief more narrowly.

Existing tests changed (tests/test_lane_tk.py), and why. Only how the tests read the result changed, not what they expect it to show:
- press() builds the interaction with _it. ephemeral() now asserts response.calls == [defer] and reads followup.calls[0]. New shown() asserts the defer and exactly one edit, and returns it.
- Every press-side read of p.response.calls[0] and its kind "edit_message" now reads self.shown(p) and kind "edit_original_response":
  - test_i4 (pick edits), test_i5 (first roll; cancel content and view), test_i6 (embed and content None);
  - test_i7 (four kind checks: "its result is private", embed not None);
  - test_i8 (kind, embed, view, content);
  - test_z1 relink/leave loop (kind and GONE tuple); z1 picker cleared (kind and WAITING, plus a kind after the re-pick); z1 controls (kind);
  - test_z2 (kind after the re-press); test_z3 (kind of Keeper's pick, kind of the control roll);
  - test_z4 (pick line, cancel line and private-result line now taken from shown()).
- _overlap builds its presses with _it (gated edits) and gains past_deadline (default False), replacing _Landing.
- StringTests.test_i10_every_string_in_both_languages: tk_ count 28 to 29 for the new tk_failed.
- tests/test_pulp_talents_t4.py W8 scan: edit_original_response added to the attributes scanned (the brief asked for this).

Suite
- tests/test_lane_tk.py with tests/test_pulp_talents_t4.py: 61 passed, 1615 subtests, 23.4 s.
- Whole suite: run from the worktree with the stated interpreter, PYTHONDONTWRITEBYTECODE=1 and -p no:cacheprovider. 1101 passed, 103 warnings, 10316 subtests passed in 106.03 s, exit 0, within the 150 s budget; test_lane_r.py passes (20 s).
- The new tests are 7: 1094 to 1101.

Noticed and left alone
- PickWithdrawn path: if its edit fails, the pick is already cleared while the table still shows it. A press from that screen then gets "pick changed" and nothing rolls. I did not apply the Y3 restore there, since the picker is no longer a Keeper.
- After an unexpected failure the public message is not edited, so it may keep its buttons, which refuse. Section 7 says so. A public closing line would be a new public string, so I did not add one.
- A pick edit that fails re-raises after the restore, and View.on_error logs it. The Keeper is not told; their press was deferred, so Discord shows nothing.
- edit_original_response does not call state.prevent_view_updates_for, as response.edit_message did. The gateway's MESSAGE_UPDATE may then refresh the stored view from the message, which matches the items by custom_id. This was not seen to matter in tests, and was not checked against real Discord.
- New small methods on KeeperPickView: sent() (Y3a), _close() and _failed() (Y1). _close only replaces the repeated closed=True plus stop().

Stopped on: nothing. No table, stored key, change in cocbot/ roll planning or persistent view was needed. The documented discord.py methods (defer, edit_original_response, followup) were enough.

Denials: none. No long-running jobs: the longest single command was the full suite, 106 s.
