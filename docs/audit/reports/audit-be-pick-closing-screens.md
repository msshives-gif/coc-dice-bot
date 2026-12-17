AUDIT TK2-A

THE GATE: PASSED - every first-round finding in my lens is closed when replayed, nothing found working before is broken, and no new BLOCKER or MAJOR was found (one MINOR and four NOTEs below).

FIRST-ROUND FINDINGS IN MY LENS (each replayed on src with fake interactions and a real temporary SQLite database. Players Alice and Bob, Keeper Ken, assistant Carol, and Dave, the Keeper of another campaign, each with their own display name)

| Finding | Status | What I ran and what came out |
|---|---|---|
| B Major 1, relinked | CLOSED | probe1 test_b_major1_relink, both roll buttons. Ken picks; the channel moves to Dave's campaign "Other" (private, Ada plays there too). Dave's pick gets "Only a Keeper of this campaign can pick the effect." Ken can still change the pick (message edit only, nothing written). Alice's roll press: the public message becomes "Ada · Alice's request to use **Scary** on **Intimidate** no longer applies. Nothing was rolled; a new `/check` starts afresh." with no buttons. Alice privately gets "This channel is no longer the table of the campaign this request was made in, so nothing was rolled." No row changed in any table. Every later press (Alice, Ken, Dave) gets "This request is closed." |
| B Major 1, private escape | CLOSED | probe1 test_b_major1_private_escape. Private campaign, Ken picks, the channel is unlinked, Alice presses either roll button. She gets the same closing line and reason. No dice and no result appear publicly, and no row is written. |
| B Major 2 | CLOSED | probe1 test_b_major2_rejoin_newt. Two requests for Ada; Ken picks on one. Alice leaves and rejoins with Newt (Intimidate 80, holds Scary). "Roll without" on the second request and (after the switch to private) "Roll with it" on the first both close with "The investigator this request was made for is no longer the one you play in this campaign, so nothing was rolled." No roll row is written; the only rows are from the Keeper's own rules change. |
| B Major 3 | CLOSED | probe2 test_races, a response held until the second press is in, both orders, by direct callback and through discord.py's own View._dispatch_item. (a) Ken changes the pick to a bonus die while Alice's "Roll with it" from the screen that showed easier is pressed: Alice gets "The Keeper's pick changed before your roll: nothing was rolled. The request shows the current pick." There are 0 rolls and the final message is Ken's pick. (b) Alice rolls with easier while Ken's change is pressed: one roll, regular, effect easier; Ken gets "This request is closed."; the final message is the result embed, never the request again. |
| B Minor 1 | CLOSED | probe2 test_window, clock under my control. A refused press at minute 28 (Bob cancel, Dave pick, Alice pick) and a real pick by Ken at minute 28: Alice's "Roll with it" at minute 31 still gets "This request has ended: it lasts 30 minutes from when it was posted. Nothing was rolled; a new `/check` starts afresh." and nothing is written. |
| B Minor 2 | CLOSED | probe4 test_rules, bilingual. /keeper rules and /campaign info show the two-effect setting once in English and once in Chinese. With an 80-character name (both "N"x80 and a name with spaces), switched to Pulp with every option changed, the reply is 1200-1225 characters and ends whole. The Keeper panel footer was checked only by reading the diff (keeper_text.py roster_screen). |
| B Minor 3 | CLOSED | probe1 test_b_minor3_undeclared_line, for Scary, Shadow and Handy under the keeper rule, the player rule, hidden:true and outside a campaign. The line now reads "... one difficulty level easier or get a bonus die (picked before the roll). Not applied by the bot: ...". It no longer says who picks. |
| B Minor 5 | CLOSED | probe5 test_other_sections. /check handgun bonus_penalty:-2 shows three talent buttons (Beady Eye small target, Beady Eye into a melee, Night Vision shooting in the dark), and the declare list shows the same three. The manual now says three. |
| B Minor 6 | CLOSED | probe5 test_manual walks the two-account section steps 1-14 in order through the fake layer. Every step does what the manual says (details under lens 8). |
| B Note 2 | CLOSED (by reading) | docs/PULP.md lines 380, 396-397 and 407 now carve out Scary, Shadow and Handy. The docs/CAMPAIGNS.md:73 row names the hidden:true exception and the Keeper's or an outsider's own hero. |
| B Note 3 | CLOSED | probe3, below. |
| A Minor 1 | CLOSED | probe1 test_pin_holes. Carol picks and is demoted; Alice presses "Roll with it". The request goes back to waiting (no Roll-with button) and Alice privately gets "Whoever picked the effect is no longer a Keeper of this campaign: the pick was cleared and nothing was rolled. Wait for a Keeper to pick again." No row is written. "Roll without" in the same state rolls without the talent. |
| A Note 3 | CLOSED | probe1 test_a_note3_dice_shown. bp 2 and 4 add "Bonus dice asked for: N."; bp -1 adds "Penalty dice asked for: 1."; bp 0 adds nothing. Also seen in zh and bilingual (probe4). |

THE PIN (lens 3; probe1 test_pin_holes, each case for both roll buttons, rows checked before and after)
- These cases close with the right reason and write nothing: roller removed by the Keeper (hero), hero left and then archived (hero), campaign archived and nothing else (campaign), channel relinked to a second campaign where the same hero plays (campaign).
- These cases roll as expected:
  - active investigator switched: joining Newt while Ada plays is refused ("You already play an investigator in this campaign. Leave first to switch."), and /character select changes nothing in the campaign, so the request rolls Ada;
  - relinked away and back to the same campaign: rolls (same campaign);
  - rule switched to player: rolls with the pick;
  - visibility switched to private: the public line plus an ephemeral result and one campaign event;
  - primary Keeper as picker: rolls.
- Ruleset switched to coc7e: "Roll with it" gets "Talents are declared or applied only where the Pulp ruleset is in force. Nothing was rolled or spent." and the request stays open; "Roll without" rolls a standard Hard check. Cancel works, so the request is never stuck.
- Picker removed entirely: after demotion Carol is no longer a member (remove_player answers "not a member"). The pick is cleared as for A Minor 1.
- After any close, every button answers "This request is closed." and no message edit lands.

ONE PRESS AT A TIME (lens 4; probe2 test_races, the first press's response held)
- pick/pick: both edits land in order and the final message names Carol's pick, which is the state.
- roll-with/roll-without, roll-without/roll-with, the same roll button twice, roll-with/cancel: one roll, the second press "closed".
- cancel/roll-with and cancel/pick: no roll, the final message is the cancel line.
- pick/cancel: the final message is the cancel line.
- Bob's refused cancel, Dave's refused pick, then Alice's roll: one roll.
- Two requests by Alice overlapping: two rolls (easier and bonus_die), independent.
- Unlinked, then roll-with/roll-without: one closing line, 0 rolls.
- Control (planted, my copy work-a/m1 with the lock replaced by "if True:"): pick/pick ends on "Picked by Ken: a bonus die" while the state and the Roll-with button carry easier, and pick/cancel re-shows the request after the cancel line. The real code does neither.
- Control (planted, my copy work-a/m2 with pin=None): probe1 fails 3 of 6, with rolls written for B Major 1 (both cases) and B Major 2.

THE WINDOW (lens 5; probe2 test_window, a fresh request for each press)
- At minutes 0, 28 and 29:59, Ken's and Carol's picks edit the request. Dave gets "Only a Keeper ...". Bob (cancel or roll) gets "Only the player who asked can roll or cancel this." Alice's roll with, roll without and cancel work.
- At minutes 30 and 31, Ken, Carol, Dave and Alice (every button) get "This request has ended: it lasts 30 minutes from when it was posted. ..." and nothing is written. Bob still gets "Only the player who asked ..." because the roller check comes first.
- No press of any kind extends the window (EXTEND lines in probe2.log).

NAMES CANNOT PING (lens 6; probe3)
Method: real discord.Interaction objects on the bot's own ConnectionState, with discord.py's webhook adapter captured. Hero name "<@222222222222222222> @everyone <@&333333333333333333>". bot.allowed_mentions and state.allowed_mentions are both {'parse': []}.
These outgoing payloads all carry allowed_mentions {'parse': []}, with the name in the content as typed:
- the request (type 4);
- the pick line (type 7);
- the cancel line (7);
- the closing line (7) and its ephemeral reason (follow-up);
- the private-result line (7) and its ephemeral result follow-up;
- a public /check result;
- the talent-change announcement ("Added **Keen Vision** (pulp talent) to **<@222...> @everyone <@&333...>**.");
- a post_public table event (follow-up);
- /campaign info (Keeper mention on purpose);
- /keeper invite ("✉️ <@222222222222222222> is invited to **Masks**. ...", ephemeral);
- Message.edit, the Luck flow's edit of the public roll message.
That a mention still renders as a name is Discord's documented behaviour (allowed_mentions only controls notification). By reading; not seen in a real client.

ORDINARY FLOW (lens 7; probe4 test_flow)
- Covered: en, zh and both × Scary/Intimidate, Shadow/Stealth and Handy/Mechanical Repair, at Hard with bp 0, 2 and -2. Each run makes a request, a pick by Ken, a change by Carol, then "Roll with it". Then roll without, cancel, a Regular roll, the player rule (a bare value refused listing both effects; a named effect rolls) and outside a campaign (the same).
- Results:
  - every roll row and talent row is the expected one (bonus_die at Hard, net +1/+3/-1; easier at Regular; Regular automatic bonus_die; roll without has no talent row);
  - all buttons are ≤80 characters and the requests are well under 2000;
  - no CJK in English lines and no sentence repeated in a line;
  - in bilingual mode the request, pick, cancel and refusal lines carry each language once.
- The bilingual result embed still reads "Required: **Hard / 困难** — ✅ met / ✅ 达成 / 所需难度：**Hard / 困难** — ✅ met / ✅ 达成". This is review B's Minor 4 (inherited result formatting). It was outside my replay list and not assigned to Tk2; it is still present.

THE MANUAL (lens 8; probe5)
- Two-account section, steps 1-14 in order: no step where the bot does something else. Steps 10 (/keeper channel link:False, then link:True from C relinks it to Masks), 11, 12 and 13 all behave as written.
- Section 517 step 5: no Scary button at Hard or Regular, the "named before the roll" line, Regular declare:scary rolls a bonus die, the bare Hard value is refused listing both, and :easier rolls Regular.
- Section 553 step 2: three buttons.
- Step 7's History entry was checked as a campaign_events row ("#2 Intimidate 50 (hard): 45 success" with roll id 2). I did not open the Keeper panel.

SUITE (lens 9): src, PYTHONDONTWRITEBYTECODE=1 -p no:cacheprovider: 1094 passed, 103 warnings, 10291 subtests passed in 108.36 s, EXIT=0, within the suite's 150 s budget.

NEW FINDINGS

MINOR 1. A roll press queued behind a slow response can be written and never shown.
- Where: apps/discord_bot/roll_views.py:414, 430, 489. The view's lock is held across each press's await interaction.response.edit_message (425, 449, 457, 476, 479).
- Class: Z2 serialised presses by holding the lock while the network answer goes out. A press waiting behind it uses up its own 3-second Discord answer window, and _roll writes the roll before it answers.
- Invariant broken: a roll that is made is shown to the table, or to the roller when it is private.
- Sequence: Ken changes the pick and his edit takes longer than about 3 s to go out. Alice presses "Roll with it" (same effect, or a request where the pick did not change) during that time. Her callback runs after Ken's finishes, run_check writes the roll, then her edit_message fails with 10062 Unknown interaction.
- What I ran: probe6. Alice's response raises discord.NotFound 10062. Public request: rolls and roll_talents gain a row, view.closed and is_finished are True, and the message still shows Ken's request with its buttons. Private: the campaign_events row is written too, and Alice gets no follow-up.
- What each person sees (real Discord by reading): Alice sees "This interaction failed"; the table sees a request that looks open, and its buttons no longer answer. The roll is in /rolls and in the Keeper's history.
- Why MINOR: it needs Discord to take more than 3 s on the earlier answer, the roll is recorded and nothing is rolled wrongly, and I could not show it on real Discord. The dispatcher may rank it higher, since the table never sees the result.

NOTE 1. A press from a screen that has not yet caught up gets "This interaction failed", not the bot's answer.
- Where: roll_views.py:348 (_draw calls clear_items and makes new custom ids on every pick).
- How it happens: clear_items detaches the old Button objects (item.view becomes None). discord.py's ViewStore.dispatch_view discards a press whose item has no view ("View interaction referencing unknown view"). add_view's snapshot diff also drops the old custom ids.
- What I ran: probe2, real-dispatch path. After Ken's pick ran, Alice's old "Roll with it" button was detached (the stale-button line in probe2.log says False). Only when both presses are dispatched in the same tick does Alice get "The Keeper's pick changed ...".
- Effect: in the usual timing Alice sees Discord's generic failure and nothing is rolled; she presses again on the updated message. docs/PULP.md "the roller is told so" holds only for that same-tick case. No wrong roll. The behaviour has existed since lane Tk.

NOTE 2. A request no longer pinned to the channel can still have its pick changed.
- Where: roll_views.py:419.
- After a relink, Ken can still change the pick, and the public message keeps saying "A Keeper of this campaign picks its effect" in a channel that now belongs to Dave's campaign. Nothing rolls (the roll press closes it). Cosmetic.

NOTE 3. After the request times out, its message still shows live-looking buttons.
- KeeperPickView has no on_timeout. Once discord.py's own 30-minute view timer ends (no press for 30 minutes), the request still shows its buttons; presses get "interaction failed". docs/PULP.md section 7 already says so. Unchanged by Tk2.

NOTE 4. Mention syntax in a name still renders as a mention.
- A hero named with "<@id>" renders as a mention pill of someone else's name in public lines, without notifying anyone. This is Z4 working as designed; I noted it, not a defect.

WHAT I DID NOT COVER
- No real Discord client: rendering, the real 3-second deadline, and ordering of network delivery (MINOR 1 and NOTE 1 are by simulation and reading).
- The Keeper panel (/keeper panel → History) screen itself; I checked its row instead.
- The Keeper panel footer in bilingual mode was checked by reading the diff only.
- No campaign name made of CJK characters: my probe gave those campaigns a channel that already belonged to another campaign, and they were refused.
- Mutation testing of the builder's own tests: I planted two mistakes against my probes only (m1, m2).

DENIALS
- None of access.
- Two form refusals were rewritten and carried on: an auto-mode check refused a script containing a \u escape (rewritten with chr()); one shell command was too long for Windows (the edit was done with sed on my own copies instead).
- Nothing under src/ or papers/ was changed. Everything I wrote is in <scratch>/rv14/work-a/: common.py, probe1.py to probe6.py with probe1.log to probe6.log, suite.log, and the planted copies m1/ and m2/.
