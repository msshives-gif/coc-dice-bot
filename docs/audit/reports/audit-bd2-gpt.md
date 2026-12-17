AUDIT TK-B

Verdict — REOPEN. Three MAJOR findings allow the wrong Keeper, the wrong investigator, or an effect the player did not see when confirming. The ordinary flow works, and the full suite passes.

MAJOR 1 — A Keeper can decide a roll belonging to another campaign.

apps/discord_bot/roll_views.py:271,364,383–384
cocbot/campaigns/checks.py:81–88

Ran drive.py relink. Alice participates in Masks and Other. Ken keeps Masks, Dave keeps Other. Alice requests Scary on Hard Intimidate in Masks. Ken unlinks the channel and Dave links it to Other, which has private rolls and Keeper selection.

Dave presses the bonus die button and receives privately:

“⚠️ Only a Keeper of this campaign can pick the effect.”

Ken presses easier and the public message says:

“Picked by Ken: **the roll one difficulty level easier**. Ada · Alice can now roll with it, roll without the talent, or cancel.”

Alice confirms. SQLite records campaign 2, Regular, private. Dave's History includes:

“private roll: #1 Intimidate 50 (regular): 65 fail · 🤖 Auto · Scary: declared before the roll: the roll one difficulty level easier”

Ken has no role in Other. The permission check uses Masks while the roll uses Other.

Also ran more.py escape. With Masks private, Ken picks a bonus die and unlinks the channel. Alice confirms on that same request. The public message now contains the dice, 65 and 85, and the failure. The stored roll is a public personal roll. The private campaign's rule has ceased to protect the outstanding request.

MAJOR 2 — An outstanding request can roll a different investigator.

apps/discord_bot/roll_views.py:291–300,381–406,427–436

Ran verify.py newt through the campaign commands. Alice opens two requests for Ada, Intimidate 50. Ken picks a bonus die on one. Alice confirms `/campaign leave`, is invited again and joins with Newt, Intimidate 80, also holding Scary.

“Roll without the talent” on Ada's request produces:

“Check by Newt · Alice · Masks · rules v2 · Pulp Cthulhu, Luck spending on · Roll #1”

Ken switches to private rolls. Alice presses “Roll with it” on the other request. The public message says:

“Ada · Alice made the roll on **Intimidate**; its result is private (this campaign's rule).”

The private result says Newt, with target 80. Keeper History says:

“**Newt** · private roll: #2 Intimidate 80 (hard): 65 success · 🤖 Auto · Scary: declared before the roll: a bonus die”

Both stored rolls belong to investigator 3, Newt. Neither belongs to Ada. The request retains Ada's displayed name but no investigator identity against which to check the fresh plan.

MAJOR 3 — A simultaneous change of pick and confirmation can roll the unseen effect and overwrite the result with a closed request.

apps/discord_bot/roll_views.py:321,368–370,381–402

Ran extra.py race and verify.py queue. The second reproduction used discord.py 2.7.1's local ViewStore dispatcher, with a fake response deliberately delaying the Keeper's edit.

The posted pick was “Picked by Ken: **the roll one difficulty level easier**.” I dispatched Ken's change to bonus die and Alice's existing “Roll with it” button before the change was displayed.

Alice's response completed first. The roll was 45 against 50, with a bonus die of 75. It said:

“Required: **Hard** — ❌ not met”

The displayed easier choice would have passed at Regular. SQLite instead recorded Hard, +1, 45. Reversing the two effects reproduced the reverse discrepancy.

Releasing the delayed Keeper edit then produced the request text and its five buttons again, after the result edit. The view was already finished. Calling its confirmation again returned “⚠️ This request is closed.” The roll still exists in `/rolls`.

The conflicting callbacks and response order are reproduced. Actual Discord network delivery and rendering of those edits remain unverified.

MINOR 1 — The documented 30-minute deadline is an inactivity timeout, extendable even by an unauthorized person.

apps/discord_bot/roll_views.py:295,357–380
docs/PULP.md:792–794
docs/MANUAL_TESTING.md:584

Ran more.py dispatch with the real local view dispatcher and a simulated monotonic clock. Initial expiry was 1800. At simulated second 1700 Bob pressed Cancel and received:

“⚠️ Only the player who asked can roll or cancel this.”

The expiry nevertheless became 3500. Alice successfully rolled without the talent at second 1900.

The idle control in verify.py old expired normally, accepted no callback and wrote zero rolls. The discrepancy is specifically the promise of expiry 30 minutes after posting.

MINOR 2 — Bilingual rule summaries repeat the new setting and can truncate the rules response.

apps/discord_bot/campaign_cog.py:118–120,378–387
cocbot/ui/pulp_text.py:859–870
cocbot/ui/keeper_text.py:26–31,98

Ran drive.py languages and summarycheck.py summaries. Both `/keeper rules` and `/campaign info` displayed each of these twice in one bilingual response:

“two-effect talents (Scary, Shadow, Handy): the player picks the effect”

“双效果天赋（Scary、Shadow、Handy）：由玩家选择效果”

The Keeper setting repeats identically. The standalone summary test misses the repetition introduced by the enclosing command response.

With a 40-character campaign name, bilingual language, switching from standard rules with Luck off to Pulp, private rolls and other rulesets allowed, the assembled response was 2,020 characters. The sent response was 2,000 and ended mid-command at “`/keeper rules luck”.

With an 80-character ASCII name the assembled response reached 2,100. The Chinese Luck explanation disappeared and the English command was cut off. English and Chinese individually fit.

MINOR 3 — The undeclared talent line tells players the Keeper picks even when the player must pick.

cocbot/ui/pulp_text.py:210–212
cocbot/i18n.py:1666–1667

Ran verify.py lastroll for all three talents under the player rule, outside the campaign and with `hidden:true`.

The line still contains “(the Keeper picks).” It then says:

“Not applied by the bot: it works only when named before the roll, in `/check declare:` (next time).”

In all three settings a bare Hard declaration actually requires the player to choose. The new next-time instruction is present, but the adjoining explanation contradicts the applicable rule.

MINOR 4 — Bilingual result and Luck controls repeat both languages.

apps/discord_bot/roll_views.py:194–197
cocbot/ui/roll_text.py:21–33

Ran drive.py languages, confirmed a Hard bonus-die request in bilingual mode and pressed Spend Luck. The confirmation button reads:

“Hard / 困难: −40 Luck / Hard / 困难：−40 幸运”

The updated roll contains:

“Required: **Hard / 困难** — ✅ met / ✅ 达成 / 所需难度：**Hard / 困难** — ✅ met / ✅ 达成”

This is inherited result formatting, also reached through the new request. The new request buttons themselves rendered cleanly.

MINOR 5 — The revised manual's handgun example has an extra talent button.

docs/MANUAL_TESTING.md:554–555

Ran manual.py one. After adding the listed talents, `/check handgun bonus_penalty:-2` produced three talent buttons:

“Beady Eye (small target): one penalty die fewer”
“Beady Eye (into a melee): one penalty die fewer”
“Night Vision (shooting in the dark): one penalty die fewer”

Autocomplete offered all three too. The revised setup added Night Vision, while step 2 still says two buttons. Both Beady Eye parts worked as described.

MINOR 6 — The new two-account manual cannot be followed continuously as written.

docs/MANUAL_TESTING.md:576–585
apps/discord_bot/pulp_cog.py:333–345

Ran manual.py two.

• Step 5 promises a Luck button. A fixed 01 produced “✨ Intimidate (trained) — CRITICAL SUCCESS” and no button. Luck appears only when eligible.

• Step 8 says K can remove Scary from A. `/pulp talent_remove` has no target-player option. Ken received “⚠️ You are not playing in this channel's campaign, so this would change your personal sheet. Use a channel outside the campaign.”

• A's alternative removal works. After it, the next request and step 9 instead return “⚠️ The hero does not have Scary.” Scary has to be restored between these exercises.

• Step 10 leaves player selection enabled. Steps 12–13 cannot start a new Keeper request in that state. Changing language alone still produces the two-effect refusal.

NOTE 1 — Named specializations cannot naturally reach any of these three requests.

cocbot/specializations.py:34–37,150–159
apps/discord_bot/main.py:92–101
apps/discord_bot/roll_views.py:341,436

Ran extra.py spec with named Language, Pilot, Survival and Lore skills against all three talents. All 12 combinations were refused and autocomplete offered none. No supported specialization family matches a request talent.

I also supplied a synthetic KeeperAsk to the actual request renderer using the real bilingual Language (French) plan. Both the English and Chinese request lines contained “Language (French) · 外语 (French)”, and cancellation repeated it too. This is a latent rendering issue, not a reachable request with the current talent data.

NOTE 2 — The general Pulp documentation still describes the previous behavior.

docs/PULP.md:380,392–397,407–439
docs/CAMPAIGNS.md:73

The general text promises one entry per effect, an offered bonus die even at the maximum, and post-roll buttons for free parts. The later specific section and the three table rows correctly describe the exceptions.

The campaign rule row omits the participant and `hidden:true` exceptions. The commands honor those exceptions.

NOTE 3 — Public request text includes unsanitized mention syntax.

apps/discord_bot/main.py:40–42,181
apps/discord_bot/roll_views.py:300,341–349

Ran extra.py ping with a valid investigator name containing `<@222222222222222222> @everyone`. Both the public request and cancellation included that text literally. Neither the bot nor the response specified allowed_mentions. Whether Discord sends notifications depends on the actual client/server behavior and permissions, which I did not test.

WHAT PASSED

• Scary/Intimidate, Shadow/Stealth and Handy/Mechanical Repair all offered the expected single Keeper entry, with values `scary:intimidate`, `shadow:stealth` and `handy:repair`. Handy also worked on Electrical Repair and Operate Heavy Machinery.

• The initial request clearly identified the investigator, player, talent, skill and difficulty. For example:

“🎭 Ada · Alice asks to use **Scary** on **Intimidate** (Hard). A Keeper of this campaign picks its effect.”
“Waiting for a Keeper. Meanwhile Ada · Alice can roll without the talent or cancel.”

The four initial buttons were “Keeper: the roll one difficulty level easier”, “Keeper: a bonus die”, “Roll without the talent” and “Cancel the request”. Choosing added “Roll with it”, highlighted the selection and named the person choosing it. Sequential changes worked in both directions.

• Across 684 wrong-person presses, including the second participating player, roller, Keeper, assistant, another campaign's Keeper and an outsider, the expected ephemeral answers appeared. Database dumps and request contents, controls and selection remained unchanged. Removing an assistant prevented their next pick.

• All 165 closed-request callback attempts refused without database changes. Concurrent double presses of both roll buttons in public and private campaigns produced exactly one roll per request.

• Initial requests, changes of pick and cancellations wrote nothing. Cancellation said “Ada · Alice withdrew the request to use **Scary** on **Intimidate**. Nothing was rolled.”

• Regular rolls automatically used a bonus die. Hard and Extreme at +5 used easier. Regular at +5 offered nothing and refused the declaration. Raw autocomplete difficulty values matched choice objects, including a string-valued dice count.

• Player selection, outside-campaign rolls, Keeper personal rolls, direct messages with a default Pulp hero and roller-hidden checks offered both effects. A bare declaration gave the actionable refusal:

“⚠️ Say which use of Scary you mean: pick one of ``scary:intimidate:easier``, ``scary:intimidate:bonus_die`` from the list. Nothing was rolled or spent.”

Both values worked. A DM without a selected default hero offered nothing. I exercised both absent channel IDs and a DM channel ID with no guild.

• In a private campaign that stayed linked, the request was public. The public completion said “Ada · Alice made the roll on **Intimidate**; its result is private (this campaign's rule).” It contained no dice, verdict, embed or controls. The roller received an ephemeral result with working Luck controls. Keeper History recorded the declared part and effect for all three talents.

• Losing the talent refused confirmation privately, left the request open and allowed rolling without it. Two simultaneous requests survived an intervening ordinary check and resolved independently. The older result's Luck button correctly refused spending after a newer roll.

• No post-roll button appeared for any of the three talents. The other current one-effect parts do not share their applicable skills, even with every talent held. I separately exercised Power Lifter, both Beady Eye parts, Night Vision, the paid Master of Disguise declaration, automatic talent dice, insane declarations, Luck cancellation and spending, replacement rolls and Keeper History.

• The revised Night Vision replacement procedure produced Spot Hidden 60 in both history entries, marked the old roll replaced, and removed the failure consequence. The creation talent counts, removal controls, random choices, talent tags, receipts, costs, SAN changes and Keeper records worked in the manual exercises.

• `talent_pick` is last in `/keeper rules`. Its choices and stored behavior worked. English and Chinese summaries each showed the selection once. Standard rules omitted it.

• Request stress tests across both selectable difficulties, all five applicable skills and three languages reached one row, five buttons, a longest label of 57 UTF-16 units and a longest request of 1,351 units using deliberately long names. English request output contained no Chinese. The bilingual rules truncation is the exception described above.

WHAT I RAN

The complete frozen suite from src, with PYTHONDONTWRITEBYTECODE=1 and pytest's cache provider disabled:

1081 passed, 103 warnings, 10207 subtests passed in 109.47s.

Additional fake-interaction and real temporary SQLite exercises are in work-b/drive.py, manual.py, extra.py, more.py, verify.py and summarycheck.py, with their logs in work-b. I corrected and reran fixture invocation errors in my own scripts. No source or paper was edited.

NOT COVERED

No bot startup, Discord connection or real client. The code assumes Discord routes current component IDs, accepts public message replacement and ephemeral follow-ups with interactive views, and stops routing expired or restarted views. I exercised local dispatch and simulated expiry. Real delivery ordering, notification behavior, visual layout, command synchronization and the client's exact failure message remain unverified.

A real named-specialization Keeper request and a naturally overlapping one-effect talent after a Keeper request are unreachable with the current catalogue. I used the separate controls described above.

DENIALS

None. Two initial search commands used unsupported Windows wildcard path syntax and were repeated with explicit paths. No access denial or escalation occurred.