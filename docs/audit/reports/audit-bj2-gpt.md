AUDIT TK4-B
THE GATE: FAILED — Arrival order is fixed, but a failure while rebuilding buttons can lose a roll or produce a wrong roll. I reproduced both through discord.py’s dispatcher. The checks also have material coverage gaps.

Reviewed frozen commit 66e1222. All review scripts, mutation copies and receipts are under work-b/. The three reviewed source files match the untouched copies by SHA-256.

1. ARRIVAL ORDER — PASSED

apps/discord_bot/roll_views.py:408–426, 481–506, 511–517, 591–607.

All three callbacks take their place with `before, mine = self._join()` before their first await. The acknowledgement starts immediately. The body waits for its predecessor, and a finally block releases its place. A failing middle press defers its release until its own predecessor finishes.

The installed discord.py 2.7.1 source supports this construction.

- discord/state.py:823 and discord/ui/view.py:1054–1085 dispatch the component.
- discord/ui/view.py:622–626 creates a task for the press.
- discord/ui/view.py:587–598 runs the preliminary checks and invokes the callback.
- discord/ui/item.py:198–204, 229–261 and discord/ui/view.py:533–559 show that these ordinary buttons and this view inherit checks that complete without suspending.

I found no suspension between starting a dispatched task and joining the line.

I also tested a third press behind a failing middle press. Across eight middle-press kinds, both visibilities and three failures — acknowledgement failure, line-wait failure and task cancellation — all 48 comparisons preserved the original first roll.

Receipt: middle.py, middle-copy.log.

2. THE MATRIX IS REAL — PARTLY PASSED

tests/test_lane_tk.py:90–177, 1284–1424.

I instrumented all 255 cells, exceeding the requested sample of twenty.

                         Public    Private
Acknowledgement             60         60
Message edit                37         37
Follow-up                   23         38
Total                      120        135

Every held run showed the following.

- The first task was unfinished, with its actual pending future in the designated event’s waiters, before dispatching the second press.
- The first task remained there after the second press ran.
- The second acknowledgement completed. The second task was suspended inside `_turn` at roll_views.py:416, with no edit or follow-up.
- The reference completed the first callback before starting the second.

For example, the first public pick held at acknowledgement had the first task suspended through lines 486, 46, 104 and 163 of the callback and fakes. The second task was in `_turn` through lines 487 and 416.

All 120 reference runs and their corresponding overlapped runs started with matching database file hashes, initial screens, dice sequences and original `/check` interaction ID.

One qualification: the individual button interaction IDs differ. For example, reference 10172/10173 versus overlap 10174/10175. tests/test_pulp_discord_play.py:25–30 allocates them from a counter. The production request uses the original command ID for recording, so this did not affect the stored rolls. My independent extension used matching button IDs too.

What the comparison actually includes

- rolls — 27 of 29 columns.
- roll_talents — 10 of 11 columns.
- campaign_events — 12 of 13 columns.
- Final public content, serialized embed and button descriptions.
- Each presser’s response kind, follow-up content, embed, buttons, ephemeral flag and original-response edits.
- Exception types.
- Current pick, picker ID, closed and finished flags, and current button descriptions.

The excluded database columns are rolls.created_at, rolls.updated_at, roll_talents.created_at and campaign_events.created_at. All roll-defining fields are included. I found no omitted database value that could conceal a different effect, participant, difficulty, dice result or visibility in these cases.

The comparison also omits embed timestamps, button IDs, disabled state, row placement, routing, callback bindings, acknowledgement arguments, picker display name, request deadline, queue state, pinned IDs and stored request arguments. These omissions could conceal a routing or later-press defect.

There is a concrete defect in the comparison of earlier edits. See MINOR 1.

Historical mutation results

- No waiting for the line — 98 failing cells, comprising 70 acknowledgement holds and 28 edit holds.
- Joining after acknowledgement — 70 failing cells, all acknowledgement holds.
- Using the current pick instead of the button’s pick — zero unequal outcome cells. The matrix nevertheless failed its final count assertion, 262 versus 255, because seven additional private follow-up holds became reachable.

The historical order defects are caught. The third mutation illustrates the limits of comparing the same implementation against itself.

Receipts: observe.py, traces.jsonl, summary.log, noline.log, late.log, current.log.

3. THE MATRIX IS COMPLETE — FAILED

The source has five button actions.

- Pick easier.
- Pick bonus_die.
- Roll with it, carrying the drawn effect.
- Roll without.
- Cancel.

The relevant presser categories are the roller, primary Keeper, assistant Keeper, bystander and another campaign’s Keeper. A withdrawn assistant is an additional authorization state. Either effect button may be a first pick, a change or a repeat.

The authored matrix covers eight selected kinds on two starting screens. It runs eleven ordered pairs from the empty screen and 49 from the changed screen, per visibility.

Its omissions include the following.

- Empty screen — every pair without the designated first-pick kind, including cancel/without and without/cancel.
- A single existing pick — all pairs.
- Changed screen — the reverse direction of change, repeat picks, most actor/button combinations and most wrong-person combinations.
- Closed requests — already rolled, cancelled or closed because the pin no longer applies.
- Expired requests.
- Campaign unlinked, relinked or archived.
- Investigator left or replaced.
- Picker withdrawn and subsequently cleared.
- Lost talent, impossible effect and unknown target.
- Unexpected failure after commitment and failure-warning delivery.
- A first press itself waiting behind another press, including a failing middle press.

For these states the omitted waiting paths include the `_gone` edit and follow-up, withdrawn-picker edit and follow-up, the failure warning, and actual suspension in `_turn`. The normal matrix does exercise the second press waiting in `_turn`.

Independent extension

I ran the real callbacks with both visibilities, all five fixture identities across available buttons, both directions of changed pick, stale buttons where applicable, and the state variants above. The extended harness used SQLite snapshots in memory, fixed interaction IDs and the same dice for each comparison. Closed and superseded buttons were exercised directly as already-dispatched callbacks.

The extension covered 30 starting-state variants per visibility.

- 39,200 serial references.
- 39,200 acknowledgement holds.
- 39,200 line holds, using an additional earlier refusal.
- 35,010 follow-up holds.
- 6,400 edit holds.
- 119,810 overlapped comparisons in total.
- Zero unequal outcomes.

Another 48 comparisons held the recovery warning after a failed public result edit, private announcement edit or private result follow-up. All matched their references.

The 48 failing-middle-press comparisons described in section 1 also passed.

These results support the construction. They do not establish that the authored matrix is complete. The failure outside the await census in MAJOR 1 produced an incorrect reference outcome too.

Receipts: extend.py, more1.log, more2.log, more3.log, supplement.py, supplement.log, middle.py.

4. WAITING-POINT CENSUS — CURRENT LIST CORRECT, ENFORCEMENT INCOMPLETE

My independent AST parse found exactly the same 34 await sites.

apps/discord_bot/roll_views.py

- `_reply` — 49 follow-up, 51 initial response.
- `_turn` — 416 asyncio.wait.
- `_refuse` — 438 reply.
- `_gone` — 447 edit, 451 follow-up.
- `_redraw` — 462 edit.
- `_failed` — 475 follow-up.
- Pick callback — 486 defer, 487 turn, 490 and 499 refuse, 502 gone, 504 redraw.
- Roll callback — 513 defer, 514 turn, 515 roll body.
- Roll body — 528, 533 and 537 refuse, 548 gone, 552 redraw, 553 follow-up, 557 and 561 reply, 571 and 574 edit, 580 follow-up, 588 failed.
- Cancel — 593 defer, 594 turn, 596 and 600 refuse, 602 edit.

Line 51 is unreachable from these acknowledged callbacks.

`run_check` at 277–308 is synchronous. I checked the planning, specialization-title and roll-service paths. There are no awaits in the cocbot Python source. Synchronous SQLite work can block the event loop, but it cannot yield to a later callback on that loop.

Source-test mutations, tests/test_lane_tk.py:1667–1702

- Add an await in the roll callback — failed.
- Remove the roll-body await — failed.
- Swap defer and turn — passed.
- Move defer ahead of `_join` — passed.
- Add a direct await in `_reply` — failed.
- Introduce an additional suspension through an indirectly reached helper while preserving the original awaited expression — passed.

The census compares sorted function, expression and occurrence triples. It discards source order and locations. It scans named module functions referenced directly by the view, without recursively following their callees.

Consequently, the current list is accurate, but the test does not establish the stronger claim that every newly introduced waiting point or dangerous movement must fail it.

Receipts: observe.py, add.log, remove.log, move.log, prejoin.log, helper.log, transitive.log.

5. FAILURE CENSUS — PASSED FOR THE LISTED REACHABLE SITES

tests/test_lane_tk.py:1426–1582.

I independently recorded the production stack frame and actual line whenever the planted exception fired. All 48 cases fired exactly once at the intended site. They cover 33 distinct reachable awaits. The remaining await is the unreachable initial-response branch.

I independently checked all 48 outcomes, including the queue’s completion and attachment of displayed request buttons.

- 36 cases left zero rolls and an open request.
- Two left zero rolls and a closed request. Both had already successfully edited the message to indicate that the request no longer applied.
- Ten left one roll and a closed request.

Examples of the independently checked outcomes:

- Failed acknowledgement — no roll or change.
- Failed pick edit — previous pick and five original buttons retained.
- Failed withdrawal edit — previous pick and five original buttons retained.
- Withdrawal follow-up failure after a successful edit — no pick and four buttons.
- Failed campaign-gone edit — open, five buttons.
- Failed campaign-gone follow-up — closed, no buttons.
- Failed cancellation edit — open, previous buttons retained.
- Failed result edit or delivery — one roll, closed.
- Failed recovery warning following commitment — one roll, closed.

The request-reopening mutation from confirmation A now fails six Q3d cases.

- Public result edit, with and without.
- Private announcement edit, with and without.
- Private result follow-up, with and without.

The census has real value. Its limitation is that it plants failures at the awaited call boundary. A synchronous failure immediately before that boundary can escape coverage, as demonstrated below.

Receipts: cases.json, observe.py, reopen.log.

6. THE REFERENCE AND THE FIVE AUTHORED-EXPECTATION MUTATIONS

Each mutation was run against the complete tests/test_lane_tk.py in its own copy.

Current pick instead of carried pick — four failures.

- test_z2_a_pick_change_then_a_roll_press
- test_y2_a_press_waiting_its_turn_was_acknowledged_before_it_waited
- Q3d’s changed-pick refusal case
- Q3b’s cell-count assertion

Private result embedded in the public announcement — one failure.

- test_i8_private_campaign_public_request_private_result

Investigator pin removed — four failures.

- test_z1_a_request_rolls_only_for_its_campaign_and_investigator, covering leaving and rejoining with a different investigator, with and without the talent.

Picker authority recheck removed — four failures.

- test_z1_a_pick_by_someone_no_longer_a_keeper_is_cleared
- Three Q3d withdrawn-picker cases.

Window ignored — thirteen reported failures.

- test_y4_the_window_refuses_at_exactly_thirty_minutes_and_accepts_just_before
- test_z3_the_request_ends_thirty_minutes_after_it_was_posted, eight subcases plus its enclosing test.
- Three Q3d expired-request cases.

All five requested mutations were caught by earlier authored expectations.

I also planted two narrower mistakes. Both passed all 43 lane tests and 1,089 subtests. See MAJOR 3 and MAJOR 4.

7. DOCS AND WHOLE SUITE

docs/PULP.md:433–437 — Supported for dispatched callbacks. Acknowledgement starts immediately and the line preserves body order.

438–442 — Supported by the pin, campaign and investigator probes.

443–445 — Supported for rejected edits. Too broad for synchronous redraw construction failure and delivery followed by a lost response.

446–449 — Supported for ordinary changed-pick and withdrawn-picker handling. MAJOR 1 and MAJOR 2 are exceptions.

450–457 — Supported in ordinary operation, including fresh planning and private delivery.

458–463 — The roll failure boundary covers the database read through delivery. The warning is best effort. The sentence saying a refusal whose answer fails leaves the request as it was is too broad. See NOTE 1.

464–468 and 827–833 — The window and removal of request routing after closure are supported. The distinction between already-dispatched callbacks and newly arriving presses is correct. Exact client wording remains unverified.

Whole suite on frozen src, supplied Python interpreter, bytecode disabled, pytest cache disabled:

1105 passed, 103 warnings, 10617 subtests passed in 124.56 seconds.
EXIT=0.
The suite reported 124.6 seconds against its 150-second budget.
test_lane_tk.py accounted for approximately 31 seconds.

Receipt: suite.log.

FINDINGS

BLOCKER — None.

MAJOR 1 — A failed button rebuild can lose a roll or make a roll using a pick that never landed.

apps/discord_bot/roll_views.py:349–373, 457–469, 535–545.
discord/ui/button.py:130–133.

`_redraw` changes the stored pick and calls `_draw()` before entering its rollback try block. `_draw()` clears the existing buttons before constructing replacements.

I planted one OSError in discord.py’s generation of a replacement button ID. No production source modification was needed. The dispatcher, callbacks and SQLite writes were real. The fault was restricted to the intended pick task.

Wrong-roll reproduction, public and private:

1. Alice has a Hard request. The displayed pick is easier.
2. Dispatch Ken’s change to bonus_die. Hold its acknowledgement.
3. Dispatch Carol’s change back to easier.
4. Dispatch Alice’s Roll with it from the original easier screen. Its acknowledgement completes while it waits.
5. Release Ken. His bonus_die edit lands.
6. Carol’s button construction raises before any message edit.
7. Alice’s queued callback sees the internally installed easier pick and rolls.

Observed result: regular, net zero, natural 75, one easier talent row. The last successfully displayed pick was bonus_die. Carol’s easier pick never reached the table.

Control: reject Carol’s edit inside the existing rollback boundary instead. The bot retains bonus_die and refuses Alice’s stale press, writing zero rolls.

Lost-roll reproduction:

1. Start from easier.
2. Dispatch Carol’s bonus_die change and hold its acknowledgement.
3. Dispatch Alice’s Roll with it from easier.
4. Release Carol and fail her first replacement button construction.

Observed result: no edit landed, zero rolls, internal pick bonus_die, zero remaining children. Alice gets a changed-pick refusal despite the displayed pick never changing.

The corresponding rejected-edit control rolls easier once.

This fails the gate independently of network ambiguity. The whole tentative state change, including construction of the replacement buttons, needs rollback protection.

Receipts: dispatch.py, verified.log, cases draw2, draw3, reject2 and reject3.

MAJOR 2 — An applied edit whose response is lost can be followed by an incorrect queued roll.

apps/discord_bot/roll_views.py:462–469, 535–545, 602–605.
discord/interactions.py:590–619.

I exercised the installed library’s ViewStore dispatcher and original-response payload construction offline. The adapter applied the outgoing edit to the simulated message, delivered its component update to ViewStore, then raised TimeoutError instead of returning the HTTP response.

Cancellation reproduction, both visibilities:

1. Start from easier.
2. Dispatch Alice’s Cancel and hold its acknowledgement.
3. Dispatch Alice’s Roll with it. Its acknowledgement completes.
4. Release Cancel.
5. Apply the cancellation message and removal of its buttons, then lose the HTTP response.
6. The queued roll runs because `_close()` was never reached.

Observed result: the cancellation message saying nothing was rolled lands, then a regular 75 with easier is stored and the cancellation message is replaced by the result or private announcement.

Pick reproduction:

1. Start from easier.
2. Dispatch a change to bonus_die and queue Alice’s original Roll with it.
3. Apply the bonus_die edit, then lose its HTTP response.
4. `_redraw` restores easier internally.
5. Alice’s queued callback rolls easier despite the successful bonus_die edit.

This is distinct from a rejected edit. It requires an already-dispatched press, so the earlier observation that newly pressed buttons would simply stop answering does not cover it.

The offline adapter establishes the application’s response to ambiguous delivery. A live Discord occurrence and its frequency remain unverified.

Receipt: verified.log, cases acceptedcancel and accepted2.

MAJOR 3 — The gate misses an early release that lets a third press make the wrong roll.

apps/discord_bot/roll_views.py:419–426.
tests/test_lane_tk.py:1405–1424, 1566–1582.

This is a test gap. The frozen implementation behaved correctly.

I replaced `before.add_done_callback(done)` with immediate `done()`.

All 43 lane tests and 1,089 subtests passed.

Exact distinguishing sequence:

1. Hold Alice’s Roll with it at acknowledgement, with easier picked.
2. Dispatch a middle press whose acknowledgement fails, whose line wait fails, or which is cancelled while waiting.
3. Dispatch Alice’s Roll without before releasing the first acknowledgement.
4. Release the first acknowledgement.

The frozen code stores regular 75 with easier. The mutant stores hard 75 without a talent. All 48 independent comparisons distinguish them.

Q3d’s overlap case ends after the failing second press and the successful first press. Its later retry therefore cannot observe premature release.

Receipts: early.log, middle-copy.log, middle-mut-early.log.

MAJOR 4 — Private Roll without can leak without any lane test failing.

apps/discord_bot/roll_views.py:574–580.
tests/test_lane_tk.py:632–657, 1372–1424.

This is a test gap. I found no such disclosure in the frozen code.

I changed the private announcement to embed the result only when `with_talent` is false.

All 43 lane tests and 1,089 subtests passed.

Direct reproduction on the mutant: private campaign, request, Keeper picks easier, Alice presses Roll without. The public edit contains the result embed. Roll with it still passes the existing private-result expectation.

The serial and overlapped runs leak identically, so the matrix accepts them.

Receipts: withoutleak.log, leak.log, supplement.log.

MINOR 1 — Earlier message edits are reconstructed from a mutable view.

tests/test_lane_tk.py:166–175, 1365–1370, 1399–1402.

Ken picks easier, then Carol changes to bonus_die. The board’s first landed edit correctly has easier selected. `_told(p1)` reads the first edit’s view after Carol’s redraw and reports bonus_die selected instead.

I measured twelve such discrepancies across the instrumented runs, including eight held cells.

The final public message is compared correctly. The per-presser edit record can conceal a different intermediate button display.

MINOR 2 — The census does not enforce ordering or transitive coverage.

tests/test_lane_tk.py:1667–1702.

Moving the roll acknowledgement before joining the line passes Q3c. An indirectly reached additional suspension also passes. The matrix catches the historical acknowledgement-order regression separately, but the source check cannot independently guarantee the construction.

NOTE 1 — A refusal follow-up failure does not invariably preserve the preceding screen.

docs/PULP.md:461–463.
apps/discord_bot/roll_views.py:447–451, 552–553.

After a successful campaign-gone edit, a failed follow-up leaves the request closed. After a successful withdrawal edit, a failed follow-up leaves the pick cleared. Both outcomes are sensible and covered by Q3d. The documentation should distinguish failure of the public edit from failure of the subsequent private explanation.

NOTE 2 — Recovery warnings are best effort.

apps/discord_bot/roll_views.py:471–477, 586–588.
docs/PULP.md:458–463, 830–833.

When the warning itself fails, it is logged. The request stays closed and the roll remains recoverable. The roller is not guaranteed to receive the warning.

NOTE 3 — Button identity is only a partial routing check.

tests/test_lane_tk.py:1542–1547.

The failure census compares child object identity with the buttons captured when the message landed. It does not independently check custom-ID registration or actual dispatch. My attachment checks passed on the listed zero-roll cases. The offline dispatcher also confirmed that fresh presses after successful closure no longer route.

NOT COVERED

- A live Discord server, real client rendering, acknowledgement deadlines, network latency or actual frequency of ambiguous HTTP delivery.
- Whether Discord displays precisely the documented failure wording on old or stopped buttons.
- Live gateway delivery order. I supplied component updates locally through the installed library.
- A live bot restart.
- Every conceivable synchronous exception or arbitrary-length press sequence. The expanded runs cover the named states, button and actor classes, targeted third-press failures and the delivery failures described above.
- Timing-dependent expiration while a callback waits in the line. The implementation checks the application deadline when the callback body reaches `_ended_code`.

The code assumes a component defer updates the triggering message, that successful original-response edits register replacement views, and that failed HTTP calls accurately indicate whether a change reached the message. The last assumption is specifically challenged by MAJOR 2.

DENIALS

No command-form, sandbox, network or access denials.

One early scratch command resolved the temporary-directory path incorrectly and emitted a path warning. I corrected it and reran the affected mutations with the explicit work-b path. Two instrumentation mistakes were corrected and their probes rerun. All reported results are from completed runs.

No bot was started, no Discord connection was made, and no changes were made to src/ or papers/.