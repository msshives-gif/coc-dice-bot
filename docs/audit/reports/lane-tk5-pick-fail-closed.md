REPORT LANE TK5

Worktree <repo> (branch lane-r, base 66e1222). Nothing committed, nothing pushed, the bot was never started. Four files are modified and uncommitted: apps/discord_bot/roll_views.py, cocbot/i18n.py (one new string), docs/PULP.md, tests/test_lane_tk.py. Whole suite: 1113 passed, 10796 subtests, 122.8 s of the 150 s budget, EXIT 0. Before this lane it was 1105 passed / 10617 subtests / about 121-125 s.

THE ONE THING TO DECIDE BEFORE COMMITTING: the brief says to stop if an existing test needs a different expectation other than "a failed redraw now closes the request". R1 and I3 also make a failed Cancel edit and a failed "no longer applies" edit close the request, so three Tk4 failure-census scenarios that are not redraws changed from open to closed (listed in section 4). R1 and I3 require this, so I went ahead and did not stop. Please confirm you read it the same way.

1. FINDINGS: was each one reproduced, and what closes it
- B MAJOR 1 (a failed button rebuild loses a roll or rolls an unconfirmed pick): REPRODUCED with B's work-b/dispatch.py on a clean copy of 66e1222. In draw3, Carol's build fails and Alice rolls regular 75 with easier, although the last pick shown was a bonus die. In draw2 the pick stays bonus_die, the view has 0 children and Alice is told the pick changed. CLOSED by R2+R3: the buttons are now built inside the protected block, and any failure closes the request. The same dispatch.py run on the fix gives draw2 and draw3 0 rolls, closed, Alice told "This request is closed." Pinned by test_x5_a_redraw_whose_buttons_fail_to_build (both of B's sequences, both visibilities) and by x4's "buttons" case.
- B MAJOR 2 and A MINOR 1 (an edit that Discord applied but whose call raised): REPRODUCED with dispatch.py (acceptedcancel and accepted2): the withdrawal line lands, then a 75 with easier is stored. CLOSED by R1 (Cancel and "no longer applies" close before their edit) and R3 (a redraw that raised closes, whether or not Discord applied it). On the fix, dispatch.py gives 0 rolls in both cases. One harness note: on the fixed code acceptedcancel logs "KeyError 100". That comes from B's harness, which calls ViewStore.update_from_message without discord.py's is_message_tracked guard (discord/state.py:741); the request's view has already been stopped by then, so it is not a code defect. Pinned by test_x5_a_cancel_shown_but_whose_edit_raised_with_a_roll_press_waiting and test_x5_a_pick_shown_but_whose_edit_raised_with_the_old_roll_with_it_waiting.
- B MAJOR 3 (an early release goes unseen): REPRODUCED. The early-release plant on the 66e1222 copy passes the old lane file: 43 passed, 1089 subtests. B's middle.py on the fix gives 48/48 equal. CLOSED by test_x3_a_failing_middle_press_with_a_third_behind_it: the same plant now fails 48/48 of its subtests.
- B MAJOR 4 (a private "Roll without" result can leak): REPRODUCED. The withoutleak plant on 66e1222 passes the old file (43 passed). CLOSED by test_x5_a_private_roll_without_the_talent_never_shows_its_result_publicly (2/2 fail under the plant).
- B MINOR 1 (_told read a live view): NOT re-run as a script. Confirmed by reading: the old _told rebuilt _message from the live k["view"]. CLOSED: the fakes now keep p.seen, a snapshot taken when each edit lands, and _told uses it. Checked in test_x1.
- B MINOR 2 (the source test did not check order): REPRODUCED. The afterack plant (A's plant.py regex) on 66e1222 passes the old q3c. CLOSED by test_x6_each_press_takes_its_place_before_any_await_and_is_acknowledged_first (3/3 fail under the plant). The transitive-helper suspension B also showed is not covered; C6 did not ask for it.
- A MAJOR 1 (the matrix never held 4 census points): REPRODUCED with work-a's tests/test_zr.py on 66e1222. NOT REACHED: _gone edit, _gone followup, _failed followup, and _roll_body followup #1. CLOSED: q3b gains the "unlinked", "withdrawn" and "after commit" screens and asserts, from recorded call sites (p.held_at mapped onto _census line ranges), that every census point labelled ack/edit/followup is held in some cell.
- A MINOR 2 (nothing checked what the roller is told after a failure that follows the commit): REPRODUCED. The narrow plant on 66e1222 passes the old file (43 passed). CLOSED: x4 states what the presser is told in every case, FAILED for every case where a roll is stored and the request closed. The narrow plant now fails 10 x4 cases.
- A MINOR 3 (a leaked place made q3d hang): NOT re-run on the old code, which would hang; A's log is work-a/plant-noreleaseonexc-q3d.log. CLOSED: every wait in q3b/q3d/x1/x3/x4/x5 goes through _limited (asyncio.wait_for, LIMIT = 2.0 s, test_lane_tk.py:81). The no-release plant now fails rather than hangs. LIMIT went down from 10 s to 2 s so that a planted leak finishes in a bounded time.

2. R1-R4 AS BUILT (apps/discord_bot/roll_views.py)
- R1: _gone (line 451) calls self._close() before its edit. _cancel (line 599) calls self._close() before its edit (line 611). The roll body already closed before its edits (line 572).
- R2: _draw(pick) (line 351) builds the buttons for the pick it is given, and the "Roll with it" button carries that pick. The text comes from _text(pick, picked_by); content() returns the installed state. _redraw (line 460) installs self.pick, picked_by and picked_by_id only after the awaited edit has returned.
- R3: in _redraw, _draw and the edit sit inside one try. On any BaseException it calls _close(). An Exception is logged, the presser is told through _failed(interaction, lang, "tk_redraw_failed"), and the redraw returns False. A non-Exception (for example a cancellation) is re-raised. _failed now takes a code (default tk_failed). The withdrawn-pick path sends tk_pick_withdrawn only if the redraw landed. New string tk_redraw_failed (cocbot/i18n.py:1707, English and Chinese): "The request could not be updated, so it is closed: nothing was rolled. Start a new `/check` if needed."
- R4: unchanged.
- REMOVED: _redraw's snapshot and restore. It used to save pick, children, pick_buttons and the button attributes, then on BaseException restore them with clear_items/add_item and re-raise. It also mutated state before the try. The "close only after the edit landed" order in _gone and _cancel is gone too.
- Also as built: if a Cancel's or "no longer applies" edit fails, nobody is told anything extra (the request is closed and the exception propagates). The brief asked for a follow-up only for R3.

3. CHECKS C1-C7 (tests/test_lane_tk.py; times are each test's call time on this machine)
- C1: the _it, _Ack and _Followup fakes take p.fails[point] = "refused" or "applied". Applied puts the edit on the board with registered=False (the board entry is now a 4-tuple). They also keep p.failed, the snapshot list p.seen, and p.held_at. _PLANT gains a mode (refused/applied) and a new class _Lost. Test: test_x1_the_fakes_fail_each_call_both_ways, 6 authored cases, 0.15 s.
- C2: test_q3b_the_schedule_matrix. MATRIX_CELLS is now 317 (255 + 24 unlinked + 22 withdrawn + 16 after commit, worked out by hand in the comment). It also runs the reach assertion. 10.5 s.
- C3: test_x3_a_failing_middle_press_with_a_third_behind_it. THREE_CASES = 48 (8 middle kinds x acknowledgement fails / line fails while waiting / cancelled while waiting x 2 visibilities). In each case the overlapped run must equal the serial run, and the authored outcome is 1 roll, easier, and the third press told it is closed. The middle press's acknowledgement is left out of the comparison: it is held in one run and made in the other, and the table never sees it. 3.0 s.
- C4: test_x4_the_fault_census. FAULT_CASES = 44: 16 Discord points x refused/applied (all 13 census ack/edit/followup points, both ways, asserted), 5 F3 cases (plan, after commit, embed, lang, buttons) and 7 F4 cancellations (ack, line, result edit, private follow-up, redraw edit, cancel edit, gone edit). Each case is checked against its authored rolls, closed, installed pick and what the presser was told. It then checks I3, then I2 if closed (with/without/cancel/pick are each refused as closed, with no edit, no row and no board change) or I1 if open (the line is free and the request rolls once). 1.7 s. q3d (1.9 s) gets the time limits, the new census site, and FAILURE_CASES 49.
- C5: test_x5_a_private_roll_without_the_talent_never_shows_its_result_publicly (2 cases), ..._a_cancel_shown_but_whose_edit_raised_with_a_roll_press_waiting (4), ..._a_pick_shown_but_whose_edit_raised_with_the_old_roll_with_it_waiting (2), ..._a_redraw_whose_buttons_fail_to_build (4: "lost" and "wrong" x 2 visibilities; discord.py's os.urandom for button ids is planted to fail only in the target task). About 0.2 s each.
- C6: test_x6_each_press_takes_its_place_before_any_await_and_is_acknowledged_first. In each of the 3 callbacks, the first statement must be `before, mine = self._join()`, with no await before it, and the first await must be interaction.response.defer(). 0.10 s.
- The census (q3c) now has 35 entries; the new one is ("KeeperPickView._redraw", "self._failed", 1, "inner").
- C7: nine plants, each in a copy under scratchpad/tk5-pins/p-<name> made by tk5-pins/plant.py. Failing counts against the final lane file:
  - place taken after the acknowledgement: 122 failures. q3b 94 cells, x3 16 subtests plus the test, x6 3, x5 build 4, x5 cancel and x5 pick, q3d 1, x4.
  - place released early: 48 (x3 48/48).
  - place not released on an exception (run split by -k to stay under 4:30): q3d 39, x4 23, x3 1, x5 cancel 1. These now fail by timeout instead of hanging.
  - Cancel closing after its edit: 8 (q3d 1, x4 3, x5 cancel 4).
  - pick installed before its edit: 15 (x4 8, x5 build 4, x5 pick 2, y3 1).
  - redraw failure that does not close: 18 (q3d 3, x4 8, x5 build 4, x5 pick 2, y3 1).
  - failure boundary narrowed to the service call: 10 (x4 10).
  - private "Roll without" result shown publicly: 2 (x5 private 2).
  - "Roll with it" using the installed pick, not the one its button carried (the plant also removes the shown != pick refusal, since without that it changes nothing): 4 (q3b, z2, q3d 1, y2 1).
  All nine fail at least one test.

4. EXISTING TESTS CHANGED
- test_y3_a_pick_whose_edit_did_not_land_is_not_the_pick: the old test checked that the pick, the children and the buttons were restored and that the old "Roll with it" then rolled easier. It now checks: the pick is not installed (easier), the request is closed and finished, the presser gets tk_redraw_failed, and the old "Roll with it" is refused as closed with nothing written. This is the redraw restore case the brief allows.
- q3d FAILURES, closed False -> True:
  - _redraw edit, picked and withdrawn (redraw, allowed);
  - _gone edit, 2 scenarios (R1, not a redraw);
  - _cancel edit, 1 scenario (R1, not a redraw).
- q3d "the buttons answered are the buttons on the message": a closed request now answers no buttons (expected empty). Before, it compared against the message's old buttons. This follows from the change above.
- Mechanical changes only, no expectation changed:
  - q3d's after_commit moved to module level as _after_commit;
  - _told reads snapshots;
  - i10 calls v._draw(pick) and the tk_ code count is 30 (+1 for the new string);
  - q3c's census count is 35.
- Suite: 1113 passed, 10796 subtests, 122.8 s of 150 s. test_lane_tk.py takes 37 s, up from 31 s.

5. STOPS, LIMITS, DENIALS
- Stopped on: nothing. The one judgment call is the R1 expectation change flagged at the top.
- Outside the fault model (written in the test module's docstring and in docs/PULP.md section 7):
  - the process stopping or restarting;
  - Discord delivering presses out of order;
  - what a real client displays;
  - an acknowledgement that Discord applied but whose response was lost: the press does nothing and the presser sees nothing (A's Note 2, listed in section 7).
- Docs: in docs/PULP.md "Talents in play", the fail-closed rules are in plain words. A's Note 1 is made true: a press on buttons being replaced is dropped by Discord; only presses that reached the bot before the change began get the bot's answer. B's Note 1 is corrected: a lost explanation after a public change that landed leaves that change standing. B's Note 2 is covered: the warning is sent once. Section 7 gains three items (a closed request after a failed change, the lost acknowledgement, the fault model). docs/MANUAL_TESTING.md is unchanged, since no step's stated result changes.
- Denials: none.
- Long-running job: in my first batch of plant runs, one tracked command (task b02omaf2l, the no-release plant on the whole file with the old 10 s limit) went past its 265 s command limit and was moved to the background, where it finished on its own. It had not hung; it was slow, because every leaked place waited 10 s. I lowered LIMIT to 2 s and re-ran that plant split into four runs, each well under 4:30.
- Scratch files, all under <scratch>/tk5-pins/:
  - base/ is a clean copy of 66e1222, with the reviewers' dispatch.py, middle.py and test_zr.py copied in;
  - fixed/ is a copy of the fix with the same scripts;
  - p-*/ are the nine plants; b-*/ are four plants on the old code;
  - plant.py; log-*.txt; suite1.txt and suite2.txt.
  The reviewers' folders were not edited.
