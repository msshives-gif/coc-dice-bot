AUDIT TK5-A
THE GATE: PASSED. Within F1-F4, R1-R4 are built as written. I1-I3 held in all 97,858 cases of my own harness, and in every replay of the earlier reviewers' reproductions. C1-C7 exist, and each of the nine planted mistakes fails at least one test.

Everything is in <scratch>/rv17/work-a/ (shortened below to work-a/). work-a/run is a copy of src plus the earlier reviewers' scripts, adapted. Nothing under src/, papers/ or rv16/ was changed.

LENS 1. THE RULES AS BUILT (apps/discord_bot/roll_views.py)
- R1 holds. Every place the request is closed comes before any edit:
  - roll: close at :572, edits at :580 and :583;
  - Cancel: close at :611, edit at :612;
  - "no longer applies" (_gone): close at :454, edit at :455;
  - an unexpected roll failure: close at :596, then only a follow-up (:597).
  - A failing edit after any of these leaves the request closed.
- R2 holds. The only place a pick is set is :476, after the awaited edit at :468 returned. __init__ sets None.
- R3 holds.
  - One try (:466-468) covers _draw, _text and the edit. `except BaseException` closes at :470.
  - A cancellation is re-raised. Any other failure logs and sends tk_redraw_failed through _failed (:474); _failed swallows its own failure.
  - The withdrawn-pick redraw uses the same path (:561) and sends tk_pick_withdrawn only when the redraw landed.
  - The restore code is gone (diff hunk 454-473). No path puts old buttons back. _draw's clear_items detaches the old items (discord/ui/view.py:498-509), and dispatch then discards them (view.py:1078-1080).
  - The new string exists in English and Chinese (cocbot/i18n.py:1707).
- R4 holds.
  - Stated refusals set `stated` and re-raise without closing (:591).
  - Any other failure closes and points to /rolls (:596-597).
  - The order construction is unchanged (lens 4).
- Every edit of the request message: _gone :455, _redraw :468, roll :580/:583, Cancel :612. Each is either preceded by a close or inside R3's boundary. _reply only sends follow-ups.

LENS 2. THE EARLIER REPRODUCTIONS, REPLAYED
- Confirmation B's dispatch.py (work-a/run/dispatch_b2.py, log work-a/lens2-b2.log). Two adaptations: the told and final message are printed, and update_from_message is guarded by is_message_tracked. Without the guard, the adapter raised KeyError on the view that Cancel had now stopped first; that was an artifact of the script.
  - MAJOR 1 (draw2, draw3: a planted button-id failure while the buttons are built), public and private: 0 rolls, closed. The presser is told tk_redraw_failed. Alice's waiting "Roll with it" is told "This request is closed."
  - Final message: draw2 shows the last confirmed easier screen; draw3 shows Ken's bonus die, which landed. No roll with an unconfirmed effect.
  - The reject2/reject3 controls give the same result.
  - MAJOR 2a (acceptedcancel): the withdrawal line lands and the call raises. 0 rolls, closed, nothing lands after the line. Alice is told closed; the canceller is told nothing (their edit raised).
  - MAJOR 2b (accepted2): Carol's bonus die is shown and the call raises. 0 rolls, closed. Carol gets tk_redraw_failed; Alice gets closed.
- Confirmation A's MINOR 1, test_zc.py (work-a/zc.txt; the board-tuple unpacking was adapted). All 32 rows have 0 rolls and the request closed:
  - Cancel then without/with: the withdrawal line is last and nothing lands after it.
  - pickB then with, and pickE then cancel: tk_redraw_failed to the presser, closed to Alice.
  - This covers direct and store dispatch, concurrent and serial, public and private.
  - Because test_zc collects the earlier harness, the same run also replayed A's lenses 2-4: L3 1,682 direct and 123 store cells, L4 211 cells, all with 0 failures.

LENS 3. THE INVARIANTS UNDER THE MODEL (my harness: work-a/run/audit_tk5.py, analysis in work-a/analyze.py, logs work-a/base-*.jsonl and work-a/base-analysis.txt)
- Screens:
  - none: first pick, another first pick, without, cancel, refused (Bob);
  - changed: change, same pick again, with from the current screen, with from the previous screen, without, cancel, refused;
  - withdrawn and unlinked: pick, with, without, cancel.
- Sequences: every sequence of 2 and 3 presses (with repeats). Length 2 public and private; length 3 public and private.
- Faults:
  - F2: each press's acknowledgement, edit and follow-up, each "refused" and "applied then raises".
  - F3, roll presses only: _lang, plan_check, require_keeper, specialization_title, service before commit, service after commit, roll_embed, roll_view.
  - F4: each press cancelled at its acknowledgement, its turn, its edit and its follow-up.
  - Each fault is run serial and overlapped: press 0 is held at its acknowledgement while the others queue (F1).
- Checks, from an event log:
  - I1: a roll is made only by a roll press, on an open request. A keeper-picked effect equals the effect its button carried, the installed pick, and the last pick whose edit returned.
  - I2: after the first close, no roll, and no edit by any other press; the closing press edits at most once.
  - I3: after any edit that raised or was cancelled, the request is closed before any other press acts, and is closed at the end.
  - Also: nothing lands on the board after a closing line; a private result never goes public; after the run, a fresh press on a closed request does nothing, and on an open one it rolls (the line is not leaked); every wait has a 5 s limit.
- Result: 97,858 cases, the fault actually fired in 64,131. 0 errors, 0 hangs, 0 violations of I1, I2 or I3.
- Told checks:
  - R3: tk_redraw_failed when the follow-up still works.
  - R4: /rolls warning when a roll was stored and the request closed.
  - 0 misses in the base run.
- Serial against overlapped: 47,694 pairs, 1,192 differ. Every difference is explained: in serial, "Roll with it" is taken from the screen after the pick change; overlapped, it was pressed on the old screen.
- The harness catches broken code:
  - Tk4's code, one shard: 377 violations (I3, and results landing after a closing line).
  - Cancel closing after its edit: 110.
  - Redraw failure left open: 164.
  - Roll with it using the installed pick: 600.
  - Private Roll without leaking its result: 510.
  - Early release: 0 invariant violations, but 30 unexplained serial/overlap differences (an ordering defect).
  - Narrowed failure boundary: caught by the told check (228 missing /rolls warnings).
  - Pick installed before its edit: 0 (see NOTE 1).

LENS 4. THE ORDER CONSTRUCTION IS UNCHANGED
- `diff rv16/src rv17/src`: only the four files of lane-tk5.diff differ.
- In roll_views.py there is no hunk in _join, _turn or _leave (:415-433), nor in the first statements of the three callbacks. `before, mine = self._join()` is still at :490, :520 and :600, with the defer as the first await. The Cancel hunk only moves the close.
- 54 of the earlier overlap cells (A's L2: 6 pairs × points held × public/private × direct/store; work-a/l2-now.txt against rv16/work-a/lens2c.txt): all 54 OK, with the same rolls, talents and request state as before.
- 2 cells differ, only in what was dispatched: store, Cancel then with, edit held, public and private. The second press is now discarded by discord.py, because Cancel stops the view before its edit (R1). Outcome unchanged: 0 rolls, closed.

LENS 5. TEST COUNTS AND TIMES (on src)
- tests/test_lane_tk.py: 51 passed, 1,266 subtests, 38.7 s.
- tests/test_pulp_talents_t4.py: 22 passed, 827 subtests, 5.1 s.
- tests/test_lane_r.py: 81 passed, 495 subtests, 21.4 s.
- Whole suite: 1,113 passed, 10,796 subtests passed, 136.9 s against the 150 s budget, EXIT=0 (work-a/suite.log; test_lane_tk 42 s there).

C1-C7
- C1, test_x1: the fakes fail each call "refused" or "applied", and records are snapshots.
- C2, q3b: 317 authored cells, and it asserts that every census point labelled ack, edit or followup was held.
- C3, x3: 48 cases.
- C4, x4: 44 cases. It also states what each presser was told, puts a time limit on every wait, and covers all 13 ack/edit/followup census points both ways.
- C5: the four x5 tests.
- C6, x6: AST order check.
- C7: nine plants, each run on the whole of test_lane_tk.py (logs work-a/c7-*.log). Every one fails; counts are failed tests plus subtests:

  | Plant | Failed | Where |
  |---|---|---|
  | place taken after the acknowledgement | 73 | q3b, x3, x4, x6 |
  | place released early | 48 | x3 |
  | place not released on an exception | 33 | q3d, x3, x4; finished in 115 s, no hang |
  | Cancel closing after its edit | 8 | q3d, x4, x5 |
  | pick installed before its edit | 15 | x4, x5, y3 |
  | redraw failure that does not close | 18 | q3d, x4, x5, y3 |
  | failure boundary narrowed to the service call | 13 | q3c, q3d, x4, y1 |
  | private "Roll without" result shown publicly | 5 | q3b, q3d, x5 |
  | "Roll with it" using the installed pick | 4 | q3b, q3d, y2, z2 |

FINDINGS
- BLOCKER: none.
- MAJOR: none.
- MINOR: none.
- NOTE 1: The plant "pick installed before its edit" (R2) does not change behaviour under R3 plus the line. No press can run while the edit is in flight, and any failure closes the request. My harness found no visible difference (0 violations, 0 unexplained differences). The tests catch it only through the internal `view.pick` (x5, y3). That is fine as a regression check, but R2 is not independently observable.
- NOTE 2: After a failed redraw the public message still looks live: the last pick or the waiting line, with buttons. Only the presser is told privately; anyone else gets Discord's failure message when pressing. docs/PULP.md section 7 accepts this.
- NOTE 3: Since R1, a press that reaches the bot while a closing edit is in flight is discarded by discord.py (the view is already stopped, view.py:622-624). It is no longer answered "closed". This matches the docs' "no longer reach the bot".
- NOTE 4: docs/PULP.md says a press on old buttons is "dropped by Discord". In fact discord.py discards it (item.view is None after clear_items, view.py:1078-1080), and Discord then shows its failure message. Wording only.
- NOTE 5: x4 covers part of the in-model F3 and F4 points. There is no F3 at require_keeper, specialization_title, roll_view or before the commit, and no F4 at refusal or gone follow-ups. My harness covered all of them with 0 violations, so no break slips through. It is a place the checks could be stronger.
- NOTE 6: The suite has 13 s of headroom against its budget (136.9 s of 150 s).

KNOWN LIMITS (outside the model)
- The process dying or restarting.
- Discord reordering presses, and what a real client displays.
- An acknowledgement Discord applied whose call raised: the press does nothing, which is documented.
- The view's own discord.py timeout. It is not a press, and the window check at :437 governs.

NOT COVERED
- Live Discord: real applied-but-lost responses and real gateway order.
- Sequences longer than 3.
- F2 on a second call of the same kind within one press. The fakes fail only the first call of each kind, but every press path makes at most one call of each kind, so this misses nothing today.
- A fault inside discord.py's synchronous code other than button-id generation.

DENIALS: none. One command was refused for its form (too long for the Windows shell: writing a whole roll_views.py through printf). I rewrote it as a small script, work-a/plant.py. No .env file was touched, the bot was not started, and nothing outside work-a/ was written.
