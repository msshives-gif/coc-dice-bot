# Audit T — Pulp talent automation and player feedback

**Verdict: FAIL against the owner's requested standard.**

The bot has substantial working talent support, but a player cannot reliably tell which benefits have already been applied and which still require action at the table.

I audited the frozen export of `ea36f54` against the owner's book, covering **all 40 Pulp talents and all 19 distinct insane talents**.

## 1. Executive summary

| Capability | Verified result |
|---|---|
| Standard talents available on the character sheet | 40/40 |
| Standard talents available through `/pulp talents` | 40/40 |
| Insane talents available on the sheet and talent list | 19/19 |
| Standard talents automatically adding dice to `/check` | 8/40 |
| Standard talents producing situational `/check` reminders | 13/40 |
| Fixed-cost talents correctly deducting Luck | 8/8 |
| Insane talents producing relevant `/check` reminders | **0/19** |
| Explicit automatic indication on automatic talent dice | Yes |
| Consistent manual indication | **No** |
| Separate automatic/manual indications for mixed talents | **No** |

The most consequential defects are:

1. **Paying Luck for a talent does not establish that its benefit was applied.** The confirmation frequently says the character *used* the talent, even though only the payment happened.
2. **The situational reminders arrive after the dice have already been rolled.** They often describe a modifier that needed to be supplied beforehand.
3. **Insane talents are effectively reference cards.** Their advantages, duration limits and failure consequences are absent from the relevant rolls.
4. **Some mechanical outcomes are incorrect or silently applied**, including an experience-check problem with Master of Disguise and a silent SAN reduction associated with Mythos Knowledge.

These are independent of whether the owner ultimately chooses to automate more rules. Much of the gap could be closed by accurately marking and presenting manual effects.

## 2. Verification performed

I used the specified Python environment, with the frozen export as the working directory. I exercised the actual Discord command callbacks, views, confirmation buttons, services, rules and database operations using simulated Discord interactions.

The database was SQLite in memory. I disabled dotenv loading before importing the application. No bot process was started.

| Verification | Observed result |
|---|---:|
| Standard talent creation-screen selections and saved summaries | 40 |
| Standard random-table entries exercised | 40 |
| Insane table die results exercised | 20 |
| Individual talent additions, sheet inspections and talent-list inspections | 59 each |
| Talent/target combinations with `/check` default | 129 |
| Same combinations with `talents:true` | 129 |
| Same combinations with `talents:false` | 129 |
| Total checks in the isolated comparison | **387** |
| Fixed-cost talent payment confirmations | 8 distinct talents |
| `/pulp reference` topics inspected | 10 |

Further tests covered campaign versus personal resources, successful and failed checks, manual bonus and penalty dice, difficulty choices, the dice ceiling, Luck recovery, healing, SAN expenditure, damage calculations, creation allocations, roll history, language settings and both Amnesia results.

The figures below are derived from the individual effects, including mixed talents, rather than assigning one verdict to each entire talent.

### Classification totals

| Class | Physical | Mental | Combat | Misc. | Insane | Total |
|---|---:|---:|---:|---:|---:|---:|
| AUTO-TOLD | 8 | 5 | 3 | 5 | 0 | **21** |
| AUTO-SILENT | 0 | 0 | 0 | 1 | 0 | **1** |
| MANUAL-SHOWN | 1 | 1 | 0 | 0 | 0 | **2** |
| MANUAL-UNMARKED | 7 | 3 | 10 | 11 | 0 | **31** |
| MANUAL-ELSEWHERE | 0 | 8 | 2 | 4 | 46 | **60** |
| MISSING | 0 | 0 | 0 | 3 | 7 | **10** |
| WRONG | 0 | 1 | 0 | 1 | 0 | **2** |
| CREATION-ONLY | 0 | 4 | 0 | 3 | 0 | **7** |
| **Total parts** | **16** | **22** | **15** | **28** | **53** | **134** |

The classification counts include consequential interactions with the general rules, such as experience eligibility and maximum SAN. I separated alternative modifiers when the player or Keeper must choose between them.

I treated a visible receipt that names the talent and shows its arithmetic as AUTO-TOLD even where it lacks the literal word “automatic.” I required a manual effect to be recognizably outstanding for MANUAL-SHOWN. A statement that something “may apply” does not establish that.

---

# 3. Findings ranked by severity

## Blocker

**None established that prevents the bot from being used at a table.**

The owner's acceptance condition is nevertheless unmet. Players can run the game with substantial manual intervention and their own knowledge of the rules.

## Major

### T-01 — All insane talents disappear from ordinary play

**Affected:** Table 12, every entry, pp. 77–79.

The talent can be rolled, added, listed and displayed. Its mechanics are subsequently ignored by the check modifier engine.

**Reproduction**

1. Give the hero Insane strength using `/pulp talent_add`.
2. Run `/check STR`.
3. Repeat with `talents:true`.
4. Force a failed roll.
5. Run `/pulp talents`.

Observed check:

> 🎲 `99`  
> **Target:** `60`  
> **Hard:** `30` **Extreme:** `12`

There is no talent die, activation question, manual instruction or failure consequence. The talent list contains the otherwise useful summary.

The same result held across the applicable targets of all 19 insane talents. I also forced successful checks and manually supplied bonus dice. Neither caused the talent consequences to appear.

**Mechanism:** `cocbot/pulp/rules.py:322-346` explicitly limits the modifier lookup to ordinary Pulp talents. `cocbot/ui/pulp_text.py:81-86` can retrieve insane summaries, but the check path never requests them.

This is the largest single gap in the audit.

### T-02 — Luck payment is presented as successful use of the whole talent

**Affected:** Iron Liver, Stout Constitution, Tough Guy, Heavy Hitter, Rapid Attack, Fleet Footed, Master of Disguise and Resourceful.

All eight charge the correct amount. The service records the talent and deducts the Luck. It does not implement their subsequent advantages.

**Reproduction**

1. Give Ada Tough Guy, 50 Luck and 18 HP.
2. Run `/pulp talent_luck talent:tough_guy`.
3. Confirm.
4. Run `/pulp wound damage:12`.

Observed confirmation result:

> ✨ **Ada** used **Tough Guy**: Luck 50 − 10 = 40.

Observed damage calculation:

> **Ada** (HP 18 of 24) taking 12 damage in one hit: HP 18 − 12 → 6.

The payment is real. The damage calculation still uses 12. The output never says the player must adjust the damage amount.

The same distinction applies to every fixed-cost talent. For Heavy Hitter, a subsequent `/roll 1d6` produced exactly one die. For Iron Liver, an entered penalty die remained. For Master of Disguise, the paid-for die did not appear.

**Mechanism:** `cocbot/pulp/service.py:636-643,768-776`, `cocbot/ui/pulp_text.py:209-212,250-251`, `cocbot/i18n.py:921-924`.

The current wording risks making players believe they have received an advantage for which they have only paid.

### T-03 — Situational roll modifiers are announced too late and are unmarked

**Affected:** Night Vision, Power Lifter, Arcane Insight, Sharp Witted, Fast Load, Nimble, Beady Eye, Outmaneuver, Rapid Fire, Scary, Shadow, Handy and Master of Disguise.

**Reproduction**

1. Give Ada Power Lifter.
2. Roll `/check STR` for lifting something.
3. Compare the result with `/check STR bonus_penalty:1` using the same dice sequence.

Default result:

> 🎲 `73`  
> 💡 Power Lifter may apply here: Bonus die on STR rolls made to lift objects or people.

Manually adjusted result:

> 🎲 `23`  
> **Bonus Dice (1):** `73` `23`*  
> 💡 Power Lifter may apply here: Bonus die on STR rolls made to lift objects or people.

The reminder is identical in both cases. It neither states that the bot did not add the die nor identifies whether the user-supplied die represents this talent.

I separately entered a handgun penalty with Night Vision, Fast Load, Beady Eye and Rapid Fire held. The bot retained the penalty and printed four reminders underneath the finished roll.

**Mechanism:** `apps/discord_bot/main.py:132-151`, `cocbot/ui/pulp_text.py:145-154`, `cocbot/i18n.py:861-862`.

This especially matters for modifiers that affect which dice should have been rolled. A reminder after the result may require the table to invalidate a roll it has already seen.

### T-04 — Master of Disguise can incorrectly award an improvement check

**Class:** WRONG. Printed pp. 26, 62.

The book's general Pulp experience rule excludes a skill success obtained by spending Luck. Master of Disguise purchases an advantage on the skill roll.

**Reproduction**

1. Give Ada Master of Disguise.
2. Set Disguise to 60.
3. Pay the talent's 10 Luck.
4. Supply the paid-for bonus die manually using `/check disguise bonus_penalty:1`.
5. Use dice producing 73 and 23.
6. Inspect `/rolls` for that roll.

Observed:

> ✨ **Ada** used **Master of Disguise**: Luck 50 − 10 = 40.

> **Bonus Dice (1):** `73` `23`*

> Improvement check: earned

The same result occurred with Acting.

The successful result depends on the purchased die. The bot records the Luck expenditure separately and consequently treats the skill roll as Luck-free.

**Mechanism:** `cocbot/pulp/service.py:768-776`, `cocbot/rolls/service.py:101-105`, `cocbot/rolls/rules.py:83-99`, `cocbot/ui/roll_text.py:92-101`.

A manual workflow needs an explicit warning about the experience consequence if the payment and roll remain separate.

### T-05 — Important contextual talents have no timely reminder

**Affected:** Hardened, Quick Study, Linguist's identification effect, Arcane Insight's learning time, Photographic Memory's recall effect, Alert, Quick Draw, Weird Science, Shadow's additional surprise opportunity and other MANUAL-ELSEWHERE parts in the tables below.

**Reproductions**

| Talent | Action tested | Observed |
|---|---|---|
| Hardened | `/check SAN`, then `/pulp sanity` | Normal SAN roll and Luck expenditure. No exemption reminder. |
| Quick Study | Library Use, Mythos and casting reference | No reading-time reminder. |
| Linguist | Own and foreign Language checks | Automatic die only. Identification benefit absent. |
| Arcane Insight | Hard INT learning check | No learning-time reminder. The text appears later on POW checks. |
| Alert | DEX, Fighting and combat reference | No surprise reminder. |
| Quick Draw | DEX, Handgun and combat reference | No initiative reminder. |
| Weird Science | Mechanical Repair, Electrical Repair, Computer Use, Occult and Mythos | No gadget-related text. |
| Shadow | Stealth followed by a melee or firearm attack | Stealth mentions surprise. Neither attack does. |

For several of these, the bot has no corresponding scene-management command. That is a reasonable reason to leave the underlying rule manual. It does not establish that players receive the information when needed.

**Mechanism:** `data/pulp/talents.json`, `cocbot/pulp/rules.py:335-346`, `cocbot/ui/pulp_text.py:22-24,365-378`, `apps/discord_bot/pulp_cog.py:345-350`.

### T-06 — Some summaries omit mechanically significant rules

These are MISSING parts even after consulting `/pulp talents`, `/character view`, the relevant roll table and `/pulp reference`.

| Talent | Printed page | Missing information |
|---|---:|---|
| Gadget | 86 | Possessing this talent can also qualify the hero to construct gadgets. |
| Master of Disguise | 26 | The distance aspect of its voice-projection benefit. |
| Master of Disguise | 26 | The two specific detection skills affected by its Hard requirement. |
| Insane recall | 77 | The temporary-insanity consequence for a previously sane hero who fails. |
| Insane language | 77 | The temporary language capability includes reading, important for tomes. |
| Insane brutality | 78 | Which three social skills can stop the hero. |
| Insane brutality | 78 | The restriction on how many people may attempt that intervention each round. |
| Insane skill augmentation | 78–79 | How satisfying one threshold yields a partial outcome. |
| Insane skill augmentation | 79 | How satisfying both thresholds yields the complete outcome. |
| Insane skill augmentation | 79 | The additional minimum SAN consequence of a failed pushed attempt. |

**Reproduction:** Add each talent, inspect `/pulp talents` and the sheet, then run the relevant check or reference topic. For insane talents, also roll the matching Table 12 entry.

For example, the available Insane brutality text ends:

> “…unless knocked out or talked down with a Hard social roll.”

That leaves the table without the actual eligible-skill and attempt restrictions.

For augmentation, I tested Medicine 75 and Mythos 10 with rolls of 05, 13, 32 and 99. The first two both displayed ordinary Extreme Medicine successes. The bot provided no distinction between the two augmented outcomes.

**Mechanism:** `data/pulp/talents.json:516,622`, `data/pulp/tables.json:229,253,325,333`, `cocbot/i18n.py:1077`.

### T-07 — Awarding Mythos Knowledge can silently lower SAN

**Class:** AUTO-SILENT. Printed pp. 26, 69.

This concerns the maximum-SAN consequence of increasing Cthulhu Mythos.

**Reproduction**

1. Give a finished Pulp hero POW 95, current SAN 95 and Mythos 0.
2. Use `/pulp talent_add talent:mythos_knowledge`.
3. Inspect the sheet and make a SAN check.

Observed receipt:

> Added **Mythos Knowledge** (pulp talent) to **Ada**.  
> • Cthulhu Mythos: 0 → 10

Verified database change:

| Resource | Before | After |
|---|---:|---:|
| Cthulhu Mythos | 0 | 10 |
| Personal stored SAN | 95 | **89** |
| Effective SAN check target | 95 | **89** |

The SAN cap is correct. The six-point reduction is absent from the talent-change receipt.

In the campaign test, the stored campaign SAN remained 95 while the campaign check target became 89. This distinction also deserves explanation.

Removing the talent afterwards did not reverse the skill grant or restore SAN, consistent with the service's finished-character progression policy.

**Mechanism:** `cocbot/pulp/service.py:213-220,367-377,430-442`, `cocbot/characters/models.py:96-107`, `cocbot/ui/pulp_text.py:381-387`.

### T-08 — Amnesia does not suspend talent benefits

**Cross-cutting finding outside the 134 individual talent-part counts.** Printed pp. 75–76.

Both Amnesia entries explain that talent access is lost. The table command does not implement that condition.

**Reproduction**

1. Give a hero Keen Vision and a fixed-cost talent.
2. Force result 1 on `/pulp table` for either bout table.
3. Immediately roll Spot Hidden and try the fixed-cost talent.

Observed:

> For 1D10 rounds the hero forgets they are a hero and cannot use any pulp talents.

Immediately afterwards:

> 🎯 Keen Vision: +1 bonus die (talent, added automatically)

Fixed-cost talent payments also remained available.

The table roll is a reference result and does not establish whether the Keeper adopted it. Accordingly, I treat the implementation gap as missing manual coordination. If the table adopts the Amnesia result, the automatic talent benefit is then wrong.

`talents:false` can suppress check modifiers, but there is no comparable general suspension control covering recovery, healing and payments.

**Mechanism:** `apps/discord_bot/pulp_cog.py:241-260`, `cocbot/ui/pulp_text.py:341-347`, `cocbot/pulp/rules.py:322-346`.

## Minor

### T-09 — Photographic Memory applies its Know bonus to every EDU check

**Class:** WRONG for an EDU roll that is not a Know roll. Printed p. 25.

The book assigns this bonus to Know. The bot normalizes Know and EDU to the same characteristic key.

**Reproduction:** Give the talent and compare `/check know`, `/check EDU` and `/check education`.

All three added the same die:

> 🎯 Photographic Memory: +1 bonus die (talent, added automatically)

The distinction matters whenever the Keeper calls for EDU for another purpose. The supplied Pulp book itself distinguishes EDU and Know when describing Insane recall on p. 77.

If the table deliberately treats every direct EDU check as Know, the extra application becomes a local convention. The bot currently cannot express the distinction.

**Mechanism:** `cocbot/characters/check_target.py:52,104-116`, `data/pulp/talents.json:278-282`, `cocbot/pulp/rules.py:342-343`.

### T-10 — Sharp Witted prompts on explicitly excluded Idea rolls

**Reproduction:** Give Sharp Witted and run `/check idea`.

Observed:

> 💡 Sharp Witted may apply here: Collates facts quickly; bonus die on INT rolls, except Idea rolls.

No die was incorrectly added, but the bot suggests the talent may apply to the very roll that its text excludes.

**Mechanism:** `cocbot/characters/check_target.py:50`, `data/pulp/talents.json:327-332`.

### T-11 — The bonus-dice ceiling produces contradictory feedback

**Reproduction:** Give Keen Vision and run Spot Hidden with five bonus dice.

Observed:

> 🎯 Keen Vision: +1 bonus die (talent, added automatically)  
> The roll already had the most bonus dice allowed (5), so the talent adds no more.

The stored modifier correctly remained 5. The first sentence claims an addition that the second sentence retracts.

**Mechanism:** `apps/discord_bot/main.py:135-138`, `cocbot/ui/pulp_text.py:148-151`.

### T-12 — Creation choices are stored incompletely

Fast Load does not capture the chosen firearm specialization. Lore does not record the selected field. Gadget and Animal Companion do not create separate equipment or companion records.

I exercised the actual Talents creation view and inspected the resulting investigator.

For example:

> Talents saved: Gadget, Fast Load.

The summaries were visible. No firearm selection or gadget specification followed.

These are primarily manual creation steps. The existing documentation acknowledges the specialization limitation in `docs/PULP.md:225-228`.

**Mechanism:** `apps/discord_bot/pulp_creation_views.py:333-384,410-426`, `cocbot/pulp/service.py:287-329`.

### T-13 — Psychic and Lore access is advisory

The creation service warns about inappropriate use but permits it. I verified:

- Lore was rollable without its talent, at base 1.
- All five psychic skills were rollable without Psychic Power, at base 0.
- Points assigned without the talent produced warnings.
- With Psychic Power, funding two psychic skills produced a warning.
- A successful psychic skill check did not deduct MP or display its cost.

This advisory approach is documented in `docs/PULP.md:35-36,234-235`. The concern for this audit is the absence of the relevant manual information on the skill roll.

**Mechanism:** `cocbot/occupations/service.py:166-178,575-587`, `cocbot/characters/check_target.py:118-159`, `cocbot/i18n.py:1067`.

### T-14 — Talent attribution is lost in roll history

The original roll message retains its talent lines when edited after a Luck spend. I verified that through the real Luck button and confirmation view.

The subsequent `/rolls` detail displayed:

> bonus dice 1: 73, 33 (units 3) → Failure

It did not identify Keen Vision or include the Night Vision reminder.

This makes it difficult to reconstruct whether a modifier came from a talent or a manual entry.

**Mechanism:** `apps/discord_bot/roll_views.py:57-78,166,202-214`.

## Notes

- The sheet shortens long talent lists. A test holding 19 insane talents displayed six entries and `… +13`. `/pulp talents` successfully returned all 19 summaries.
- The `talents` option defaults to **true**. Players do not have to opt in to the eight implemented automatic bonus-die talents.
- Setting the option to false removes reminders along with automatic dice.
- Plain numeric checks have no talent association.
- A standard-rules campaign suppressed Pulp talent dice as expected.
- The Chinese automatic and reminder wrappers work, but the underlying talent summaries remain English. Bilingual mode presents the English talent lines once.
- The unofficial Quick Healer plus Medicine interpretation implemented by the fork is documented. I verified the resulting four-point calculation and have not classified that documented interpretation as a defect.

---

# 4. Complete talent-by-talent audit

The following tables contain all **134 classified parts**. Short codes keep the individual rows readable.

### Classification key

| Code | Class |
|---|---|
| **AT** | AUTO-TOLD |
| **AS** | AUTO-SILENT |
| **MS** | MANUAL-SHOWN |
| **MU** | MANUAL-UNMARKED |
| **ME** | MANUAL-ELSEWHERE |
| **M** | MISSING |
| **W** | WRONG |
| **C** | CREATION-ONLY |

### Evidence and source notation

Each quote is an extract of the observed bot output. **List** identifies text retrieved from `/pulp talents` or the character sheet. **Prompt** means the payment confirmation. **Ref** means a separate `/pulp reference` lookup.

The following source abbreviations give the file for every line citation.

| Prefix | File |
|---|---|
| D | `data/pulp/talents.json` |
| I | `data/pulp/tables.json` |
| R | `cocbot/pulp/rules.py` |
| S | `cocbot/pulp/service.py` |
| U | `cocbot/ui/pulp_text.py` |
| L | `cocbot/i18n.py` |
| B | `apps/discord_bot/main.py` |
| P | `apps/discord_bot/pulp_cog.py` |
| V | `apps/discord_bot/pulp_creation_views.py` |
| O | `cocbot/occupations/service.py` |
| T | `cocbot/characters/check_target.py` |
| X | `cocbot/rolls/rules.py` |

For the rows containing only list or table summaries, the common display mechanisms are `U:365-378` and `cocbot/ui/sheet_text.py:60-90`. The common check decision is `R:322-346`. Insane table results use `U:341-347`.

## Table 3 — Physical talents

Printed p. 24, with healing clarification on p. 66.

| Talent | Table/roll | Page | Effect part | Class | Observed player feedback | Source |
|---|---|---:|---|---|---|---|
| Keen Vision | 3/1 | 24 | Spot Hidden bonus die | **AT** | “Keen Vision: +1 bonus die (talent, added automatically)” | D:40, R:342, U:149 |
| Quick Healer | 3/2 | 24,66 | Natural healing becomes 3 HP daily | **AT** | “3 a day (Quick Healer) = 3 hit points.” Personal HP 10 → 13. | R:174, S:792-799, U:319-324 |
| Quick Healer | 3/2 | 66 | Campaign HP application | **MS** | “In a campaign the Keeper applies hit points: ask them to add 3 HP.” | S:799, U:334-335 |
| Night Vision | 3/3 | 24 | Easier Spot Hidden in darkness | **MU** | “Night Vision may apply here: In darkness: Spot Hidden is one difficulty level easier…” | D:70, U:152-153 |
| Night Vision | 3/3 | 24 | Waive darkness shooting penalty | **MU** | “…no penalty die for shooting in the dark.” Entered penalty remained. | D:70, R:344 |
| Endurance | 3/4 | 24 | CON bonus die, including chase-speed determination | **AT** | “Endurance: +1 bonus die (talent, added automatically)” | D:92, R:342 |
| Power Lifter | 3/5 | 24 | Conditional STR die for lifting | **MU** | “Power Lifter may apply here: Bonus die on STR rolls made to lift…” | D:107, U:153 |
| Iron Liver | 3/6 | 24 | Pay 5 Luck | **AT** | “used Iron Liver: Luck 50 − 5 = 45.” | S:636-643, U:251 |
| Iron Liver | 3/6 | 24 | Disregard alcohol-related skill penalties | **MU** | Prompt “ignore the effects (skill penalties) of heavy drinking.” No change to subsequent penalty. | D:122, U:211 |
| Stout Constitution | 3/7 | 24 | Pay 10 Luck | **AT** | “used Stout Constitution: Luck 50 − 10 = 40.” | S:636-643, U:251 |
| Stout Constitution | 3/7 | 24 | Halve poison or disease damage | **MU** | Prompt “halve the damage…” Wound input remained unchanged. | D:135, P:211 |
| Stout Constitution | 3/7 | 24 | Halve other poison or disease effects | **MU** | Prompt “…and effects of a poison or disease.” | D:135, U:211 |
| Tough Guy | 3/8 | 24 | Pay 10 Luck | **AT** | “used Tough Guy: Luck 50 − 10 = 40.” | S:636-643, U:251 |
| Tough Guy | 3/8 | 24 | Ignore up to 5 damage within a combat round | **MU** | Prompt “ignore as much as 5 points…” Wound still calculated all 12 damage. | D:148, P:211 |
| Keen Hearing | 3/9 | 24 | Listen bonus die | **AT** | “Keen Hearing: +1 bonus die (talent, added automatically)” | D:161, R:342 |
| Smooth Talker | 3/10 | 24 | Charm bonus die | **AT** | “Smooth Talker: +1 bonus die (talent, added automatically)” | D:176, R:342 |

**Physical total:** 16 parts. Eight AT, one MS and seven MU.

## Table 4 — Mental talents

Printed p. 25. Additional rules appear on pp. 34, 61 and 82–86.

| Talent | Table/roll | Page | Effect part | Class | Observed player feedback | Source |
|---|---|---:|---|---|---|---|
| Hardened | 4/1 | 25 | Exempt SAN losses from the specified human violence, injury and death situations | **ME** | List “No Sanity loss from attacking other humans…” No SAN-action reminder. | D:191, P:136-141 |
| Resilient | 4/2 | 25,61 | Charge one Luck per point removed | **AT** | “Luck 50 − 3 = 47” | S:607-626, U:199-204 |
| Resilient | 4/2 | 25,61 | Calculate reduced SAN loss, alone or following halving | **AT** | “Resilient: 3 more points removed for 3 Luck.” Verified losses 8 → 5 and 8 → 4 → 1. | R:82-89, S:617-625, U:239-245 |
| Resilient | 4/2 | 25,61 | Apply remaining SAN loss | **MS** | “The bot does not change SAN: subtract the loss on your sheet.” | U:246, L:907-909 |
| Strong Willed | 4/3 | 25 | POW bonus die | **AT** | “Strong Willed: +1 bonus die (talent, added automatically)” | D:219, R:342 |
| Quick Study | 4/4 | 25 | Halve initial tome-reading time | **ME** | List “Initial and Full Readings…” | D:234 |
| Quick Study | 4/4 | 25 | Halve full tome-reading time | **ME** | List “…take half the time.” | D:234 |
| Quick Study | 4/4 | 25 | Halve other book-reading time | **ME** | List “…and other books…” | D:234 |
| Linguist | 4/5 | 25 | Recognize spoken and written languages | **ME** | List “Can tell which language is spoken or written…” | D:247, U:149 |
| Linguist | 4/5 | 25 | Bonus die for Language rolls | **AT** | “Linguist: +1 bonus die (talent, added automatically)” on both language skills. | D:247-251, R:342 |
| Arcane Insight | 4/6 | 25,82–83 | Halve spell-learning time | **ME** | List “Learns spells in half the time…” Also appears on POW, absent on learning INT. | D:263, L:1069 |
| Arcane Insight | 4/6 | 25,83 | Bonus die for spell casting | **MU** | “Arcane Insight may apply here: …bonus die on spell casting rolls.” | D:263, R:344 |
| Photographic Memory | 4/7 | 25 | Exceptional detail recall | **ME** | List “Remembers many details…” | D:278 |
| Photographic Memory | 4/7 | 25 | Know bonus die | **AT** | “Photographic Memory: +1 bonus die (talent, added automatically)” | D:278, T:52 |
| Photographic Memory | 4/7 | 25 | Restrict that benefit to Know | **W** | Same automatic die on raw EDU and education. | T:52,104-116, R:342 |
| Lore | 4/8 | 25 | Choose a Lore specialization | **C** | Creation “Knows a Lore specialization (e.g. Dream Lore)…” Specific field not captured. | D:293, V:346-352 |
| Lore | 4/8 | 25 | Invest occupation or interest points | **C** | Creation “…occupation or interest points should be spent on it.” Verified 20 points yielded 21. | O:166-178,191-212 |
| Psychic Power | 4/9 | 25,86 | Choose one psychic skill | **C** | Review “each Psychic Power talent gives one psychic skill (1 here).” Advisory enforcement. | R:286-295, O:576-587 |
| Psychic Power | 4/9 | 25,34 | Assign skill points | **C** | Review “0 of 1 has points.” Verified allocation to one and two skills. | O:578-586 |
| Psychic Power | 4/9 | 84–85 | Use the chosen power and account for MP | **ME** | Ref “Each use costs magic points…” MP stayed 9 on successful psychic checks. | L:1067, T:146-159 |
| Sharp Witted | 4/10 | 25 | Rapidly assemble relevant facts | **MU** | “Sharp Witted may apply here: Collates facts quickly…” | D:327, U:153 |
| Sharp Witted | 4/10 | 25 | INT bonus die excluding Idea | **MU** | “…bonus die on INT rolls, except Idea rolls.” No automatic die. Same prompt on Idea. | D:327, T:50, R:344 |

**Mental total:** 22 parts. Five AT, one MS, three MU, eight ME, one W and four C.

## Table 5 — Combat talents

Printed p. 25.

| Talent | Table/roll | Page | Effect part | Class | Observed player feedback | Source |
|---|---|---:|---|---|---|---|
| Alert | 5/1 | 25 | Prevent combat surprise | **ME** | List “Is never surprised in combat.” | D:342 |
| Heavy Hitter | 5/2 | 25 | Pay 10 Luck | **AT** | “used Heavy Hitter: Luck 50 − 10 = 40.” | S:636-643, U:251 |
| Heavy Hitter | 5/2 | 25 | Add the appropriate weapon damage die | **MU** | Prompt “add one more damage die (of the weapon's type)…” Subsequent `/roll 1d6` rolled once. | D:355, B:95-103 |
| Fast Load | 5/3 | 25 | Choose and observe one firearm specialization | **MU** | “For one chosen Firearms specialization…” No stored selection. | D:368, V:374-384 |
| Fast Load | 5/3 | 25 | Waive the combined loading/firing penalty | **MU** | “Fast Load may apply here: …no penalty die…” Entered penalty remained. | D:368, R:344 |
| Nimble | 5/4 | 25 | Retain the next action after diving for cover | **MU** | “Nimble may apply here: Does not lose the next action…” | D:389, U:153 |
| Beady Eye | 5/5 | 25 | Waive the penalty for a small target | **MU** | “No penalty die for aiming at a small target (Build -2)…” | D:404, R:344 |
| Beady Eye | 5/5 | 25 | Waive the penalty for shooting into melee | **MU** | “…or for firing into a melee.” | D:404, R:344 |
| Outmaneuver | 5/6 | 25 | Treat initiating hero's Build as one higher | **MU** | “Outmaneuver may apply here: Counts as one Build higher…” | D:425, R:344 |
| Rapid Attack | 5/7 | 25 | Pay 10 Luck | **AT** | “used Rapid Attack: Luck 50 − 10 = 40.” | S:636-643, U:251 |
| Rapid Attack | 5/7 | 25 | Grant one extra melee attack that round | **MU** | Prompt “one extra melee attack in a combat round.” | D:447, U:211 |
| Fleet Footed | 5/8 | 25 | Pay 10 Luck | **AT** | “used Fleet Footed: Luck 50 − 10 = 40.” | S:636-643, U:251 |
| Fleet Footed | 5/8 | 25 | Ignore melee outnumbering for the encounter | **MU** | Prompt “for a whole fight, foes gain no outnumbering benefit…” | D:460, U:211 |
| Quick Draw | 5/9 | 25 | Receive firearm initiative adjustment without readying it | **ME** | List “Gets the +50 DEX…without having it readied.” | D:473 |
| Rapid Fire | 5/10 | 25 | Waive the multiple-handgun-shot penalty | **MU** | “Rapid Fire may apply here: No penalty die for firing multiple handgun shots.” | D:486, R:344 |

**Combat total:** 15 parts. Three AT, ten MU and two ME.

The three automated parts are payments. No combat benefit in Table 5 is itself mechanically executed by the bot.

## Table 6 — Miscellaneous talents

Printed p. 26. Related rules appear on pp. 62, 69 and 86–87.

| Talent | Table/roll | Page | Effect part | Class | Observed player feedback | Source |
|---|---|---:|---|---|---|---|
| Scary | 6/1 | 26 | Keeper may lower Intimidate difficulty | **MU** | “Scary may apply here: Intimidate rolls are one difficulty level easier…” Hard remained Hard. | D:501, B:139-142 |
| Scary | 6/1 | 26 | Keeper may instead grant a bonus die | **MU** | “…or get a bonus die (Keeper's choice).” | D:501, R:344 |
| Gadget | 6/2 | 26 | Start with a gadget | **C** | Creation “Starts play with one weird science gadget.” No separate item created. | D:516, V:346-352 |
| Gadget | 6/2 | 86 | Qualify to construct gadgets | **M** | No corresponding text on the talent or reference screens. | D:516, U:23-24 |
| Lucky | 6/3 | 26,62 | Add 1D10 to Luck recovery | **AT** | “Lucky talent: +1D10 (6).” Verified Luck 4 → 30. Campaign shows “+ 1D10 Lucky”. | R:53-65, S:805, U:272-273,291-295 |
| Mythos Knowledge | 6/4 | 26 | Begin with Mythos 10 | **C** | “Starts play with Cthulhu Mythos 10.” Verified saved skill 10. | D:544, O:202-219 |
| Mythos Knowledge | 6/4 | 26,69 | Apply the starting-value grant when awarded later | **AT** | “Cthulhu Mythos: 0 → 10” | S:367-377,430-442, U:385-386 |
| Mythos Knowledge | 6/4 | 69 | Enforce the resulting lower SAN maximum | **AS** | Only the Mythos increase was reported. Stored SAN 95 → 89. | S:213-220 |
| Weird Science | 6/5 | 26,86–87 | Permission to construct unusual devices | **ME** | List “Can build and repair weird science devices.” | D:562 |
| Weird Science | 6/5 | 26 | Permission to repair unusual devices | **ME** | Same list text. No repair-check reminder. | D:562 |
| Shadow | 6/6 | 26 | Keeper may lower Stealth difficulty | **MU** | “Shadow may apply here: Stealth one level easier…” | D:575, B:139-142 |
| Shadow | 6/6 | 26 | Keeper may grant a Stealth bonus die | **MU** | “…or a bonus die (Keeper's choice)…” | D:575, R:344 |
| Shadow | 6/6 | 26 | Two surprise attacks before discovery while unseen | **ME** | Stealth reminder “…two surprise attacks before being located.” No subsequent attack reminder. | D:575, R:344 |
| Handy | 6/7 | 26 | Keeper may lower difficulty on the three listed technical skills | **MU** | “…one difficulty level easier…” Verified all three targets. | D:590, R:344 |
| Handy | 6/7 | 26 | Keeper may instead grant a bonus die | **MU** | “…or a bonus die (Keeper's choice).” | D:590, R:344 |
| Animal Companion | 6/8 | 26 | Start with a loyal animal | **C** | Creation “Starts with a loyal animal companion…” No separate companion record. | D:607, V:346-352 |
| Animal Companion | 6/8 | 26 | Animal Handling bonus die | **AT** | “Animal Companion: +1 bonus die (talent, added automatically)” | D:607, R:342 |
| Master of Disguise | 6/9 | 26 | Pay 10 Luck | **AT** | “used Master of Disguise: Luck 50 − 10 = 40.” | S:636-643, U:251 |
| Master of Disguise | 6/9 | 26 | Gain a Disguise bonus die | **MU** | “Spend 10 Luck for a bonus die on Disguise or Acting…” No die after payment. | D:622, R:344 |
| Master of Disguise | 6/9 | 26 | Gain an Acting bonus die | **MU** | Same reminder on Acting. No die after payment. | D:622, R:344 |
| Master of Disguise | 6/9 | 26 | Voice projection | **MU** | “…can throw voice.” | D:622, U:153 |
| Master of Disguise | 6/9 | 26 | Increase disguise detection difficulty | **ME** | “Spotting the disguise is a Hard roll.” No indication on the observer's check. | D:622 |
| Master of Disguise | 6/9 | 26 | Extended voice-projection range | **M** | Summary ends at “can throw voice.” | D:622 |
| Master of Disguise | 6/9 | 26 | Identify affected detection skills as Spot Hidden and Psychology | **M** | Summary only says “Spotting the disguise…” | D:622 |
| Master of Disguise | 6/9 | 62 | Exclude a success purchased with Luck from improvement eligibility | **W** | “Improvement check: earned” after a paid bonus die produced the success. | X:83-99, S:768-776 |
| Resourceful | 6/10 | 26 | Pay 10 Luck | **AT** | “used Resourceful: Luck 50 − 10 = 40.” | S:636-643, U:251 |
| Resourceful | 6/10 | 26 | Replace the required Luck roll | **MU** | Prompt “Spend 10 Luck (no Luck roll)…” | D:638, U:211 |
| Resourceful | 6/10 | 26 | Find a useful item in the current location | **MU** | Prompt “…find a useful item, such as a flashlight or rope…” | D:638, U:211 |

**Miscellaneous total:** 28 parts. Five AT, one AS, eleven MU, four ME, three M, one W and three C.

---

## Table 12 — Insane talents, rolls 1–10

Printed p. 77.

For every ME row below, the quoted text was reachable through the talent list or the insane-talent table. The indicated check or damage action did not display it.

| Talent | Table/roll | Page | Effect part | Class | Observed player feedback | Source |
|---|---|---:|---|---|---|---|
| Insane strength | 12/1 | 77 | STR bonus die | **ME** | List “Bonus die on a STR roll…” | I:189, R:335-341 |
| Insane strength | 12/1 | 77 | Failure causes injury based on damage bonus or object breakage | **ME** | List “1D3 plus damage bonus in damage, or the object breaks.” | I:189 |
| Insane dexterity | 12/2 | 77 | DEX bonus die | **ME** | List “Bonus die on a DEX roll…” | I:197, R:335-341 |
| Insane dexterity | 12/2 | 77 | Failure causes 1D4 injury or breakage | **ME** | List “1D4 damage, or breaks what they were working on.” | I:197 |
| Insane power | 12/3 | 77 | POW bonus die | **ME** | List “Bonus die on a POW roll…” | I:205, R:335-341 |
| Insane power | 12/3 | 77 | Failure causes collapse or excessive power | **ME** | List “passes out, or the effect is dangerously stronger…” | I:205 |
| Insane constitution | 12/4 | 77 | Optional CON check to halve incoming damage | **ME** | List “may make a CON roll to halve it…” Absent from `/pulp wound`. | I:213, P:211 |
| Insane constitution | 12/4 | 77 | Failure takes full damage and incapacitates for 1D3 rounds | **ME** | List “takes full damage and is incapacitated for 1D3 rounds.” | I:213 |
| Insane appearance | 12/5 | 77 | Scene-limited bonus die on APP and suitable social checks | **ME** | List “For a scene, a bonus die on APP rolls or rolls appearance affects…” | I:221 |
| Insane appearance | 12/5 | 77 | Failed use brings social consequences | **ME** | List “a failure brings social disgrace.” | I:221 |
| Insane recall | 12/6 | 77 | Recall bonus die on EDU, Know or relevant skills | **ME** | List “Bonus die on an EDU, Know or skill roll to remember something…” | I:229 |
| Insane recall | 12/6 | 77 | Failure costs one SAN | **ME** | List “a failure costs 1 SAN…” Verified SAN unchanged. | I:229 |
| Insane recall | 12/6 | 77 | Failure triggers a bout | **ME** | List “…and a bout of madness.” | I:229 |
| Insane recall | 12/6 | 77 | Newly impose temporary insanity when previously sane | **M** | No corresponding text. | I:229 |
| Insane speed | 12/7 | 77 | Bonus die on the chase-entry CON roll | **ME** | List “Bonus die on the CON roll for chase speed…” | I:237 |
| Insane speed | 12/7 | 77 | Successful roll increases speed by one | **ME** | List “success +1 speed…” | I:237 |
| Insane speed | 12/7 | 77 | Extreme success increases speed by two | **ME** | List “Extreme +2…” | I:237 |
| Insane speed | 12/7 | 77 | Failure loses at least 1D3 movement rounds | **ME** | List “a failure loses at least 1D3 rounds of movement.” | I:237 |
| Insane driver | 12/8 | 77 | Bonus die throughout one chase | **ME** | List “Throughout one chase…the hero gets a bonus die…” | I:245 |
| Insane driver | 12/8 | 77 | Failed Drive check loses control | **ME** | List “the vehicle goes out of control…” | I:245 |
| Insane language | 12/9 | 77 | Temporary 75% capability in the specified languages | **ME** | List “Briefly speaks all modern languages…at 75%.” Foreign Language still targeted 1. | I:253, T:146-159 |
| Insane language | 12/9 | 77 | Capability extends to reading a tome | **M** | Available text describes speaking only. | I:253 |
| Insane language | 12/9 | 77 | Failed roll replaces native-language access for 1D6 days | **ME** | List “a failed roll swaps the native tongue for it for 1D6 days.” | I:253 |
| Insane accuracy | 12/10 | 77 | Firearms bonus die until a miss or empty weapon | **ME** | List “Bonus die on all Firearms rolls until a shot misses or the gun is empty…” | I:261 |
| Insane accuracy | 12/10 | 77 | Miss strikes an unintended target with Extreme damage | **ME** | List “missed shot hits something unwanted as an Extreme success.” | I:261 |

## Table 12 — Insane talents, rolls 11–20

Printed pp. 78–79.

| Talent | Table/roll | Page | Effect part | Class | Observed player feedback | Source |
|---|---|---:|---|---|---|---|
| Insanely intimidating | 12/11 | 78 | Intimidate bonus die | **ME** | List “Bonus die on Intimidate rolls…” | I:269 |
| Insanely intimidating | 12/11 | 78 | Failed use causes uncontrolled rage or humiliation | **ME** | List “a violent rage, or the hero is belittled and shamed.” | I:269 |
| Insanely hard to hit | 12/12 | 78 | Dodge bonus die during the fight until failure | **ME** | List “Bonus die on all Dodge rolls this combat until one fails…” | I:277 |
| Insanely hard to hit | 12/12 | 78 | Failed Dodge converts incoming damage to Extreme | **ME** | List “that attack then deals damage as an Extreme success.” | I:277 |
| Insane sense of direction | 12/13 | 78 | Keeper provides direction toward a chosen destination | **ME** | List “The Keeper gives the way to a chosen destination…” | I:285 |
| Insane sense of direction | 12/13 | 78 | Luck check with danger on failure | **ME** | List “a failed Luck roll leads straight into a trap or danger.” | I:285 |
| Insane understanding | 12/14 | 78 | Obtain an honest answer to one specific plot question | **ME** | List “the player asks the Keeper one specific plot question and gets an honest answer…” | I:293 |
| Insane understanding | 12/14 | 78 | Consume the talent after use | **ME** | List “the talent is then lost.” Removal requires `/pulp talent_remove`. | I:293, P:321-335 |
| Insane vision | 12/15 | 78 | Spot Hidden bonus die | **ME** | List “Bonus die on a Spot Hidden roll…” | I:301 |
| Insane vision | 12/15 | 78 | Treat complete darkness as reduced lighting | **ME** | List “seeing even total darkness as twilight…” | I:301 |
| Insane vision | 12/15 | 78 | Failure brings temporary blindness or delusions | **ME** | List “1D10 rounds of blindness or an hour of delusions.” | I:301 |
| Insane hearing | 12/16 | 78 | Listen bonus die | **ME** | List “Bonus die on a Listen roll…” | I:309 |
| Insane hearing | 12/16 | 78 | Detect extremely faint sounds despite interference | **ME** | List “hearing the faintest sound…” | I:309 |
| Insane hearing | 12/16 | 78 | Failure brings temporary deafness or auditory delusions | **ME** | List “1D10 minutes of deafness or an hour of auditory delusions.” | I:309 |
| Insane stealth | 12/17 | 78 | Stealth bonus die | **ME** | List “Bonus die on a Stealth roll…” | I:317 |
| Insane stealth | 12/17 | 78 | Attempt otherwise implausible concealment | **ME** | List “even hiding in plain sight…” | I:317 |
| Insane stealth | 12/17 | 78 | Failure creates noise or breakage | **ME** | List “a failure breaks something or causes a commotion.” | I:317 |
| Insane brutality | 12/18 | 78 | Roll melee damage twice and retain the higher result | **ME** | List “Roll melee damage twice and keep the higher…” | I:325, B:95-103 |
| Insane brutality | 12/18 | 78 | Compulsory continued violence until a killing blow | **ME** | List “cannot stop until a killing blow…” | I:325 |
| Insane brutality | 12/18 | 78 | Unconsciousness or a successful Hard intervention can stop it | **ME** | List “unless knocked out or talked down with a Hard social roll.” | I:325 |
| Insane brutality | 12/18 | 78 | Restrict intervention to Fast Talk, Charm or Intimidate | **M** | Only “a Hard social roll” is specified. | I:325 |
| Insane brutality | 12/18 | 78 | One intervening person per combat round | **M** | No corresponding text or tracking. | I:325 |
| Insane skill augmentation | 12/19–20 | 76,78 | Choose one skill and agree its expanded scope with the Keeper | **ME** | List “One skill (player's choice, Keeper agreeing) becomes augmented…” | I:333 |
| Insane skill augmentation | 12/19–20 | 78–79 | Compare one roll to both skill-fifth and Mythos thresholds | **ME** | Ref “one roll is compared with a fifth of the skill and with Cthulhu Mythos…” | L:1077 |
| Insane skill augmentation | 12/19–20 | 78–79 | Qualify for a partial, limited outcome on one threshold | **M** | Neither summary nor reference explains the partial result. | I:333, L:1077 |
| Insane skill augmentation | 12/19–20 | 79 | Obtain the complete result when both thresholds are met | **M** | Neither summary nor reference explains the complete-result condition. | I:333, L:1077 |
| Insane skill augmentation | 12/19–20 | 79–80 | Pay one SAN per use while sane, with the insanity exception | **ME** | Ref “a sane user loses 1 SAN each use.” SAN remained unchanged. | L:1077 |
| Insane skill augmentation | 12/19–20 | 79 | Additional minimum 1D6 SAN consequence on failed pushed use | **M** | No corresponding text. | I:333, L:1077 |

**Insane total:** 53 parts. Forty-six ME and seven M. No insane-talent play effect was automatically applied or contextually presented.

### Additional talent-box option outside the numbered tables

The book also describes **Psychic Attack** on printed p. 86 as a special Keeper-approved option occupying the hero's talent selection.

I excluded this from the 134-part census because it is outside Tables 3–6 and 12.

| Part | Class | Evidence |
|---|---|---|
| Select Psychic Attack during creation | MISSING | The creation view returned “Unknown talent psychic_attack.” |
| Prevent selection of other creation talents with that option | MISSING | There is no corresponding selectable talent or exclusivity rule. |
| Resolve opposed POW and MP consequences | MANUAL-ELSEWHERE | `/pulp reference psychic` describes the basic contest and MP cost. |
| Observe the special targeting, retry and failure restrictions | MISSING | The short psychic reference does not cover them. |

Sources: `cocbot/pulp/rules.py:286-295`, `cocbot/pulp/service.py:300-310`, `cocbot/i18n.py:1067`.

---

# 5. What the existing automatic/manual marking actually does

## Automatic checking

The best existing implementation is the automatic bonus-die line.

```text
🎯 Keen Vision: +1 bonus die (talent, added automatically)
```

Source: `cocbot/i18n.py:857-858`.

I verified the following automatic dice.

| Talent | Target |
|---|---|
| Keen Vision | Spot Hidden |
| Endurance | CON |
| Keen Hearing | Listen |
| Smooth Talker | Charm |
| Strong Willed | POW |
| Linguist | Own Language, Foreign Language |
| Photographic Memory | Know, including normalized EDU inputs |
| Animal Companion | Animal Handling |

With deterministic test dice, the automatic checks produced a stored modifier of `+1` and a result of `23`. With `talents:false`, the stored modifier was `0` and the result was `73`.

The automatic marking therefore corresponds to a real mechanical change.

## Manual checking

The current equivalent is:

```text
💡 Power Lifter may apply here: Bonus die on STR rolls made
to lift objects or people.
```

Source: `cocbot/i18n.py:861-862`.

“May apply here” communicates that the circumstances matter. It does not explicitly establish whether the player must supply the modifier, whether it was already included, or what to do now that the roll is complete.

There is no general `MANUAL` indicator.

## Mixed effects

The clearest positive examples are healing and SAN expenditure.

```text
3 a day (Quick Healer) = 3 hit points.
HP 17 + 3 = 20 (maximum 24).
In a campaign the Keeper applies hit points: ask them to add 3 HP.
```

```text
Resilient: 3 more points removed for 3 Luck.
The bot does not change SAN: subtract the loss on your sheet.
```

Those outputs identify the work remaining for the player. This is the pattern the other mixed talents need.

By contrast:

```text
✨ Ada used Master of Disguise: Luck 50 − 10 = 40.
```

This gives no indication that the bonus die still needs to be supplied or that the experience consequence must be handled.

## Opt-in discoverability

| Feature | How it is activated | Would the player know? |
|---|---|---|
| Automatic talent dice | Default `/check` behavior | Reasonably clear. The option says “add talent bonus dice automatically (default on)”. |
| Automatic dice suppression | `talents:false` | Discoverable, although it also suppresses reminders. |
| Situational bonus die | Manually enter `bonus_penalty` | Weak. The talent reminder appears after the check. |
| Situational difficulty reduction | Manually choose the adjusted difficulty | Weak. No pre-roll guidance. |
| Fixed talent payment | `/pulp talent_luck` and Confirm | Good from `/pulp talents`, which links the command. |
| Resilient | `/pulp sanity`, supply `resilient`, optionally `halve:false` | Reasonably discoverable through the command options. The generic talent-payment command refuses it. |
| Quick Healer | `/pulp heal` with natural healing | Clear once the command is used. |
| Lucky | `/pulp recover` or `/keeper luck_recovery` | Clear once the command is used. |
| Insane talent activation | No activation mechanism | Poor. Requires independent knowledge and manual management. |
| Insane talent acquisition | `/pulp table` followed by `/pulp talent_add` | Clear. The table provides the exact addition instruction. |

---

# 6. Recommended acceptance criteria

I would retain the current automated mechanics and establish a consistent presentation contract before adding more automation.

### A. Label each effect independently

For example, a completed Tough Guy payment could read:

> **Tough Guy**  
> 🟢 **AUTOMATIC** — 10 Luck spent. 50 → 40.  
> 🟡 **MANUAL** — Reduce this round's qualifying damage by up to 5 HP. Enter the adjusted damage when calculating the wound.

A successful Master of Disguise payment could read:

> **Master of Disguise**  
> 🟢 **AUTOMATIC** — 10 Luck spent.  
> 🟡 **MANUAL** — Add one bonus die to your next qualifying Disguise or Acting roll.  
> 🟡 **MANUAL** — Do not claim an improvement check for the Luck-assisted roll.

### B. Present roll-changing decisions before the roll

The bot needs an opportunity to identify relevant conditional talents before committing the dice.

For Power Lifter, that might be a small confirmation asking whether the STR roll concerns lifting. Similar branching could select the Keeper-approved option for Scary, Handy and Shadow.

A lighter implementation could give a pre-roll reminder with explicit instructions and a button to continue.

### C. Separate insane talent ownership from active use

The effects can carry serious drawbacks. Automatically adding every insane bonus whenever the related skill is rolled would create a new rules problem.

The appropriate distinction is between:

- Holding the talent.
- Choosing to invoke it.
- Applying its benefit.
- Resolving its consequence.
- Ending or consuming the effect.

At minimum, the bot should offer the relevant manual text when the player makes an affected check and highlight the consequence after a failed invocation.

### D. Make the talent list an accurate capability reference

`/pulp talents` should identify each part as automatic, manual or creation-only, including the command needed to activate it.

This would help players discover features without reading the development documentation.

### E. Test the classification exhaustively

The implementation should carry a deterministic, independently authored list of talent parts and expected behaviors. The verification should cover:

- Every Table 3–6 and Table 12 entry.
- Default, explicitly enabled and disabled talent checks.
- Automatic modifier arithmetic and the stored roll.
- Manual indication and the absence of unintended automation.
- Fixed-cost payment separately from benefit application.
- Personal and campaign resource changes.
- Successful and failed insane talent use.
- Limits, expiration and consumption where implemented.
- Both English and Chinese output.

The current test suite has useful coverage of the existing mechanics. Its current expectations also explicitly accept ignored insane talent keys and situational reminders, so passing those tests alone would not establish the owner's new acceptance condition.

# 7. Coverage limits and denials

### Covered

- All requested standard and insane talent entries.
- The specified frozen code and the supplied book extraction.
- Real command callback execution, Discord response construction, confirmation views and SQLite persistence.
- Actual creation-screen summaries, individual sheet displays and the talent list.
- All ten reference topics.
- Representative campaign and ordinary-rules controls.
- Relevant general Pulp rules affecting talent use.

### Not covered

- A live Discord client, Discord server interaction routing or actual message rendering on desktop/mobile.
- The live bot, deployed database, tokens or the repository being edited by the other agent.
- Independent validation against the separate standard Call of Cthulhu rulebook.
- A complete simulation of encounters, chases, spell learning, roleplayed conversations or inventory management. The frozen bot has no corresponding full scene or encounter engine. I exercised the nearest available commands and inspected their supporting code.
- Every possible combination of simultaneously held talents. I tested individual talents and several combined cases.
- The entire existing regression suite. This was a targeted read-only behavioral audit.

### Denials and execution issues

**No permission or access denials occurred.**

During harness preparation, one source lookup used an incorrect module path, one search expression required correction for PowerShell encoding, and an initial negative-test harness expected an embed where the bot returned an error message. I corrected each and reran the affected work.

No files were changed in the frozen export or projects directory. No Discord connection was made. No secret file was read. The report is delivered here in accordance with the read-only instruction.

---

**Bottom line:** The existing implementation provides a useful foundation. The eight automatic talent dice genuinely work, the eight fixed Luck prices are correct, and the talent library is broadly accessible. The largest remaining task is establishing a trustworthy distinction between what the bot has already done and what the player or Keeper still needs to do, especially for conditional combat benefits and every insane talent.
