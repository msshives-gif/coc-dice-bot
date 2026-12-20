# Occupations and skill allocation (Milestone 2)

## 1. What the existing spreadsheets contain

| File | Content | Verdict |
|---|---|---|
| `data/seed/COC七版人物卡v1.35.xlsx`, sheet `职业列表` | 114 rows: number, Chinese name, Credit Rating range, skill-point formula (Chinese), occupation skills (Chinese free text). Row 0 is a "clear template" switch, row 1 a custom-occupation placeholder. | **Primary source.** Usable after parsing. |
| `data/seed/career.xlsx` | Same 114 rows with English names; formulas in `EDU*2+STR/DEX*2` notation; English skill text only for rows 1–9. | English names only, after correcting typos/duplicates. Formulas used as a cross-check. |
| `data/seed/skillset.xlsx` | The 85 skills with EN/ZH names and specialization groups. | Already matches our `skill_defs`. |
| Workbook sheets `人物卡`, `分支技能` | Base value for every skill. | Used to verify our base values (see §4). |
| `scripts/import_master_from_excel.py` | Writes `professions` / `skills_master` tables that nothing at runtime reads. | Superseded by `scripts/import_occupations.py`; left in place. |

Findings:

* **The two occupation sources agree** on every Credit Rating range and skill list. The only conflict is **Musician**: the workbook says EDU×2 + (POW or DEX)×2, `career.xlsx` says (DEX or APP). **Decision (maintainer, citing the Keeper Rulebook):** keep EDU×2 + (DEX or POW)×2. Superseded in lane B16 P2 (the owner: the Investigator Handbook wins): EDU×2 + (APP or DEX)×2 (I 85), see section 8.
* **Provenance tags** in the Chinese names: `原作向` (11 rows, rulebook-oriented versions), `古典` (4, 1920s), `现代` (1, modern). Untagged rows mix rulebook occupations with community additions (e.g. 除魅师 Disenchanter, 业余技艺爱好者). The data does not say which untagged rows are official.
* **English names** had typos and duplicates, corrected in the importer: Anitique→Antique Dealer, Firefigher→Firefighter, Enthsiast→Enthusiast, a second "Artist" (艺人) → Entertainer, a second "Psychiatrist" (精神病医生（古典）) → Psychiatrist (Classic), and 驻外记者 "Writer / Journalist" → Foreign Correspondent. Other translations are kept as given and **have not been reviewed**.

## 2. Licensing status

**No licensing clearance has been obtained for either the dataset or the bot.** The owner of this fork has chosen to share it as an unofficial fan project under the MIT License for its code (README, "Unofficial fan project" and "License"; `LICENSE`). The points below are the open questions as first written down; none has been resolved, and the licence for the code settles none of them.

1. **Chaosium Fan Material Policy does not cover this project.** That policy explicitly excludes software, apps and virtual tabletops, so a Discord bot implementing Call of Cthulhu rules cannot rely on it, regardless of being free and non-commercial. Public release needs a different basis, such as a licence or written permission from Chaosium (e.g. through their licensing programmes), or limiting the bot to content and mechanics that need no permission. *Status: unresolved.*
2. **The community workbook's redistribution rights are unknown.** `data/seed/COC七版人物卡v1.35.xlsx` and `career.xlsx` have no stated author or licence in the repository, and `data/occupations/occupations.json` is derived from them. *Status: unresolved;* identify the author and terms, or replace the data.
3. **Rule-derived occupation data.** Even without prose, a full catalogue of a published game's occupations (names, Credit Rating ranges, skill lists, formulas) may need permission as part of item 1. *Status: unresolved.*
4. **Existing seed data.** The skill names, base values and Chinese translations seeded in `data/sql/002`–`005` have the same open questions as items 1 and 3. *Status: unresolved.*

What the code does to keep this resolvable:

* The catalogue stores only structured fields (names, numbers, skill structure), no descriptions or rulebook prose.
* The built-in catalogue is **one replaceable file**. `COC_OCCUPATIONS_PATH` points the bot at a different JSON in the same schema (e.g. a licensed or self-authored dataset), or `COC_OCCUPATIONS_PATH=none` runs with homebrew occupations only. Removing or replacing the file never deletes investigators; entries absent from a new file are only marked retired.
* The Excel files are used only by the developer import script, never at runtime.
* Every entry is `verified: false` and labelled as unverified community data in the bot.

## 3. Parsing result## 3. Parsing result

`scripts/import_occupations.py` regenerates `data/occupations/occupations.json` (committed, reviewed) from the workbook. The bot only reads the JSON.

* **113 occupations** imported, **0 unmapped phrases**, every one has **8 occupation skills** plus Credit Rating.
* **24 need review** (full list printed by the importer). None were guessed silently; each is flagged on the entry and shown to players:
  * **Specializations the skill catalogue does not have** → any Art/Craft is offered: Technical Drawing (Architect, Engineer), Performance types (Entertainer), Farming (Farmer), Instrument (Musician), Typing/Shorthand (Secretary), Carpentry/Welding/Plumbing (Mechanic (and Skilled Trades)).
  * **Specialization kept generic** because we have one skill for it: Language (Latin) → Language (Other) (Doctor of Medicine, Forensic Surgeon, Pharmacist); Pilot (Aircraft/Boat) → Pilot (6 occupations); Survival (Alpine/Sea) → Survival. Since sweep O the hero names the specialization in that slot, and where the occupation names one (see §8) another one is a note for the Keeper.
  * **"Art" in "Art/Craft (Art or Photography)"** approximated as Fine Art (Investigative Reporter).
  * **"Academic"/"study" restrictions** on free choices are not enforced (Doctor, Librarian, Professor, Psychologist, Researcher, Students).
  * **Unspecified "Language"** offered as Own or Other (White Collar Clerk).

## 4. Existing data bug found: skill base values

Migration `003` seeded seven base values that disagree with both 7e and the workbook. Points are added on top of the base, so this matters for allocation and also for current `/check` results:

| Skill | Seeded | 7e / workbook |
|---|---|---|
| Library Use | 10 | 20 |
| Stealth | 10 | 20 |
| Chainsaw | 15 | 10 |
| Flail | 15 | 10 |
| Spear | 15 | 20 |
| Sword | 15 | 20 |
| Whip | 15 | 5 |

Fixed by migration `009` (updates `skill_defs.base` only; investigators' trained values are untouched).

## 5. Data model

```
occupations                         catalogue (built-in synced from JSON at start-up; homebrew per user)
  occupation_id, key UNIQUE, source ('builtin'|'homebrew'), owner_user_id (homebrew only)
  name_en, name_zh, era, rulebook_variant, credit_min, credit_max
  skill_points_json   [{"stats":["EDU"],"mult":2},{"stats":["DEX","STR"],"mult":2}]
  slots_json          [{"kind":"fixed|choose|any","count":n,"options":[skill keys]}, …]
  keeper_note_zh, verified, issues_json, retired

investigators (+ columns)
  occupation_id       → occupations
  creation_validated  1 when finished under the occupation rules

investigator_occupation_picks       which skills fill each choose/any slot
  (investigator_id, slot_index, pick_index) -> skill_key

investigator_skill_points           creation bookkeeping
  (investigator_id, skill_key) -> occupation_points, interest_points

investigator_skills (+ column)
  source              'manual' | 'allocation'; allocation rows hold base + points
```

* Built-in occupations are **upserted by key** at start-up from the JSON, so catalogue fixes need no migration. Entries removed from the JSON are marked `retired`, never deleted, because investigators may reference them.
* Homebrew occupations are owned by the user who created them and visible only to them (Keeper-shared homebrew belongs to the campaign milestone).
* M1 investigators keep working unchanged: no occupation means the M1 "basic sheet" path.

## 6. Rules as implemented

Standard rules (7e, chapter 3):

1. Occupation skill points = the occupation's formula; Personal interest points = INT × 2. Tracked separately.
2. Occupation points may be spent only on the occupation's 8 skills (as chosen) and Credit Rating.
3. Personal interest points may be spent on any skill except Cthulhu Mythos.
4. Credit Rating must end within the occupation's range.
5. No skill may exceed 99 at creation; Cthulhu Mythos stays 0, except the Occultist's elective (§8).
6. Dodge and Language (Own) bases come from DEX/2 and EDU and follow characteristic edits.

Decisions (confirmed by the maintainer in the PR #2 review):

* **"EDU × 2 + (STR or DEX) × 2"**: the player chooses the characteristic on the Points step; the choice is saved (`investigators.skill_point_stat`). Until they choose, the higher value is suggested and used. Choosing a lower value can overspend the budget, which blocks finishing but never deletes points.
* **Credit Rating with personal interest points**: allowed, as long as the final value stays in range.
* **Unspent points**: allowed, but finishing with unspent points needs an explicit second confirmation. They are not carried over.
* **Changing characteristics after allocating**: budgets are recomputed live; an overspent budget blocks finishing but never deletes allocations.
* **Changing occupation** clears that occupation's skill choices and occupation points (after confirmation); personal interest points are kept.
* **Unverified data stays visible**: an unverified occupation is flagged in the occupation summary; at review the warning appears when its data records an issue (`issues`), so an entry marked unverified with no issue recorded reaches review without it. An approximated specialization is recorded as an issue, so it is flagged at review.

Hand-entered skill values (closes a validation bypass found in review):

* While a draft has an occupation, `/character skill` and the editor's **Skill** button refuse changes; skills get their values only from points.
* Values typed in **before** an occupation was chosen (Milestone 1 behaviour) are kept, but any that differ from the skill's base are a **blocking error** at review: they were not paid for. The player reconciles each one explicitly on the Review step: **convert** (spend occupation points first if it is an occupation skill, then personal interest, only if the budgets and rules allow) or **discard** (back to base). Nothing is deleted without that choice. Cthulhu Mythos cannot be converted; values above 99 cannot be converted.
* `creation_validated` is set only when every trained value equals base + points and all rules pass.
* Finished investigators (and Milestone 1 investigators without an occupation) keep free manual editing for progression; this check applies only to occupation-based creation.
* **Optional rules not implemented**: half-value Credit Rating adjustments. Quick-fire skill values are implemented for a draft on its book's quick-fire characteristics (docs/PULP.md 1.18; docs/ROLLS.md "Point buy and quick fire"). The cap on starting skills is a campaign rule (`/keeper rules skill_cap:`, default 80; docs/PULP.md, "Making a character for a campaign").

## 7. Creation flow in Discord

Biography → Characteristics → Occupation → Occupation skill choices → Skill-point allocation → Review & Finish. Every step saves immediately; **Occupation & skills** in the sheet editor resumes at the right step. Details and manual checks: `docs/MANUAL_TESTING.md` (Milestone 2 sections).

### Point forms are atomic

A pool's points are typed in one box (**Type occupation points**, **Type interest points**, and for a Pulp hero or an experience package **Type archetype points** / **Type package points**; `apps/discord_bot/points_views.py`). The box opens filled in, one skill a line (`Listen: 40`): occupation skills, or the skills holding points from that pool. A line is a skill and the number of points it should have from that pool (`Listen 40`, `listen=40`, `图书馆使用：40`; a specialization in full, a new Firearms or Fighting one with its base: `Firearms (Crossbow) base 20: 30`); blank lines and lines starting with `#` are skipped, a skill left out keeps what it has, and a line that cannot be read (no number, a sign, no such skill, a skill twice) is listed with the reason, never guessed at. Submitting saves nothing: the preview shows each change (`Listen 20 → 60 (+40 occupation)`), the pool's balance before and after, every unread line and every refusal; **Save these points** (off while any line is refused or unread) saves; **Edit again** reopens the box with what was typed. `/character allocate` answers with the same preview. The batch is validated against the **final** totals (`rules.evaluate_batch`) and written in one transaction, or not at all:

* Order does not matter, and lowering one skill while raising another works even when the budget was fully spent.
* If the batch would exceed a budget, nothing is saved and the reply states the exact excess (e.g. "exceed the budget by 15 (315 of 300; 60 occupation points were left)").
* Per-skill rules (occupation-only spending, 99 cap, Credit Rating maximum, Cthulhu Mythos, unreconciled hand-entered values) apply to each changed skill in the batch.
* A budget that is already over its limit (e.g. after EDU was lowered) may be reduced in steps; a batch is refused only if it *increases* spending in a budget that ends over the limit.
* Every number is the points the skill has from that budget, not the skill's value; a number typed with a sign is refused. **Edit one skill…** opens one skill's form (its occupation and interest points), and **Other skill** gives interest points to one skill from the picker.

### Skill picker

Discord select menus hold at most 25 options, so all 85 skills are never put into one dropdown. Choices with ≤ 25 options are shown directly; larger sets (e.g. "any two skills", or personal interest) first offer nine categories, each ≤ 25 skills (`cocbot/ui/skill_picker.py`), plus search by English/Chinese name, canonical key or alias in any display language. The same picker serves occupation choices and personal-interest skills.

*Modal select menus* (`discord.ui.Label` with a `Select`) exist since discord.py 2.6. They were not used: options are still capped at 25, a modal cannot change its options after opening (so no category drill-down inside it), and it would raise the minimum discord.py version from 2.4. The picker uses ordinary message components instead.

### Display language

`/language` stores a per-user preference (`user_preferences`, migration 012): English, 简体中文 or bilingual. Without a stored choice, Chinese Discord clients default to Chinese. Localized: the occupation wizard, skill picker, point forms and the creation-related validation errors (`cocbot/i18n.py`). Skill keys and occupation keys stay language-independent; search accepts both languages regardless of the preference. Not yet localized: Milestone 1 screens (sheet, list, basic editor), `/check` and `/roll`.

## 8. Corrections against the books (sweep O, 2026-12-19)

The committed JSON files carry corrections made by hand against the owner's copies of the books; `scripts/import_occupations.py` does not know them, so re-running it over `data/occupations/occupations.json` would undo them. Occupations are synced by key at start-up, so the corrections reach the bot at its next start (no migration). **A character already finished, or a draft whose points were already spent, keeps its points and its skills**: only the occupation's rules change from 2026-12-19, and a draft whose budget now differs shows it at Review as any change of characteristics does.

Compared by script, every entry, against the Investigator Handbook pp. 70-93 (standard) and Pulp Cthulhu pp. 24-34 (Pulp): skill-point formula and Credit Rating range of all 113 standard entries (the 114th, below, is new) and all 68 Pulp entries. The skill lists were not compared by script; the ones the sweep found were checked on their pages.

* **Formulas:** Cult Leader EDU×2 + APP×2 (I 77; was EDU×4); Sailor, Naval and Sailor, Commercial EDU×2 + (DEX or STR)×2 (I 89; were EDU×4).
* **Credit Rating:** Union Activist 5-30 (I 93; was 5-50).
* **Names:** the entry keyed `private_investigator` carries the Handbook's Agency Detective (I 70: Credit Rating 20-45) and is now named so; the entry keyed `private_detective` (I 87: 9-30) is now named Private Investigator. The keys stay, so characters keep their occupation; the occupation text stored on a hero is never rewritten at start, so a hero made under an entry's old name keeps the text they have (fix run FX12C). The Handbook's list names (Laborer, Unskilled; Sailor, Naval; Sailor, Commercial) are aliases of their entries.
* **Skill lists:** Animal Trainer has Animal Handling where it had Psychology (I 71); Hunter's science may be Zoology too (I 73); Butler/Valet/Maid has two free choices, not a required other language and one (I 74).
* **New:** Unskilled Laborer (I 83: EDU×2 + (DEX or STR)×2, Credit Rating 9-30, the same skills as the Pulp Laborer).
* **Book names:** each standard entry whose catalogue name differs from the Handbook's carries the Handbook's name (`aliases`, migration 124), and search and exact lookup find it by that name: Dilettante, Author, Big Game Hunter, Hobo, Drifter, Gun Moll and the rest. The occupation card lists them ("Also known as"). An entry whose name is exactly what was typed comes first. Closing sweep K: a name typed for the occupation is matched exactly, then by these names, then by a part of an entry's name ("Explorer" finds Explorer (Classic)); when two entries or more match at a step (7e "Sailor", "Gangster") the player is asked to type one in full (for a Pulp hero, the Pulp-era entries are taken first). Fix FX16 D: the name of a group of the books (Investigator Handbook pp. 70-93: Actor, Computer Programmer/Technician/Hacker, Criminal, Driver, Gangster, Journalist, Laborer, Police Detective/Officer or Police, Sailor, White-Collar Worker; Pulp Cthulhu pp. 24, 29: Actor, Gangster) is matched after the exact names and before the other names, and lists every entry of the group (`cocbot/occupations/catalogue.py` GROUPS), so `/character occupation Actor` asks between Film Star and Stage Actor and `Police` between Police-Detective and Uniformed Police Officer. **Ours:** an entry named exactly as its group (Pilot, Photographer; a Pulp hero's Sailor, Criminal, Laborer) is still found by that name; a Pulp hero typing Driver, Journalist or Police is offered the Pulp list's matching entries.
* **Shown names (lane B16 P2).** Each of the 114 standard entries' English name was compared by script with its heading in the Investigator Handbook (pp. 70-93); the 50 that differed in more than spelling or punctuation now show the Handbook's name (Dilettante, Alienist (Classic), Drifter, Author, Federal Agent, Criminal-Gun Moll (Classic), Sailor, Naval, ...), and the name each replaced is kept as an alias, so a search, a stored occupation text and an imported sheet that carry it still find the entry. **Ours:** an entry the bot names as "group-entry" keeps that form with the book's names when its group is the book's heading (Criminal-Burglar, Driver-Chauffeur, Gangster-Gangster Underling; the three "Criminals" entries became "Criminal-"), otherwise it takes the heading alone (Investigative Journalist, Uniformed Police Officer); the bot's era tags (Classic, Modern) stay as they were; the Chinese names are unchanged. Characters keep their occupation by key, and an occupation text holding a former name shows the new one. `/character occupation Criminal` lists all eleven criminal entries. `scripts/import_occupations.py` does not produce the hand corrections since sweep O (names, aliases, formulas): the JSON is the source.
* **Where the two standard books differ, the Investigator Handbook wins** (lane B16 P2, the owner's decision): the six entries the reviewers found (Musician, the freelance Criminal, Entertainer, Investigative Journalist, Military Officer, Missionary) follow the Handbook, and each one's occupation card has a "Keeper Rulebook's sample" line saying how the sample (K pp. 40-41) differs. Musician changed to EDU×2 + (APP or DEX)×2 (I 85; was the Keeper Rulebook's DEX or POW); the other five already followed the Handbook. The Pulp Laborer and Tribe Member keep the owner's recorded readings.
* **The specialization an occupation names** (slot `spec`): Pilot (Aircraft) for Pilot, Aviator (Classic) and the Pulp Aviator; Pilot (Boat) for Diver, both standard Sailors and the Pulp Sailor; Survival (Sea) for Sailor, Naval and the Pulp Sailor; Pilot (Aircraft or Boat) for the Smuggler's pilot choice; Language (Latin) for Doctor of Medicine, Forensic Surgeon, Pharmacist and the Pulp Doctor of Medicine; Art/Craft (Technical Drawing) for Architect, Engineer and the Pulp Engineer; Art/Craft (Farming) for Farmer; Art/Craft (Typing or Shorthand) for Secretary and the Pulp Secretary. The occupation card says it on the slot. Another specialization of the same family in that slot is allowed and is a line at Review for the Keeper ("Aviator asks for Pilot (Aircraft); this hero has Pilot (Boat)"), kept on the finished sheet's Keeper notes. **Ours:** informing, not refusing, since the Keeper may agree to it. Not checked: lists the books leave open (Musician's instrument, Entertainer's performance, the Mechanics' trades, Mountain Climber's "Alpine or similar"), and the academic fields of Student/Intern, Doctor, Professor and the like, which keep their Review note.
* **The Occultist's Mythos option** (slot `mythos_max`): the elective "any one other skill" may be Cthulhu Mythos, up to 10 for the standard Occultist (I 85) and 20 for the Pulp one (P 31), the books' advised starting maxima, which the bot holds as limits (**ours**). Only occupation points go there; Review carries a line that it needs the Keeper's agreement (kept on the sheet's notes), and Maximum Sanity falls with it as with any Cthulhu Mythos.
* **Closing sweep P.** Criminal (freelance/solo): its interpersonal choice is Charm, Fast Talk or Intimidate (I 76; the Keeper Rulebook's generic Criminal, K 40, also has Persuade, with another skill list; the entry follows the Handbook). The occupation card shows each slot as Choices and Review do: the specialization the occupation names, the Occultist's Mythos option, and an elective slot's note for the Keeper from the data (the Pulp Student/Intern's three fields of study, the Yogi's psychic skills, the academic fields; Review lists the Pulp ones as a note too, never a stop), and the entry's other names. The old "no bot skill" notes of the slots that name an Art/Craft specialization (Technical Drawing, Farming, Typing or Shorthand) are gone: the hero names it. The Steadfast and Swashbuckler archetypes' suggested "Private Detective" (P 22) is the Pulp Private Investigator (P 32; **ours**); a suggestion no entry matches is listed by name on the suggestions screen.
* **Batch 14, D-4: the Farmer's wagon** (slot `alt`). Both standard books let a Farmer drive a wagon in place of Drive Auto (K 40, I 80). The bot has no wagon skill: the occupation card's notes say so and that Drive Auto stands for it (points in Drive Auto, rolled for the wagon; K 54 lets a setting rename a driving skill). **Ours:** the nearest existing skill rather than a custom one, so the occupation's points and Review need no change.
