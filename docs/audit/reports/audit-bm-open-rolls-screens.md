AUDIT KV-A
VERDICT: NO BLOCKER OR MAJOR. Nothing the lane changed meets the BLOCKER or MAJOR bar. One older gap does meet the MAJOR wording; it is listed first so you can decide on it: the lane did not cause it and V3 forbade changing it.

Work folder: <scratch>/rv18/work-a (scripts kvcommon.py, table.py, make_rows.py, lens.py, small.py, tiny.py; outputs table_out.jsonl, old_rows.json, helper_rows.json, lens_out.json, small_out.json, suite.log; old/ = src with papers/lane-kv.diff reverse-applied by "git apply -R", i.e. the code before the lane, used only to make old rows).

== MAJOR-CLASS GAP THE LANE DID NOT CAUSE (V3: "list it", not change it) ==
M0. A participant can change their campaign investigator's skills and characteristics, and only they see the change.
- Where: apps/discord_bot/characters_cog.py:218-244 (/character skill). /character edit (characters_cog.py:169-178) is the same; I checked that one by reading only.
- What I ran: Alice sends /character skill Intimidate 90 in #table (a campaign channel) for her investigator Ada, who is playing in the campaign.
- Alice sees: "📚 **Ada**: Intimidate = **90**", shown only to her.
- The Keeper sees nothing. No campaign_events row is written. CampaignService.context(...).investigator.skills["intimidate"] is now 90, so the next /check in the campaign uses it.
- Why: set_skill and set_characteristics have no campaign guard (cocbot/characters/service.py:389, 681). _ensure_not_in_campaign guards only archive and delete (:828-870). The same works in a DM, so where the command is sent does not matter.
- This matches the MAJOR wording ("change that investigator's values ... result shown only to the player"). It predates the lane: characters_cog.py and characters/service.py are not in lane-kv.diff.

== MINOR ==
1. docs/MANUAL_TESTING.md:185 is false about the Luck prompt.
   - It says: "P's result, prompt and updated result are seen by P and K there".
   - What happens: the prompt is always shown only to P. roll_views.py:180 sends it with ephemeral=True when the roll is public.
   - What I ran: P sends /check STR in a linked #p-private, then presses Spend Luck. The prompt comes back as send_message EPH: "Spend Luck on roll #5 (STR (characteristic), rolled 95 vs 60)? ...".
   - K sees the roll and the updated roll, but never the prompt.
2. docs/MANUAL_TESTING.md:142, in the new two-account section, gives K a step K cannot complete.
   - The step: "K: `/check STR hidden:True` in #table → only K sees the result".
   - The setup (line 102) gives P a finished investigator and K none.
   - What I ran: K with no investigator sends /check STR hidden:True in #table. K gets, shown only to K: "❌ **STR** needs an active investigator. Use `/character select` (or `/check <number>`)." No roll is made.
   - The step only works if K has a personal hero or uses a number. With /check 50 hidden:True I got a private result, stored "private", with no history line.
3. Two docs contradict each other on whether a new history line can be written.
   - docs/ROLLS.md:135 says no command writes a new "private roll" line.
   - docs/PULP.md:407 says a replacement is "logged for the Keeper like the first roll".
   - The code agrees with PULP.md: rolls/service.py:254 still writes a line when old.private.
   - What I ran: rows made by the pre-lane code (old/), read by the new code. I pressed Power Lifter on stored-private roll #4. It wrote roll #5 with visibility "private" and a new campaign_events 'roll' row: "#5 STR 60 (regular): 29 hard".
   - Can this happen in production? Only through a button still live in memory. Views are not persistent (no add_view; LUCK_WINDOW_SECONDS = 1800), so a deploy restart kills them. It never happens for a roll made after the lane.

== NOTE ==
4. docs/MANUAL_TESTING.md:141 tells P to run /pulp heal in #table "(a Pulp campaign)". Nothing in that section or its setup makes Masks a Pulp campaign. In a standard 7e campaign, pulp_cog.py:226-229 answers with the needs-Pulp text, shown only to P (by reading).
5. /roll hidden:true still works for a participant in the campaign's channel, as the brief left it.
   - P sends /roll 1d100 hidden:True in #table. P sees, shown only to P: "🎲 `1d100` → **3**".
   - Nothing is stored and no history line is written.
   - So a player can roll a d100 unseen and compare it to a skill by hand. The Keeper has no trace.
6. Edge states use the outsider rule or the no-campaign rule, as the brief says (C2/C3). In each case P sends /check intimidate hidden:true in #table, and it is shown only to P and stored "private" with no history line:
   - After /campaign leave: it rolls Ada's personal sheet. Ada is the same investigator, still selected.
   - Campaign archived (set by SQL): it rolls Ada as outside a campaign.
   - Investigator archived (set by SQL; no command allows archiving one that is in a campaign): it rolls a plain number.
   I consider all three right.
7. A stored "private" rule never goes away.
   - Every later rules change copies it forward: after /keeper rules critical_max:2, v4's rules_json still has "roll_visibility": "private".
   - No command can store "public" again: the option is gone, and only the service accepts it.
   - It is harmless: every summary says "rolls public" (en "rolls public", zh "检定公开", checked in both and in all three languages).
8. The declare autocomplete with hidden:True filled in still offers the Keeper's choice: ["Scary: the Keeper picks the effect (before the roll) / Scary：由守秘人选择效果（掷骰前）", "scary:intimidate"]. Submitting the command is then refused. No roll and no write.
9. The old-row helper has one fidelity limit (tests/helpers.py old_private_roll).
   - Verified: it makes the same rows as the pre-lane /check hidden:true. I ran the same sequence in old/ and with the helper: rolls 1-3, campaign_events 1-8 and roll_talents are identical in every column except timestamps, and the messages are equal.
   - Limit: it cannot make an old hidden roll that declares Scary, Shadow or Handy when both effects are possible. The old settle() let a hidden roller name the effect. The new settle (roll_talents.py:226) asks the Keeper, so the helper raises AssertionError. This is by reading; no test needs that case.
10. Older display issues, not caused by the lane:
   - In "both" language, /rolls roll:N doubles the Luck reason ("Luck: ...\n此后...\n幸运：You have rolled...").
   - If public_message.edit fails (roll_views.py:232-235), the updated result is shown only in P's prompt.
11. A participant's /pulp heal is now posted in the channel, but it still writes no campaign_events row (B4). The Keeper sees it only when it is posted, and has no history line for it afterwards.

== LENS RESULTS ==
1. Table: driven through the real commands, 208 cells.
   - Size: 2 stored rules x 8 roles (participant, second participant, Keeper, assistant, member with no active hero, outsider, outside a campaign, DM) x 13 action/hidden pairs. Plus 2 setup rows.
   - Expected values were written in work-a/table.py before I read tests/test_lane_kv.py.
   - Results: 0 mismatches where the code disagrees with the brief. Every cell under the stored private rule matched the public one. No 'roll' history line in any cell.
   - P and P2 hidden /check, and their Keeper-picks request: refused, shown only to them, nothing written.
   - Heal, talent add/remove, /pulp table, the Luck button and /pulp scratch by a participant: posted; the Luck prompt is shown only to the player.
   - K, A, member and outsider hidden /check: shown only to them, stored "private". No Luck button.
   - luck_recovery by K or A: table posted.
   - Driver-side mismatches that were not code: X's hidden Luck cell had no Luck left, so I reran it in lens 3, where the private flow works. My DM actor had no hero in a DM.
   - Against test_lane_kv.TableTests, no cell's outcome disagrees. Its gaps:
     - It has no cell for the Luck button on a /check; its "a Pulp Luck spend" is /pulp shrug_fumble. Mine shows the button public under both stored rules.
     - No second participant and no second linked channel.
     - Its member-with-no-hero has no personal hero at all, and its DM actor has one (a global select). Fixture choices only.
2. The refusal: 18 runs, all refused and shown only to the caller. In every run the database dump before and after was byte-equal.
   - Runs: #table and a second linked channel x en/zh/both x declare none, master_of_disguise, or master_of_disguise:die (Luck cost 10).
   - Exact text: "⚠️ Rolls in **Masks**'s channels are open to the Keeper, so nothing was rolled. Roll again without `hidden`; for a roll the table should not see, use your private channel with the Keeper."
   - zh: "⚠️ **Masks** 的频道中的检定对守秘人公开，因此未进行掷骰。请不带 `hidden` 重新检定；若不想让其他玩家看到，请在你与守秘人的私人频道中掷骰。"
   - "both" shows the English line, then the Chinese line.
   - Control: the same declare without hidden paid the 10 Luck (60 → 50).
   - Can any path reach a hidden participant roll? No. The refusal sits in plan_check (checks.py:106-107), before _pay, and every path re-plans through it: the command, the autocomplete (it no longer passes hidden), and run_check for "Roll with it", "Roll without" and the request. A request can't carry hidden:true, because the hidden /check that would make it is refused first.
   - Left, archived campaign and archived investigator: see note 6.
3. Who still hides: each of these was shown only to the caller, stored "private", and wrote no history line (7 checks):
   - Keeper, with a hero and without (/check 50).
   - Assistant, without a hero and with one.
   - Member with no active hero; outsider; outside a campaign.
   - A hidden roll outside a campaign keeps the private Luck flow: the prompt and the outcome both edit the private message.
   - /roll hidden:true: shown only to the roller, in all 16 cells including a participant in #table (note 5). In a DM, hidden /check is private too.
4. Healing: posted for a participant in #table and #p-private; shown only to the caller in #lounge (pulp_cog.py:237).
   - My search for other commands that answer only the caller found:
     - /character skill and /character edit (M0).
     - The Luck prompt: shown only to the player, but its outcome is posted.
     - Refusals of every kind: nothing rolled.
     - /pulp recover: refused in a campaign channel.
     - /pulp wound, talents and reference: no dice.
   - No other command or button rolls dice for a participant in a campaign channel and answers only the caller.
5. Old rows were made by the pre-lane code in old/ and read by the new code.
   - The new code read:
     - Old rule-private roll #4: Luck prompt edits the private message (public_message None), outcome edits it too, luck_spend written. Power Lifter after it: new roll "private" (+ note 3).
     - /rolls for P in en/zh/both: "private" / "暗骰" / "private / 暗骰" tags. /rolls roll:1 by the Keeper: "⚠️ No such roll of yours."
     - The Keeper's history in en/zh/both: every old "private roll" line, with talent detail ("🤖 Auto · Power Lifter: a bonus die, applied after the roll; this roll replaces roll #1" and "replaced by roll #2..."), and the old /pulp table line with no ref.
     - /keeper rules (no argument), /campaign info and the panel footer under the stored private rule: "rolls public" in all three languages, no "private" text.
   - I did not check the replay of an old private Pulp spend. It needs the in-memory prompt.
6. Keeper-picks: 6 runs (stored public and stored private x Roll with it, Roll without, Cancel).
   - With and Without: the request message itself became the result (content None, embed and buttons). No follow-up; stored "public"; no history line.
   - Cancel: "Ada · User withdrew the request to use **Scary** on **Intimidate**. Nothing was rolled."
   - The request text has no promise of privacy. No tk_* catalogue string mentions private.
7. Manual and CAMPAIGNS.md: I drove the new two-account section from the first step to the last:
   - refusal; /rolls empty ("You have no recorded rolls yet."); public /check; heal posted; K hidden (finding 2); P hidden in #lounge;
   - link: "This channel is now linked to **Masks**."; P's /check there posted, footer "Check by Ada · User · Masks · rules v2 · Pulp Cthulhu, Luck spending on · Roll #4"; hidden there refused;
   - unlink: "This channel is no longer linked to **Masks**.".
   Other changed steps:
   - Keeper-picks step 7 (C hidden declare:scary): refused as written.
   - Keeper-picks step 9 (#lounge): it lists both effects, and declare:scary:intimidate:easier rolls privately.
   - Luck line 185: false (finding 1).
   - Rules line: matches.
   CAMPAIGNS.md "Rolls are open to the Keeper; private channels":
   - The command name and option (`/keeper channel link:True`, primary Keeper only) are right.
   - "(with `campaign:` if they run more than one)" is right: with two campaigns and no campaign:, you get "⚠️ You keep several campaigns; name one with the `campaign` option."
   - No step is missing or false.
8. Whole suite on src: 1124 passed, 10938 subtests passed, 103 warnings, 130.14 s (exit 0). A small script ran in parallel during it.

Map: every entry I relied on matched the code, so I found no wrong entry. Checked: A2 old string, A10, A12 (old branch, via the diff), A14, A16, A17, B3 a-c (old rows reproduced exactly), B4, C2, C3, C4, C6, fact 5.

NOT COVERED:
- V8 (RollStored): the user-facing result when /check, or an apply button, raises it after the commit. It passes CharacterError handlers and reaches discord.py's error path; I only read this.
- Manual talent step 7 (Insane strength and Night Vision series) was not driven.
- A real Discord client's display.
- Replay of an old private Pulp action.
- I did not read the README.md and PULP.md changes line by line against the code beyond the lines quoted above.

DENIALS: none. All writes went to work-a only; src and papers were not changed (old/ is a copy in work-a). I ran no bot and read no .env file.
