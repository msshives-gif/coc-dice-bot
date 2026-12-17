# Talent stage 2 and fix-round review

**Verdict: reopen for a focused fix round.** I found one major defect, seven minor defects, and four notes. No blocker.

The dice arithmetic, replacement storage, payment transactions, improvement decisions, and ordinary refusal controls held up well. The main problems concern what players and Keepers are told about those operations.

I reviewed the frozen `e7dcc9d` export against `9f1126c` and the supplied diff. I made no file changes, started no bot, and made no Discord connection.

## 1. Findings

### Major

#### M1. Declaring a manual benefit removes the instructions needed to resolve it

**Invariant.** A player following the bot's instructions must retain enough information to resolve the benefit and its consequence correctly.

**Locations:** `cocbot/ui/pulp_text.py:299–310,314–319`, `cocbot/pulp/roll_talents.py:379–382`, `data/pulp/tables.json:374–386`, `tests/test_pulp_talents_t3.py:198–204`.

**Reproduction**

1. Give a hero Insane language and a foreign language at its base of 1.
2. Run `/check language_foreign`, rolling 55.
3. Read the instruction to declare the talent and compare against 75 yourself.
4. Follow it with `/check language_foreign declare:insane_language:speak:` and roll 55 again.

The declared result shows target 1, failure, a manual declaration receipt and a bold consequence for the Keeper to apply. **The explanation about 75 has disappeared.**

| Skill | Roll | Result under the talent | Declared message |
|---:|---:|---|---|
| 1 | 55 | Success | Failure consequence |
| 1 | 87 | Failure | Failure consequence |
| 1 | 01 | Success | No consequence |
| 80 | 78 | Failure against 75 | No consequence |

I reproduced the first three cases in all three languages and the fourth on a named French specialization.

The database correctly records `declared`, `effect=NULL`, cost 0. The defect is in the handoff to the table. The declared row suppresses the manual part through the chain's used-part filter, and the renderer substitutes a generic declaration receipt.

The same class affects Insane constitution and Insane sense of direction. Their successful declarations lose the manual benefit instructions too.

The skill-target limitation is explicitly accepted in `docs/PULP.md:614–616`. That makes retaining the manual comparison instruction particularly important. Printed pp. 77–78.

The V5 test exercises the undeclared reminder, which explains why it passes.

### Minor

#### m1. Different talent parts have indistinguishable buttons and autocomplete entries

**Invariant.** A player must be able to identify the particular part being recorded.

**Locations:** `cocbot/ui/pulp_text.py:323–352`, `data/pulp/talents.json:684–723`, `apps/discord_bot/roll_views.py:120–128`.

Give a hero Beady Eye. Roll Handgun with two penalty dice, units 5 and tens 2, 7, 8.

Both buttons read **Beady Eye: one penalty die fewer**. The two autocomplete names are identical too.

| Action | Stored part | Net dice | Result |
|---|---|---:|---:|
| Original | — | −2 | 85 |
| Press second button | `melee` | −1 | 75 |
| Press remaining button | `small` | 0 | 25 |

The two parts cover different circumstances, printed p. 25. Their arithmetic works, but a player cannot tell which circumstance a button records. `/rolls` also omits the distinction.

Reproduced in English, Chinese and bilingual mode.

#### m2. Campaign-channel rolls assign personal resource changes to the Keeper

**Invariant.** Manual instructions must identify the person who can actually edit the resource.

**Locations:** `cocbot/ui/pulp_text.py:171–176,292,318–319`, `cocbot/rolls/service.py:191–196`, `cocbot/campaigns/checks.py:78–89`.

1. Give the Keeper or an outsider a personal Pulp hero with Psychic Power and Resilient.
2. In another hero's campaign channel, run `/check clairvoyance` and `/check SAN`.
3. Inspect the result and stored scope.

Both rolls have the campaign ID but `luck_scope='none'`. They use the personal hero. Both messages direct the player to ask the Keeper to modify the resource.

The Keeper has no participant sheet for that hero. The campaign test in the renderer checks for a campaign ID, which identifies the channel context without establishing participation.

**24/24 reproductions** across Keeper and outsider, two subjects, both campaign visibility settings and all three languages. Personal Luck remained protected.

#### m3. Autocomplete and manual instructions advertise unavailable actions

**Invariant.** Instructions and offered choices should agree with the action the command will accept in that context.

**Locations:** `apps/discord_bot/main.py:242–265`, `cocbot/ui/pulp_text.py:180–204,314–319`, `cocbot/pulp/service.py:474–482`, `cocbot/pulp/roll_talents.py:309–339`.

Three reproducible cases:

- A Pulp hero permitted in a standard campaign receives up to 25 declaration suggestions before typing a subject, or with an unresolved subject. Typing a valid subject removes them. Execution refuses every declaration.
- Keepers and outsiders in a campaign channel receive Master of Disguise autocomplete and manual declaration instructions. Following them produces the campaign-channel refusal. The same problem occurs with insufficient Luck or a declared bonus die at the limit.
- Scary, Shadow and Handy describe both Keeper choices when only one button is possible. At Regular difficulty only the bonus button appears. At Hard with +5 dice only the easier-difficulty button appears.

The execution controls worked. The misleading suggestions are the defect.

#### m4. Declaration refusals ignore the selected language

**Invariant.** Bot-generated refusal messages should follow `/language`.

**Locations:** `apps/discord_bot/main.py:142,156–157`, `apps/discord_bot/views.py:101–124`.

Set Chinese or bilingual mode. Try an unheld declaration, wrong subject, impossible effect, missing Keeper choice, insufficient Luck or standard-campaign declaration.

All returned English-only refusal text. For example, the Chinese session with zero Luck received “Not enough Luck: this costs 10 and the hero has 0.”

The command obtains the language but calls `reply_error` without the context needed for localization. Apply-button refusals correctly used the selected language.

#### m5. Held insane talents are still reported absent when entered by display name

**Invariant.** An ownership refusal must accurately describe the held talent.

**Locations:** `apps/discord_bot/pulp_cog.py:152–161`, `cocbot/pulp/service.py:655–661,692`, `docs/MANUAL_TESTING.md:402`.

Give the hero `insane_strength`. Enter the following two values manually.

| `/pulp talent_luck talent:` | Result |
|---|---|
| `insane_strength` | Correct no-fixed-cost refusal |
| `Insane strength` | Hero does not have insane strength |

The latter is the display name used in the manual testing instructions. The payment autocomplete excludes these talents, so the player cannot select an entry that supplies the internal key.

All 19 held insane talent display names produced the false ownership response in all three languages, **57/57**. The canonical-key repair itself works.

#### m6. Cancelling Luck leaves a contradictory message after a successful private apply

**Invariant.** The edited message must describe the action that just completed.

**Locations:** `apps/discord_bot/roll_views.py:145–150,233–241`.

1. Make a private STR roll with Power Lifter, rolling 65 against 60.
2. Open Spend Luck, then Cancel.
3. Press Power Lifter with an extra tens die of 2.

The cancellation edit sets the content to “Cancelled — nothing changed.” The successful application writes a replacement and sends an edit containing only `embed` and `view`.

The previous content is therefore left in place alongside the successful new roll. I reproduced the edit payload sequence in all three languages. Live Discord rendering was not exercised.

#### m7. `/rolls` talent effects bypass the automatic/manual tags

**Invariant.** Every effect shown in play should identify its automation status.

**Locations:** `cocbot/ui/pulp_text.py:343–357`, `cocbot/i18n.py:1478–1487`, `apps/discord_bot/roll_views.py:267–274`, `docs/PULP.md:212–223`.

Open the detail of a declared Master of Disguise roll, applied Power Lifter roll or declared Insane language roll.

The field describes when each part was used without its Auto or Manual tag. The distinction matters particularly for declarations, since some declarations apply an effect automatically and others only record a manual benefit.

Bilingual detail also renders already-bilingual effect and timing strings inside each language's row. In the five-part shooting chain this occupied most of the talent field, although the tested messages remained within Discord's limits.

### Notes

**n1. Private Keeper history has insufficient context to adjudicate a declared consequence independently.**  
`cocbot/rolls/service.py:214–217,247–250`, `cocbot/ui/keeper_text.py:90–129`.

In my private scene, the Keeper saw five Handgun rolls, a separate Luck deduction and two Intimidate rolls. The records give neither replacement links nor the risky declaration or consequence. The Keeper cannot open the player's `/rolls` details. This satisfies U4's narrow requirement to preserve the existing private-roll record, but the player must relay the missing information.

**n2. The append-only guarantee has a SQLite replacement exception.**  
`data/sql/105_roll_talents.sql:23,33–43`, `cocbot/db/connection.py:21–25`.

Direct UPDATE and DELETE are refused. With the connection's default `recursive_triggers=0`, I used `INSERT OR REPLACE` against an existing request ID and changed a recorded Scary effect from `easier` to `bonus_die`. The original row disappeared. No Discord command performing that operation was found.

**n3. Declaration validation precedes the transaction.**  
`cocbot/pulp/roll_talents.py:254–277`.

I prepared a STR check plan, removed Power Lifter through another connection, then submitted the original plan with that declaration. It recorded the die despite the hero no longer holding the talent. This contradicts the builder's assertion about the transaction boundary. I did not reproduce a normal Discord interleaving that causes it.

**n4. Unbounded typed declarations can exceed the refusal-message limit.**  
`cocbot/pulp/roll_talents.py:123–128,219–233`, `apps/discord_bot/views.py:118–124`.

A 2,100-character unrecognized declaration produced a 2,127-character response. The simulated command generated that payload. I did not test whether a particular Discord client permits that input length. Ordinary choices and names stayed within limits.

## 2. Item-by-item assessment

### Stage 2

| Item | Verdict | Evidence |
|---|---|---|
| U1 | Partly | Migration, schema, uniqueness and ordinary immutability work. SQLite replacement exception n2. |
| U2 | Done | Recorded effects survive fresh rendering, Luck edits and history. |
| U3 | Partly | Dice, charges, improvement and normal refusals work. M1, m3, m4 and n3 remain. |
| U4 | Done | Replacement arithmetic, eligibility, replay, privacy, links and improvement controls passed. |
| U5 | Partly | Views rebuild correctly. Ambiguous controls, unavailable instructions and stale cancellation content remain. |
| U6 | Done | Player history has stored effects, paid Luck, links and improvement decisions. Tag issue covered under V6. |
| U7 | Done | Sharp Witted applies on INT and is absent on Idea. Photographic Memory remains on EDU and Know. |
| U8 | Done | Requested documentation and limits are present. |

### Fix round

| Item | Verdict | Evidence |
|---|---|---|
| V1 | Done | Effective personal and campaign SAN receipts matched subsequent rolls. |
| V2 | Done | Fixed costs appear on the repaired manual surfaces. Payment receipts avoid repeating the cost. |
| V3 | Done | Recall covers the skill catalogue, specializations, EDU and Know. Hardened reaches Sanity confirmations and receipts. |
| V4 | Done | All three record-only declarations are available and store NULL effects. |
| V5 | Partly | The undeclared reminder is repaired. The declared result loses the essential comparison instruction, M1. |
| V6 | Partly | Tables, Sanity confirmation and Keeper talent-action history are tagged. Roll details remain untagged. |
| V7 | Partly | Personal and participant cases work. Keeper and outsider personal heroes receive incorrect instructions. |
| V8 | Partly | Canonical keys work for all 19 insane talents. Typed display names still produce false ownership refusals. |
| V9 | Done | Ten- and 59-talent lists split between headings. |
| V10 | Done | Luck and difficulty changes remove obsolete failure emphasis. |
| V11 | Done | Independent comparison of all 135 part strings found a longest shared run of six words. |
| V12 | Done | The documentation-table and numeric-effect tests passed. |
| V13 | Done | Required documentation additions are present, including the accepted limitations. |

## 3. Play evidence

### Declaration and button census

I exercised all **28 declarable parts**, representing **31 choices**. Eleven free parts provide fourteen possible button choices.

| Parts exercised | Before application | Stored result |
|---|---|---|
| Night Vision `spot` | Easier button above Regular | Difficulty reduced, original dice retained |
| Night Vision `shoot`, Fast Load, both Beady Eye parts, Rapid Fire | Drop-penalty buttons with a negative net | Final tens die removed |
| Power Lifter, Arcane Insight | Bonus button below +5 | Additional tens die, or negative net reduced |
| Scary, Shadow, Handy | Each feasible Keeper choice | Selected difficulty or dice change |
| Master of Disguise | Declaration only | Bonus die, 10 Luck charged, improvement withheld |
| Insane strength, dexterity, power, appearance, recall, speed, driver, accuracy, intimidating, hard to hit, vision, hearing and stealth | Declaration only | Bonus die and conditional consequence |
| Insane constitution, language and sense of direction | Declaration only | NULL effect and conditional consequence |

For successful applies, the original row stayed unchanged, a linked replacement appeared, the used part disappeared from the available buttons, and the remaining buttons were recalculated. The exceptions concern presentation as described above.

### Whole scene

I ran the scene with all 59 talents held, in each language, personally and in public and private campaigns.

| Roll | Action | Stored outcome |
|---|---|---|
| #1 | Handgun −5, declare Insane accuracy | −4, 95 |
| #2 | Apply Night Vision | −3, 85 |
| #3 | Apply Beady Eye `melee` | −2, 75 |
| #4 | Apply Fast Load | −1, 65 |
| #5 | Apply Rapid Fire, spend 5 Luck | 0, 55 → 50 |
| #6 | Declare Master of Disguise | +1, 23, 10 Luck paid |
| #7 | Hard Intimidate, declare Insanely intimidating | +1, 43, requirement missed |
| #8 | Apply Scary | Same dice, Regular requirement met |
| #9 | Spot Hidden with Keen Vision and declared Insane vision | +2, 32 → 25 using 7 Luck |
| #10 | Foreign language, declare Insane language, Linguist automatic | +1, 55, M1 reproduced |

Each scene ended with ten rolls, twelve talent rows, two roll-Luck events and one talent payment. Luck fell from 50 to 28 in the correct scope. In campaign scenes personal Luck remained 50.

All ten details were accessible to the player. All 180 attempts by the Keeper or outsider to open another player's details were refused.

The failure consequence disappeared after the successful Scary application and both Luck upgrades.

### Earlier findings replayed

| Earlier finding | Current result |
|---|---|
| T-M1 | Fixed. Untouched SAN 95 became 89. Personal/campaign 45/95 became 45/89. The reverse became 89/45. |
| T-M2 | Fixed. Both wound reminders identify their 10 Luck costs and payment command. |
| T-M3 | Recall fixed. Insane language still loses context on the declared path. |
| T-m1 | Random and insane tables, campaign Sanity confirmation and Keeper action history fixed. Reference remains intentionally untagged. New roll-history gap m7. |
| T-m2 | Fixed. INT and Idea differ as intended. |
| T-m3 | Fixed for ordinary participants. Nonparticipant campaign-channel issue m2. |
| T-m4 | Fixed for internal keys. Display-name issue m5. |
| T-m5 | List association fixed. The compact sheet still combines the two icons beside one summary, as designed. |

### Discord limits

Measured maxima from the ordinary simulated flows, including the many-talent scenes and table commands.

| Surface | Observed maximum | Limit |
|---|---:|---:|
| Message content | 2,000 | 2,000 |
| Embed description | 1,978 | 4,096 |
| Embed field | 912 | 1,024 |
| Embed fields | 6 | 25 |
| Embed total | 2,079 | 6,000 |
| Button label | 72 | 80 |
| Components | 6 | 25 |
| Rows | 2 | 5 |
| Components per row | 5 | 5 |
| Autocomplete name | 100 | 100 |
| Autocomplete value | 35 | 100 |
| Autocomplete choices | 25 | 25 |

The intentionally oversized refusal is the exception in n4.

Ten talents produced three messages in each language. All 59 produced nine English messages, eight Chinese messages and nine bilingual messages. Every continuation began with a talent heading.

## 4. Commands and results

I used the supplied virtual-environment Python with `-B`, `PYTHONDONTWRITEBYTECODE=1`, frozen working directories, cache-disabled pytest and in-memory SQLite. Scripts were supplied through standard input with a 240-second subprocess timeout.

### Targeted tests

Equivalent pytest selection for the first run, with the in-memory fixture adapter loaded before collection:

```text
pytest -q -s -p no:cacheprovider --disable-warnings --tb=short
  tests/test_pulp_roll_talents.py
  tests/test_pulp_talents_t3.py
  tests/test_pulp_discord_play.py
  tests/test_roll_discord.py
  tests/test_pulp_talent_parts.py
  -k "not test_105_adds_one_table_and_leaves_rolls_and_roll_events_as_they_were"
```

```text
111 passed, 1 deselected, 3720 subtests passed in 6.19s
```

The deselected test needs a temporary migration directory. I independently migrated an in-memory database using the before export's actual SQL directory through 104, then applied the reviewed migration directory.

```text
['105_roll_talents.sql'] [] 12 True
```

Only 105 applied, the repeat applied nothing, and all twelve inspected upstream roll schema objects remained identical.

```text
pytest -q -p no:cacheprovider --capture=sys --disable-warnings --tb=short
  tests/test_pulp_fix2.py tests/test_pulp_fix3.py tests/test_pulp_data.py
```

```text
77 passed, 410 subtests passed in 3.62s
```

**Combined targeted result: 188 passed and 4,130 subtests passed.**

### Independent callback runs

These used the actual `/check`, `/rolls`, Pulp command, confirmation, Luck and talent callbacks, with the supplied simulated interactions and fixed dice.

| Run | Completed coverage | Result |
|---|---|---|
| Declarations | 792 accepted rolls, 396 autocomplete checks, 348 insane consequence checks | Expected stored effects matched |
| Declaration refusals | 279 wrong subject, 252 impossible effect, 93 standard campaign, 9 insufficient Luck, 93 unheld | No unwanted writes or charges |
| Application arithmetic | 283 successful applies | Dice, copied context and unchanged original rows matched |
| Application refusals | 308 other-user presses, 154 each expired, replaced, stale, Luck-spent and chain reuse | Guards held |
| Additional application controls | 42 each removed talent, wrong subject, impossible effect and standard campaign, plus 51 declare-only controls | Refused |
| Keeper and outsider roles | 360 free declarations, 168 applications, 12 paid refusals | Correct storage and scope, 24 incorrect resource instructions |
| Recall coverage | 91 catalogue skills, two named specializations and characteristic controls, 576 success/failure roll checks | All expected Recall rows and consequences present |
| Fix-round surfaces | 180 insane table results, 180 random table messages, 171 held-key payment refusals, 18 lists, 15 SAN receipt cases | Passed after correcting the harness's Chinese name expectation |
| Whole scenes | Nine scenes, 90 details, 180 unauthorized detail attempts | Storage and access controls passed |
| Transaction failures and replay | Six deliberately failed insertions and six duplicate interactions | Complete rollback and single execution |
| Before-copy regression | 24 paired scenarios, 264 response/edit payloads per export | All paired digests matched |
| Book comparison | 135 strings, two tokenization methods | Zero seven-word matches, longest six |

The regression comparison covered the talent-free Pulp hero and standard hero, all three languages, personal public and hidden rolls, and public and private campaigns. It compared serialized embeds, button labels, styles, visibility, Luck prompts, edits, recent history, details and stored outcomes after normalizing timestamps.

## 5. Coverage limits and denials

- **Temporary filesystem access was denied.** The initial test fixture could not create a temporary directory. The escalation request failed before execution. Pytest's default temporary capture also failed. I used memory-backed databases and in-memory capture instead. Database connections remained separate, with foreign keys enabled.
- **PowerShell denied changing console encoding** under constrained language mode. I used ASCII-safe Python output and `chr()` for unusual characters.
- One synthetic attempt to construct a button for a record-only declaration raised `KeyError: 'pp_apply_'`. Such a button is never offered. I exercised the underlying application callback directly for those refusal controls.
- An initial Handy test lacked an affordable Luck upgrade at the skill's base value of 1. I repeated the complete application run with a trained value of 40. All 154 Luck-spent refusal cases then executed.
- The initial Chinese Sanity checks expected the English talent name. I corrected the expectation to the localized name and reran the complete surface checks.
- I did not run the entire repository suite, connect to Discord, exercise actual network delivery, wait for real view retirement, or test a bot restart. Expiry was simulated through the service clock. Simultaneous real Discord interactions remain unverified.
- The first fixture setup imported the project's normal configuration before failing at temporary-directory creation. I subsequently disabled its optional dotenv loader in every Python review harness. I did not inspect, print or list any secret file.
- No scripts, databases or review papers were written to disk. The report is delivered here.

**Recommended first repair:** preserve the manual resolution instructions when a risky talent is declared, especially Insane language. Then make the choice labels and resource instructions depend on the actual part and participant context. Those changes address the most consequential discrepancies I observed during play.
