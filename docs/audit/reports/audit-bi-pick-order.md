AUDIT TK4-A
THE GATE: FAILED. Item (2) is not complete: the schedule matrix never reaches 4 of the 13 waiting points its own census says it holds. Items (1) and (3) held for the ordering class. Every gap I found can be fixed in the tests alone, plus one MINOR about how a failure is read.

Paths below are relative to <scratch>/rv16. All my scripts and logs are under work-a/.

LENS 1: THE CONSTRUCTION. Holds.
Here is what runs between a press arriving and it taking its place:
- discord/state.py:814-823 parse_interaction_create runs synchronously and calls ViewStore.dispatch_view (ui/view.py:1054-1085), also synchronous. That does the lookup by (message id, custom id), discards an item whose view is None (1078-1080), then calls _dispatch_item (622-626), which only does create_task.
- Inside the task, _scheduled_task (view.py:587-600) runs these steps:
  - item._refresh_state: Button does not override it, and the base at item.py:122 returns None.
  - await item._run_checks (item.py:198-205): awaits Item.interaction_check, which returns True without awaiting anything (item.py:229-261). Buttons have no parent.
  - await self.interaction_check: the default at view.py:533 returns True, and KeeperPickView does not override it.
  - it sets the timeout expiry, then awaits item.callback.
- None of these coroutines ever yields, so the task does not suspend before the callback's first statement: _join at roll_views.py:481 (pick), 511 (roll) and 591 (cancel). _join (408-412) is synchronous.
- Tasks start in create_task order. No eager task factory is set anywhere in apps/ or cocbot/ (grep found nothing).

Release of the place:
- Every callback releases in a finally block (505-506, 516-517, 606-607). Nothing can exit before _join. Normal return, a stated refusal, an exception (acknowledgement included) and a CancelledError all release.
- _leave (419-427) completes this press's future only once the future before it is done. So a press is never released early, and `if not mine.done()` makes the release happen once.
- _turn (414-417) uses asyncio.wait, which never cancels the press ahead. The futures in the line are never cancelled.

LENS 2: REPLAY OF CONFIRMATION B's MAJOR 1. Fixed.
All six of B's pairs, public and private. The first press's acknowledgement was held, and also each other waiting point it reaches. Run once with direct callbacks and once through a real discord.py ViewStore (the fake edit registers the view after it lands, as Interaction.edit_original_response does).
- 54 cells, 0 differences from the presses run in arrival order (work-a/lens2c.txt).
- with/without: Regular, 1 talent row easier.
- without/with: Hard, no talent row.
- cancel/with: no roll.
- with/cancel: easier.
- change to bonus, then with: pick-changed refusal.
- change to bonus, then easier: final pick easier.

LENS 3: THREE AND FOUR PRESSES. No defect.
- 17 sequences covering all the shapes the brief asked for: pick/roll/cancel, roll/pick/roll, roll/roll/roll, pick/pick/roll from the old screen, a refused press in each position, and four-press runs by the same person and by different people. Public and private.
- Holds: every waiting point of press 1 crossed with every waiting point of press 2, plus press 3's first point; every release order.
- Direct callbacks: 1682 cells, 0 failures. ViewStore: 123 cells, 0 failures.
- In 45 store runs discord.py dropped a press; see NOTE 1.
- Extra states the matrix lacks (withdrawn picker, unlinked, impossible, unknown skill, expired): 760 direct and 303 store cells, 0 failures (work-a/extra.txt).
- Invariants checked in every run, none violated: at most one roll; nothing lands after a result or closing line; no result embed on the public message in a private campaign; every follow-up carrying an embed is ephemeral.

LENS 4: FAILURES IN A LINE. No defect.
- A failure raised at each waiting point of press 1, then of press 2, with presses waiting behind. Also press 1's task cancelled at each of its points, and the service failing before and after its commit.
- 211 cells (118 direct, 93 store), all equal to the same failures run one after the other (work-a/lens34.txt).
- Holding the /rolls failure warning while presses wait: 24 cells, 0 failures (work-a/failedhold.txt).

LENS 5: PLANTED MISTAKES. Counts are failing matrix cells out of 255 and failing failure-census cases out of 48, then my lens 2 and lens 3 harness.
- No line: matrix 98, census 1; my harness 30/54 and 980/1682.
- Line taken after the acknowledgement: matrix 70, census 1; my harness 24 and 804.
- Place released before the body's last answer: matrix 28, census 0; my harness 6 and 248.
- Place not released on an exception: matrix 0. The census HANGS at tests/test_lane_tk.py:1560 (I killed it at 250 s; the faulthandler dump confirms the spot). See MINOR 3.
- Redraw that does not restore on failure: matrix 0, census 2.
- Failure boundary narrowed to the service call: matrix 0, census 0. The whole of test_lane_tk.py still passes (43 passed, 1089 subtests). See MINOR 2.
Plant script: work-a/plant.py; copies: work-a/p-*; logs: work-a/plant-*.log.

LENS 6: SUITE COUNTS on src.
- test_lane_tk.py, test_pulp_talents_t4.py and test_lane_r.py together: 146 passed, 2411 subtests, 57.0 s.
- Whole suite: 1105 passed, 10617 subtests, 103 warnings, 120.8 s, within the 150 s budget, no failures.

FINDINGS

MAJOR 1: The matrix does not hold every waiting point the census says it holds.
- Class: a check that claims coverage it does not have. Invariant broken: every census entry labelled "ack", "edit" or "followup" (tests/test_lane_tk.py, CENSUS) is held in at least one matrix cell.
- Measured with work-a/run/tests/test_zr.py (output work-a/reach.txt). These 4 are never reached by test_q3b:
  - KeeperPickView._gone edit_original_response #1
  - KeeperPickView._gone followup.send #1
  - KeeperPickView._failed followup.send #1
  - KeeperPickView._roll_body followup.send #1 (the withdrawn pick)
- Cause: the matrix only uses the "none" and "changed" screens. The unlinked, withdrawn-picker and after-commit screens never appear in it.
- Effect: a new await in _gone, or in the withdrawn-pick path, joins the census and passes the census test without any order check.
- I held all four points myself (lenses 3 and 4): 0 failures. So the code is sound there and only the check is incomplete.
- Fix in tests: add those screens or press kinds to the matrix, and assert that every census point labelled ack/edit/followup is reached by some cell (record the call site, as test_zr does).

MINOR 1: An edit that Discord applies but whose call still raises is treated as not made.
- Class: the request's state follows whether the edit call raised, not what the message shows.
- Invariant broken: the state the line serves later presses against equals the message as the table last saw it.
- Where: roll_views.py:461-470 (_redraw restores the old pick and buttons), 598-605 (_cancel closes only after its edit returns), 445-450 (_gone).
- Reproduction, with the fakes and with a ViewStore: work-a/run/tests/test_zc.py::ZC::test_zc_lost, output work-a/c.txt.
  - (a) Public campaign, Keeper has picked easier. Alice presses Cancel and its acknowledgement is held. Alice presses Roll without, which waits its turn. Cancel's edit lands (the "withdrew the request" line, no buttons), then raises. Cancel's press ends without closing the request. Roll without then rolls and edits the result over the withdrawal line. Result: 1 roll, and a result lands after the closing line. The same happens with Roll with it (talent row easier). That contradicts docs/PULP.md:464-465.
  - (b) Carol changes the pick to bonus while Alice's Roll with it (pressed on the easier screen) waits. Carol's edit lands, then raises. The view goes back to easier, and Alice rolls with easier after the message showed Carol's bonus pick. Carol is told nothing.
  - On real discord.py, store_view runs only after a successful edit (interactions.py:614-617). So after (b), the buttons on the message are not registered and none of them answer.
- Why MINOR and not gate-failing: it needs a lost response or a task cancelled mid-request. It is not an ordering defect: the same failure run one after the other gives the same result. Each roll is the one the roller pressed, and no roll is ever duplicated.
- Owner's call. A fail-closed option: close before the Cancel edit (as a roll press does), and close on an unclear redraw failure. The cost is only buttons that stop answering, which the gate already accepts.

MINOR 2: No test checks what the roller is told after a failure that follows the commit.
- Invariant (lane brief Q2, Y1): every unexpected roll-press failure points the roller to /rolls.
- The narrowed-boundary plant passes the whole of test_lane_tk.py, yet the roller gets no message: in work-a/b-p-narrow.txt the follow-ups are [], while src sends tk_failed (work-a/b-run.txt).
- test_y1 (tests/test_lane_tk.py:1086-1123) only covers failures inside the service. The failure census does not look at what anyone was told.
- Fix in tests: in the failure census, for every case with rolls=1 and closed, assert the roller's follow-up is FAILED.

MINOR 3: The failure census catches "place not released" only by hanging.
- tests/test_lane_tk.py:1560 calls arun with no time limit, so a leaked place makes the suite hang instead of fail.
- Fix: put a time limit on that wait (asyncio.wait_for) so the leak shows up as a failure.

NOTE 1: Presses that arrive during a redraw's edit are dropped by discord.py, not queued.
- _draw calls clear_items (roll_views.py:350), which detaches the shown buttons (view.py:498-509) before the edit's await (463). dispatch_view then drops any press on them (view.py:1078-1080), and Discord shows its own failure message.
- Seen in store runs: (pickB, with) with the edit held dispatched only [0]; (pickB, with, cancel) dropped Cancel.
- docs/PULP.md:433-434 ("takes its place ... the moment it arrives") and 447-449 ("only a press that arrives while the change is being made gets the bot's answer") are inaccurate. The press that gets the bot's answer is one that arrived before the change started (while the pick waits for its acknowledgement or its turn). Nothing is rolled wrongly; this goes to section 7.

NOTE 2: An acknowledgement that Discord applied but whose call raised makes the press do nothing, with no message to the presser. Known-limits item.

NOT COVERED (needs real Discord)
- How often edits are applied but their responses lost, and when the bot's tasks get cancelled.
- Real gateway delivery order and latency.
- How the client renders the failure message for dropped presses.
- A press waiting longer than the interaction token's life behind a stalled HTTP call.
- What the code assumes: an exception from edit_original_response means the edit did not land; and the gateway delivers presses in the order they were made.

DENIALS: none. I changed nothing under src/ or papers/. I wrote only in work-a/, did not start the bot and made no network calls.
