AUDIT KV2-B
THE GATE: PASSED — All first-round defects in this lens are closed, the previously working cases still work, and I found no new BLOCKER or MAJOR.

Frozen source f080ccb. Full suite: 1,133 passed, 11,131 subtests passed, 103 warnings, 135.24 seconds, exit 0.

1. FIRST-ROUND FINDINGS

| Finding | Verdict | Replay and result |
|---|---|---|
| A MINOR 1 — Luck prompt | CLOSED | MANUAL_TESTING.md:185. Rolled 95 against STR 60 in the second linked channel. P alone received the prompt. P and K saw the original and updated result. K's history recorded the spend. |
| A MINOR 2 — Keeper without a hero | CLOSED | MANUAL_TESTING.md:142. The former STR command still gives the expected missing-investigator error. The revised `/check 50 hidden:True` produced a caller-only result, stored private, without a roll history entry. |
| A MINOR 3 — Replacement history | CLOSED | ROLLS.md:137 and PULP.md:410–411 now agree. Applied Power Lifter to old private roll #4. The replacement was private roll #5, with its own Keeper history entry and the talent detail. |
| A NOTE 4 — Heal prerequisite | CLOSED | MANUAL_TESTING.md:141 now names the prerequisite. First Aid posted in a Pulp campaign. In a standard campaign P received the private explanation reproduced below. |
| A NOTE 5 — Hidden plain dice | CLOSED | Kv3 refused the participant's hidden `/roll` before parsing or rolling. Other callers retained their previous behavior. |
| B MAJOR 2 — Duplicate after a post-commit CheckTargetError | CLOSED | Held the first acknowledgement, queued Roll without, then injected the error after commitment. Both first buttons, both stored rules and all three languages produced one roll. The queued and later presses were refused as closed. |
| B MINOR 1 — No answer for RollStored | CLOSED | Ordinary checks and after-roll talent buttons now answer privately with the stored-roll warning in all three languages. The replacement and applied talent survive. |
| B MINOR 2 — Three surviving mutations | CLOSED | Reintroduced all three in a scratch copy. The healing mutation failed 24 subtests. Rewriting the stored rule failed its preservation test. The false hidden description failed its exact-text test. |
| B MINOR 3 — Contradictory docs | CLOSED | Replayed the old replacement, a planning failure followed by a failed warning, and HTTP 403 on the three Pulp first replies. Checked ROLLS.md, ROADMAP.md, PULP.md, CAMPAIGNS.md and README.md against those results. |
| B MAJOR 3 — Repeated delivery of the same original interaction | CLOSED as the documented limit required by Z5 | Directly delivered the same command twice. The ordinary check and Roll without still produced two records. The declared request produced one. PULP.md:683–685 records this distinction. The owner's closing-review boundary makes actual redelivery a NOTE. |
| B NOTE 1 — Failed public delivery | CLOSED as a documented limit | Forced HTTP 403 on a Pulp public follow-up and on a public Luck edit. The earlier fallback behavior remains. The campaign resource changes are recorded. |

The remaining observations from review A were also checked. Leaving the campaign, an archived campaign and an archived investigator continue to take the nonparticipant path. The old private setting survives unrelated rules changes. Hidden declaration autocomplete still offers the Keeper's choice. The historical helper's two-effect limitation and the older bilingual Luck duplication remain. Healing still writes no campaign history entry. These are existing limits, not regressions in the reviewed work.

2. NEW FINDINGS

BLOCKER — None.

MAJOR — None.

MINOR 1 — A stored roll's detail can direct the player to a button that does not exist.

Files:
- cocbot/ui/roll_text.py:117–119
- cocbot/i18n.py:458–459
- apps/discord_bot/main.py:190–193, 218–228
- apps/discord_bot/roll_views.py:150–154, 573–590

Exact sequence, run in work-b/fault.py:

1. P has STR 60 and Luck 50 in Masks.
2. P sends `/check STR`. The deterministic result is 99.
3. RollService._get raises NotFound once after the commit. A separate connection verifies that the public roll exists.
4. P receives the new private stored-roll warning.
5. P opens `/rolls roll:1`.

The detail says exactly:

    Luck: can be spent (see the roll's button)

There is no roll message with that button. `/rolls` itself supplies no button. K and the table received no result from the original command. K's attempt to open the roll gets:

    ⚠️ No such roll of yours.

I reproduced the same misleading detail for an eligible Power Lifter replacement and an eligible Keeper-picked roll. In the replacement case, the old message remains, and its talent button correctly reports that the roll has already been replaced.

The stored result is retrievable, the warning is accurate, and no duplicate is created. This is a recovery-message defect. It does not fail the gate.

NOTE 1 — The standard 7e creation introduction remains English in Chinese mode.

File: apps/discord_bot/views.py:296–299.

In Alpha, a 7e campaign, set the player's language to Chinese, request Pulp and submit Gil. The new override note is Chinese and correct. The first paragraph of the private reply is still English. The form title is also “New investigator”. In bilingual mode the standard introduction appears once in English. This predates Hr. The complete messages are below.

NOTE 2 — A valid 7e age can prevent an immediate switch back to Pulp.

Files:
- cocbot/characters/service.py:37–38, 155–159, 546–559
- apps/discord_bot/pulp_creation_views.py:816–836

I requested Pulp in a 7e campaign, archived the campaign before submission, and entered age 91. The 7e draft was made without a campaign. Its Rules control exists, but pressing it gives:

    ⚠️ A Pulp hero's age is between 15 and 90 (got 91). Enter an age in that range (Bio).

Changing the age to 90 through Bio and pressing Rules and its confirmation successfully switched the draft to Pulp.

The control named in the note is correct. The existing validation still applies. No creation was incorrectly refused.

NOTE 3 — An extreme Unicode length case remains unverified at Discord.

File: apps/discord_bot/views.py:277–299.

With an 80-character campaign name and a 64-character investigator name made entirely of supplementary-plane emoji, the bilingual Pulp override reply measured 1,687 Python characters and 2,135 UTF-16 code units. The fake accepted it. I did not establish whether Discord accepts or rejects that payload. All ordinary maximum-length campaign-name cases fit. This is a client/API boundary observation only.

3. THE INDEPENDENT VISIBILITY TABLE

I wrote work-b/matrix.py from the briefs before reading the lane tests. The interaction driver is work-b/probe.py. Each cell records the replies, edits and follow-ups, plus changes in rolls, campaign_events, pulp_events and roll_talents.

468 cells = 2 stored settings × 9 actor/channel combinations × 26 action/hidden combinations.

The nine combinations were P in #table, P in #p-private, Q in #table, primary Keeper, assistant, member without an active campaign hero, outsider, outside a campaign and DM. The nonparticipants had personal heroes so that an absent investigator would not mask the visibility decision.

| Stored setting | Public | Caller only | Refused | Total |
|---|---:|---:|---:|---:|
| public | 88 | 44 | 102 | 234 |
| private | 88 | 44 | 102 | 234 |
| Total | 176 | 88 | 204 | 468 |

Zero expected-outcome mismatches. Zero differences between corresponding stored-rule cells. Zero new campaign_events rows of kind `roll`.

The action table below applies under both stored settings.

P includes both linked channels and Q. K/A means the Keeper or assistant. M/X means the member without an active campaign hero or the outsider. Away includes the unlinked channel and DM.

| Action | P | K/A | M/X | Away |
|---|---|---|---|---|
| `/check STR` | Public | Public | Public | Public |
| `/check STR hidden:true` | H | Caller only | Caller only | Caller only |
| `/roll 1d6` | Public | Public | Public | Public |
| `/roll 1d6 hidden:true` | H | Caller only | Caller only | Caller only |
| Hard Intimidate, declare Scary, Roll with it | Public request and result | E | E | E |
| Same, Roll without | Public request and result | E | E | E |
| Either request with hidden:true | H | E | E | E |
| Luck on public STR check | Private prompt, public edit | No button | No button | Private prompt, public edit |
| Luck on hidden STR check | H | Private check, no button | Private check, no button | Private prompt and edit |
| `/pulp conscious round:1` | Private confirmation, public result | C | C | Private confirmation, public result |
| `/pulp table` | Public | Public | Public | Public |
| `/pulp heal`, all 12 combinations | Public | C | C | Caller only |
| Talent add and removal | Public | C | C | Caller only |
| `/keeper luck_recovery` | K | Private confirmation, public result | K or X | N |

Refusals were shown only to the caller. The exact English messages were:

H

    ⚠️ Rolls in **Masks**'s channels are open to the Keeper, so nothing was rolled. Roll again without `hidden`; for a roll the table should not see, use your private channel with the Keeper.

E

    ⚠️ Say which use of Scary you mean: pick one of ``scary:intimidate:easier``, ``scary:intimidate:bonus_die`` from the list. Nothing was rolled or spent.

C

    ⚠️ You are not playing in this channel's campaign, so this would change your personal sheet. Use a channel outside the campaign.

K

    ⚠️ Only this campaign's Keepers can do that.

X

    ⚠️ Campaign not found, or you are not a member of it.

N

    ⚠️ You are not a Keeper of any campaign. Create one with `/campaign create`.

The unlinked-channel and DM actors in this table had no Keeper role in any campaign.

Storage and history:

- Successful checks stored 48 public and 24 private roll records. A successful request stored one public roll when rolled. Roll with it also stored the declared talent. Roll without stored no declared talent.
- `/roll` stored nothing. The dice function was called once in each of the 30 accepted cells and zero times in the six refused cells.
- The six participant Luck purchases wrote six `luck_spend` events. The original roll remained the record being updated.
- Pulp conscious wrote a `stay_conscious` Pulp event and, for participants, a `pulp_stay_conscious` campaign event.
- Healing wrote `heal` Pulp events and no campaign history. In a campaign it gave the Keeper the result to apply. Outside, it applied the personal sheet change.
- Table rolls wrote none of the four kinds of records inspected.
- Participant talent additions and removals wrote six `pulp_talent_add` and six `pulp_talent_remove` campaign events. The personal heroes used for the outside cells were not playing in a campaign.
- Keeper and assistant recovery produced eight `pulp_recover_luck` campaign events across the two profiles, plus the individual and aggregate Pulp records.
- No refusal changed any of those four record sets.

Healing was First Aid, Medicine and Natural, each with extreme false/true crossed with medicine false/true. All 216 healing cells were exercised.

Additional controls in work-b/edge.py covered Scratch, random talents, a paid Master of Disguise declaration, other players pressing P's Luck button, and cancellation of a Keeper request. The paid declaration charged 10 Luck and posted the roll. The hidden declaration charged nothing. Q and X each got:

    ⚠️ Only the player who rolled can spend Luck on this roll.

The only intended visibility change against review A's lens 1 is the participant's hidden plain dice roll. A's other successful cases still work. This run also exercised the missing second linked channel and the DM with a globally selected hero.

4. KV3 — EXACT REFUSALS

I ran valid `1d6`, valid `1d100` and invalid `not dice` with hidden true in each language. Every one received the same refusal for its language, with zero dice-function calls and zero writes.

English:

    ⚠️ Rolls in **Masks**'s channels are open to the Keeper, so nothing was rolled. Roll again without `hidden`; for a roll the table should not see, use your private channel with the Keeper.

Chinese:

    ⚠️ **Masks** 的频道中的掷骰对守秘人公开，因此未进行掷骰。请不带 `hidden` 重新掷骰；若不想让其他玩家看到，请在你与守秘人的私人频道中掷骰。

Both:

    ⚠️ Rolls in **Masks**'s channels are open to the Keeper, so nothing was rolled. Roll again without `hidden`; for a roll the table should not see, use your private channel with the Keeper.
    **Masks** 的频道中的掷骰对守秘人公开，因此未进行掷骰。请不带 `hidden` 重新掷骰；若不想让其他玩家看到，请在你与守秘人的私人频道中掷骰。

The invalid expression without hidden called the parser once and returned privately in all three modes:

    ❌ Invalid dice expression. Use like 1d100, 2d6+1, d20.

The two commands share `_refuse_hidden` in cocbot/campaigns/checks.py:99–118. The plain dice callback does its check before `parse_and_roll` at apps/discord_bot/main.py:127–145.

5. THE MANUAL, IN ORDER

I ran work-b/manual.py against the intact source.

MANUAL_TESTING.md:140–145:

1. P's hidden STR check in #table received H. `/rolls` was empty before and after. No campaign history change.
2. P's ordinary STR check posted roll #1. First Aid posted publicly. K could see both.
3. K without an investigator rolled hidden 50. K alone got “✅ Target 50 — SUCCESS”, stored private as #2. P's hidden STR in #lounge was private #3. P's hidden plain dice in #table got H. K's hidden plain dice there and P's hidden plain dice in #lounge each returned privately:

       🎲 `1d6` → **3**

4. K linked the second channel and received:

       This channel is now linked to **Masks**.

5. P's check there was public #4. The footer was:

       Check by Ada · User · Masks · rules v2 · Pulp Cthulhu, Luck spending on · Roll #4

   The record names the same campaign and rules version as #1. Hidden there received H.

6. K unlinked it and received:

       This channel is no longer linked to **Masks**.

The former K command, `/check STR hidden:True`, still gives:

    ❌ **STR** needs an active investigator. Use `/character select` (or `/check <number>`).

The revised number step avoids that error.

Standard 7e healing control:

    **Masks** plays by standard Call of Cthulhu 7e rules and this is a Pulp Cthulhu rule, so nothing was done. The Keeper can switch the ruleset with `/keeper rules`.

Other changed manual steps:

- Line 136. `/keeper rules` has no roll_visibility parameter. All three summaries said “rolls public”.
- Line 185. The public roll was 95 against STR 60. P's private prompt was:

      Spend Luck on roll #5 (STR (characteristic), rolled 95 vs 60)? Your Luck: 50.
      • Regular success: spend 35 → 60 (Luck 15)
      This spends your campaign Luck in **Masks**; your personal sheet is unchanged.

  The private confirmation was:

      🍀 Spent 35 Luck: 95 → 60 (Regular success). Luck 50 → 15.

  The public embed changed to success with the 95 → 60 arithmetic. K's history showed “spent Luck 50 → 15”.
- Lines 371–378. Gil was made for Alpha as 7e with the note. Hap was made as Pulp for no campaign without the note. After K allowed other rulesets, the next form carried Pulp, Alpha and no override. I closed that form and archived Gil and Hap.
- Lines 573–577. The first Insane strength failure retained its consequence. The second failed at 65, was purchased down to 60 and lost its consequence. A Spot Hidden roll of 42 against 60 missed Hard. Night Vision replaced #3 with #4 on the public message and removed the consequence. The Luck prompt and confirmation remain private.
- Lines 593–594. Hidden Scary in the campaign got H without a request.
- Line 596. Outside the campaign, unspecified Scary got E. Explicit `scary:intimidate:easier` rolled privately at Regular without a request.

No changed manual step produced a contrary result. Actual channel access by the third account is a Discord permission question.

6. STORED ROLL READ FAILURES

work-b/fault.py exercised 96 cases:

- Four actions.
- Two stored visibility settings.
- English, Chinese and both.
- NotFound, CheckTargetError, RuntimeError and sqlite3.OperationalError.

The injection ran once at RollService._get outside the transaction. A separate database connection confirmed the committed record before raising.

| Action | P sees | K, Q and the table see | Database and later press |
|---|---|---|---|
| Ordinary `/check STR` | Private stored-roll warning | No result | One public record. `/rolls` shows 99 against 60. No button to press again. |
| Power Lifter on 99 | Private stored-roll warning | Original result remains | One public replacement, 29, with `power_lifter`, applied, and the original roll reference. Another press is refused. |
| Keeper picked easier, Roll with it | Private failed-request warning | Existing picked request remains, no result edit | One public Regular roll with Scary declared. Request closed and finished. |
| Keeper picked easier, Roll without | Private failed-request warning | Existing picked request remains, no result edit | One public Hard roll without a declaration. Request closed and finished. |

All 48 Keeper-request cases included an acknowledged, queued Roll without. Every queued press and every later callback was refused as closed. None produced another roll or public edit.

Ordinary and after-roll warning, English:

    ⚠️ The roll was made and stored, but showing it failed: look at `/rolls` to see it.

Chinese:

    ⚠️ 这次检定已掷出并记录，但显示时出现故障：请用 `/rolls` 查看。

Both:

    ⚠️ The roll was made and stored, but showing it failed: look at `/rolls` to see it.
    这次检定已掷出并记录，但显示时出现故障：请用 `/rolls` 查看。

Keeper-request warning, English:

    ⚠️ Something failed during the roll, and the roll may have been recorded: look at `/rolls`, and start a new `/check` if needed. This request is closed.

Chinese:

    ⚠️ 掷骰时出现故障，这次检定可能已被记录：请查看 `/rolls`，如有需要请重新使用 `/check`。此请求已结束。

Both:

    ⚠️ Something failed during the roll, and the roll may have been recorded: look at `/rolls`, and start a new `/check` if needed. This request is closed.
    掷骰时出现故障，这次检定可能已被记录：请查看 `/rolls`，如有需要请重新使用 `/check`。此请求已结束。

Each warning appears once per selected language.

Example second Power Lifter press:

    ⚠️ This roll was already replaced by roll #2. Nothing changed.

Its bilingual counterpart in the run with replacement #18:

    ⚠️ This roll was already replaced by roll #18. Nothing changed.
    本次掷骰已被第 18 号掷骰取代。未作任何更改。

Second Keeper-request press:

    ⚠️ This request is closed.
    ⚠️ 此请求已结束。
    ⚠️ This request is closed. / 此请求已结束。

Those are the three separate language settings.

For every NotFound run I opened P's recent list, P's roll detail and K's attempted detail. All 24 records were available privately to P. The detail carried the correct visibility, difficulty, result and talent relationship. K received “⚠️ No such roll of yours.” The bilingual Luck status still repeats its bilingual reason, as first review A observed.

For the pre-commit control I failed planning and refused the warning follow-up. The request closed and finished with zero new records. Neither the player nor table received a result. PULP.md:464–469 now describes this correctly.

7. HISTORICAL DATA

I used the service-built old_private_check fixture without the command.

- The initial message was ephemeral.
- Opening Luck edited that private message. Spending 35 changed 95 to 60 privately. No public edit and no follow-up.
- An attempted talent application after spending Luck gave the existing refusal:

      ⚠️ Luck was already spent on this roll, so no talent can be applied to it now. Nothing changed.

- On another eligible old private roll, I opened and cancelled Luck, then applied Power Lifter. This reproduced A's #4 → #5 sequence. The edit stayed on the private message. The new record was private, and the new event was kind `roll`.

The Keeper's history included:

    private roll: #5 STR 60 (regular): 29 hard · 🤖 Auto · Power Lifter: a bonus die, applied after the roll; this roll replaces roll #4

The old roll's entry identified the replacement:

    private roll: #4 STR 60 (regular): 99 fail · 🤖 Auto · replaced by roll #5, which stands in its place; nothing on this roll is for the Keeper to apply

P's `/rolls` retained the tags “private”, “暗骰”, and “private / 暗骰” in their respective modes. The replacement and replaced-by references appeared. K could see the campaign history but could not open P's personal roll detail.

Changing critical_max to 2 under the old stored rule left `"roll_visibility": "private"` in the new rules JSON. `/keeper rules`, `/campaign info` and the actual Keeper panel footer each displayed “rolls public”, “检定公开”, or both. None advertised private rolls.

The old two-effect fixture limit remains. `old_private_roll` returned KeeperAsk for the manually hidden Scary declaration. `old_private_check` raised its assertion. This limits construction of that historical fixture. It did not break the old rows exercised here.

8. LANE HR

I drove `/character create`, the BioModal submission, the campaign selector, the actual ruleset switch confirmations, the creation steps, Review, Finish and `/campaign join`.

The form title was “New investigator”. The response after submission was private. The 7e override opened EditorView. The Pulp override opened ArchetypeStepView.

| Campaign | Asked | Other rulesets | Stored | Made for | Override note |
|---|---|---|---|---|---|
| 7e | Pulp | Off | 7e | Alpha | Yes |
| Pulp | 7e | Off | Pulp | Alpha | Yes |
| 7e | Pulp | On | Pulp | Alpha | No |
| Pulp | 7e | On | 7e | Alpha | No |
| Either | Its own | Off | Its own | Alpha | No |
| Either | Omitted | Off | Campaign's | Alpha | No |
| Either, No campaign selected | Opposite | Off | Asked | None | No |
| Either, archived before submission | Opposite | Off | Campaign's at command | None | Gone note |
| Either, deleted before submission | Opposite | Off | Campaign's at command | None | Gone note |

The No campaign choice was actually offered as “No campaign”, “不为任何团”, and “No campaign / 不为任何团”, each with value `none`.

Typed `alpha`, `1` and `#1` all opened the correct form. An unknown campaign still received the private refusal:

    ⚠️ That campaign cannot be chosen here. Pick one from the list: a campaign with a channel in this server, or one you are invited to or play in.

The only invited campaign also supplied the override in a DM.

Maximum-length campaign name, 80 ordinary characters:

| Stored ruleset | English | Chinese | Both |
|---|---:|---:|---:|
| 7e | 809 | 567 | 1,202 |
| Pulp | 1,004 | 505 | 1,565 |

These are complete content lengths for Gil. The largest corresponding embed measured 815 characters. The tested reply and embed limits passed. The new override note appeared exactly once in each selected language.

Exact complete open-campaign messages follow. These are the bot's own interaction strings.

7e campaign, Pulp requested, English:

    ✅ Created **Gil** as a draft. Next: enter or roll characteristics, then **Occupation & skills** to choose an occupation and spend skill points. Everything saves as you go, so you can stop and continue later.
    Rules: **Call of Cthulhu 7e**.
    Made for campaign **Alpha**: starting skills capped at 80. To change it, use **Campaign** on the sheet editor (or in Pulp options).
    Campaign **Alpha** plays Call of Cthulhu 7e and takes no investigator of another ruleset, so this investigator uses Call of Cthulhu 7e, not Pulp Cthulhu as asked. For a Pulp Cthulhu investigator, use `/character create` with `campaign:` No campaign, or a campaign that takes Pulp Cthulhu.

7e campaign, Pulp requested, Chinese:

    ✅ Created **Gil** as a draft. Next: enter or roll characteristics, then **Occupation & skills** to choose an occupation and spend skill points. Everything saves as you go, so you can stop and continue later.
    规则：**克苏鲁的呼唤第七版**。
    为 **Alpha** 团创建：起始技能上限 80。如需更改，请使用角色卡编辑器（或低俗选项）中的“团”。
    **Alpha** 团使用克苏鲁的呼唤第七版，不接受其他规则的调查员，因此此调查员使用克苏鲁的呼唤第七版，而非所选的低俗克苏鲁。如需低俗克苏鲁调查员，请使用 `/character create` 并将 `campaign:` 设为“不为任何团”，或设为接受低俗克苏鲁的团。

7e campaign, Pulp requested, both:

    ✅ Created **Gil** as a draft. Next: enter or roll characteristics, then **Occupation & skills** to choose an occupation and spend skill points. Everything saves as you go, so you can stop and continue later.
    Rules: **Call of Cthulhu 7e / 克苏鲁的呼唤第七版**.
    规则：**Call of Cthulhu 7e / 克苏鲁的呼唤第七版**。
    Made for campaign **Alpha**: starting skills capped at 80. To change it, use **Campaign** on the sheet editor (or in Pulp options).
    为 **Alpha** 团创建：起始技能上限 80。如需更改，请使用角色卡编辑器（或低俗选项）中的“团”。
    Campaign **Alpha** plays Call of Cthulhu 7e and takes no investigator of another ruleset, so this investigator uses Call of Cthulhu 7e, not Pulp Cthulhu as asked. For a Pulp Cthulhu investigator, use `/character create` with `campaign:` No campaign, or a campaign that takes Pulp Cthulhu.
    **Alpha** 团使用克苏鲁的呼唤第七版，不接受其他规则的调查员，因此此调查员使用克苏鲁的呼唤第七版，而非所选的低俗克苏鲁。如需低俗克苏鲁调查员，请使用 `/character create` 并将 `campaign:` 设为“不为任何团”，或设为接受低俗克苏鲁的团。

Pulp campaign, 7e requested, English:

    ✅ Created **Gil** as a draft Pulp hero. Pulp heroes are made in the book's order: 1) **Archetype**, the kind of hero you play (it picks your *core characteristic*, the one rolled with better dice); 2) characteristics; 3) **Talents**, two special knacks; 4) occupation and skill points. Start here: choose an archetype from the list below. Everything saves as you go, so you can stop and continue later.
    Rules: **Pulp Cthulhu**.
    Made for campaign **Alpha**: starting skills capped at 80. To change it, use **Campaign** on the sheet editor (or in Pulp options).
    Campaign **Alpha** plays Pulp Cthulhu and takes no investigator of another ruleset, so this investigator uses Pulp Cthulhu, not Call of Cthulhu 7e as asked. For a Call of Cthulhu 7e investigator, use `/character create` with `campaign:` No campaign, or a campaign that takes Call of Cthulhu 7e.

Pulp campaign, 7e requested, Chinese:

    ✅ 已创建低俗英雄草稿 **Gil**。低俗英雄按规则书的顺序创建：1) **原型**，即你扮演的英雄类型（它决定你的*核心属性*，该属性用更好的骰子掷出）；2) 属性；3) **天赋**，两项特殊本领；4) 职业与技能点数。请从下方列表中选择原型开始。所有操作即时保存，可随时中断后继续。
    规则：**低俗克苏鲁**。
    为 **Alpha** 团创建：起始技能上限 80。如需更改，请使用角色卡编辑器（或低俗选项）中的“团”。
    **Alpha** 团使用低俗克苏鲁，不接受其他规则的调查员，因此此调查员使用低俗克苏鲁，而非所选的克苏鲁的呼唤第七版。如需克苏鲁的呼唤第七版调查员，请使用 `/character create` 并将 `campaign:` 设为“不为任何团”，或设为接受克苏鲁的呼唤第七版的团。

Pulp campaign, 7e requested, both:

    ✅ Created **Gil** as a draft Pulp hero. Pulp heroes are made in the book's order: 1) **Archetype**, the kind of hero you play (it picks your *core characteristic*, the one rolled with better dice); 2) characteristics; 3) **Talents**, two special knacks / 两项特殊本领; 4) occupation and skill points. Start here: choose an archetype from the list below. Everything saves as you go, so you can stop and continue later.
    ✅ 已创建低俗英雄草稿 **Gil**。低俗英雄按规则书的顺序创建：1) **原型**，即你扮演的英雄类型（它决定你的*核心属性*，该属性用更好的骰子掷出）；2) 属性；3) **天赋**，two special knacks / 两项特殊本领；4) 职业与技能点数。请从下方列表中选择原型开始。所有操作即时保存，可随时中断后继续。
    Rules: **Pulp Cthulhu / 低俗克苏鲁**. / 规则：**Pulp Cthulhu / 低俗克苏鲁**。
    Made for campaign **Alpha**: starting skills capped at 80. To change it, use **Campaign** on the sheet editor (or in Pulp options).
    为 **Alpha** 团创建：起始技能上限 80。如需更改，请使用角色卡编辑器（或低俗选项）中的“团”。
    Campaign **Alpha** plays Pulp Cthulhu and takes no investigator of another ruleset, so this investigator uses Pulp Cthulhu, not Call of Cthulhu 7e as asked. For a Call of Cthulhu 7e investigator, use `/character create` with `campaign:` No campaign, or a campaign that takes Call of Cthulhu 7e.
    **Alpha** 团使用低俗克苏鲁，不接受其他规则的调查员，因此此调查员使用低俗克苏鲁，而非所选的克苏鲁的呼唤第七版。如需克苏鲁的呼唤第七版调查员，请使用 `/character create` 并将 `campaign:` 设为“不为任何团”，或设为接受克苏鲁的呼唤第七版的团。

Archived and deleted campaigns:

For each ruleset and language the introduction and Rules lines remained exactly as above. The campaign and override lines were replaced by the following. Archived and deleted produced identical content.

7e draft:

    Campaign **Alpha** is no longer open, so this investigator is made for no campaign.
    When you used the command, campaign **Alpha** played Call of Cthulhu 7e and took no investigator of another ruleset, so this investigator uses Call of Cthulhu 7e, not Pulp Cthulhu as asked. To change its ruleset, use **Rules** on the sheet editor.

    **Alpha** 团已不再开放，因此此调查员不为任何团创建。
    使用命令时，**Alpha** 团使用克苏鲁的呼唤第七版，不接受其他规则的调查员，因此此调查员使用克苏鲁的呼唤第七版，而非所选的低俗克苏鲁。如需更改其规则，请使用角色卡编辑器上的“规则”。

Pulp draft:

    Campaign **Alpha** is no longer open, so this investigator is made for no campaign.
    When you used the command, campaign **Alpha** played Pulp Cthulhu and took no investigator of another ruleset, so this investigator uses Pulp Cthulhu, not Call of Cthulhu 7e as asked. To change its ruleset, use **Switch to Call of Cthulhu 7e** in **Pulp options**.

    **Alpha** 团已不再开放，因此此调查员不为任何团创建。
    使用命令时，**Alpha** 团使用低俗克苏鲁，不接受其他规则的调查员，因此此调查员使用低俗克苏鲁，而非所选的克苏鲁的呼唤第七版。如需更改其规则，请使用低俗选项中的“切换为第七版”。

Bilingual mode showed the English and Chinese gone lines, followed by the English and Chinese override lines. Each appeared once.

I pressed the controls on all 12 gone-campaign cases, including the confirmation. The 7e draft offered “Rules”, “规则” or “Rules / 规则”. The Pulp draft opened on Archetype, from which Sheet led to “Pulp options / 低俗选项” and “Switch to Call of Cthulhu 7e / 切换为第七版”. The individual English and Chinese labels matched the note. The stored investigator switched successfully in every ordinary case and remained unattached.

Continuing creation:

I ran four complete creation paths, both override directions and their no-option controls.

- On each draft the Campaign screen initially selected Alpha. Choosing Beta, No campaign and Alpha again changed the campaign ID without changing the ruleset. The opposite-ruleset selection displayed the mismatch explanation.
- The 7e path rolled characteristics, chose Accountant, completed the choices, allocated Credit Rating, opened Review and confirmed Finish.
- The Pulp path selected Adventurer and DEX, rolled characteristics, selected two talents, chose Pulp Archaeologist, completed its choices and archetype points, allocated Credit Rating, opened Review and confirmed Finish.
- The creation steps carried the Alpha cap line. The Pulp options Campaign control returned to Pulp options.
- Each investigator ended `ready`, with creation_validated true, the expected ruleset and creation_campaign_id 1.
- After invitation each joined Alpha through `/campaign join`. The campaign context returned the correct investigator and ruleset.

The join receipt was:

    ✅ **Gil** joined **Alpha**. Campaign HP/MP/SAN/Luck start from your current values.

9. KEEPER-FACING DOCUMENTATION

CAMPAIGNS.md:78–88 — Matches the successful-delivery behavior I ran. The named campaign actions are public for participants. The two hidden commands are refused. Keeper, assistant, nonparticipant and outside hidden rolls remain caller-only. Both channels used the same campaign and profile.

With two campaigns, omitting the campaign argument on a new channel gave:

    ⚠️ You keep several campaigns; name one with the `campaign` option.

Naming the campaign linked the channel. The Discord-permissions statement is consistent with the callback and service code by reading. Historical private rolls and their history entries remained available.

README.md:99–103 — Matches the tested role and visibility distinctions. The listed campaign actions are visible on successful delivery. The documented delivery-failure and old-record exceptions remain relevant.

PULP.md:174–205 — The creation selection, override, campaign-gone behavior, draft controls, campaign selector and continuation through Finish agreed with the interactions. The player can choose No campaign under the localized name the note gives. The switch remains subject to existing investigator validation.

PULP.md:464–469, 681–691, 815–818 — The tested failure and older-limit entries now match the behavior. In particular, refusing the initial table reply stored nothing and reached nobody. Refusing the talent-add and talent-remove replies retained their respective campaign history changes and showed no receipt.

10. RECEIPTS, LIMITS AND DENIALS

Whole suite on frozen src:

    1133 passed, 103 warnings, 11131 subtests passed in 135.24s (0:02:15)
    this run took 135.2s, within the whole suite's budget of 150s

Independent verification:

    matrix 468
    faults 96 queued 48
    hr 34 switch 12
    joins 4
    issues 0 []

Additional localized and campaign-selection controls ran separately in extra.py.

Scratch mutation receipt:

    26 failed, 1 passed, 14 deselected, 1 warning, 48 subtests passed in 2.01s

The 26 failures were the 24 affected healing combinations and the two other targeted assertions. The unmodified suite passed.

Scripts, command transcripts and the mutation copy are under work-b/. The main receipts are probe.log, summary.log, fault.log, manual.log, hr.log, creation-messages.txt, finish.log, extra.log, edge.log, mutations.log and suite.log.

NOT COVERED:

- Real Discord rendering, component dispatch after a view stops, channel ACL enforcement, interaction redelivery and acceptance of the extreme Unicode payload.
- Reconstructing a historical database with the pre-lane executable. I used the specified historical service fixtures and verified the resulting stored records.
- Every possible Pulp table entry, talent combination, occupation, campaign cap and creation choice. I exercised the requested visibility matrix and representative complete creation paths. The full suite covered its additional cases.
- An independent reconstruction of the entire Tk scheduling and cancellation census. I ran the existing suite plus the targeted queued post-commit replays.
- Review B's historical mechanics-map observations. The map was outside the supplied review material.

DENIALS: None. A malformed PowerShell command, a nonexistent guessed source path, and several initial probe-fixture errors were corrected during the run. No access was refused. I made no changes under src/ or papers/, started no bot, connected to no Discord service and read no environment file.