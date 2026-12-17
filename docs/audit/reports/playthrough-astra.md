> Play-through of character creation at fdf81a5 by GPT (through the Codex CLI), from the brief
> `briefs/playthrough-creation.md`. Outcome, by the dispatcher: Major 1 (Mathematics) fixed in migration 102;
> Minor 2 (Psychic Power with no power funded) now a Review reminder; Minor 3 (the Pulp finish message)
> fixed. Major 2 (specializations), Minor 1 (Lore for standard 7e), the notes and the screen
> observations are recorded in `docs/PULP.md` section 7 or left with the owner as decisions.

# Character creation play-through — `fdf81a5`

**Seven characters completed successfully. No blockers found.** I would run character creation for the campaign with a Keeper checking the finished sheets, particularly skill specializations and psychic powers.

I found two major rules issues, several smaller discrepancies, and some misleading screen text. The fundamental calculations held up well.

| Result | Count |
|---|---:|
| Completed Pulp heroes | 5 |
| Completed standard investigators | 2 |
| Simulated creation interactions | 306 |
| Finished sheets reopened and compared | 7/7 |
| Pulp skill bases inspected | 91 |
| Standard skill bases inspected | 85 |
| Blockers | 0 |
| Major findings | 2 |
| Minor findings | 3 |
| Rules notes | 2 |

## 1. Method and authority

Verified checkout `fdf81a5a4de84e7e22c0531296048ad3e1a63203`.

I used the repository's virtual environment, the real `CharacterCog` creation and viewing callbacks, Discord views, buttons, selects, modals, `fake_interaction`, and `set_input`. Each play-through started with a new investigator in an independently bootstrapped, in-memory SQLite database.

I queued the characteristic and talent dice with `SeqRandom`. Every queued roll was consumed. I disabled dotenv loading before importing the bot's configuration.

After finishing each character, I reopened the sheet through `/character view` and compared the returned embed with the Finish embed. All seven matched.

The expectations below come from the supplied books, independently of the bot's calculations.

- **P** = *Pulp Cthulhu*, printed page numbers.
- **K** = *Keeper Rulebook*, printed page numbers.
- **House** = `docs/PULP.md`, “Rearranging rolled characteristics.”

All characters used Boston as residence and Chicago as birthplace.

---

# 2. Findings

## Major 1 — Mathematics starts nine points too low

**Both rulesets are affected.**

The Keeper Rulebook gives Mathematics a specific base of 10%, distinct from the usual Science base of 1%. The bot uses 1%.

| Character | Points invested | Expected | Finished sheet |
|---|---:|---:|---:|
| Dee, Pulp | 40 | 50 | **41** |
| Ed, standard | 50 | 60 | **51** |

**Reproduction**

1. Create a standard Athlete and choose Mathematics as the unrestricted occupation skill, or a Pulp Archaeologist and choose Mathematics as the Science option.
2. Inspect the Skill points screen.
3. Allocate occupation or interest points to Mathematics.
4. Review, finish and reopen the sheet.

The incorrect base persists throughout creation and on the finished sheet.

**Authority:** K pp. 56, 75. P pp. 34, 36 cover the relationship between Pulp skills and standard skill descriptions.

**Source:** `data/sql/003_seed_skill_bases.sql:58` explicitly assigns Mathematics a base of 1. Allocation then uses that base in `cocbot/occupations/service.py:208–217`.

**Campaign consequence:** A player who budgets for a particular Mathematics percentage spends nine unnecessary points or starts nine points below their intended value.

## Major 2 — Several skills lose their required specialization

The bot records some specialized skills as a single generic percentage.

Gia's finished sheet demonstrated the problem particularly clearly.

| Entry | Book requirement | Finished sheet |
|---|---|---|
| Pilot | Specific vehicle or aircraft specialization | Pilot 85 |
| Other Language | Identified language | Language(Foreign) 70 |
| Survival | Specified environment | Survival 60 |
| Lore | Specified field of knowledge | Lore 41 |
| Fast Load | Chosen Firearms specialization | Talent present, selection absent |

**Reproduction**

1. Create an Adventurer and select Fast Load, Lore and Linguist.
2. Choose Aviator, which specifies aircraft piloting.
3. Select Other Language as the additional skill.
4. Allocate occupation and archetype points to Pilot and Other Language.
5. Allocate archetype points to Survival and interest points to Lore.
6. Finish and reopen the sheet.

The arithmetic is correct, but the player receives no creation form for recording the required distinctions. Aviator's Review screen does warn about its generic Pilot mapping. The other distinctions are similarly absent from the finished sheet.

**Authority:** K pp. 54, 56, 66, 68–69, 71, 77. P pp. 16, 25, 27, 34, 36.

**Source:**

- `data/sql/002_seed_skill_defs.sql:53,66,86`
- `data/sql/100_pulp.sql:71`
- `data/pulp/occupations.json:851`
- `data/pulp/talents.json:288,363`
- `cocbot/occupations/service.py:216–218` writes an empty specialization.
- `cocbot/ui/sheet_text.py:144–147` displays the generic skill names.

The database already has a specialization column in `data/sql/006_investigator_collection.sql:62–71`.

**Campaign consequence:** The bot cannot distinguish, for example, French from German or desert survival from Arctic survival on these sheets. This matters repeatedly during play.

## Minor 1 — Standard investigators cannot select Lore

**Reproduction**

1. Create a standard investigator.
2. Open Skill points → Other skill → Search.
3. Search for `Lore`.

Finn received `No available skill matches Lore`. Lore was also absent from Show all skills.

K pp. 56, 68–69 include Lore as an uncommon specialized skill with a 1% base. Its availability can depend on Keeper permission, but it is a standard skill.

The bot classifies Lore as exclusively Pulp. This is also a discrepancy in the bot's own rules documentation.

**Source:** `data/sql/100_pulp.sql:71`, `cocbot/occupations/service.py:102–114`, `docs/PULP.md:53–58`.

## Minor 2 — Psychic Power can be completed without investing in a psychic skill

**Reproduction**

1. Create a Mystic.
2. Choose Psychic Power and Mythos Knowledge.
3. Choose Archaeologist, complete its choices, and assign valid Credit Rating.
4. Leave every psychic skill at zero.
5. Review and confirm Finish.

The bot allowed completion. Review displayed no warning about the unused Psychic Power talent. The finished sheet contained the talent and no trained psychic skill.

P pp. 25, 34 direct the player to invest points in the selected power. The creation checklist documents warnings for powers taken without their talent, but does not identify the reverse omission.

**Source:** `cocbot/occupations/service.py:573–585`. The checks start with skills that already have points. They detect missing talent prerequisites and excessive psychic skills, but do not flag a talent with no funded power.

A warning at Review would be sufficient to catch this mistake.

## Minor 3 — Pulp Finish message incorrectly advises age adjustments

All five completed Pulp heroes received the standard completion message, including:

> Age adjustments are not automated yet; confirm them with your Keeper.

P p. 23 explicitly removes age adjustments for heroes. The bot's actual Pulp calculations correctly ignored age, including for the 65- and 90-year-old characters.

**Reproduction:** Finish any Pulp hero through Review.

**Source:** `apps/discord_bot/creation_views.py:60–61,1322`, `cocbot/i18n.py:317–318`.

Interestingly, `cocbot/occupations/service.py:537` already removes the standard age warning from Pulp Review. The final confirmation still uses the shared text.

## Note 1 — Standard 99 cap is a bot restriction

Ed's Brawl reached exactly 99. Attempting 100 was refused.

K p. 48 presents starting skill limits as an optional Keeper decision. I found no universal starting-skill ceiling of 99 in the supplied chapters.

The bot's behavior matches its README and the requested cap test. The screen presents the ceiling as an absolute creation rule, however.

**Source:** `cocbot/occupations/rules.py:21,411–412,433–435`, `cocbot/i18n.py:83`.

## Note 2 — Pulp has a technical ceiling of 200

With 285 occupation points still available, Gia attempted to invest 200 points in Pilot, which has a base of 1.

The bot refused the resulting 201 and explicitly identified its technical limit.

P pp. 34, 60 permit higher skill values subject to Keeper discretion. The screen is candid about the restriction. I did not find it listed among the known creation limits in `docs/PULP.md`.

**Source:** `cocbot/characters/service.py:37`, `cocbot/occupations/service.py:428`, `cocbot/occupations/rules.py:411–412`, `cocbot/i18n.py:591`.

This is unlikely to affect an ordinary campaign.

---

# 3. Character-by-character play-through

## Shared reading key

Characteristic dice are listed in the following order throughout:

**STR, CON, SIZ, DEX, APP, INT, POW, EDU, Luck.**

Each digit in a dice group is one D6 result. For example, `655` means 6 + 5 + 5. A two-die group receives the appropriate +6, and a core group receives +13, before multiplication by five.

| Rule | Expected | Authority |
|---|---|---|
| Ordinary STR, CON, DEX, APP, POW | 3D6 × 5, range 15–90 | P23, K30–31 |
| Ordinary SIZ, INT, EDU | (2D6+6) × 5, range 40–90 | P23, K31 |
| Pulp core | (1D6+13) × 5, range 70–95 | P15, P23 |
| Pulp Luck | (2D6+6) × 5, range 40–90 | P23 |
| Standard Luck | 3D6 × 5, range 15–90 | K32 |
| Half and fifth | Round down | P23, K32 |
| Personal interest | INT × 2 | P34, K35–36 |
| Archetype | 100 restricted bonus points | P15–22, P34 |

I checked all **56 full characteristics, 56 halves and 56 fifths** on the seven finished sheets. All 168 values matched expectations.

The bot displays trained skill percentages without their half and fifth values on these finished embeds.

---

## Character A — Ace

**Pulp · Cold Blooded · INT core · Archaeologist · Age 90**

### Path

- Selected Cold Blooded, which supplied a single INT core.
- Rolled `655 / 443 / 23 / 333 / 444 / 4 / 555 / 35 / 16`.
- Initially chose Strong Willed and Resilient, deliberately omitting Hardened.
- Tested a refused rearrangement, then saved a permitted one.
- Chose Archaeologist and Astronomy.
- Left the occupation selection unsaved and Credit Rating empty to test Review.
- Corrected the choices and talents to Hardened and Strong Willed.
- Allocated all occupation and archetype points, leaving 120 interest points.
- Confirmed their loss and finished.

### Finished sheet

| STR | CON | SIZ | DEX | APP | INT | POW | EDU | Luck |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 55 | 55 | 80 | 45 | 60 | 85 | 75 | 70 | 65 |

| HP | MP | SAN | DB | Build | MOV | Dodge |
|---|---|---|---|---:|---:|---:|
| 27/27 | 15/15 | 75/99 | +1D4 | 1 | 7 | 22 |

**Trained skills:** Acting 40, Archaeology 66, Brawl 70, Credit Rating 40, Disguise 25, History 95, Mechanical Repair 80, Spot Hidden 90.

| Budget | Allocation | Used / available |
|---|---|---:|
| Occupation | CR 40, History 80, Archaeology 65, Spot Hidden 55, Mechanical Repair 40 | 280/280 |
| Interest | History 10, Spot Hidden 10, Mechanical Repair 30 | 50/170 |
| Archetype | Acting 35, Disguise 20, Brawl 45 | 100/100 |

### Checks

| Check | Page | Expected | Bot | Verdict |
|---|---|---|---|---|
| Original roll | P23 | 80,55,55,45,60,85,75,70,65 | Same | Pass |
| INT core | P16–17,23 | 85 | 85 | Pass |
| Required talent | P17 | Hardened plus another | Missing Hardened blocked Review | Pass |
| Invalid swap | House | DEX 45 cannot take SIZ 55 | Save disabled | Pass |
| Valid swap | House | STR 80 may exchange with SIZ 55 | Saved | Pass |
| Age 90 | P23 | Accepted, no modifiers | Accepted, unchanged | Pass |
| Occupation | P26 | Seven fixed skills plus Navigate/Science | Astronomy accepted | Pass |
| CR range | P26 | 10–40 | 0 blocked, 40 accepted | Pass |
| Budgets | P17,26,34 | 280 / 170 / 100 | Same | Pass |
| HP, MP, SAN | P23 | 27 / 15 / 75 | Same | Pass |
| DB, Build, MOV | P23 | +1D4 / 1 / 7 | Same | Pass |
| Dodge | P36 | 22 | 22 | Pass |
| Trained skill totals | P34–36 | Eight calculated values | All matched | Pass |
| Unspent interest | P34 | 120 forfeited | Confirmation required | Pass |
| Completion advice | P23 | No age adjustment | Standard age warning | Fail |

**Review behavior:** All three deliberate errors appeared together. After saving Astronomy, choosing Hardened and funding Credit Rating, all three cleared.

---

## Character B — Bea

**Pulp · Adventurer · DEX core · Athlete · Age 15 · Low-pulp HP · One talent**

This was the principal points-allocation stress test.

### Path

- Set low-pulp hit points and one creation talent.
- Selected Adventurer and chose DEX from DEX/APP.
- Rolled `666 / 432 / 11 / 1 / 222 / 24 / 114 / 66 / 11`.
- Rolled talent D4 **1**, D10 **1** → Keen Vision.
- Selected Athlete, Charm and Spot Hidden.
- Changed the suggested STR occupation formula to DEX.
- Used all three budgets in both set and add/remove modes.
- Finished with zero points remaining.

### Finished sheet

| STR | CON | SIZ | DEX | APP | INT | POW | EDU | Luck |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 90 | 45 | 40 | 70 | 30 | 60 | 30 | 90 | 40 |

| HP | MP | SAN | DB | Build | MOV | Dodge |
|---|---|---|---|---:|---:|---:|
| 8/8 | 6/6 | 30/99 | +1D4 | 1 | 9 | 35 |

**Trained skills:** Brawl 85, Climb 170, Credit Rating 20, Diving 51, Drive Auto 70, Jump 170, Ride 65.

| Budget | Allocation | Used / available |
|---|---|---:|
| Occupation | CR 20, Climb 150, Jump 150 | 320/320 |
| Interest | Brawl 60, Ride 60 | 120/120 |
| Archetype | Diving 50, Drive Auto 50 | 100/100 |

The deliberately extreme Climb and Jump values tested the Pulp exception to the standard cap. They would require Keeper agreement in an actual game.

### Checks

| Check | Page | Expected | Bot | Verdict |
|---|---|---|---|---|
| Characteristics and Luck | P23 | 90,45,40,70,30,60,30,90,40 | Same | Pass |
| Core choice | P16 | DEX or APP | Both offered | Pass |
| Core minimum | P23 | 70 | 70 | Pass |
| Pulp Luck minimum | P23 | 40 | 40 | Pass |
| One talent | P8,42 | Allowed | 1 | Pass |
| Random talent | P24 | Keen Vision | Keen Vision | Pass |
| Age 15 | P23 | No deductions | None | Pass |
| Athlete choices | P26 | Interpersonal and unrestricted | Charm, Spot Hidden | Pass |
| CR | P26 | 9–70 | 20 | Pass |
| STR formula | P26 | 180+180=360 | 360 | Pass |
| DEX formula | P26 | 180+140=320 | 320 | Pass |
| Interest and archetype | P16,34 | 120 / 100 | Same | Pass |
| Low-pulp HP | P42 | floor(85/10)=8 | 8 | Pass |
| MP and SAN | P23 | 6 / 30 | Same | Pass |
| DB, Build, MOV | P23 | +1D4 / 1 / 9 | Same | Pass |
| Skills above 100 | P34,60 | Permissible with Keeper agreement | 170 twice | Pass |
| Zero unspent | P34 | No forfeiture confirmation needed | Finished directly | Pass |
| Completion advice | P23 | No age adjustment | Standard age warning | Fail |

### All three point budgets, both form modes

Each pair below was edited in one form submission. Credit Rating already held 20 occupation points.

| Budget | Set-mode overspend | Accepted set | Accepted transfer | Add/remove overspend | Accepted reversal |
|---|---|---|---|---|---|
| Occupation, Climb/Jump | 150/151 refused | 150/150 | 145/155 | +6/−5 refused | +5/−5 |
| Interest, Brawl/Ride | 60/61 refused | 60/60 | 55/65 | +6/−5 refused | +5/−5 |
| Archetype, Drive Auto/Diving | 50/51 refused | 50/50 | 45/55 | +6/−5 refused | +5/−5 |

**All six one-point overspends were refused.** Each subsequent legal submission reported the original balances, confirming that the rejected changes had not partially saved.

The final totals were exactly 320, 120 and 100.

---

## Character C — Cy

**Pulp · Mystic · POW core · Archaeologist · Age 48 · Typed quick-fire characteristics**

### Path

- Selected Mystic.
- Returned to the editor and used both characteristic forms.
- Entered the quick-fire array, with 90 in POW.
- Entered Luck 75 manually, corresponding to a possible Pulp Luck roll of 4 and 5.
- Chose Psychic Power and Mythos Knowledge.
- Selected Archaeologist and Navigate.
- Funded Clairvoyance through both archetype and interest points.
- Confirmed forfeiture of 80 interest points.

This uses the quick-fire characteristic array with the ordinary skill-budget workflow, as anticipated by `docs/PULP.md` item 1.18.

### Finished sheet

| STR | CON | SIZ | DEX | APP | INT | POW | EDU | Luck |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 40 | 60 | 50 | 70 | 50 | 80 | 90 | 60 | 75 |

| HP | MP | SAN | DB | Build | MOV | Dodge |
|---|---|---|---|---:|---:|---:|
| 22/22 | 18/18 | 89/89 | 0 | 0 | 8 | 35 |

**Trained skills:** Clairvoyance 80, Credit Rating 10, Cthulhu Mythos 10, History 75, Library Use 90, Mechanical Repair 70, Navigate 70, Psychology 50, Stealth 50.

| Budget | Allocation | Used / available |
|---|---|---:|
| Occupation | CR 10, Library Use 60, History 50, Navigate 60, Mechanical Repair 60 | 240/240 |
| Interest | Library Use 10, History 20, Clairvoyance 50 | 80/160 |
| Archetype | Clairvoyance 30, Psychology 40, Stealth 30 | 100/100 |

### Checks

| Check | Page | Expected | Bot | Verdict |
|---|---|---|---|---|
| Quick-fire core | P41 | POW 90 | 90 | Pass |
| Other quick-fire values | P41 | 80,70,60,60,50,50,40 | Same multiset | Pass |
| Entry hints | P23,41 | Core and ordinary arrays distinguished | Correct | Pass |
| Mystic core | P20 | POW | POW | Pass |
| Psychic Power | P20,25,83–86 | Mystic can take a power with Keeper agreement | Offered | Pass |
| Mythos Knowledge | P26 | Mythos 10 | 10 | Pass |
| SAN ceiling | P23, K61 | min(90,99−10)=89 | 89/89 | Pass |
| Occupation and CR | P26 | Navigate permitted, 10–40 | Navigate, 10 | Pass |
| Budgets | P20,26,34 | 240 / 160 / 100 | Same | Pass |
| Clairvoyance | P20,25,84 | 0+30+50=80 | 80 | Pass |
| HP and MP | P23 | 22 / 18 | Same | Pass |
| DB, Build, MOV | P23 | 0 / 0 / 8 | Same | Pass |
| Age 48 | P23 | MOV unchanged | 8 | Pass |
| Other trained totals | P34–36 | Correct bases plus points | All matched | Pass |
| Completion advice | P23 | No age adjustment | Standard age warning | Fail |

The initial SAN of 89 is correct despite POW 90. Mythos Knowledge lowers the permitted maximum.

I also tested two variants of this draft:

- One Psychic Power talent with two funded powers produced a warning about the extra power.
- Psychic Power with no funded powers finished without a corresponding warning, as reported in Minor 2.

---

## Character D — Dee

**Pulp · Adventurer · APP core · Archaeologist · Age 65 · Four random talents**

### Path

- Attempted ages 14 and 91. Both were refused.
- Created the hero at age 65.
- Set four creation talents.
- Selected Adventurer and APP.
- Rolled `555 / 656 / 66 / 656 / 6 / 11 / 666 / 15 / 66`.
- Rolled all four talents, deliberately supplying a duplicate result.
- Selected Archaeologist and Mathematics.
- Invested in Telekinesis without Psychic Power.
- Finished with the psychic warnings present to determine whether they were advisory.

### Random talent results

| D4 | D10 | Expected | Bot |
|---:|---:|---|---|
| 2 | 2 | Resilient | Resilient |
| 2 | 2 | Duplicate | Rerolled |
| 3 | 1 | Alert | Alert |
| 4 | 3 | Lucky | Lucky |
| 1 | 4 | Endurance | Endurance |

The distinct results match P pp. 24–26. The duplicate handling matches the bot's documented random-talent behavior. The duplicate did not consume a talent slot.

### Finished sheet

| STR | CON | SIZ | DEX | APP | INT | POW | EDU | Luck |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 75 | 85 | 90 | 85 | 95 | 40 | 90 | 60 | 90 |

| HP | MP | SAN | DB | Build | MOV | Dodge |
|---|---|---|---|---:|---:|---:|
| 35/35 | 18/18 | 90/99 | +1D6 | 2 | 7 | 42 |

**Trained skills:** Climb 65, Credit Rating 25, First Aid 85, History 55, Library Use 75, **Mathematics 41**, Spot Hidden 95, Telekinesis 25.

| Budget | Allocation | Used / available |
|---|---|---:|
| Occupation | CR 25, Mathematics 40, History 50, Library Use 55, Spot Hidden 70 | 240/240 |
| Interest | Telekinesis 25 | 25/80 |
| Archetype | First Aid 55, Climb 45 | 100/100 |

### Checks

| Check | Page | Expected | Bot | Verdict |
|---|---|---|---|---|
| Ages 14 and 91 | P23 | Refused | Refused | Pass |
| Characteristics and Luck | P23 | 75,85,90,85,95,40,90,60,90 | Same | Pass |
| Core maximum | P23 | 95 | 95 | Pass |
| Luck maximum | P23 | 90 | 90 | Pass |
| Four talents | P8 | High-pulp option | 4 | Pass |
| Random tables | P24–26 | Four distinct listed talents | Correct | Pass |
| Occupation and CR | P26 | Science permitted, 10–40 | Mathematics, 25 | Pass |
| Budgets | P16,26,34 | 240 / 80 / 100 | Same | Pass |
| HP, MP, SAN | P23 | 35 / 18 / 90 | Same | Pass |
| DB, Build, MOV | P23 | +1D6 / 2 / 7 | Same | Pass |
| Dodge | P36 | floor(85/2)=42 | 42 | Pass |
| Mathematics | K56,75, P34 | 10+40=50 | **41** | Fail |
| Telekinesis base | P84 | 0+25=25 | 25 | Pass |
| Missing psychic prerequisites | P25,83,86 | Needs Keeper attention | Two warnings | Documented assist |
| Completion advice | P23 | No age adjustment | Standard age warning | Fail |

**Important campaign observation:** Dee is a finished bot character with Telekinesis despite lacking Psychic Power and a normal psychic route. The warnings explicitly identified both issues. This matches the documented warning-only treatment in item 1.17, so I have not counted it as a rules defect.

I would not approve this particular sheet for play without resolving those warnings.

---

## Character E — Ed

**Standard 7e · Athlete · Age 26 · Rolled**

### Path

- Rolled `111 / 255 / 11 / 566 / 423 / 36 / 354 / 55 / 666`.
- Selected Athlete, Charm and Mathematics.
- Chose DEX for the occupation formula.
- Attempted Brawl 100 and then 99.
- Attempted Credit Rating 71, then 8.
- Confirmed Review blocked the below-minimum value.
- Corrected Credit Rating to 70.
- Trained Dodge through the other-skill picker.
- Finished with 146 points unspent.

For the manual age-dependent EDU check, the unchanged EDU 80 represents a non-improving result. The bot did not roll that check.

### Finished sheet

| STR | CON | SIZ | DEX | APP | INT | POW | EDU | Luck |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 15 | 60 | 40 | 85 | 45 | 75 | 60 | 80 | 90 |

| HP | MP | SAN | DB | Build | MOV | Dodge |
|---|---|---|---|---:|---:|---:|
| 10/10 | 12/12 | 60/99 | −2 | −2 | 8 | 62 |

**Trained skills:** Brawl 99, Charm 65, Climb 90, Credit Rating 70, Dodge 62, **Mathematics 51**.

| Budget | Allocation | Used / available |
|---|---|---:|
| Occupation | Brawl 74, CR 70, Mathematics 40, Climb 55, Charm 50 | 289/330 |
| Interest | Mathematics 10, Climb 15, Dodge 20 | 45/150 |

### Checks

| Check | Page | Expected | Bot | Verdict |
|---|---|---|---|---|
| Characteristics and Luck | K30–32 | 15,60,40,85,45,75,60,80,90 | Same | Pass |
| STR minimum | K30 | 15 | 15 | Pass |
| SIZ minimum | K31 | 40 | 40 | Pass |
| Luck maximum | K32 | 90 | 90 | Pass |
| Age 26 | K32 | One EDU check handled manually | Reminder shown | Documented |
| Occupation skills | K40 | Athlete plus two player choices | Correct | Pass |
| Occupation budget | K40 | 160+170=330 | 330 | Pass |
| Interest budget | K35–36 | 150 | 150 | Pass |
| Brawl 100 | K48 | Keeper-set starting limit | Refused | Bot rule |
| Brawl 99 | K48,56 | 25+74=99 | 99 | Pass |
| CR 71 | K39–40 | Above 70 | Immediately refused | Pass |
| CR 8 | K39–40 | Below 9 | Saved provisionally, Review blocked | Pass |
| CR 70 | K40 | Valid | Accepted | Pass |
| HP, MP, SAN | K33–34 | 10 / 12 / 60 | Same | Pass |
| DB, Build, MOV | K33 | −2 / −2 / 8 | Same | Pass |
| Trained Dodge | K35,56 | 42+20=62 | 62 in both fields | Pass |
| Mathematics | K56,75 | 10+40+10=60 | **51** | Fail |
| Unspent points | K35–36 | 41+105=146 forfeited | Confirmed | Pass |

Credit Rating's asymmetric validation is sensible for incremental allocation. The bot permits a player to work toward the minimum while preventing an invalid finished sheet.

---

## Character F — Finn

**Standard 7e · Antiquarian · Age 55 · Typed**

### Path

- Entered the characteristics through both forms.
- Used age-adjusted values representing STR 75 reduced to 65, APP 50 reduced to 40, and EDU improved from 70 to 73.
- Selected Antiquarian.
- Chose Photography, Persuade and Own Language.
- Allocated all occupation points.
- Searched for Lore among personal-interest skills.
- Finished with 85 interest points unspent.

The pre-adjustment values and EDU improvement are a manually constructed valid example. The bot did not generate them.

### Finished sheet

| STR | CON | SIZ | DEX | APP | INT | POW | EDU | Luck |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 65 | 60 | 55 | 55 | 40 | 65 | 55 | 73 | 50 |

| HP | MP | SAN | DB | Build | MOV | Dodge |
|---|---|---|---|---:|---:|---:|
| 11/11 | 11/11 | 55/99 | 0 | 0 | 6 | 27 |

**Trained skills:** Credit Rating 30, History 75, Own Language 93, Library Use 65, Persuade 75, Photography 65, Spot Hidden 72.

| Budget | Allocation | Used / available |
|---|---|---:|
| Occupation | Own Language 20, CR 30, Photography 60, Persuade 55, History 60, Library Use 40, Spot Hidden 27 | 292/292 |
| Interest | Persuade 10, History 10, Library Use 5, Spot Hidden 20 | 45/130 |

### Checks

| Check | Page | Expected | Bot | Verdict |
|---|---|---|---|---|
| Typed characteristics | K30–32 | Preserve supplied adjusted values | Preserved | Pass |
| EDU 73 fractions | K32 | 36 / 14 | 36 / 14 | Pass |
| Age 55 adjustments | K32 | Manual deductions and three EDU checks | Reminder shown | Documented |
| Occupation | K40 | Art/Craft, interpersonal, unrestricted selections | All offered | Pass |
| CR | K40 | 30–70 | 30 accepted | Pass |
| Occupation budget | K40 | 73×4=292 | 292 | Pass |
| Interest budget | K35 | 65×2=130 | 130 | Pass |
| HP, MP, SAN | K33–34 | 11 / 11 / 55 | Same | Pass |
| DB and Build | K33 | 0 / 0 | Same | Pass |
| MOV | K33 | 8−2=6 | 6 | Pass |
| Dodge | K56 | 27 | 27 | Pass |
| Own Language | K32,56 | 73+20=93 | 93 | Pass |
| Photography | K56 | 5+60=65 | 65 | Pass |
| Lore | K56,68–69 | Available as an uncommon specialization | Absent | Fail |
| Unspent points | K35–36 | 85 forfeited | Confirmed | Pass |

This character confirms that the bot automatically applies the standard age reduction to MOV even though it leaves characteristic adjustments and EDU checks to the player.

---

## Character G — Gia

**Pulp · Adventurer · DEX core · Aviator · Age 30 · Three talents**

I added this seventh character to investigate specialization handling after seeing generic skill names in the earlier play-throughs.

### Path

- Set three talents.
- Selected Adventurer with DEX.
- Rolled `123 / 356 / 12 / 5 / 234 / 44 / 444 / 55 / 55`.
- Chose Fast Load, Lore and Linguist.
- Selected Aviator and Other Language.
- Tested the technical skill ceiling with Pilot.
- Invested in Pilot, Other Language, Survival and Lore.
- Finished with 45 interest points unspent.

### Finished sheet

| STR | CON | SIZ | DEX | APP | INT | POW | EDU | Luck |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 30 | 70 | 45 | 90 | 45 | 70 | 60 | 80 | 80 |

| HP | MP | SAN | DB | Build | MOV | Dodge |
|---|---|---|---|---:|---:|---:|
| 23/23 | 12/12 | 60/99 | −1 | −1 | 8 | 45 |

**Trained skills:** Credit Rating 55, Handgun 75, Language(Foreign) 70, Lore 41, Mechanical Repair 70, Navigate 55, Pilot 85, Spot Hidden 82, Stealth 40, Survival 60.

| Budget | Allocation | Used / available |
|---|---|---:|
| Occupation | CR 55, Pilot 74, Other Language 49, Mechanical Repair 60, Navigate 45, Spot Hidden 57 | 340/340 |
| Interest | Lore 40, Handgun 55 | 95/140 |
| Archetype | Pilot 10, Other Language 20, Stealth 20, Survival 50 | 100/100 |

### Checks

| Check | Page | Expected | Bot | Verdict |
|---|---|---|---|---|
| Characteristics and Luck | P23 | 30,70,45,90,45,70,60,80,80 | Same | Pass |
| Three talents | P42 | Allowed | 3 | Pass |
| Occupation | P27 | Aviator skills including aircraft piloting | Generic Pilot with warning | Partial |
| CR | P27 | 30–60 | 55 | Pass |
| Occupation budget | P27 | 160+180=340 | 340 | Pass |
| Other budgets | P16,34 | 140 / 100 | Same | Pass |
| HP, MP, SAN | P23 | 23 / 12 / 60 | Same | Pass |
| DB, Build, MOV | P23 | −1 / −1 / 8 | Same | Pass |
| Pilot arithmetic | P36 | 1+74+10=85 | 85 | Pass |
| Language arithmetic | P36 | 1+49+20=70 | 70 | Pass |
| Survival arithmetic | P36 | 10+50=60 | 60 | Pass |
| Lore arithmetic | P25,36 | 1+40=41 | 41 | Pass |
| Specialization identities | K54,66,68,71,77 | Identified specialties | Generic entries | Fail |
| Fast Load selection | P25 | Chosen Firearms specialty | No recorded choice | Fail |
| Pilot 201 | P34,60 | Subject to Keeper discretion | Technical ceiling | Note |
| Completion advice | P23 | No age adjustment | Standard age warning | Fail |

---

# 4. Cross-character checks

## Finished-sheet calculations

For quick comparison, these are the actual displayed values.

| Character | HP | MP | SAN | Luck | DB | Build | MOV | Dodge |
|---|---:|---:|---|---:|---|---:|---:|---:|
| Ace | 27 | 15 | 75/99 | 65 | +1D4 | 1 | 7 | 22 |
| Bea | 8 | 6 | 30/99 | 40 | +1D4 | 1 | 9 | 35 |
| Cy | 22 | 18 | 89/89 | 75 | 0 | 0 | 8 | 35 |
| Dee | 35 | 18 | 90/99 | 90 | +1D6 | 2 | 7 | 42 |
| Ed | 10 | 12 | 60/99 | 90 | −2 | −2 | 8 | 62 |
| Finn | 11 | 11 | 55/99 | 50 | 0 | 0 | 6 | 27 |
| Gia | 23 | 12 | 60/99 | 80 | −1 | −1 | 8 | 45 |

**Every displayed derived value in this table matched the books.**

The group covers every ordinary human damage-bonus band from −2 through +1D6, all three unadjusted movement rates, age-reduced movement, low-pulp HP, a Mythos-reduced SAN ceiling and trained Dodge.

## Skill bases

I opened Show all skills on a Pulp and standard draft before any allocation, then compared the displayed rows against an independently specified list using K pp. 54–56, 66–75 and P pp. 34–36, 84.

| Check | Expected | Observed |
|---|---:|---:|
| Pulp visible rows | 91 inspected | 90 numerically correct |
| Standard visible rows | 85 inspected | 84 numerically correct |
| Pulp Mathematics | 10 | **1** |
| Standard Mathematics | 10 | **1** |
| Standard Lore | 1 | **Absent** |
| Pulp Lore | 1 | 1 |
| Pulp Computer Use | 0 | 0 |
| Standard Computer Use | 5 | 5 |
| Five Pulp psychic skills | 0 each | 0 each |
| Pulp Dodge with DEX 70 | 35 | 35 |
| Standard Dodge with DEX 55 | 27 | 27 |
| Pulp Own Language with EDU 90 | 90 | 90 |
| Standard Own Language with EDU 73 | 73 | 73 |
| Credit Rating | 0 | 0 |
| Cthulhu Mythos before talents | 0 | 0 |

The count measures the bot's displayed catalogue, including its implementation-specific subdivisions of Art/Craft and Science. It does not establish that every possible book specialization exists.

## Rearrange rolls

I tested the owner's house rule separately from the books' optional rearrangement method.

| Situation | Expected under house rule | Observed |
|---|---|---|
| Ace sends DEX 45 up for SIZ 55 | Refuse | Refused, explanation shown |
| Ace sends STR 80 up for SIZ 55 | Allow | Saved |
| Ed sends STR 15 up for SIZ 40 | Refuse | Refused |
| Ed sends DEX 85 up for SIZ 40 | Allow | Saved |
| Bea's core DEX 70 takes SIZ 40 | Refuse | Refused |
| Bea's core DEX 70 takes STR 90 | Allow | Allowed |
| Bea then moves the displaced 70 to SIZ and 40 to STR | Allow cumulative arrangement | Saved |
| Luck during these changes | Unchanged | Unchanged |

The supplementary Ed and Bea rearrangement tests used separate drafts, so their reported finished sheets retain their original rolled values.

The accepted three-way movement produced STR 40, SIZ 70, core DEX 90 and preserved Luck 40. Low-pulp HP recalculated to 11, MOV to 8 and Dodge to 45.

**Verdict:** All tested arrangements followed `docs/PULP.md:60–102`. The screen identified the failed group or core comparison and disabled Save for invalid results.

## Talent and archetype rules

| Test | Expected | Result |
|---|---|---|
| Cold Blooded without Hardened | Review blocks | Pass |
| Cold Blooded with Hardened | Review clears | Pass |
| More than two selected under default setting | Refused | Pass |
| One, two, three and four talent settings | Supported | Pass |
| Random selection from each of four tables | Correct D4/D10 mapping | Pass |
| Adventurer core alternatives | DEX and APP | Pass |
| Mystic single core | POW | Pass |
| Cold Blooded single core | INT | Pass |
| Mystic recommendation ambiguity | Disclose conflicting readings | Pass |
| One psychic talent, two funded powers | Warning | Pass |
| Psychic skill without talent | Warning | Pass |
| Psychic skill outside usual route | Warning | Pass |
| Psychic talent without funded power | No corresponding reminder | Finding |
| Mythos Knowledge | Mythos 10 and SAN ceiling 89 | Pass |

I inspected the four talent menus and their forty entries against P pp. 24–26. I exercised the chosen and rolled creation behavior. The in-play execution of individual talent benefits was outside this play-through.

---

# 5. Player-facing confusion

These observations are separate from the rules findings.

### 1. The save instructions contradict each other

On occupation choice screens the footer says changes save immediately. After ticking a choice, the body correctly says it has not been saved yet.

I reproduced the consequence with Ace. Selecting Astronomy and navigating to Review without pressing Save choices left the occupation choice incomplete.

**Source:** `apps/discord_bot/creation_views.py:129,447,494`, `cocbot/i18n.py:135,202`.

This is the most likely everyday source of confusion.

### 2. Biography offers an occupation field before occupation selection

The creation form asks for an occupation as free text, and later the occupation workflow asks the player to choose a catalogue occupation with its rules.

A first-time player can reasonably think the first field has already selected the occupation.

**Source:** `apps/discord_bot/views.py:168–192`.

### 3. The two ways of finishing have significantly different meanings

The editor offers Finish basic sheet before occupation selection. I pressed it on a Pulp draft and verified that the bot displayed a clear second confirmation explaining which checks would be skipped.

The warning is good. The initial button still gives a player an easy opportunity to leave the full creation workflow early.

For campaign characters, players should use **Occupation & skills → Review → Finish creation**.

**Source:** `apps/discord_bot/views.py:415–439`.

### 4. The Biography age hint excludes 90

The age placeholder describes 15–89 as typical. Pulp creation accepts 90, as it should.

**Source:** `apps/discord_bot/views.py:178`.

### 5. Review's green success message can coexist with unresolved prerequisites

Dee's Review declared that she met the checked occupation and point rules, followed by warnings that her Telekinesis required both attention to her talent and psychic eligibility.

The message is technically accurate. Players may interpret the green result as approval of the whole hero and overlook the notes.

### 6. Archetype points inherit a mode selected elsewhere

The add/remove toggle is on the main Skill points screen. The Archetype points screen inherits it without providing its own toggle.

Both modes worked correctly. The existing help text explains the active mode, but someone trying to change it must leave that screen. This is already documented in section 7.

### 7. The finished sheet does not preserve Review's qualifications

Gia's Pilot approximation and Dee's psychic warnings appeared on Review. They did not travel with the finished character sheets.

For a long campaign, someone reading a completed sheet months later cannot reconstruct those qualifications from the embed alone.

### 8. A blank age can reach a finished Pulp sheet

In a supplementary Mystic draft, I omitted age, completed occupation and talent selection, and finished successfully.

The bot validates an entered age correctly. It does not require that the player supply one. P p. 23 calls for choosing an age.

The same general issue applies to completing personal details. The five Biography fields provide limited space for the book's broader character background. The documentation already identifies the backstory tables and financial guidance as outside automation.

---

# 6. Coverage and limitations

## Covered

- Seven complete creation paths from an empty character to a reopened finished sheet.
- Five Pulp heroes and two standard investigators.
- Real Discord-layer menus, buttons, forms and callbacks.
- Both ordinary characteristic dice families used as Pulp cores.
- Single-core and alternative-core archetypes.
- Cold Blooded's required talent.
- Chosen and rolled talents, duplicate rerolling, and one through four configured talents.
- Default and low-pulp HP.
- Typed quick-fire Pulp characteristics.
- Standard rolled and typed characteristics.
- Occupation formula and skill choices.
- All three budgets, transfers, overspends, refused submissions and both form modes.
- Psychic skills with and without their talent.
- Standard 99 ceiling, Credit Rating boundaries and unspent-point confirmation.
- Review errors appearing and clearing.
- Rearrangement refusal, acceptance and a chained core exchange.
- All characteristic halves and fifths.
- Finished-sheet calculations, trained skills and persistence.
- The complete visible base-skill lists on representative Pulp and standard drafts.

## Not covered

- Every combination of the 22 archetypes and 68 Pulp occupations.
- Every standard occupation, custom occupation or occupation import approximation.
- All possible dice outcomes or all permutations of rearrangements.
- In-play talent effects, actual psychic attacks, combat or development phases.
- Real Discord rendering, timing, concurrent interactions and network failures.
- Chinese and bilingual presentation.
- Campaign joining, character migration or an existing production database.
- The full optional quick-fire skill array, which the bot documents as a reference-only feature.
- Independent visual inspection of the printed Pulp hero sheet. The supplied Pulp text extraction contained only index headings for printed pp. 271–272. I used the readable skill lists and descriptions elsewhere in the two supplied books.
- A separate cross-model audit. This was a single offline play-through and verification pass.
- The entire repository pytest suite. I exercised the requested creation paths directly in memory.

## Denials and environment issues

One filesystem permission denial occurred. Git reported that it could not access `the global git ignore file` during the initial and final diff checks. I did not attempt to access that file separately. The requested tracked-path differences were empty.

Some exploratory commands used nonexistent source paths or unsupported PowerShell wildcard forms. Those were corrected using the actual source locations. Several exploratory harness runs also stopped when I selected a disabled control or used a button label that changed after confirmation. I corrected those harness assumptions and replayed the complete paths successfully.

There were no denied network, credential, database or escalation requests.

**No repository files were changed. No `.env` file was read or listed. No bot entry point was started, and no Discord connection was made.** All scripts and databases existed in memory only.

---

# 7. Campaign recommendation

I would prioritize the following before the players build their permanent heroes.

1. **Correct Mathematics to 10%.** This is a straightforward numerical defect affecting both rulesets.
2. **Establish how specializations will be recorded.** Until the bot supports them fully, keep a separate written record of languages, Pilot, Survival, Lore and talent-specific choices.
3. **Have the Keeper inspect Review before Finish.** Pay particular attention to psychic eligibility, funded powers and skills above 100%.
4. **Remove the Pulp age-adjustment completion message.**
5. **Tell players explicitly to save occupation choices and use full creation.**

The underlying dice, budgets, derived characteristics, rearrangement restrictions and ordinary point arithmetic performed well across these seven characters. The main long-campaign risk is losing information about what a skill percentage actually represents.
