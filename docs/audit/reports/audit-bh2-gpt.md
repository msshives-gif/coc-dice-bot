AUDIT TK3-B
THE GATE: FAILED — Tk3 fixes the first-response deadline, but a later press can overtake an earlier press and produce the wrong roll. Reproduced through discord.py 2.7.1’s dispatcher and confirmed against the pre-Tk3 code.

1. Y2 — NOT CLOSED

Every dispatched request callback starts with interaction.response.defer() before acquiring the request lock. The subsequent Discord calls are valid for a component interaction. The remaining defect is the order in which callbacks acquire that lock.

I checked the installed discord.py 2.7.1 source and exercised its real Interaction, InteractionResponse, Webhook and ViewStore classes with an offline adapter capturing the outgoing payloads.

Call sequences

D = interaction.response.defer(), with no arguments.
E = interaction.edit_original_response(content=…, embed=…, view=…).
F = interaction.followup.send(…, ephemeral=True).

The initial /check posts the public request with interaction.response.send_message(text, view=request), then calls request.sent() locally.

- Keeper picks or changes the effect — D, E(request text, None, redrawn request view). The message shows the new pick and buttons.
- Roll with it or roll without, public campaign — D, close and stop the request, E(None, result embed, result view or None).
- Either roll, private campaign — D, close and stop, E(private-roll announcement, None, None), F(result embed, optionally its result view).
- Cancel — D, close and stop, E(cancellation line, None, None).
- Wrong Keeper, wrong roller, closed request, expired request, changed pick, unavailable effect, lost talent, other stated character or target refusal — D, F(reason). No public edit.
- Picker no longer authorized — D, E(waiting text, None, redrawn request view), F(reason). The request remains open without Roll with it.
- Authorized pick after the channel leaves the campaign, or either roll after the campaign or investigator no longer matches — D, close and stop, E(closing line, None, None), F(reason).
- Unexpected run_check failure — D, close and stop, F(failure warning mentioning /rolls and /check).
- Result construction failure — D, close and stop, F(failure warning).
- Public or private result edit fails — D, attempted E, F(failure warning). Already closed.
- Private result follow-up fails — D, E(private announcement), attempted F(result), F(failure warning).
- Pick edit fails — D, attempted E, restore the previous pick and button objects, propagate the exception to the view error handler.
- If the failure warning itself cannot be sent, the exception is logged. There is no further delivery attempt.
- A failed deferral, or an exception during the language lookup before run_check, escapes the roll handler’s recovery block. See NOTE 1.

Source basis

discord/interactions.py:811–816, 823–901 — a component defer defaults to deferred_message_update, response type 6. A second initial response is disallowed. The response is marked done after the adapter returns.

discord/interactions.py:407–415, 467–470, 590–619 — the original response for this kind of component deferral is the triggering message. Its edit uses the interaction webhook and stores a dispatchable, unfinished view against the returned message ID.

discord/webhook/async_.py:502–508, 1851–1877, 1909–1929 — the edit targets @original. The application webhook supports ephemeral follow-ups and registers their views against their own returned message IDs.

The calls preserve the bot’s allowed_mentions setting. The captured request edits and follow-ups containing text had {"parse": []}.

Button routing and gateway updates

- discord/ui/button.py:130–133 generates new custom IDs for these buttons. roll_views.py:349–373 rebuilds every button on every draw.
- discord/ui/view.py:498–509 detaches the previous children. Until the new edit completes, the old items may still have dispatch entries, but their view is None and dispatch_view discards them.
- discord/ui/view.py:352–363, 940–968 stores the new IDs and removes the previous snapshot’s obsolete IDs. After a successful redraw, only the new request buttons route.
- discord/ui/view.py:1054–1085 dispatches by message ID, component type and custom ID, with a fallback lookup for unbound views. A callback already scheduled can still run with the effect captured by its original button.
- discord/state.py:735–742 and discord/ui/view.py:1107–1118, 628–648 process gateway component updates for tracked messages. An update can refresh a matching button’s underlying component, including its label or appearance. It cannot restore unknown old IDs or replace the callback. I injected both old and matching components and verified these outcomes.
- Unlike InteractionResponse.edit_message, edit_original_response does not first call prevent_view_updates_for. Matching gateway updates can therefore reach the tracked view during editing. The fresh IDs protect the new draw from an older draw’s components.
- stop() unregisters the request and cancels its timer. A public result with buttons registers its own view. A private result registers its buttons on the ephemeral follow-up. No request buttons remained routable after closure in my successful-result cases.
- discord/ui/view.py:287–302, 587–626, 650–665 implements the sliding view timeout. A dispatched press refreshes it before the callback. Re-registering a view refreshes it too. The independent application deadline still refuses a request at 1,800 seconds.

The library behavior above is established by source and offline execution. Actual client rendering and notification timing remain unverified.

2. DEADLINE AND OVERLAPS — NOT CLOSED

Closing review A Minor 1 itself is CLOSED.

I ran 47 checks in work-b/overlap.py, including direct callbacks and the real local ViewStore dispatcher. All 47 produced the expected outcomes.

The first answer was held while the second press ran. The fake then rejected any late first response with discord.NotFound 10062. I checked the second press’s recorded defer before releasing the first answer.

- Same-effect pick followed by Roll with it — one Regular roll, natural 75, easier recorded.
- Changed pick followed by Roll without — one Hard roll, natural 75, no talent recorded.
- Both sequences in a private campaign — one roll each, public announcement without dice or result, ephemeral result delivered.
- Pick followed by cancel — cancellation line last, zero rolls.
- Pick followed by pick — both edits in order, final state and message agree.
- Changed pick followed by the previous Roll with it — private changed-pick refusal, zero rolls.
- Wrong roller or wrong Keeper waiting behind an edit — private refusal, no edit from the refused press.
- Roll followed by pick, another roll or cancel — exactly one roll, subsequent authorized press refused as closed.
- Cancel followed by roll or pick — zero rolls, cancellation line last.
- Bystander refusals overlapping a roll — one roll.
- Two requests from Alice — independent rolls, one easier and one bonus_die.
- Unlinked channel followed by both roll presses — one closing line, zero rolls.

No request edit landed after the result or closing line in those runs.

However, holding the first press’s defer instead of its subsequent message edit exposed MAJOR 1 below. That breaks the earlier arrival-order guarantee.

3. ORDINARY FLOW AND PRIVACY — CLOSED

I exercised Scary on Hard Intimidate with English, Chinese and bilingual preferences, each in public and private campaigns. All six flows passed, using the real library’s outgoing payload construction.

Each flow covered the request, Ken picking easier, Carol changing it to a bonus die, Roll with it, a separate Roll without, cancellation and wrong-person presses.

- Roll with it stored Hard, bonus +1, natural 25, with one bonus_die talent row.
- Roll without stored Hard, bonus 0, natural 75, with no talent row.
- Cancel stored nothing.
- Both effect buttons refused Alice, Bob and Dave. Both roll buttons and Cancel refused Ken, Carol, Bob and Dave. All 108 wrong-person answers were ephemeral and left the request unchanged.
- Private campaign results produced the expected Keeper history records. The public announcement contained no result embed, result buttons, dice or outcome.
- The captured maximum request/answer content was 350 characters, button label 57, custom ID 32, embed description 390 and total embed text 505. Component counts and individual field limits passed.
- Four buttons appeared initially and five after a pick. The selected effect, picker and current controls agreed.

The inherited bilingual result formatting remains as described in the closing reviews. The request, pick, cancellation and refusal text showed the appropriate languages.

4. TEST FAKES AND SOURCE SCAN — CLOSED, WITH COVERAGE NOTES

tests/test_lane_tk.py:60–92, 204–215, 708–732; tests/test_discord_layer.py:23–54.

I exercised the fake directly.

- An original-response edit before acknowledgement raised AssertionError.
- A second initial response raised AssertionError.
- The deadline fake rejected an expired first response with 10062.
- The fake records the original-response edit in the appropriate press’s edits list and preserves the order in which held edits land.
- The fake does not actually maintain a Discord message or dispatch registry. An interaction with message=None still records an edit. Its interpretation of the edit destination is correct for the production component defer, which I verified independently with the real library.
- FakeFollowup accepts an early follow-up without an acknowledgement. The production callbacks I exercised deferred first. See NOTE 3.

Existing expectations

I compared the old and new assertions in the diff. The existing expectations about displayed content, required and absent embeds, button views, privacy, stored rolls, refusals and ordering remain intact.

The changes redirect those assertions through shown(), ephemeral(), edits and the new overlap fake. This includes the authorization, closure, declared-result, changed-state, private-result, campaign pin, withdrawn-pick, overlap, window and mention tests.

The string census increases from 28 to 29 for tk_failed. That is the one existing count expectation changed for new content.

W8

tests/test_pulp_talents_t4.py:279–289 now scans edit_message, edit and edit_original_response.

I found 14 matching calls, including all seven new original-response edits at roll_views.py:450, 460, 493, 501, 527, 530 and 552.

In a scratch copy, I removed each required keyword from all seven new edits and ran the actual W8 test.

- Missing content — seven failures.
- Missing embed — seven failures.
- Missing view — seven failures.
- Restored source — zero failures.

All 21 omissions were detected. The scan establishes explicit keyword presence for these direct calls.

5. DOCUMENTATION — NOT CLOSED

docs/CAMPAIGNS.md:73 — CLOSED. I ran 72 combinations covering the three talents, Keeper/player selection, both visibility settings, hidden true/false, participant, Keeper and outsider. All agreed with the changed row. A campaign’s own private visibility still allows a public request.

docs/MANUAL_TESTING.md:532 — CLOSED for the tested behavior. With a result view kept alive by a bystander’s press, the talent and Luck buttons privately refused the roller at 1,900 seconds. Database contents stayed unchanged. After view timeout there was no dispatched callback.

docs/PULP.md:

- 433–434 — NOT CLOSED. Every dispatched callback attempts acknowledgement immediately, but arrival order is not preserved when deferrals complete out of order.
- 435–439 — CLOSED. The campaign and investigator closing behavior agrees with the unlinked, relinked, archived, left and rejoined cases exercised by the suite and probes.
- 440–441 — CLOSED for a rejected edit. Both an initial pick and a changed pick whose edit failed restored the original button objects and routing. The next valid roll used the pre-failure state.
- 442–446 — CLOSED for ordinary use and the stale-button behavior. A scheduled changed-pick callback receives the bot’s refusal. A detached or superseded button does not dispatch. The withdrawn-picker path works when its edit succeeds.
- 454–457 — NOT CLOSED as an unconditional description. The tested planning, rendering, edit and private-follow-up failures closed the request and produced the recovery warning. A database failure during the preceding language lookup did neither.
- 458–460 — CLOSED for the request deadline and prevention of subsequent request edits. The delayed-send test and boundary tests passed. I independently confirmed acceptance at 1,799.999 seconds and refusal at 1,800 seconds despite earlier presses.
- 815–821 — CLOSED for the ordinary timeout behavior. The talent and Luck services use a strict greater-than comparison at 1,800 seconds, while requests use greater-than-or-equal. The library timer can continue routing after either application window.
- 822–824 — NOT CLOSED as an unconditional description. See NOTE 1. Also, after stop(), newly arriving presses on apparently live buttons are discarded by the library. Only callbacks already scheduled can receive the bot’s closed-request answer.

6. WHOLE SUITE — CLOSED

Frozen src, supplied Python interpreter, PYTHONDONTWRITEBYTECODE=1, pytest cache disabled.

1101 passed, 103 warnings, 10316 subtests passed in 114.05 seconds. EXIT=0.

The suite reported its 150-second budget satisfied.

NEW FINDINGS

MAJOR 1 — Deferring before entering the lock allows the second press to roll first.

apps/discord_bot/roll_views.py:435–436, 474–475, 544–545.
docs/PULP.md:433–434.

Exact reproduction:

1. Alice requests Hard Intimidate with Scary. Ken picks easier.
2. Dispatch Alice’s Roll with it.
3. Hold the completion of its response.defer() in the offline adapter.
4. Dispatch Alice’s Roll without the talent and allow its defer to finish.
5. The second callback acquires the lock, stores a Hard roll without the talent and displays it.
6. Release the first defer. Alice’s original Roll with it receives the private closed-request answer.

The first press should have stored a Regular roll with easier. The actual stored roll is Hard without the talent.

The same comparison produced these outcomes:

First / second              Before Tk3                 After Tk3
Cancel / with               No roll                    Regular, easier
With / cancel               Regular, easier             No roll
With / without              Regular, easier             Hard, no talent
Without / with              Hard, no talent             Regular, easier
Change to bonus / with      Changed-pick refusal        Regular, easier
Change to bonus / easier    Final pick easier           Final pick bonus

I reconstructed the pre-Tk3 production files in work-b/copy by reversing the supplied diff. The reconstructed Git blob prefixes matched the diff’s originals: main.py 18269ac, roll_views.py 2692654, i18n.py db062d7.

work-b/compare.py dispatched both presses through discord.py and held the first callback’s first HTTP response in each version. All six comparisons reproduced the difference. work-b/order.py also reproduced all six with the first callback already waiting on its defer before the second was dispatched.

The underlying library does not serialize these acknowledgements across interactions. discord/webhook/async_.py:147–152, 170, 445–450 keys its HTTP locks by interaction ID and token. discord/interactions.py:892–900 awaits the HTTP response before completing defer.

This meets the stated MAJOR bar. It can produce the wrong roll or lose the first roll to a later cancellation. It requires neither a failed Discord call nor an expired interaction.

The repair needs to preserve callback arrival order before the first await while still starting each acknowledgement immediately. Both delayed acknowledgement and delayed message edit should be covered by the overlap tests.

NOTE 1 — Database failure before run_check escapes the new recovery boundary.

apps/discord_bot/roll_views.py:485–486; cocbot/preferences.py:17.

I held BEGIN EXCLUSIVE on a second SQLite connection, then pressed each roll button on a picked request. Both deferred successfully. The language SELECT raised sqlite3.OperationalError before the try block. The request remained open, the roller received no failure warning and a later Cancel succeeded.

No roll was written. This is a pre-write failure and does not reproduce the duplicate-roll problem. It is a gap in the broad failure wording of Y1 and the changed documentation.

NOTE 2 — A failed withdrawn-pick redraw leaves the visible buttons unroutable.

apps/discord_bot/roll_views.py:498–502.

Carol picks, Carol is demoted, Alice presses Roll with it, and the edit returning the request to waiting fails with 10015. The request remains open internally with its pick cleared. All five original visible buttons have been detached. The dispatcher ignored every one.

No roll was written. This is an inherited failure path, outside the new rollback for a Keeper’s own pick edit. A fresh /check remains available.

NOTE 3 — The fake does not enforce follow-up ordering or simulate asynchronous acknowledgement.

tests/test_discord_layer.py:49–54; tests/test_lane_tk.py:60–92, 708–732.

Calling the fake follow-up before defer succeeded. The existing deadline test also completes defer synchronously and gates only the later edit. Consequently it cannot reveal MAJOR 1. The fake’s initial-response and original-edit assertions themselves work.

BLOCKER findings — none.
Other MAJOR findings — none.
MINOR findings — none.

NOT COVERED

- A live Discord server or client, including real delivery latency, the actual first-response deadline, stale-screen wording, notification rendering and network ordering frequency.
- A message edit that Discord accepts but whose HTTP response is lost. The rollback probes simulated rejected edits.
- A live bot restart. The loss of these nonpersistent views follows from the library and application source.
- Actual gateway traffic. I exercised the installed library’s refresh and dispatch mechanisms with locally supplied component payloads.
- A separate repeat of closing review B’s post-commit SQLite contention experiment. The supplied Y1 suite cases ran, and I independently exercised the result-delivery failure paths.

DENIALS

No command-form, sandbox or access denials.

One attempted change to a temporary test database’s roll timestamp was rejected by its existing SQLite immutability trigger. I used the services’ supported injectable clocks instead. The expiration checks then passed.

All review scripts, copied code and logs are under work-b/. I made no changes to src/ or papers/, started no bot and made no Discord connection.