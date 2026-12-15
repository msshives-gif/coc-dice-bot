# Pulp Cthulhu support

Rules basis for the Pulp ruleset, and what the bot does with each rule.

Source: *Pulp Cthulhu* (Chaosium 23107, PDF v1.7), read in full for chapters 2, 4, 5, 6,
the villain rules of chapter 9, the reference tables of chapter 15, the index and the hero sheet.
Page numbers below are the book's printed page numbers (PDF page = printed page + 1).
Everything here is restated in our own words: names and numbers only, no rulebook text.
Chapters 1 (history), 3 (organizations), 7 (Keeper advice), 8 (the 1930s) and 10-14
(scenarios, handouts) contain no player-facing mechanics and are not modelled.

Status column: **auto** = the bot applies it; **assist** = the bot rolls or records it when
asked; **ref** = shown as reference text only; **none** = not modelled (Keeper handles it).

## 1. Hero creation (chapter 2)

| # | Rule | Page | Status |
|---|---|---|---|
| 1.1 | Seven steps: archetype, characteristics, talents, occupation, skills, backstory, details | 15 | auto (backstory/details: existing bio fields) |
| 1.2 | 22 archetypes. Each gives a core characteristic (one, or a choice of two), 100 bonus skill points for a fixed skill list, a talent rule and advisory occupations and traits | 15-22 | auto |
| 1.3 | Core characteristic is rolled (1D6+13)x5, range 70-95; the other seven use the standard dice (3D6x5 for STR CON DEX APP POW, (2D6+6)x5 for SIZ INT EDU) | 15, 23 | auto |
| 1.4 | Age 15-90, chosen freely; age modifiers are not used (no characteristic changes, no EDU checks, and MOV is not reduced for age) | 23 | auto |
| 1.5 | Luck is (2D6+6)x5 | 23 | auto |
| 1.6 | SAN = POW; MP = POW/5; Damage Bonus, Build and MOV tables as standard 7e | 23 | auto (unchanged) |
| 1.7 | Hit points = (CON+SIZ)/5 rounded down (double the standard) | 23 | auto |
| 1.8 | Two pulp talents, chosen from four tables of ten (Physical, Mental, Combat, Miscellaneous) or rolled (1D4 for the table, 1D10 for the talent) | 23-26 | auto |
| 1.9 | Archetype talent rules: Cold Blooded must take Hardened plus one other; recommended only: Dreamer Strong Willed, Femme Fatale Smooth Talker, Grease Monkey Weird Science, Mystic Psychic Power (the Mystic text says "must" in the prose and "recommended" in the list; we treat it as recommended and say so) | 17-20 | auto |
| 1.10 | Scholar always starts as a non-believer in the Mythos | 21 | ref |
| 1.11 | 68 pulp occupations, each with a skill-point formula, Credit Rating range and skill list; any other occupation may be used with the Keeper's agreement | 24-34 | auto |
| 1.12 | Occupation points: per formula, spent on occupation skills and Credit Rating (within the range) | 34 | auto (existing) |
| 1.13 | Archetype points: 100, only on the archetype's skills, unspent points are lost | 34 | auto |
| 1.14 | Personal interest points: INT x 2, any skill, not Cthulhu Mythos unless the Keeper agrees | 34 | auto (existing) |
| 1.15 | No cap on points in one skill at creation; skills above 100% are allowed at the Keeper's discretion | 34, 60 | auto (pulp heroes are not held to the 99 creation cap) |
| 1.16 | Skill list and bases as on the hero sheet. Differences from the bot's 7e list: Computer Use base 00; Lore (01, specializations); five psychic skills at 00 (Clairvoyance, Divination, Medium, Psychometry, Telekinesis) | 35-36, 84, 271 | auto |
| 1.17 | Psychic skills need the Psychic Power talent; Lore needs the Lore talent | 25, 86 | auto (warning, not a block) |
| 1.18 | Quick-fire creation: 90 in the core characteristic and 80, 70, 60, 60, 50, 50, 40 in the others; skill array 80, 70, 70, 60, 60, 50, 50, 50, 40 over eight occupation skills and Credit Rating; five other skills +20; then archetype points | 41 | assist (characteristic array offered; skill array is ref) |
| 1.19 | Optional: hit points (CON+SIZ)/10 for low pulp | 42 | auto (per-hero switch) |
| 1.20 | Optional: number of talents 0, 1, 3 or (high pulp) 4 instead of 2 | 8, 42 | auto (campaign rule; outside campaigns the default 2 is a warning, not a block) |
| 1.21 | Cash and assets by Credit Rating (1930s table); living standards | 35, 42 | ref |
| 1.22 | Backstory tables (description, ideology, significant people, possessions, traits) | 38-41 | none |

## 2. Game system (chapter 4)

| # | Rule | Page | Status |
|---|---|---|---|
| 2.1 | Luck may adjust a skill or characteristic roll after it is made, 1 Luck per point, limited only by current Luck | 60 | auto (existing Luck flow; standard in Pulp, so on by default) |
| 2.2 | It's Only a Scratch: 20 Luck for an immediate 1D6 hit points, not above maximum | 61 | assist |
| 2.3 | Avoiding Certain Death: all Luck, needs at least 30; regain 1D6+1 hit points; Luck is 0 afterwards | 61, 67 | assist |
| 2.4 | Ignore a melee weapon fumble or firearm malfunction: 10 Luck; the roll itself is unchanged and still fails | 61 | assist |
| 2.5 | Halve a Sanity loss after a failed Sanity roll: Luck equal to twice the loss; Resilient may then reduce the remainder 1 for 1 | 61 | assist |
| 2.6 | Stay conscious: 1 Luck for the current round, doubling each further round (2, 4, 8...) | 61 | assist |
| 2.7 | Luck cannot be spent on Luck rolls, damage rolls, pushed rolls, Sanity rolls or experience checks | 62 | auto (existing) |
| 2.8 | A success made with any Luck spent earns no experience check | 62 | auto (pulp: differs from the 7e staff ruling the bot follows for standard rolls) |
| 2.9 | Luck recovery at the start of each session: roll 1D100; above current Luck gain 2D10+10, otherwise gain 1D10+5; Luck never exceeds 99 | 62 | assist |
| 2.10 | Only a natural 01 is a critical; a roll lowered to 01 with Luck is an Extreme success. A natural 100 on a non-combat skill cannot be bought off | 62 | auto (existing) |
| 2.11 | Skills over 100%: allowed; 100 always fails | 60 | auto (existing) |
| 2.12 | NPC Luck (equal to POW for major NPCs), NPC Luck spends, Look Out Master | 62-63 | none |
| 2.13 | Mooks are out of the fight at half hit points; average mook statistics | 63 | ref |
| 2.14 | Combat tweaks: escaping melee (Dodge opposed by Fighting), knockout maneuver (1 damage), shooting through cover, prone modifiers, suppressing fire | 63-65 | ref |
| 2.15 | Natural healing 2 hit points a day (3 with Quick Healer, or after a successful daily Medicine roll); First Aid and Medicine each restore 1D4 (4 on an Extreme success, optional for ordinary First Aid) | 37-38, 66 | assist |
| 2.16 | No major wounds for heroes. One hit for the hero's full maximum kills; one hit for half the maximum or more that also takes the hero to 0 means dying; otherwise 0 hit points is unconscious; half or more in one hit while still above 0 needs a CON roll to stay conscious | 66 | assist (damage calculator) |
| 2.17 | Dying: CON roll at the end of each round or die; First Aid stabilizes; near-death costs 0/1 SAN | 66 | ref |
| 2.18 | Blaze of Glory: one final action with a bonus die, then the hero is dead | 69 | ref |
| 2.19 | Development phase: self-help success +1D10 SAN, failure -1 SAN; key connection gives a bonus die and ends indefinite insanity; rare award of a new talent | 69 | assist (talents can be added later) |
| 2.20 | Optional Luck limits: cap of 10 or 25 Luck per roll; fumble/malfunction avoidance off or 25 Luck; Sanity halving off; Avoiding Certain Death off | 70 | auto (campaign rules) |
| 2.21 | Optional: Keeper grants a flat 10, 20 or 30 Luck instead of the recovery roll; Luck awards during play | 70 | assist (Keeper adjust, existing) |
| 2.22 | Optional: dual wielding (penalty die on every attack; fumble on 96-100 with a target of 50+, 90-100 below 50) | 71 | ref |
| 2.23 | Optional: dodge fumble/critical consequences, critical benefits, alcohol table, alternative NPC Luck, Mythos gain in development | 70-73 | ref |

## 3. Sanity (chapter 5)

| # | Rule | Page | Status |
|---|---|---|---|
| 3.1 | Bout of madness, real time: 1D10 table, 1D10 rounds | 74-75 | assist (table roll) |
| 3.2 | Bout of madness, summary: 1D10 table | 75-76 | assist (table roll) |
| 3.3 | Insane talents: 1D20 table, gained at the Keeper's discretion when a hero goes insane, kept afterwards | 75-78 | assist (table roll; can be added to the sheet) |
| 3.4 | Augmented skills: one roll compared with a fifth of the skill and with Cthulhu Mythos; a sane user loses 1 SAN each use | 76-80 | ref |
| 3.5 | Permanent insanity at 0 SAN | 74 | ref |

## 4. Magic, psychic powers, weird science (chapter 6)

| # | Rule | Page | Status |
|---|---|---|---|
| 4.1 | Faster reading and spell learning (1D6 hours from a book, 1D4 from a teacher) | 81-83 | ref |
| 4.2 | Casting roll is a Hard POW roll, needed only until the spell has been cast once; failed pushed casting multiplies the cost by 1D6 | 83 | ref |
| 4.3 | Failed casting effects: 1D20 table | 82 | assist (table roll) |
| 4.4 | Psychic skill costs in magic points: Clairvoyance 1D6+1 (5 more to push), Divination 1D6, Medium 1D10, Psychometry 1D6+4, Telekinesis 1 per object or per point of armour | 84-85 | ref (skills are rollable with /check) |
| 4.5 | Psychic attacks (POW against POW, 1D10 magic points), possession | 85-86 | ref |
| 4.6 | Weird science gadgets: build difficulty tiers and sample gadgets | 86-88 | none |

## 5. Keeper-side material (chapters 9 and 15)

NPC hit points stay at (CON+SIZ)/10; NPC versions of talents cost 10 Luck (p. 121). Weapon and
equipment tables (pp. 254-262). Not modelled: the bot has no NPC sheets or weapon tables.

## 6. Counts used by the tests

22 archetypes; 40 pulp talents (4 tables of 10); 20 insane-talent rolls (19 entries, the last
covers 19-20); 68 pulp occupations; 10 + 10 bout-of-madness entries; 20 failed-casting entries;
5 psychic skills.
