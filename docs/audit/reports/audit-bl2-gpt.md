AUDIT TK5-B
THE GATE: FAILED — R4 fails under F3, also reproduced with F1. A roll-service exception after commitment can leave the request open and allow a second roll.

Reviewed frozen commit 5afbf6a. All nine required mutations and all five additional mutations were detected. The ordering construction held. The failure is in the classification of roll-service exceptions, outside the cases the authored fault census exercises but inside its written fault model.

All scripts, mutation copies and receipts are under rv17/work-b/.

1. CHECKS C1–C7

C1 — PASSED, with one qualification.

tests/test_lane_tk.py:124–166, 190–249, 1450–1455, 1735–1775.

test_x1_the_fakes_fail_each_call_both_ways passed all six combinations in 0.14 seconds.

- Refused acknowledgements, edits and follow-ups raise before recording delivery.
- Applied acknowledgements and follow-ups record delivery before raising.
- An applied edit records its message and buttons on the board before raising. Its registration flag remains false.
- A successful edit reaches the registration step.

The installed discord.py 2.7.1 implementation confirms the important edit distinction. In discord/interactions.py:603–618, the HTTP operation is awaited before construction of the returned message and registration of its view. An exception from that operation prevents registration.

I also replayed applied edits through the installed library's original-response implementation and ViewStore, using an offline adapter. The replacement button IDs were absent from dispatch registration after the simulated lost response.

The snapshot repair works. I had Ken pick easier and Carol change to bonus_die. The first presser's `_told` record retained the original selection and matched the first board entry. The underlying raw edit dictionary still referenced the changed view, demonstrating why the snapshot matters.

One qualification about acknowledgement state appears under NOTE 1.

Receipts — lane.log, dispatch.py, dispatch.log, queue.py, queue.log.

C2 — PASSED.

tests/test_lane_tk.py:1360–1393, 1457–1517, 2182–2256.

test_q3b_the_schedule_matrix passed in 12.48 seconds. test_q3c_every_waiting_point_is_listed passed in 0.01 seconds.

My independent cell count was:

                         Public   Private   Total
No pick                      22        23      45
Changed pick                 98       112     210
Campaign unlinked            12        12      24
Picker withdrawn             10        12      22
Failure after commit          8         8      16
Total                       150       167     317

I instrumented all 317 held runs. In each one, the first task remained suspended on the designated event, the second acknowledgement completed, and the second press waited in `_turn` at roll_views.py:423.

Actual suspension sites and counts in roll_views.py:

    49   refusal follow-up                    46
   455   no-longer-applies edit                8
   458   no-longer-applies follow-up           8
   468   redraw edit                          32
   484   failure warning                       8
   495   pick acknowledgement                 48
   522   roll acknowledgement                 80
   562   withdrawn-picker follow-up            4
   580   public result edit                   17
   583   private announcement edit            17
   589   private result follow-up             17
   602   Cancel acknowledgement               16
   612   Cancel edit                          16

All 13 required Discord call sites were held. The recorded sites matched the actual suspended coroutine chains.

I removed the unlinked screen and deliberately reduced the authored count from 317 to 293 in that copy. All 293 remaining comparisons passed. The independent reach assertion then failed, naming both missing `_gone` sites.

This closes confirmation A's MAJOR 1.

Receipts — observe.py, observe.log, screen.log.

C3 — PASSED.

tests/test_lane_tk.py:1777–1859.

test_x3_a_failing_middle_press_with_a_third_behind_it passed all 48 comparisons in 3.57 seconds.

I instrumented all 48 and retained ten representative coroutine-chain records, spanning both visibilities and all three failure modes.

In every overlapped run:

- Alice's first Roll with it was still waiting inside its acknowledgement at roll_views.py:522.
- The middle press had failed or been cancelled.
- Alice's third press had been dispatched and was suspended inside `_turn` at line 423.
- The first acknowledgement's event was still unset.

The outcome matched the serial reference. One roll used easier, and the third press received the closed answer.

The immediate-release mutation failed all 48 comparisons.

This closes confirmation B's MAJOR 3.

Receipt — observe.log, early.log.

C4 — PASSED FOR THE AUTHORED CASES. INCOMPLETE FOR F3 AS WRITTEN.

tests/test_lane_tk.py:1519–1677, 1861–2029.

The older test_q3d_the_failure_census passed 49 scenarios in 2.26 seconds. The new test_x4_the_fault_census passed 44 cases in 1.96 seconds.

I independently instrumented all 44 new cases, exceeding the requested sample of twenty. I checked their actual intervention sites, roll counts, closed state, installed pick, private answers, stored effects and completion of the request's line.

The authored expectations were correct for all 44.

The following are representative results. Case numbers follow `_fault_cases()` in order.

Cases 1–6 — Pick, roll and Cancel acknowledgements, refused and applied. Zero rolls, open, easier retained, no further answer.

Cases 7–8 — Campaign-gone edit, refused and applied. Zero rolls, closed.

Cases 9–10 — Pick redraw, refused and applied. Zero rolls, closed, easier retained, redraw warning delivered.

Cases 11–12 — Withdrawn-picker redraw, refused and applied. Zero rolls, closed, bonus_die retained, redraw warning delivered.

Cases 13–18 — Public result and private announcement edits, both delivery modes. One roll, closed, `/rolls` warning delivered.

Cases 19–20 — Cancel edit, both modes. Zero rolls, closed.

Cases 21–22 — Bystander refusal follow-up. Zero rolls, open. Only the applied delivery reached the presser.

Cases 23–24 — Campaign-gone explanation failure. Zero rolls, closed. The preceding public change stood.

Cases 25–26 — Post-commit failure followed by warning failure. One roll, closed. Only the applied warning reached the roller.

Cases 27–28 — Refused redraw followed by warning failure. Zero rolls, closed. Only the applied warning reached the presser.

Cases 29–30 — Withdrawal explanation failure after successful redraw. Zero rolls, open, pick cleared.

Cases 31–32 — Private result delivery failure. One roll, closed. The refused case delivered the warning alone. The applied case delivered the private result followed by the warning.

Cases 33–37 — Planning, post-commit, result construction, language read and button construction failures. Respectively zero, one, one, zero and zero rolls. All closed with the applicable warning.

Cases 38–44 — Cancellation at acknowledgement, line wait, public result edit, private follow-up, pick edit, Cancel edit and campaign-gone edit. The first two remained open. The other five closed. Only the result edit and private follow-up cases stored a roll.

Each primary Discord intervention fired exactly once at its intended production site. The deliberately combined failures in cases 25–28 also fired their prerequisite fault. The five exception injections and seven cancellations reached their intended locations.

The timeout repair works. The leaked-place mutation completed with 64 reported failures, including 39 Q3d and 23 X4 failures. It did not hang.

The missing F3 case is described in MAJOR 1.

Receipts — observe.py, observe.log, leak.log, check.py, check.log, queue.py, queue.log.

C5 — PASSED.

tests/test_lane_tk.py:2031–2151.

All four authored tests passed.

- test_x5_a_private_roll_without_the_talent_never_shows_its_result_publicly — two cases, 0.22 seconds. With and without an existing pick, the public message contained only the private-roll announcement. The result was ephemeral and no talent row was written.
- test_x5_a_cancel_shown_but_whose_edit_raised_with_a_roll_press_waiting — four cases, 0.22 seconds. Both roll buttons and visibilities. Zero rolls, withdrawal remained the last message, queued press refused.
- test_x5_a_pick_shown_but_whose_edit_raised_with_the_old_roll_with_it_waiting — two cases, 0.21 seconds. The new selection landed visibly without registration, the previous installed pick remained, the request closed and Alice rolled nothing.
- test_x5_a_redraw_whose_buttons_fail_to_build — four cases, 0.26 seconds. Both earlier button-construction sequences and both visibilities. Zero rolls, correct last confirmed pick, closed request.

I adapted confirmation B's earlier dispatch.py and ran twelve offline ViewStore cases covering rejected edits, replacement-button construction failures and applied edits with lost responses.

All twelve closed with zero rolls. The two-press construction failure retained easier. The three-press construction failure retained Ken's successfully displayed bonus_die. The applied Cancel and pick edits prevented Alice's queued roll.

The private Roll without disclosure mutation failed both corresponding authored cases.

These close confirmation B's MAJORs 1, 2 and 4.

Receipts — lane.log, dispatch.py, dispatch.log, private.log.

C6 — PASSED.

tests/test_lane_tk.py:2153–2172.

test_x6_each_press_takes_its_place_before_any_await_and_is_acknowledged_first passed in 0.12 seconds.

I independently moved acknowledgement before `_join()` in each callback, leaving the others unchanged.

    _pick       1 failed, specifically callback='_pick'
    _roll       1 failed, specifically callback='_roll'
    _cancel     1 failed, specifically callback='_cancel'

The source check requires the queue assignment as the first statement, verifies that it contains no await, and checks that the first awaited expression is the acknowledgement.

This closes the specified ordering gap from confirmation B's MINOR 2.

Receipts — latepick.log, lateroll.log, latecancel.log.

C7 — PASSED.

Every required planted mistake failed at least one lane test. Full counts follow.

2. MUTATION RESULTS

Each mutation had its own source copy. I ran the complete tests/test_lane_tk.py against each of the nine required and five additional mutations.

Counts below are pytest-reported failures, including failing unittest subtests. They are not counts of distinct test methods.

Required nine:

    Mistake                                         Failed
    Place taken after acknowledgement, all three       122
    Place released immediately                          48
    Place leaked on exception                           64
    Cancel closes after editing                          8
    Pick installed before editing                       15
    Failed redraw leaves request open                   18
    Failure boundary narrowed to service call           10
    Private Roll without result shown publicly           2
    Installed pick used instead of carried pick          4

Additional five:

    Mistake                                         Failed
    No-longer-applies closes after editing               5
    Failed withdrawn-picker redraw stays open            3
    No warning after failed withdrawn-picker redraw      2
    Lost edit response installs the displayed pick       4
    Fault census skips applied mode                      1

Survivors — zero of fourteen.

For the final mutation I also reduced the authored fault-case count to 28. The remaining failure came from the coverage assertion naming all thirteen missing applied-mode sites.

The narrowed-boundary mutation was caught exclusively by X4. The private Roll without disclosure was caught exclusively by X5. The early release was caught exclusively by X3.

The leaked-place run finished in 176.57 seconds, within the command bound. No mutation required splitting.

Receipts — run.py and late.log, early.log, leak.log, cancel.log, pick.log, openredraw.log, narrow.log, private.log, installed.log, gone.log, withdraw.log, silent.log, lost.log and skip.log.

3. EXISTING TESTS CHANGED

I compared the four-file diff with the frozen implementation.

tests/test_lane_tk.py:1257–1279, test_y3_a_pick_whose_edit_did_not_land_is_not_the_pick

The substantive expectation changed. Previously the failed edit propagated, restored the old button objects and permitted the earlier easier roll. Now the failure is logged, the presser receives the new warning, the previous pick remains installed, the request is closed and finished, and the saved old button cannot roll or edit.

Correct under R2 and R3.

tests/test_lane_tk.py:1360–1517, test_q3b_the_schedule_matrix

The cell count changed from 255 to 317. Added three screens, actual-site coverage and bounded waits. Earlier landed edits are now represented by snapshots. The existing serial-versus-overlap comparison remains.

Correct under C1 and C2.

tests/test_lane_tk.py:1523–1656, test_q3d_the_failure_census

Five existing scenario expectations changed from open to closed:

- Campaign-gone edit after a pick.
- Campaign-gone edit after Roll without.
- Pick redraw edit.
- Withdrawn-picker redraw edit.
- Cancel edit.

The expected number of rolls remains zero in each.

The added scenario covers failure of the warning after a refused redraw. The authored count changed from 48 to 49.

The attachment expectation now distinguishes an open request's displayed buttons from a closed request, which answers none. The press and retry waits gained deadlines.

Correct under R1–R3.

tests/test_lane_tk.py:2252–2256, test_q3c_every_waiting_point_is_listed

The expected await count increased from 34 to 35 for the new redraw-warning call.

Correct.

tests/test_lane_tk.py:2281–2289, test_i10_every_string_in_both_languages

The catalogue count increased from 29 to 30. cocbot/i18n.py:1706–1708 adds the redraw-failure warning in English and Chinese.

Correct under R3.

tests/test_lane_tk.py:2292–2305, test_i10_the_request_and_its_buttons_fit_in_every_language

The fixture now passes its pick to `_draw(pick)`. Its display and size expectations are unchanged.

No existing ordinary-use expectation changed about the actual roll, permitted presser, campaign and investigator pins, window, visibility or displayed result.

The production diff removes the old saved-button restoration logic. It draws the proposed state separately and installs it only after the edit returns.

4. DOCUMENTATION

docs/PULP.md:433–438

Supported for dispatched callbacks. Joining precedes waiting, acknowledgements start immediately, bodies remain ordered, failed middle presses cannot release subsequent presses early, and failed acknowledgements produce no further bot answer.

439–443

The campaign and investigator restrictions remain supported by the existing pin tests and the unlinked-screen runs. Delivery of an explanation depends on the relevant Discord calls succeeding.

444–450

Supported for the redraw, Cancel and campaign-gone cases exercised. Closed-before-edit and install-after-return both held. Button construction failure, refused edits, applied edits and cancellation during redraw all closed the request.

The roll-closing statement requires the F3 qualification in MAJOR 1.

451–457

Supported. The carried effect is checked against the installed pick. A stale dispatched press is refused. View.clear_items detaches the old items at discord/ui/view.py:498–509, and ViewStore.dispatch_view discards a detached item at lines 1079–1081.

The offline replay also confirmed that old buttons could not dispatch during replacement. Exact client wording remains unverified.

The withdrawn-picker explanation correctly describes the successful redraw path.

458–464

Ordinary fresh planning, declaration, public and private delivery and Cancel behavior passed. The statement that the request makes only one roll fails in the injected F3 case.

465–472

The warning and refusal description holds for the authored fault cases. The distinction between a failed explanation and an earlier successful public change is correct.

Two qualifications remain. MAJOR 1 contradicts the unconditional failure and single-roll claims. NOTE 2 concerns the statement that the roll remains available after warning failure.

843–845

Supported for failed pick, withdrawn-pick, Cancel and campaign-gone edits, including ambiguous delivery. These paths closed with zero rolls.

846–847

Supported. Applied acknowledgement followed by an exception produced no request change or additional answer.

848–852

The written fault model matches the brief, including unrestricted exception type and position during a roll press. That wording is why MAJOR 1 is inside the gate.

The listed process, delivery-order and client-display limits are appropriate.

5. WHOLE SUITE

Frozen src, supplied interpreter, bytecode disabled, pytest cache disabled.

    1113 passed
    10796 subtests passed
    103 warnings
    138.24 seconds
    EXIT=0

The suite reported 138.2 seconds against the 150-second budget, approximately 11.8 seconds inside it.

test_lane_tk.py accounted for approximately 40 seconds in the whole-suite receipt.

Standalone lane run:

    51 passed
    1266 subtests passed
    1 warning
    44.30 seconds
    EXIT=0

Receipts — full.log, lane.log.

FINDINGS

BLOCKER — None separately classified.

MAJOR 1 — A roll-service exception after commitment can be mistaken for a stated refusal, allowing a second roll.

Fault model F3, independently and combined with F1. Violates R4 and the requirement that a completed roll ends the request. The second roll breaches the intended I2 protection because the first roll's request never enters the closed state.

apps/discord_bot/roll_views.py:550–572, 590–597.
cocbot/pulp/roll_talents.py:481–485.
cocbot/rolls/service.py:274–281.
tests/test_lane_tk.py:103–113, 1909–1913.

`RollTalentService.check` commits at line 484 and then retrieves the stored roll at line 485.

`_roll_body` treats every `CharacterError` escaping `run_check` as a stated refusal. It sets `stated=True`, sends the error and returns before `_close()`.

`NotFound` is a subclass of `CharacterError`. It is an exception used by the roll service.

Exact reproduction, through the installed ViewStore dispatcher:

1. Start an open Hard request with easier successfully displayed.
2. Dispatch Alice's Roll with it and hold its acknowledgement.
3. Dispatch Alice's Roll without. Confirm that its acknowledgement completes and its task is pending.
4. Release the first acknowledgement.
5. Allow the real roll and transaction to complete.
6. At RollTalentService.check's call to RollService._get on line 485, raise `NotFound(Msg("roll_not_found"))` once, restricted to the first task. Confirm that the connection is outside a transaction and a separate connection can already read the first roll.
7. Allow the queued Roll without to proceed.

Observed in both public and private campaigns:

    First stored roll     ID 1, regular, natural 25, easier
    First private answer  No such roll of yours.
    Second stored roll    ID 2, hard, natural 67, no talent
    Second public edits   1

The first roll remained stored. The second press made another roll on the same request.

The sequential reproduction also showed `closed=False` and `is_finished=False` immediately after the first exception. Both initial Roll with it and initial Roll without allowed a subsequent Roll without to write a second row.

Control — replace the injected exception at precisely the same post-commit read with `sqlite3.OperationalError`. Both visibilities then retain one roll, deliver the `/rolls` warning and refuse the queued press as closed.

The fault injection matters. I did not establish that the current `_get` implementation spontaneously raises `NotFound` on an ordinary SQLite failure. Its present missing-row behavior is to return None. I injected a roll-service exception at the post-commit read, just as the existing fault tests inject exceptions. F3 explicitly covers any exception from the roll service at any point. It does not restrict the exception class to those currently observed at that particular line.

The authored census's post-commit injection always raises `sqlite3.OperationalError`. Consequently it exercises the unexpected-failure branch and misses the misclassification.

A regression check should distinguish an actual no-write refusal from a service failure once a commit may have occurred, including exceptions belonging to the otherwise user-facing refusal hierarchy.

Receipts — check.py, check.log, queue.py, queue.log.

MINOR — None that independently changes the verdict.

NOTE 1 — The applied-acknowledgement fake conflates remote acceptance with local response state.

tests/test_lane_tk.py:144–152, 1760–1761.
discord/interactions.py:888–900.

The fake sets `_done=True` before raising its lost-response exception. The installed library assigns `_response_type` only after the adapter returns.

For an HTTP response lost before return, Discord's remote acceptance and the library's local `is_done()` can therefore differ.

The current callbacks exit immediately on acknowledgement failure. I found no resulting invariant break. The fake correctly captures the remote delivery distinction required by the present behavior.

NOTE 2 — The documentation assumes a recorded roll when the warning itself fails.

docs/PULP.md:468–469.

I injected a planning failure before writing anything, then refused the warning follow-up. The request closed, no warning arrived and zero rolls existed.

The statement about the roll remaining in `/rolls` applies when a roll was actually recorded. A pre-commit failure has nothing to recover.

Receipt — check.log, warning-refused case.

KNOWN LIMITS

- Process death or restart destroys the in-memory request.
- Discord can deliver presses in a different order from the user's physical presses.
- Real client rendering, failure wording and stale-button presentation were not established.
- Arbitrary faults inside synchronous runtime or library machinery fall outside the gate unless they surface through the specified fault model. The requested button-construction fault was nevertheless exercised successfully.
- The offline adapter establishes behavior under simulated ambiguous delivery. It does not measure how often Discord actually produces such failures.

WHAT I DID NOT COVER

- A live Discord connection, actual gateway latency, client behavior or a live restart.
- Exhaustive arbitrary-length F1 schedules beyond the requested matrix, three-press cases and targeted replays.
- Every possible exception class at every service instruction. I exercised the authored census and the additional post-commit exception-class reproduction.
- The real repository or any builder report.

DENIALS

None.

An initial offline replay attempted a ViewStore message update after Cancel had already removed message tracking. I corrected the harness to check `is_message_tracked` before updating and reran all twelve cases, verifying that the intended lost-response exception fired. The reported dispatcher results are from that corrected run.

No bot was started, no Discord connection was made, and no source or papers were edited.