REPORT LANE TK4

Worktree <repo> (branch lane-r, base 59c9876). Nothing committed. Changed files: apps/discord_bot/roll_views.py, tests/test_lane_tk.py, docs/PULP.md. Scratch work (pre-edit copies, the plant script, the planted copies and their logs) is in <scratch>/tk4-pins.

1. Q1: how the order is fixed
- Construction: a chain of futures that belongs to the view. self._last is the future of the latest place in the line. _join() (roll_views.py:408) creates the press's own future, swaps it in as the latest, and returns (before, mine). This is plain synchronous code. _turn(before) (:414) waits only when the press before has not finished. It waits with asyncio.wait((before,)), so cancelling a waiting press never cancels the press ahead of it. _leave(before, mine) (:419) runs in a finally on every exit. It completes mine at once if the press before has finished, and otherwise only when that press finishes (add_done_callback). So a press that fails early, even before its turn, can neither open the line early nor block it. There is no lock, no table, no thread and nothing outside the view. asyncio.Lock is gone.
- The first statement of each callback, before any await, is the same: before, mine = self._join(). This is at :481 (_pick's cb), :511 (_roll's cb) and :591 (_cancel). Next comes try: await interaction.response.defer(). The acknowledgement does not wait for the line. Then await self._turn(before), then the body, then finally: self._leave(before, mine).
- discord.py 2.7.1 source, showing nothing can wait between dispatch and those statements:
  - state.py:814-823: parse_interaction_create calls ViewStore.dispatch_view synchronously for each component interaction, in gateway order.
  - ui/view.py:1054-1085: dispatch_view is synchronous and calls item.view._dispatch_item.
  - ui/view.py:622-626: _dispatch_item calls asyncio.create_task(self._scheduled_task(...)), one task per press, created in arrival order. The loop starts ready tasks first-in, first-out.
  - ui/view.py:587-598: _scheduled_task runs _refresh_state (synchronous), then await item._run_checks(...) and await self.interaction_check(...), then await item.callback(interaction).
  - ui/item.py:198-204 (_run_checks) and the default interaction_check methods (ui/item.py:229-261 and ui/view.py:533-559) just return True. KeeperPickView overrides neither. Awaiting a coroutine that never suspends does not yield to the loop.
  - So a press's task runs without suspending from its start into our callback's _join(). The first real suspension is the defer's HTTP call (interactions.py:892-900), and by then the place is taken.

2. Q2: the failure boundary
- Roll presses: the body is now _roll_body (:520), with one try around everything: the roller check, the closed/window check, the pick-changed check, the language read, run_check, the result build and every answer. A stated refusal sets stated=True before its answer: the roller check, the window check, pick changed, RequestGone, PickWithdrawn, CheckTargetError and CharacterError. A failure while giving that answer is re-raised to discord.py's on_error, which logs it; the request stays open and nothing is written. Any other failure closes the request and sends tk_failed. That includes the language read (confirmation B Note 1, confirmation A Note 2), a missing roll (now raises inside the boundary) and every display failure. The language for tk_failed falls back to the request's language if the read itself failed. The separate inner display except is gone: it is the same boundary.
- Redraws: one helper, _redraw (:453), saves the pick, picker and children (the same objects) and the named buttons. It draws and edits, and on any failure (BaseException) restores them and re-raises. It is used for a Keeper's pick and for the withdrawn pick (confirmation B Note 2, now restored).
- _gone (:444) handles a request that no longer applies, at a pick or a roll press. It now edits the message first and closes only once the edit has landed, then sends the follow-up.
- Cancel likewise closes only after its edit lands.
- Reason for those two: with close-then-edit, a failed edit left a closed request whose message still showed buttons that no longer answer. That breaks "buttons answered equal buttons shown". Now a failed edit leaves the request open as the table sees it, and nothing is written either way. This changes only the failure paths. No string, roll or permission changed, and no Tk-Tk3 test expectation changed.
- Acknowledgement failure: the defer is inside the try/finally after _join. If it raises, the exception goes to on_error: nothing is read, rolled or changed, and the place is released through finally.

3. Q3: the checks (tests/test_lane_tk.py)
(a) Fakes:
- _Ack (replaces FakeResponse inside _it): the first response is awaited, can be held through the press's holds["ack"], and counts as done only once it completes. A second first response fails an assertion, including while the first is still on its way.
- _Followup: asserts the press was acknowledged, and can be held.
- The edit asserts the acknowledgement completed, and can be held.
- holds maps "ack", "edit" or "followup" to an event that holds the first such call; reached records which held point was reached.
- board records the message (content, embed, buttons and the button objects) as each edit lands.
- _Deadline now builds on _Ack.
- test_q3a_the_fakes_model_waiting pins all of the above.

(b) Matrix, test_q3b_the_schedule_matrix: 8 kinds.
- The kinds: a Keeper's first pick (KEEPER, easier); a change of pick (CAROL, bonus die); Roll with it from the current screen; Roll with it from the screen showing the previous pick (a button carrying a bonus die, while the pick is now easier); Roll without; Cancel; a bystander (BOB on Roll without); another campaign's Keeper (DAVE on a pick button).
- Starting screens: the screen with no pick yet is used for pairs containing a first pick (there is no Roll with it then; 6 kinds, 11 pairs). Otherwise the screen where the Keeper picked a bonus die and then changed to easier is used (7 kinds, 49 ordered pairs, including pairs of the same kind).
- Each pair runs in the public and the private campaign.
- Every waiting point the first press reaches (its acknowledgement, its edit, its private follow-up) is held while the second press is dispatched and runs until it settles.
- Compared with the one-after-the-other reference: the rows in rolls, roll_talents and campaign_events (every column except *_at), the final public message (content, embed, buttons), what each presser was told (response kinds, follow-ups, edits), exceptions, and the request's state (pick, picker, closed, finished, buttons).
- Each run restores the same database file and uses the same /check interaction id and the same dice.
- Authored cell count: 255 (derivation written next to MATRIX_CELLS); asserted, and it matched on the first run. The test takes 8.6 s.

(c) Census, test_q3c_every_waiting_point_is_listed with the module-level CENSUS: 34 authored entries, each (function, what is awaited, ordinal, role).
- Roles: ack, edit or followup (the points the matrix holds), line, inner (the view's own coroutine, whose awaits are listed too) and unreached. The only unreached entry is _reply's response.send_message: every press is acknowledged first.
- _census() parses roll_views.py. It walks every method of KeeperPickView with its nested callbacks, plus every module function the class references. It asserts run_check is synchronous and contains no await.
- The failure census asserts its keys equal the census, so a new await fails both until it is listed in both.

(d) Failure census, test_q3d_the_failure_census: 48 authored cases covering all 34 entries.
- The unreached entry has no case, and the test shows it is never hit. Helper entries get one case per press type that reaches them.
- Planting: the failure is raised only when the call comes from that await's lines. The test reads the calling frame's qualified name and line against the census's line range. It does this through the fakes for interaction calls, and through wrappers on _turn, _refuse, _gone, _redraw, _failed, _roll_body, _reply and asyncio.wait. It asserts the plant fired exactly once.
- Checks for every case: rolls written equal the authored number (0 or 1), and with 0 every table count is unchanged; closed equals the authored value; when nothing is rolled, the buttons answered are the identical objects on the message as last landed (none once closed).
- When closed: Roll with it, Roll without and Cancel are all told it is closed and write nothing.
- When open: a later Roll without still rolls once, which shows the line is free (except where the request can no longer roll: expired, unlinked, unknown skill).
- The two planted mistakes: I read them as confirmation A's m7, the request reopened when showing the result fails, at the public result edit and at the private result. Planted in a scratch copy (reopen-display), 6 failure-census cases fail: the public edit x2, the private line edit x2 and the private result follow-up x2. Every Tk-Tk3 test still passes, as A found.
- A broader plant, reopened after any unforeseen roll failure, fails 8 failure-census cases plus 12 test_y1 subcases.
- The test takes 1.9 s.

(e) Historical plants, each in its own copy under tk4-pins/, failing matrix cells out of 255:
- No line at all (_turn returns at once): 98 (70 with the acknowledgement held, 28 with the edit held). The census test and the z2/y2 tests also fail.
- Line taken after the acknowledgement: 70, all with the acknowledgement held. 1 failure-census case also fails.
- The actual roll_views.py at 59c9876 dropped into the current tests: 70, all with the acknowledgement held. The census and failure census also fail.
- Roll with it using the current pick and not the one its button carried: 0 matrix cells. This plant changes the reference and the overlapped run the same way, and the matrix compares only the two. It is caught by the authored tests instead: test_z2_a_pick_change_then_a_roll_press, test_y2 (second='roll_with_button'), and 1 failure-census case (the pick-changed refusal is never reached). So the matrix alone does not catch this class. It catches order defects, and the "what is rolled" reference stays pinned by the Tk-Tk3 tests, as the brief describes.

4. Existing tests and suite
- No expectation changed. The only lines removed from the test file are the old _it and _Deadline fakes (the import and the fake bodies), now _Ack, _Followup and the new _it. That changes how the fakes are read, not what the tests expect. Every Tk-Tk3 test passed unchanged before and after the new fakes.
- Whole suite: 1105 passed, 103 warnings, 10617 subtests passed in 114.8 s, EXIT=0, within the 150 s budget. Baseline from the reviews: 1101 passed, 10316 subtests, about 110 s.
- tests/test_lane_tk.py alone: 43 passed, 1089 subtests, 29 s.
- tests/test_pulp_talents_t4.py passes. The W8 edit-keyword scan covers the new _gone and _redraw edits.

5. Limits, stops and denials
- Stopped on: nothing. No change in cocbot/, no table, no persistent view, no new string.
- Docs (docs/PULP.md "Talents in play" and section 7):
  - the order of presses (place taken on arrival, acknowledged at once, one at a time, a failing press gives up its turn, a failed acknowledgement does nothing);
  - every redraw or closing edit that does not reach Discord changes nothing;
  - the failure sentence now covers the press from its first reading to its last answer, and a refusal whose answer is lost leaves the request as it was;
  - leftover buttons after a request closes get Discord's own failure message and roll nothing (a press already in flight is told it is closed).
  No rulebook wording.
- Not reached by any test:
  - real Discord: real latency, the real 10062, client rendering, and whether gateway delivery order equals press order;
  - an edit that Discord applied but whose response was lost (we restore, and the table shows buttons whose ids were never stored; nothing rolls);
  - a view cancelled by a restart. Its loss is unchanged from before.
- Denials: none. No command ran longer than about 36 s. No long-running jobs. The papers were only read.
