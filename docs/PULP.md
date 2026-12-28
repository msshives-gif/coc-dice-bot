# Pulp Cthulhu support

Rules basis for the Pulp ruleset, and what the bot does with each rule.

Source: *Pulp Cthulhu* (Chaosium 23107, PDF v1.7), read in full for chapters 2, 4, 5, 6,
the villain rules of chapter 9, the reference tables of chapter 15, the index and the hero sheet.
Page numbers below are the book's printed page numbers (PDF page = printed page + 1).
Everything here is restated in our own words: names and numbers only, no rulebook text.
Chapters 1 (history), 3 (organizations), 7 (Keeper advice), 8 (the 1930s) and 10-14
(scenarios, handouts) contain no player-facing mechanics and are not modelled.

Status column: **auto** = the bot applies it; **assist** = the bot rolls or records it when
asked; **ref** = shown as reference text only (`/pulp reference`, the archetype screen, or a hint on a
form); **none** = not modelled (Keeper handles it).

The `pulp_events` table is append-only: its triggers refuse a change to or the deletion of a row.
Every Pulp action is idempotent by its request id: a repeated press does
nothing (`docs/code/stored-names.md`, "Pulp event kinds, details and request ids").

## 1. Hero creation (chapter 2)

| # | Rule | Page | Status |
|---|---|---|---|
| 1.1 | Seven steps: archetype, characteristics, talents, occupation, skills, backstory, details | 15 | auto (backstory: the sheet's ten backstory boxes and "My story", see "The rest of the sheet"; details: the bio fields) |
| 1.2 | 22 archetypes. Each gives a core characteristic (one, or a choice of two), 100 bonus skill points for a fixed skill list, a talent rule and advisory occupations and traits | 15-22 | auto (the suggested traits are shown on the archetype preview as the book prints them, names only, under the owner's narrow exception for single words and short phrases; the archetype preview's talent lines follow the number this draft takes, 0-4: the required talent only when at least one is taken, a recommended one only then too) |
| 1.3 | Core characteristic is rolled (1D6+13)x5, range 70-95; the other seven use the standard dice (3D6x5 for STR CON DEX APP POW, (2D6+6)x5 for SIZ INT EDU) | 15, 23 | auto (an archetype or core chosen over a filled value marks the core as pending; the Archetype step then offers a core-only re-roll or keeping the value, and entering a new value also settles it; full creation cannot finish while it is pending. A core value the core dice cannot give, anything but 70, 75, 80, 85, 90 or 95, is a warning that names the dice and the quick-fire 90, not an error) |
| 1.4 | Age 15-90, chosen freely; age modifiers are not used (no characteristic changes, no EDU checks, and MOV is not reduced for age) | 23 | auto (an age outside 15-90 is refused, also when a draft switches to Pulp) |
| 1.5 | Luck is (2D6+6)x5 | 23 | auto |
| 1.6 | SAN = POW; MP = POW/5; Damage Bonus, Build and MOV tables as standard 7e | 23 | auto (unchanged) |
| 1.7 | Hit points = (CON+SIZ)/5 rounded down (double the standard) | 23 | auto |
| 1.8 | Two pulp talents, chosen from four tables of ten (Physical, Mental, Combat, Miscellaneous) or rolled (1D4 for the table, 1D10 for the talent) | 23-26 | auto |
| 1.9 | Cold Blooded requires Hardened. A Mystic requires Psychic Power even without points in psychic skills. Dreamer, Femme Fatale and Grease Monkey recommend Strong Willed, Smooth Talker and Weird Science respectively. | 17-20 | auto. We follow the Mystic description on p. 20 where it differs from the talent list. Review and Finish enforce both requirements on guided and imported drafts. Finish also checks basic sheets. Neither archetype requires a talent when the number in force is zero, including a campaign that allows zero talents. Finished heroes keep their talents. |
| 1.10 | Scholar always starts as a non-believer in the Mythos | 21 | auto (the Mythos experience package does not ask a Scholar "believer" and lowers no current Sanity; Maximum Sanity still falls with Cthulhu Mythos. A believer answer given before the archetype became Scholar stops Finish until the package is taken again) |
| 1.11 | 68 pulp occupations, each with a skill-point formula, Credit Rating range and skill list; any other occupation may be used with the Keeper's agreement | 24-34 | auto |
| 1.12 | Occupation points: per formula, spent on occupation skills and Credit Rating (within the range) | 34 | auto (existing) |
| 1.13 | Archetype points: 100, only on the archetype's skills, unspent points are lost | 34 | auto |
| 1.14 | Personal interest points: INT x 2, any skill, not Cthulhu Mythos unless the Keeper agrees | 34 | auto (creation puts no interest points into Cthulhu Mythos; a value the Keeper agrees to is set on the finished sheet. The Occultist's elective may take Cthulhu Mythos as occupation points, up to 20 here, 10 for the standard Occultist, with a Review line that it needs the Keeper's agreement: Handbook p. 85, Pulp p. 31; docs/OCCUPATIONS.md section 8) |
| 1.15 | The book leaves creation points uncapped and skills over 100% to the Keeper | 34, 60 | Pulp campaigns default to 80 for starting skills. The Keeper can change or disable that cap with `/keeper rules skill_cap:`. The technical ceiling for Pulp creation is 200. See “Making a character for a campaign”. |
| 1.16 | Skill list and bases as on the hero sheet. Differences from the bot's 7e list: Computer Use base 00; five psychic skills at 00 (Clairvoyance, Divination, Medium, Psychometry, Telekinesis). Lore (01, by specialization) is on the hero sheet; the Keeper Rulebook lists it too, as an uncommon skill (p. 56, pp. 68-69), so the bot offers it under both rulesets (see "Specializations") | 35-36, 84, 271 | auto |
| 1.17 | Psychic skills need the Psychic Power talent, one psychic skill per talent; Lore needs the Lore talent; psychic powers suit a Mystic (archetype), an Occultist or a Yogi (occupations) | 20, 25, 33, 83-84, 86 | auto. A hero must choose one power on the Psychic Power talent before putting points in its skill (p. 25). This covers occupation, interest, archetype, package and quick-fire points and hand-entered values. The talent allows points only in the chosen power. Taking points off is never refused. A draft that holds such a value anyway (the talent removed or its power changed after the points, or an imported sheet) has it listed among what stops Finish, with **Take Psychic Power** or **Choose Psychic Power's power**, and cannot be finished until the talent names that skill or the value is brought back to 0. An imported sheet keeps the values as typed (fix FX16N: only the import's own writing of them; a new value given to the imported draft afterwards, by any route, is refused as on any draft, and so is a modern-only skill with the switch off); the editor's Imported sheet list names them, and Finish is refused as for any draft. On a finished hero the same talent check applies when a player adds or raises a value through `/character skill` or the editor. The Keeper can override it with `/keeper change` or **Change sheet**. The post warns if the talent is missing, unnamed or names a different power. Existing values stay visible and rollable. The player may lower or clear them, including setting them to 0. A roll can still earn an improvement on an existing positive value (docs/ROLLS.md, “Improvement”). Review still allows an unfunded power or a hero outside the routes of p. 86 and warns the Keeper. The Lore talent stays a note (it covers every Lore specialization) |
| 1.18 | Quick-fire creation: 90 in the core characteristic and 80, 70, 60, 60, 50, 50, 40 in the others; skill array 80, 70, 70, 60, 60, 50, 50, 50, 40 over eight occupation skills and Credit Rating; five other skills +20; then archetype points | 41 | assist (the characteristic array is a hint on the entry forms, and the draft editor's **Quick fire** form takes it: the core 90, the other seven each number once, refused in words otherwise (sweep P; docs/ROLLS.md "Point buy and quick fire"). Batch fifteen C, the skill step: a draft whose characteristics are that array now (read from the characteristics, however they were entered) takes its skills the quick-fire way on the Skill points step. **Quick-fire values** (in place of occupation points; the occupation formula does not apply) takes each skill's value, not points: 80, 70, 70, 60, 60, 50, 50, 50, 40, each once, on the occupation's skills and Credit Rating, kept as occupation points equal to the value less the base. A value used twice or not in the array, a skill not the occupation's, and a Credit Rating outside the occupation's range (in Review's words) are refused in words before anything is saved; Review and Finish list values not given. The value must exceed the skill's base for this character (**ours**). A refusal lists remaining values that raise this skill and empty skills that can take the proposed value. A zero clears a placement. A high base never spends a free value automatically. When none of the remaining values can raise any empty occupation skill, Review lists the unused values and explains why Finish allows them. Review suggests moving any old placement recorded at or below base (migration 141) and still counts it for Finish. Which step a draft on the array takes is a stored choice of the draft (fix FX15X, migration 134), never read from the shape of its points: a draft no skill point was ever written for takes the quick-fire step while it holds no occupation or interest points (a fresh quick-fire hero; **ours**), and every write of skill points keeps the step its screen showed then, so typing occupation points never switches it. A draft on the point budgets (one from before the step, one whose player placed points, one whose points were written while its characteristics were off the array) keeps them; its Skill points screen offers **Use the quick-fire values: clears the points placed**, one press, the only way to switch (fix FX15C). Where the occupation's Credit Rating range ends below 40 (Hobo 0-5), Credit Rating takes the 40's place at a value in its range and what it leaves of 40 is shared on top of the eight others' values; Review checks that all of it was shared unless a high base leaves a value unused (**ours**: the book says to share the excess, not how). Personal interest is five other skills at +20 each: the interest box with a budget of 100, a skill not at exactly +20 or an occupation skill refused; fewer than five is a note and Finish asks, as unspent points do. Archetype points as for any Pulp hero. Changing the occupation clears the values, and the occupation card says so before. The book offers the skill step only as part of quick-fire creation, so a draft with other characteristics keeps the point budgets. Lane B16 P2: a standard 7e draft made by quick fire takes the same step with its own book's numbers (docs/ROLLS.md "Point buy and quick fire"). Fix FX16 D: while the campaign's modern-game switch is off, an occupation skill that can take no value (Hacker's and Computer Programmer/Technician's Computer Use and Electronics; in Pulp, Electronics) is left out of the step's box, and as many values may stay ungiven; the Skill points screen says so, and Review asks only for the rest (**ours**)) |
| 1.19 | Optional: hit points (CON+SIZ)/10 for low pulp | 42 | auto (the book makes it a choice for the game: a campaign's `/keeper rules low_hp:` (off by default) decides it for the Pulp drafts made for that campaign at Finish, and Review says what Finish will set; the per-hero switch in Pulp options stays for drafts made for no campaign (a draft made for a Pulp campaign has the switch off, and its Pulp options panel says what Finish will set; fix run FX13P). A hero already finished keeps its own until a Keeper of a campaign it plays in applies the setting with `/keeper low_hp`, one participant at a time, posted where the command runs in the campaign's channel and logged in the history; the damage taken is kept across the change (ours, fix run FX13P: 20 of 24 becomes 8 of 12, and back again 20 of 24), never below 1 by this command (the post says when it stopped at 1; a hero at 0 stays at 0), and the new current hit points are logged as an ordinary hit-point change, so History and the rules that look for a later hit-point change see it. Sweep P. Fix run FXCLP: the draft's sheet, Review, its PDF and Finish read the hit points through one function, so the PDF holds the number the sheet shows) |
| 1.20 | Optional: number of talents 0, 1, 3 or (high pulp) 4 instead of 2 | 8, 42 | auto (per-hero setting in Pulp options, 0-4, default 2, drafts only; a draft made for a Pulp campaign follows the campaign's number at Review and Finish (see "Making a character for a campaign"); for any other hero the campaign's number is compared at join and shown as a note, not a block) |
| 1.21 | Spending level, cash and assets by Credit Rating | 35, 42; Keeper Rulebook 47 | auto for the amounts only. The Keeper interprets living standards. The same figures serve 1930s Pulp and 1920s games. The bot omits the modern-day column. See "The rest of the sheet". |
| 1.22 | Backstory tables (description, ideology, significant people, possessions, traits) | 38-41 | none |

### Specializations

The books split some skills by specialization (Keeper Rulebook p. 56; Pulp Cthulhu p. 36). The bot
names eight of them: Language (Other), Pilot, Survival, Lore, Art/Craft, Science, Fighting and Firearms,
and a ninth family, **Custom skill**, holds skills on no list (below). A specialization ("Language (French)")
is a skill like any other once it is saved: occupation points, interest points, archetype points, the
sheet, the creation panel and `/check` all treat it as one, and every player is offered the ones in use.

- **Typing a name.** In a command or a sheet field, use the full name, such as
  `Survival (Desert)`. A points line adds the amount, as in `Survival (Desert): 20`.
  In Choices and the creation menus’ **Type another…** boxes, the heading already tells
  you the family. Enter `Desert`, `Survival (Desert)`, `Survival: Desert` or `Survival - Desert`.
  The heading ignores case and accepts round or square brackets, including full-width pairs.
  A saved label wins first. Otherwise only the box’s own heading in those forms comes off.
  For example, `Survival Desert` stays a two-word label. Leaving the preset alone keeps
  the pick. The 24-character limit applies to the label alone.
- **When one exists.** Choosing or typing a name on a naming screen saves nothing by itself. The
  specialization is created by the same save as the first thing that uses it: the occupation pick,
  the points, or a value set with `/character skill` or the sheet's **Skill** form. A form that is
  refused (points that are not a number, a budget overspent) or a screen left without saving leaves
  nothing behind. When the last use goes (a pick changed or cleared, points taken back to 0 or
  returned, a hand-entered value removed, the investigator deleted, archetype points dropped by a
  change of archetype), the specialization goes in the same save. A use is a pick, points or a value
  held by any investigator; old rolls keep their own text and do not count.
- **Which names are the same.** Two names are the same specialization when they match after
  ignoring letter case, full-width forms, spaces and punctuation between words, and accents on Latin,
  Greek and Cyrillic letters: French, FRENCH and Ｆｒｅｎｃｈ are one; Français and Francais are one;
  Ancient Greek and ancient-greek are one; Ελληνικά and Ελληνικα are one. Marks on letters of other
  scripts change the word, so they are kept: ガ and カ, or กิน and กน, are two names. Letters that are
  distinct letters, not marked ones (Ø and O, ı and i), stay distinct. The spelling kept is the
  first one saved, exactly as typed except that spaces at the ends are dropped and a run of spaces
  (or a tab) becomes one; letter case is never changed. The same rule finds a specialization typed
  in `/check`, `/character skill` or any other command in any matching spelling, with the family's
  English or Chinese name ("外语 (French)"), and no spelling of a specialization reaches another skill.
- **Names refused, with the reason:** more than 24 characters; more than one line; invisible
  characters anywhere in the name (zero-width spaces, direction marks, control characters, and the
  letters that show nothing: the Hangul fillers and the blank braille pattern); no letter or digit at
  all ("!!!"); the characters `* _ ~ | > # @ :`, backticks or brackets; and a name that matches, by the
  rule above, a name of another skill: "Own", "Ówn" and "Own." in Language are refused because
  Language(Own) is Own Language, and "Foreign" in any spelling because Language(Foreign) is the
  family's own skill. A name in another script works.
- **Limit.** A family holds at most 200 specializations in use at once.
- **Untrained, by `/check`** (sweep O; Keeper Rulebook pp. 54, 66-67). `/check Survival (Sea)` for a specialization
  no sheet holds rolls at its family's base (Survival 10, Language and Pilot 01, Art/Craft 05, Science 01), the same
  whether or not another player holds it. The check makes the definition, which nothing uses, so a later save may
  tidy it away; an improvement tick on that roll names it again. Fighting and Firearms specializations, and custom
  skills, have no family base (their base is given when one is named), so an unnamed one is still an unknown skill.
- **Occupation weapon skills** (Keeper Rulebook p. 36, Investigator Handbook pp. 50, 90, Pulp pp. 24–34).
  When the occupation gives Fighting or Firearms without a specialty, select one or more in that family.
  They fill one group together. An either/or choice still takes just one side. An explicitly named skill stays
  specific. Spend occupation points on each selected skill separately. In quick fire each placement uses one
  of the existing values, even when two go to the same family (our reading of Keeper p. 48 and Pulp p. 41).
- **Talents on a named Fighting or Firearms specialization** (sweep O; pp. 24-25). A talent part on every firearm
  skill of the catalogue (Night Vision's shooting, Beady Eye) or on every melee one (Outmaneuver) is on a
  specialization the player named in that family too ("Firearms (Air Rifle)", "Fighting (Bayonet)"); a part on one
  firearm only (Rapid Fire's handgun) is not.
- **Art/Craft, Science, Fighting, Firearms.** The catalogue's own members (Photography, Chemistry, Brawl,
  Handgun and the rest) stay single skills with their own names and bases; a named one ("Art/Craft (Pottery)",
  "Science (Linguistics)", "Fighting (Bayonet)", "Firearms (Crossbow)") joins them. A player may put points in
  any specialization, never in the family's own skill (Keeper Rulebook p. 54). A name that matches a member's
  name, alias or key by the rule above leads to that member: "photography" in Art/Craft is Photography, never a
  second skill. Wherever "any" of these is offered the family is offered too, as the way to name one: an
  occupation group that lists every member of the family (an "any Art/Craft" group), an archetype's
  "Fighting (any)" and the like, and the Interest picker; Fast Load's choice of firearm lists the hero's own
  Firearms specializations after the catalogue's. Bases: Art/Craft 05 (p. 58), Science 01 (p. 73). Fighting
  and Firearms have varying bases (p. 64), so the person naming a new one gives its base (0-99) in the same form
  (the naming form, the sheet's **Skill** form, or `/character skill`'s `base`); without one the name is
  refused. Ours: a definition is shared, so the first one saved sets the base for everyone, and a base typed
  later for a name already in use is ignored.
- **Custom skill: a skill on no list.** A player can add a skill of their own ("Etiquette", "Radio Operator")
  with a base (0-99; blank: 01, ours). It is shown under its bare name, with no family in front, and follows
  every rule of this section. A name that matches any skill already in the catalogue, an alias or a
  specialization in use leads to that skill ("spot hidden" is Spot Hidden). It is added where skills are
  added: **Custom skill** in the creation lists (Choices, Interest picker), and written in full as
  `Custom skill (Etiquette)` (or `自定义技能(Etiquette)`) in `/character skill` or the sheet's **Skill** form;
  once it exists, its bare name reaches it everywhere. A bare unknown name is refused with a hint to write it
  that way, so a typo does not make a new skill.
- **Own Language has a name.** The investigator's own language stays the one Language (Own) skill with its EDU
  base (p. 56); only its name is stored, per investigator: `/character skill skill:Language (Own) (English)`
  (or `母语(English)`, also in the sheet's **Skill** form, also during creation) names it, leaving the value as
  it is unless a value is given too. The sheet, the creation skills list, the `/character skill` reply and the
  `/check` title then read "Language(Own): English" ("母语：English"), and `/check English` rolls it for that
  investigator. A copy keeps the name. One language has one score (Keeper Rulebook pp. 66-67; sweep P): a Language
  (English) value, points or pick on an investigator whose own language is named English is refused in words (the
  sheet's forms) or stops Finish on Review (points and picks), pointing to Language (Own); naming the own language
  after a Language skill of that name is held is refused the same way. `/check Language (English)` (`外语(English)`,
  `Language (Own) (English)`, and the title's own form copied as shown, "Language(Own): English" or "母语：English": fix
  FX13Z) rolls Language (Own) for that investigator, and a tick by hand on that name ticks
  Language (Own): no roll, tick or development phase makes a second entry for the own language (fix run FX13P). An
  entry made that way before is named on the sheet's notes (the player's and the Keeper's) for the Keeper to clear; the
  bot does not delete it. A skill name written with other spacing or
  punctuation than the catalogue's ("Language (Own)", "Spot-Hidden") reaches the one skill whose name it matches.

- **Where a name is asked for.** One screen does it everywhere: a menu of the book's suggestions
  first, then the specializations in use (the hero's own first), at most 25, and **Type another…**
  for a new name. Ticking several family skills at once on the Choices step asks for each name in
  turn; the group is saved when the last one is named (**Save choices** is off on the naming screens
  until then). **Back** on any of those naming screens drops everything that tick did: the group shows
  what it held before the tick, nothing of the tick stays selected (the names already given in it
  included), and no **Save choices** is offered for part of it. Suggestions, names only: Pilot: Aircraft, Boat, Dirigible, Balloon
  (Keeper Rulebook pp. 71-72); Survival: Desert, Sea, Arctic (p. 77); Lore: Dream, Necronomicon,
  UFO, Vampire, Werewolf, Yaddithian (pp. 68-69); Language: none, since the book names the
  language (pp. 66-67).
- **Survival can be trained on its own.** This is a table choice for the bot. A fixed Survival
  slot starts with plain Survival. Leave it alone or choose a specialization instead. In a
  choice group or the interest picker, the menu offers both. Archetype and package points
  can also go directly to Survival where it is listed. Plain Survival and each named skill
  keep separate scores and improvement ticks. `/check Survival` uses the plain score.
- **Other families require a name for training.** Language (Foreign), Pilot and
  Lore stay in the lists as the way to name one; occupation, interest and archetype points on them,
  and a value above the base set with `/character skill` or the sheet's **Skill** form (drafts and
  finished investigators alike), are refused with a message to name the specialization. Points or a
  value already on one (from before) may be lowered, and Review notes them. `/check` on the
  family's own skill rolls its base, or, where the investigator still holds a value on it from before,
  that value (as lowered). `/character skill` takes a new specialization written in
  full ("Language (German)", "外语(German)"), so one learnt in play can be recorded, and its
  autocomplete offers the investigator's own. Left without a value it clears the skill back to its base
  (the receipt names it as it was stored).
- **Occupations.** For a family that requires a name, a fixed occupation slot (most often
  Language (Other)) requires a pick on the Choices step before Finish. The chosen specialization
  takes the occupation points. A family in a "choose" or "any" slot also offers a menu. One family may fill several slots with
  different specializations. Changing the named one returns its occupation points, as any changed
  pick does: the screen shows the points to be returned before **Save choices** (see "Confirmations"
  below).
  A hero may hold more languages than the occupation gives, on interest points.
- **Archetypes.** Where an archetype lists a family (Adventurer: Language, Pilot, Survival), the
  Archetype points screen lists the hero's specializations of it and an **Add** button to name
  another; any specialization of a listed family may take archetype points, and keeps them when the
  archetype or core changes to one that still lists the family.
- **Points boxes.** Each line shows this pool’s points followed by the current total from the base and
  all pools, for example `Spot Hidden: 0  # total 50`. Quick-fire keeps its assigned values (1.18).
  The box includes skills funded elsewhere that this pool can take. Interest excludes occupation
  skills in quick-fire. Edit the points or the total. If you change both, they must agree.
  The total needs a space before `#` or `＃`, then `total` or `合计`, a space and the number.
  This pool’s allocations come first, then skills funded elsewhere. The box counts any
  skills left out for space. They keep their points.
  When an archetype or experience package offers a skill with no named kind
  to list, one comment names the families that need a kind. Add a new line with the full
  name and points. A name chosen on a points screen stays there until you save points for it.
  On a Pulp hero's Skill points screen, **Review** turns blue when all pools are spent. With
  four boxes and the quick-fire switch, the step menu holds the **Experience package** shortcut.
- **Talents.** Linguist's bonus die applies to every Language specialization; the Lore talent
  unlocks every Lore specialization (item 1.17).
- **Lore under standard 7e.** A standard 7e investigator may take a Lore specialization; Review
  then notes that Lore is an uncommon skill needing the Keeper's agreement (Keeper Rulebook p. 56).
- **Lists.** General lists (Show all skills for nobody in particular, the skill counts in section 6)
  do not grow as players name specializations; the lists about one investigator (the creation
  panel, the Interest picker, the Archetype points screen, the `/check` and `/character skill`
  autocompletes) add that investigator's own, and other players' never take their places. A name is
  shown the same everywhere: the family part in the reader's language, the label as saved, on every
  screen, receipt and title, including the sheet, the `/check` title and the `/character skill`
  reply, whatever language the name was typed in. A receipt for a save that removed a specialization
  (its last use) still names it. In the English skills table a long name is shortened by its family
  ("Lang (Mandarin)", "Surv (Arctic)").
- **Confirmations.** A creation screen that shows a number of points and asks for a second press
  applies only those numbers: **Save choices** with points to be returned, the interest screen's
  **Confirm remove**, and Review's **Confirm: finish and lose N points**. Any change to the
  investigator made elsewhere in between (another panel or a command, whatever it changed) stops it:
  nothing is saved and the screen is drawn again as it is now, without the confirmation, so the next
  press asks again with the current numbers ("Out-of-date screens" below). A
  screen that has just removed a specialization (points taken to 0, a refused form) still knows its
  name, also after a visit to **Add skill** and **Back**, so its **Edit … again** button saves it
  again. An **Edit … again** button is offered only when pressing it can save: the skill is defined
  now, or the screen still carries the name to define it with the save; a screen drawn again after an
  out-of-date refusal carries no names, so it offers the button only for a skill still defined. A form
  opened on a specialization that is then removed from another panel is out of date.

### Out-of-date screens

The fork's own rule, not the book's. An investigator carries a revision number that every change to
it moves on, whatever made the change: a creation step, the sheet editor, a command, a Luck spend or
a Pulp action at the table, joining or leaving a campaign, and another investigator being made active
in its place in the same selection scope (this server's own choice, or the default everywhere: a server's
own choice made over a default leaves the default's investigator as it was, and its screens current). A talent part declared with `/check declare:` that pays Luck from the sheet is such a change:
sheet and creation screens open before it are out of date (one paid from a campaign's Luck, or costing
nothing, changes nothing of the investigator's). Each screen sends with its save the number its values were read at: the one it was
drawn from (a form: the one it was filled from when it opened). A screen that holds values not saved
yet (ticked choices, a name given on a naming screen, an arrangement being tried, a choice or a
confirmation waiting for its button) keeps the number those values came from while the player moves
around it, even when the move draws it again; only a screen read again from storage takes the new
number. Comparing the number comes first in every writer a screen reaches, before it checks the
investigator's present state, and in every form, before what was typed is judged, so an out-of-date
screen is told so and never gets another refusal first. Play and the Keeper's actions send no number
and may check their own input first. When the number has moved on, nothing is
saved and the player sees the current screen or, when that screen no longer applies, the sheet.
The new screen starts from storage. Characteristic refusals also show the unsaved entries for comparison.
With the same rolls, **Review my changes** lets the player compare the attempted arrangement with
the current sheet before deciding whether to save. A stale archetype choice reopens its preview when
available and still needs a core button press. Whether the investigator plays in a campaign in this channel (its HP, MP, SAN and Luck then
changed with `/adjust`, not the editor) is read from storage whenever the sheet editor, or a screen opened from it, is drawn,
never carried from an older editor. This covers every button and form that saves, on the creation steps, the sheet editor and
its panels, including the confirmations, and forms whose fields are filled in: an old form never
writes back values that were changed elsewhere. A command typed fresh (`/character skill`,
`/character occupation` and the others) and play (`/check` and its Luck button, the `/pulp`
actions) go ahead whatever changed; they keep their own checks. A change made through a campaign (the Keeper's
adjust and revert, `/adjust`, Luck spends and Pulp actions there) does not move the number: the sheet editor
offers no form for those values while the investigator plays (docs/CAMPAIGNS.md).

### Mixing rulesets in one campaign

A campaign plays one ruleset. An investigator of the other ruleset can join only when the Keeper
turns on `other_rulesets` (`/keeper rules`); a campaign cannot switch ruleset while active
participants play the other one unless that rule is on. With mixing allowed, each sheet's numbers
(hit points, skill bases) follow the investigator's own ruleset, while rolls and Luck spending
follow the campaign's rules; `/campaign info` says so. `/keeper rules` shows the "Other rulesets"
line only for a Pulp campaign or when the rule is on, so a plain standard 7e campaign reads as it
always did. Not from the book: this is the bot's rule.

### Making a character for a campaign

A Keeper usually has players build their investigators somewhere other than the campaign's own channel, so a
draft can be **made for a campaign**, and creation then follows that campaign's rules.

**Which campaign.** `/character create` has a `campaign` option (after `ruleset`), whose list offers "No campaign"
and the campaigns the player may make a character for here: the active campaigns with a channel linked in this
server, and the active campaigns the player is invited to or plays in (so it works in a direct message too). With no
option, the draft is made for this channel's campaign; else, when that list holds exactly one campaign, for it; else
for none. A value typed in the option instead of picked from the list is read in this order: "none" (any case) is No
campaign; then the number of a campaign in that list, with or without "#" (the list shows it as "(#3)"); then the
name of exactly one campaign in that list, in any case. So a campaign named "none", or named with the number of
another campaign in the list, is reached by picking it from the list; a value that is none of these is refused as a
campaign that cannot be chosen here. A campaign archived or gone by the time the form is sent leaves
the draft made for no campaign, and the message after creation says so. The ruleset is the `ruleset` option, else the campaign's, else the default; a `ruleset` the campaign does
not take (another ruleset, and `other_rulesets` is off) is replaced by the campaign's: the form opens, the
investigator is made with the campaign's ruleset for that campaign, and the message after creation adds a line saying
which ruleset was asked for and that an investigator of it is made with "No campaign" or for a campaign that takes it
(the owner's decision). If that campaign closes before the form is sent, the investigator still has the ruleset decided
at the command, and the line says the **Rules** (7e) or **Switch** (Pulp options) control changes it. The
message after creation names the campaign and its cap (or says there is none, and that there are several to choose
from when there are). On a draft, the **Campaign** button (sheet editor, and Pulp options) opens a small screen to
choose another campaign or none; it changes no ruleset, and says so when the campaign plays the other one (the
**Rules** / **Switch** controls do that, clearing what they clear). The button is there only when the draft is made
for a campaign or the player has one to choose here: a player with no campaign sees the screens as before. The
screen's list holds the draft's own campaign, selected, whenever the player may choose it there (otherwise the screen
says it is not among them, and choosing another replaces it), and says how many it leaves out when there are more
than it can show; its **Back** returns to where it was opened, or to the sheet editor when that place is gone (Pulp
options after a switch to 7e elsewhere). A finished investigator keeps the campaign it was
made for; the sheet names it in any channel.

**What creation follows.** The campaign's rules are read each time they are used, never copied onto the
investigator: a change by the Keeper shows on the player's next screen. A campaign that is archived, or gone, counts
as no campaign.

- *The cap on starting skills.* An optional rule from the Keeper Rulebook (p. 48): the Keeper may limit how high a
  skill can start. `/keeper rules skill_cap:` sets it, from 30 to 200, or 0 for no cap. It is on by default at 80,
  for every campaign including those made before it existed; 80 is the owner's choice, not the book's example. A skill
  is over the cap when it has points (occupation, interest, archetype or package) and its base plus all its points is above the
  cap. Two exemptions, readings of ours: a skill with no points is never over it, whatever its base (Language (Own)
  starts at EDU); and Credit Rating follows its occupation's range instead. Cthulhu Mythos keeps its own rule, and a
  specialization is a skill like any other. A point entry that would leave a skill over the cap is refused, naming the
  skill, the value, the cap and the campaign, unless it lowers that skill's points (a Keeper who lowers the cap leaves
  players able to spend down); at Review the skills over the cap are one error that blocks Finish, naming the cap,
  the campaign and up to 8 of the skills with their values, then how many more. The cap sits beside
  the per-ruleset maximum (99 for 7e, 200 for Pulp), which is unchanged; no campaign, or a cap of 0, means no cap.
  Values typed by hand and finished investigators are not capped: the cap is a creation rule. When a finished hero
  joins a campaign, skills above both the campaign's cap and their base (Credit Rating and Cthulhu Mythos excepted)
  are listed in a note that never blocks, also recorded with the join in the campaign history. Every such list names
  at most 8 skills, then how many more; the history line, which holds 200 characters, names as many as fit, then
  how many more.
- *The ruleset.* A draft whose ruleset the campaign does not take gets a Review warning (not an error) pointing to
  the ruleset switch and to the Campaign control. Kept with the finished hero's notes, it is worded without those
  controls, which a finished hero does not have.
- *The number of Pulp talents.* For a Pulp hero made for a Pulp campaign, the number of talents is the campaign's
  `talents` setting (item 1.20) instead of the hero's own; the Pulp options panel shows it as set by the campaign. At
  Finish the number in force becomes the hero's own setting, and from then on that stored number is the hero's,
  whatever the campaign says later (`/pulp table` random talents too; with 0 it says that nothing is rolled). The
  message after creation and the archetype preview give the number this draft takes. A hero holding more talents than
  the number in force (the Keeper lowered it, even to 0) can remove them on the Talents step: a choice that only
  removes is always accepted; one that adds is judged against the number, and while the hero holds more than the
  number the refusal says to take talents away first. On the Talents step an empty list's menu allows only what the
  number leaves after the other lists' talents, a list holding a talent is a tick list that can be emptied, and each
  press is judged by that rule against the sheet and number as they are when pressed. Once the number is reached the
  lists holding none are greyed with the reason; above the number the step says how many to untick before an empty
  list opens. At 0 the step asks for no choice. Since sweep O the campaign's
  number binds a guided, basic or imported draft. Finish reads the current count even after a warning.
  Too many creation talents stop Finish. The message names them and says how many to drop.
  Fewer stop Finish too, at every number: the campaign's number is exactly the talents a hero takes at creation, 0
  meaning none (batch fifteen C, the owner's decision; the book gives two as standard, one or none for low pulp and
  three for high pulp, pp. 8, 42, and reading each as exact is **ours**). Talents a Keeper grants later in play are not
  creation and are not counted. When the Keeper changes the number,
  `/keeper rules` names the finished heroes playing in the campaign that hold more creation talents than the new
  number; the bot removes none.

Every creation step's footer names the campaign and its cap. The skill-point help says the cap in place of "Max 99"
for a Pulp draft, and for a 7e draft when the cap is below 99 (a 7e cap of 99 or more leaves "Max 99", which is the
limit in force).

### What stops Finish whatever the method, and the occupation on the sheet

Sweep P, both rulesets, a basic sheet too:

- **CON 0 or a starting Sanity of 0 stops Finish** (Keeper Rulebook p. 37: CON 0 is dead; p. 156 and Pulp Cthulhu
  p. 74: Sanity 0 is permanent insanity). The starting Sanity is the one Finish stores, POW less what the experience
  package takes, whatever current Sanity was typed; a current Sanity of 0 stops it too (fix run FX13P). Review lists it first with a button to the screen that fixes it (the
  characteristics, or the experience package that took the Sanity), and Finish refuses with the same words. In play
  (closing sweep P): a change that leaves a participant's CON at 0, the Keeper's `/keeper change` or the player's own
  sheet edit, says CON 0 is death (Keeper Rulebook p. 37) and sets the *Dead* mark the wound rules use (once, the
  wound rules' mark in both rulesets); a mistaken change is corrected by setting CON back and then reverting in History the *Dead* line first, then the
  removal of *Dying* if the change made one, then any hit points it lowered (**ours**: the bot does not take the mark
  off when CON rises again; removing *Dead* on the Console instead leaves a replaced *Dying* gone). Fix run FXCLP: the mark is set by the
  killing hit's own writer, so it replaces what a killing hit replaces (Dying; in standard 7e Stabilised too; an
  Unconscious mark stays beside it, as after a killing hit). While CON is 0 (read from the sheet now) nothing brings
  the investigator back: a History revert that would raise hit points or take *Dead* away, a hit point gain by
  `/adjust`, `/keeper adjust` or the Console, a Pulp action that gives hit points, Avoiding Certain Death, a 7e
  week's recovery roll and removing *Dead* on the Console are each refused in words that say to set CON back first
  (**ours**: refused, not repaired). It is
  passed only by changing the numbers (ours: the bot has no Keeper's word to take during a draft; a Keeper who wants
  such a hero sets Sanity after the join with `/keeper adjust`, which marks it). A hero that joins a campaign, or is
  approved into it, at Sanity 0 (one finished before this, or brought to 0 on the personal sheet) gets *Permanently
  insane*, set by the bot once with the join as its cause, and the join notes and the campaign channel's join post say
  so and that the rest is the Keeper's call.
- **The occupation on the sheet** (Keeper Rulebook pp. 33, 36). The Bio text is the occupation's title; the catalogue
  occupation is the one whose rules were checked. Investigator autocomplete, `/character list`, Review, the sheet
  (the player's and the Keeper's) and the PDF show
  the catalogue name in the reader's language while the title is blank or one of that occupation's names, and
  otherwise both: "Sky pirate (rules: Author [Pulp])". Choosing a catalogue occupation keeps a title the player typed
  (anything but the name of the occupation chosen before) and the reply says so; a blank title, or the old
  occupation's name, becomes the new occupation's. A title counts as typed only when it is not a name or alias of any
  built-in catalogue occupation, in either language, compared without case (ours, fix run FX13P): such a text shows
  the investigator's own occupation's current name, and is replaced like a blank one on a change of occupation. The
  one entry the data has renamed (Agency Detective, once Private Investigator) kept its old name as another entry's
  name, so this covers it; the stored text is never rewritten. In both-languages mode the title line is said once per
  language, each in its own language.

### Skills under each ruleset

The Pulp-only skills (the five psychic skills) exist only where Pulp is in force; Lore is offered
under both rulesets (item 1.16). The skills of modern-day games only (Keeper Rulebook p. 56: Computer Use and
Electronics; Pulp keeps Computer Use for its 1930s machines, pp. 35-36, so in Pulp only Electronics) are offered only
where a campaign has the modern-game switch on or the sheet already holds the skill above base (docs/CAMPAIGNS.md section 5). `/check`
and its autocomplete resolve skill names under the rolling investigator's ruleset; with no
investigator, under the campaign's ruleset in a campaign channel, otherwise the default ruleset. A
standard 7e user typing a Pulp-only skill gets the usual unknown-skill answer.

### Rearranging rolled characteristics

Both rulesets. The Keeper Rulebook (p. 48) has an optional creation method in which the eight
results, five on 3D6 and three on 2D6+6, are placed on the characteristics as the player likes. The bot
offers this for its own rolls: after **Roll** on a draft, **Rearrange** on the sheet opens a
screen where two characteristics at a time trade numbers. Pick both together or submit one selection
at a time. Check that the numbers have swapped on the card, then press **Save**. **Back to sheet**
asks what to do with unsaved changes. **As rolled** resets the preview and **Undo reset** brings
the swaps back while that screen is open.

One limit applies. It is the owner's house rule, not from a book: **a number can come to the
characteristics rolled on weaker dice from stronger dice only in exchange for a number at least as
high.** The dice rank 3D6 (STR, CON, DEX, APP, POW), then 2D6+6 (SIZ, INT, EDU), then for a Pulp hero the core
dice (item 1.3). For each rank below the top one, the characteristics on those dice or weaker ones are
compared as a group: what they rolled, highest first, against what they would hold, highest first, and
no entry may be higher than the roll beside it.

The same rule said as trades: two characteristics on the same dice can always trade; across dice, the
characteristic on the weaker dice must give up a number at least as high as the one it gets. An
arrangement is allowed exactly when such trades can reach it (the tests compare the two statements over
every arrangement of sample sets of rolls). In play:

- a 3D6 characteristic that rolled 80 can send its 80 up to SIZ in exchange for SIZ's 55; SIZ's 55
  cannot come down in exchange for a 3D6 roll of 30;
- the groups are judged, not single slots. After that 80-for-55 exchange the 55 may sit on any 3D6
  characteristic, including one that rolled 30, because the five 3D6 characteristics together gave up
  an 80 for it;
- a Pulp hero's core characteristic can take a higher roll from another characteristic and never ends
  below its own roll;
- SIZ, INT and EDU never end below 40, which also keeps the book's suggested floor for INT and SIZ;
- Luck is not part of it.

The owner's sentence speaks of two pools. Treating the Pulp core dice as a third rank in the same way is
ours, and it allows exchanges to chain: with a 3D6 roll of 90, SIZ at 40 and a core roll of 70, the 90
can become the core, the core's 70 can go to SIZ and the 40 to the 3D6 characteristic. SIZ then holds a
number from the core dice, but the 3D6 group holds 40 for its 90 and the seven characteristics below
the core dice hold 70 for that 90, so neither group is better off than it rolled.

The screen judges the finished arrangement, not the trades the player made, and shows a refused one
with the reason and Save disabled. Judging each trade by the dice a number came from and whatever sits in the
slot at that moment would let three trades put a 2D6+6 roll among the 3D6 characteristics for a lower
roll (pinned in `tests/test_arrangement.py`).

The bot remembers what it rolled (migration 101) and judges every arrangement against those dice, so
going back to the numbers as rolled is always possible. Rearranging is offered while the draft still
holds exactly the rolled numbers under the ruleset and core characteristic they were rolled for.

### Table outcomes

Luck spends, the Keeper's Luck recovery, `/pulp table`, `/pulp heal`, an applied `/pulp wound` and talent changes made in a
campaign channel are posted in that channel, where the Keeper sees them (a participant's `/check` and Pulp actions in a
campaign's channels are open to the Keeper: docs/CAMPAIGNS.md, "Rolls are open to the Keeper; private channels"). A campaign
whose stored rules still say rolls are private (a setting that no longer exists) is treated as public.
A confirmation is answered once: a second press of the same prompt shows the stored result and changes
nothing. The hero, campaign and any fixed price set by the Keeper must still match.
A payment uses current Luck. If the hero cannot afford it, nothing is spent.
An action costing all Luck uses the balance at confirmation and reports a changed price. The prompt says the result is posted in the channel. The history line of each Pulp
Luck event carries the outcome the Keeper acts on: the Sanity loss asked and the loss to apply (with
halving and Resilient points), the 1D6 or 1D6+1 and the hit points regained, the round stayed conscious, the talent used, and the recovery roll and gain. Long results (a
hero's talent list, a big recovery table) are sent in several messages rather than cut; the Keeper
Console's Pulp field, which cannot be split, lists the talents that fit and says how many more there
are. In bilingual mode, lines carrying English-only data (archetype and talent names and summaries,
table entries) are shown once, in English. If Discord refuses the public post, the player is told the
change was made and shown the result privately.

### Table results carried through

`/pulp table` takes an optional `investigator:`: a Keeper or assistant names a participant of the channel's campaign
(the list `/keeper adjust` gives); anyone else gets their own investigator there (naming another is refused); a Keeper
who names no one gets a plain result. The result names that investigator. What an entry sets in motion is data in
`data/pulp/tables.json` (our own words), shown and offered with the entry:

- **dice**: dice the entry names (a duration, an amount) are rolled when it comes up, after the table's die, and shown
  with the entry: every real-time bout's 1D10 rounds; Robbed, Battered, Significant People, Phobia and Mania (summary)
  1D10 hours; Blindness 1D6 rounds; Bleeding eyes 1D4 rounds; Withered hand 1D2 HP; Blood rain 1D6 rounds; Sudden
  aging 2D10 years and Power surge 1D10 POW and 1D10 SAN.
  Both summary tables use 1D10 hours when an entry leaves the duration open. The Keeper may change it
  (Keeper Rulebook pp. 158–159, 417 and Pulp pp. 74–76). This measures time away, separate from any lasting effects.
- **Apply to <name>** (Battered in both rulesets, Pulp Cthulhu p. 76 and Keeper Rulebook p. 159). History gives
  the HP at the onset of the insanity behind the bout. Apply halves that number, rounded down, with a minimum of
  1 HP (our reading). It names the basis and takes nothing if the investigator is already at or below that target.
  A repeat bout uses the insanity already in effect before the loss. A free table roll uses the newest active
  insanity mark when several are held (our reading). Apply uses current HP and refuses if the mark has been lifted or reverted.
  Reverting the HP line in History gives the Keeper a fresh **Apply** for that bout, with the original mark
  and fallback HP (migration 154).
  The same button handles Withered hand (HP loss) and Power surge (POW gain and SAN loss).
  Withered hand counts as an injury for treatment and can require a CON roll or cause a
  standard Major Wound. At zero HP the standard campaign asks the Keeper for a ruling.
  Battered and the loss of a temporary First Aid point are not injuries.
  In a campaign a Keeper applies these changes through the
  `/keeper adjust` writer. The post shows the result and History allows a revert. POW goes through the sheet
  writer (up to 200 after creation) with a separate History entry. Outside a campaign the player applies the change to their sheet and the change posts where they pressed the button.
- **Add as condition** (campaign only, the Keepers): a Keeper-panel condition from the entry and the rolled duration
  ("Rage, 5 rounds", "Blinded, 4 rounds"); for a phobia or mania the Keeper types which in a one-line form
  ("Phobia: spiders"; fix FX13S, ours: a phobia or mania outlasts the bout, so its condition carries no bout length). Either bout's Amnesia offers
  no such button: in a campaign the bot sets its own condition ("Talents suspended", below in "Talents in play").
- **Add <talent> to <name>**: an insane talent from the insane-talent table, or each random talent, added as
  `/pulp talent_add` adds it, pressed by the investigator's player.
- **Luck roll: Treasured Possession** (batch 16 S-7; Robbed, either ruleset's bout table, P p. 76, K p. 160): the
  investigator's player makes an ordinary Luck check from the result (refused for anyone else, or while another
  investigator is theirs there); its reading follows on the post (ours: a success, the possession was not taken; a
  failure, it was, for the Keeper to note), once. After a timeout or restart the player can
  press the original button to reopen an unrolled check.
- **Roll an insane talent (Keeper)** (batch 16 S-7, p. 75, at the Keeper's discretion): in a Pulp campaign, the post
  that says a Pulp hero is indefinitely insane (the loss's) or temporarily insane (the INT roll's reading) carries one
  line and this button for the Keepers; it rolls the insane-talent table about the hero as `/pulp table
  insane_talents` does, with its **Add** for the player. Both presses require the original Pulp hero, campaign,
  channel link and insanity to still be active under Pulp rules. A bout button also checks that its table still
  matches the campaign’s rules before rolling.
- **Roll the bout** (Insane recall, item 3.3): when a participant's roll with the declared talent fails, the roll
  carries **Roll the bout (real time)** and **Roll the bout (summary)** for the Keepers. Either rolls that bout table
  about the investigator (with its own next steps) and takes the talent's 1 SAN through the campaign's writer, with a
  history line keyed to the roll; once per roll (a pushed or replaced roll shares it). Sweep S: the button does all of
  the talent's failure (p. 77): it also makes a hero who held no insanity the bot set temporarily insane (1D10 hours,
  the condition set, keyed to that loss), and the roll's line tells the Keeper to take nothing by hand. Fix FX13S: that
  point is part of the bout just rolled (p. 77): its post offers no other bout, also when it is the loss that takes the
  day's total to a fifth (the indefinite insanity is set and said, its bout is this one), and no "another bout" line is
  logged for it. Only the latest result after a push, replacement or Luck can offer a bout. Success withdraws
  the offer. Once the Keeper rolls the bout or applies an insane talent’s injury, the whole chain is closed
  to pushes, replacements and Luck, including open menus (our order of play, Pulp Cthulhu pp. 60, 77).
  Old Pulp offers, including the bout, injury, Insane Constitution and fight controls, check the campaign’s
  current rules at the press. A change to standard 7e cancels those offers.
- **Bout results.** History and the question about whether a bout has ended show the table, result and its meaning.
- **Roll a phobia** / **Roll a mania**. Both rulesets offer a 1D100 roll on the Keeper Rulebook list (pp. 160–161)
  beside **Add as condition**. The result gives the name and a short meaning in English or Chinese,
  including alternative triggers or behaviours such as the two forms of Choreomania.
  Its own **Add as condition** saves the name without a duration. A late press after a timeout or
  restart reopens the bout's form. Enter the name shown on the roll. Both Add buttons share one
  answer. The roll itself can also be reopened until made. The Console lists the decision to
  add a condition and leaves out the optional roll. Conditions, History and roll reminders
  explain matching names, including earlier rolls. The Keeper can still enter a custom description. A
  phobia or mania added as a condition this way (rolled or typed) is posted with one line of what it does while the
  investigator is insane (Keeper Rulebook pp. 159, 162); the Keeper applies it. `/pulp table` also rolls either
  list, and the two standard 7e bout tables (item 3.8).
- In either ruleset, only while the participant holds a temporary, indefinite or permanent insanity mark,
  a campaign skill, characteristic or attack post names applicable conditions beginning with
  “Phobia”, “Mania”, “恐惧症”, “恐懼症”, “躁狂症” or “狂躁症”. A single reminder covers a combined check or a whole set of shots. The Keeper decides
  whether the trigger and the insanity rules call for one penalty die (Keeper Rulebook pp. 159–162). Fighting
  and fleeing are exceptions for phobias. We treat combat skills, weapon attacks, combat comparisons
  and Dodge as fighting or evasion. An ordinary opposed check can concern anything, so the reminder
  stays and the Keeper judges flight from context. A mania depends on the Keeper's prompt and whether the hero has
  indulged it or moved away. The bot adds no die. SAN, Luck and public reveals of concealed rolls omit the line.

Each button works once.

### Talent choices

Five talents mean nothing until the player says which, and ask for it when they are taken (the creation Talents
step, `/pulp talent_add`, a table result's **Add** button): Psychic Power the power (a menu of the five psychic
skills, with points allowed only in the chosen skill), Fast Load the firearm (a menu of
the Firearms skills), Lore the field (a menu of the names the naming screen offers, or typed and checked as that
screen checks it; nothing is defined until points go on it), Gadget and Animal Companion what it is (a one-line form,
up to 60 characters). What each talent asks for is data beside it (`"choice"` in `data/pulp/talents.json`); the
choice is kept in the talent's note, so a copy of the investigator keeps it. The list (`/pulp talents`), the sheet
and the talent lines show it ("Psychic Power: Telekinesis"), or "choice not made yet". A part marked `"chosen"` in
the data (Fast Load's reload, Psychic Power's magic-point cost; our reading) shows on a check of the chosen skill
only. Until a choice is made, Fast Load shows on every firearm and Psychic Power offers no payment.
`/pulp talents` and the Talents step carry a menu
to make or change a choice; a finished hero's change is written to the history of each active campaign it plays in
("talent choice") and posted when made there. A creation talent kept while the others change keeps its choice. The
lines a roll message builds from its recorded talent rows (the automatic die) name the talent without its choice.

On a finished hero, clear the old power’s skill points before changing the named power or removing Psychic
Power. A Keeper can use `/keeper change` with **Psychic Power** and the new power’s name. The post warns
when the previous skill keeps points. Existing sheets keep their scores (our reading of pp. 20, 25, 83–86).

### Talents in play

Every talent, pulp or insane, is a list of parts in the data (`data/pulp/talents.json`, and the insane
talents in `data/pulp/tables.json`): one part per effect that can be applied on its own. Each part is
**automatic** (the bot applies it), **manual** (the table applies it) or **creation** (it acts when the
hero is made). Every line that shows a talent's effect in play starts with one of two tags: 🤖 Auto (the
bot did this) or ✋ Manual (yours to apply); a talent with both kinds of part shows one line per part. The
tags appear on `/check` (the automatic die; one manual line per manual part on that subject, pulp and
insane; kept when Luck is spent on the roll), `/pulp talent_luck` (the bot takes the Luck; what the talent
then gives stays with the player), `/pulp wound`, `/pulp sanity` (the confirmation, a campaign's included, and
the receipt), `/pulp heal`, `/pulp recover`, the Keeper's Luck recovery table, the receipt of
`/pulp talent_add`, the results of `/pulp table` for the random talents and the insane talents (each talent part
by part, not its summary) and the Keeper's history and recent-changes lines for talent actions (a talent's Luck
spend, Resilient's points). `/pulp talents` lists each talent part by part with its tag (creation parts marked
"Creation") and the command where it is used, in messages that break only between talents (a talent too long
for one message repeats its heading); the sheet marks each talent with the tags its parts carry.
`/pulp reference` topics carry no tags: they describe general rules, none of which the bot applies.

- A manual part of a talent with a fixed Luck cost (Tough Guy's damage, Stout Constitution's halving, Iron
  Liver's drink, Resourceful's find...) says its cost and `/pulp talent_luck` wherever it is shown (the wound
  lines, the check lines, the list), so a benefit is never shown as free; the receipt of the payment itself
  does not repeat it.
- A manual part whose instruction changes one of the hero's resources (Insane skill augmentation's SAN: batch 15
  J-3, the bot takes the use's 1 SAN in a campaign, the further loss of a failed push stays the Keeper's; Resilient's
  SAN after the roll) says who changes it, as the Sanity and healing lines
  do: the Keeper when the hero is a participant of the campaign here (a roll whose Luck is the campaign's, or a
  `/pulp` command that resolved that campaign), the player otherwise, a Keeper's or an outsider's own hero rolling
  in a campaign channel included. Every surface takes this from one decision.
- Moments follow the book's uses (p. 25, pp. 26 and 77): Insane recall shows on EDU and Know rolls and on any
  skill roll (it is for remembering through any of them); Hardened shows on SAN rolls and at `/pulp sanity`,
  where the loss is settled. Resourceful's find shows on Luck rolls too (it replaces one). Iron Liver and the
  other paid benefits stay at `/pulp talent_luck` (Iron Liver spares the hero both the difficulty increase on skills and
  characteristics and the extra penalty die on all rolls at excessive intake, pp. 24, 73); the Keeper sets the drink's
  penalty on the affected roll.
  Insane appearance works directly on APP, Charm and Fast Talk and by agreement on other rolls where looks matter
  (p. 77). Quick Study, Alert, Quick Draw and the other situational parts have no moment (the bot does not know when a
  reading, an ambush or a combat order happens). Batch 15 J-3: Insane
  skill augmentation's roll is declared on any skill roll (`/check declare:`); which skill the Keeper agreed is not
  kept (section 7).
- Declare Insane constitution on CON, Insane language on the language skill, or Insane sense of direction on Luck
  with `/check declare:`.
  The bot adds nothing to the dice and records the declaration; the declared roll still shows the part's own
  line (its text and what the player does), and when the roll does not meet its required difficulty the
  consequence is shown for the Keeper. A part may carry its own effective skill (`versus` in the data; Insane
  language: 75, p. 77). Batch 16 S-6: the declared roll is made against that number instead of the skill, so its
  result, its consequence, Push, the improvement tick and the Luck price all follow it (French 30, rolled 75: a
  Regular success; French 80, rolled 78: a failure, with Push and the consequence, and no tick).

- A talent die the bot could not add says so under the manual tag: when the player set `talents:false`
  (the lines still show), or when the roll already has the most bonus dice allowed.
- An insane talent's roll benefit is never an automatic die: it is shown at its roll with its failure
  consequence, and after a failed roll the consequence is the emphasised line, worded as applying if the
  player invoked the talent and the failure stands. The lines that depend on the outcome are worked out from the
  roll each time the message is built: after Luck turns the roll into a success, no failure is emphasised.
- Our reading: the bot rolls a Know roll as EDU (`/check know` is EDU), so Photographic Memory's die is
  added to every EDU roll (p. 25).
- Sharp Witted's die is automatic on INT rolls and is not added to an Idea roll (p. 25): `/check` keeps the
  named roll the player typed (`idea` or `灵感` for INT, `know` or `知识` for EDU), and a part may list the
  named rolls it does not cover. Photographic Memory's die stays on every EDU roll, Know included.
- Quick Healer with a successful daily Medicine roll heals 4 (item 2.15, our reading).
- Mythos Knowledge awarded after creation raises Cthulhu Mythos to at least 10 and caps current SAN at
  the new maximum. Both `/keeper change` and `/pulp talent_add` check Mythos Hardened immediately when
  the option is on (Keeper Rulebook p. 169). Reverting the Keeper's award in History also undoes the
  mark it caused. Removing the talent in play leaves the skill and mark in place.
- The numbers a part's text states that the data also holds (Quick Healer's hit points a day, Lucky's die,
  Mythos Knowledge's 10, each fixed Luck cost) are checked against the data by the tests, as is the table below.

#### Talents suspended (Amnesia)

A bout of madness whose result is Amnesia (roll 1 on either table, pp. 75-76) about a hero playing in a campaign sets
a condition of the bot's own on that hero, **Talents suspended (N rounds)** or **Talents suspended (until a crisis)**
(`cocbot/pulp/amnesia.py`; a `bot_key` of migration 118, no new schema). It is set by every route that rolls a bout
about a participant: `/pulp table` (the Keeper naming a participant, or a participant about their own hero), **Roll the
bout** on an Insane recall roll, and the bout buttons of an INT roll's success. The post says what it means and how
it ends:

- real time (p. 75): for the rolled 1D10 rounds. The bot keeps no round clock: **Talents return** (a Keeper or the
  hero's player) removes the condition;
- summary (p. 76): until a crisis. **Crisis: Luck roll** (the hero's player) makes an ordinary Luck check, read once:
  a success removes the condition; a failure posts "try again after 1D10 = n rounds" (rolled and shown) and leaves
  the button.

The Keeper removes it by hand like any other condition (the Console's **Remove condition…**). It is shown on the
sheets and the Console with the other conditions, by its key in the reader's language. A later Amnesia replaces one
held (ours: the later bout's duration counts). While it is held:

- refused, in words naming Amnesia and how it ends: a talent declared on a roll (`/check declare:`), a talent
  applied after a roll (its button is not offered and a press is refused), `/pulp talent_luck` and a part with a
  Luck cost declared on a roll, Resilient's points at `/pulp sanity` and at a Sanity roll's **Reduce with Luck**,
  and Tough Guy's **Enter the damage** taking damage off (a receipt paid before the bout);
- not applied, and the post says why: the automatic talent die on `/check`, a concealed check and an opposed roll (a
  roll made while it was held says so on its message), Quick Healer's third hit point at `/pulp heal natural` and at
  the Keeper's **A day's rest**, and Lucky's die at Luck recovery;
- refused in the same words: a check of the power named by the hero's Psychic Power talent (nothing is rolled) and its
  **Pay the cost** (not offered on a roll made while it is held); pushing such a roll is refused the same way. A
  cost waiting for its **Roll CON** from a power used before the Amnesia is still paid (the power was used); one from
  a power used while it was held is refused.
- a push made while it is held is rolled as a first roll would be now: without the automatic talent die the first
  roll had.
- Only a Pulp hero in a Pulp campaign: a bout's Amnesia about a standard 7e investigator, or about anyone in a
  standard 7e campaign, sets nothing of the bot's; the post says so (by every route that rolls the bout, the bout
  buttons of a loss's post in a campaign that allows other rulesets too), words the result without pulp talents (the
  investigator forgets who they are) and keeps the plain **Add as condition**, which records it as *Amnesia*.
- A later Amnesia's post replaces the earlier one's suspension: the earlier post's button then says the talents are
  still suspended by the later bout, and how that one ends. Its buttons on a post that also carries others (the bout
  buttons of an insane hero) leave those alone, and each set of buttons keeps its own time on the post.
- Our reading: Amnesia takes the **pulp** talents (p. 75 names them); insane talents still act. Creation effects
  already on the sheet (a skill a talent raised, Mythos Knowledge's Cthulhu Mythos) stay.
- Not reached (section 7): the reminder lines of manual parts on `/pulp wound`.

#### Declaring a talent before the roll, applying one after it

A part whose effect is a bonus die, one difficulty level easier, or one penalty die fewer can be used by the
bot on a `/check`, in one of two ways (the owner's decision; the book gives no timing for either, pp. 26 and
77, so which way each part takes is our reading):

- **Declared before the roll**, with the `declare` option of `/check` (its list offers the hero's parts for
  the subject typed, one entry per effect; Scary, Shadow and Handy follow their own rule, below). A part with a cost or a risk can only be used this way: Master of
  Disguise's die, bought with 10 Luck, and every insane talent's roll benefit. Free parts can be declared too.
  The bot pays the Luck the way `/pulp talent_luck` does (the hero's Luck, logged the same way),
  applies the effect to the roll being made (a bonus die within the limit of two; a penalty die waived only
  when the roll has one; one step easier only above Regular; for a part where the Keeper picks the effect, see
  below) and records it with the roll, all in one step. A refusal (the talent not held, the
  part not usable on this subject, the effect impossible on this roll, not enough Luck, a campaign not under
  Pulp rules) rolls nothing and spends nothing, and is in the player's language; a typed value it repeats is cut
  short. The talent may be typed by its key or its name, as in every command that takes a talent as text
  (`/pulp talent_luck`, `/pulp talent_add`, `/pulp talent_remove`). The list leaves out what `/check` would
  refuse for a reason it already knows: nothing where the rules in force are not Pulp, and no part that costs
  Luck for a hero with no Luck in that channel (a Keeper's or an outsider's own hero in a campaign channel); the
  manual lines leave out their "declare it" hint in the same cases. A free bonus die counts with the other
  modifiers before the roll is capped at two (Keeper Rulebook p. 91). A paid die that cannot fit or costs more
  Luck than the hero has is refused before payment. Scary, Shadow and Handy follow the dice and difficulty
  already filled in, below. Whether the
  talent is held and the part usable is decided again inside the step that writes the roll. A roll made with Master of Disguise's die earns no improvement
  check. When a roll made with a declared insane talent does not meet its required difficulty, its consequence
  appears on the post with any rolled cost. A success shows none.
- **Applied after the roll**, with a button under the result, for the free parts with one effect (no cost, no
  risk; Scary, Shadow and Handy, whose parts have two, get no button: below). The
  roll is never changed: the bot writes a new roll, copied from the old one, with the change (a bonus die: one
  more tens die rolled and added, or, when the roll had penalty dice, the last one dropped; one penalty die
  fewer: the last tens die dropped; one step easier: the same dice, the required difficulty one step lower),
  and judges it by its dice as it would a fresh roll. Count the talent before limiting the dice to two.
  Going from three penalties to two keeps the same dice. The message then shows the new roll, the applied part
  (who applied it) and a new set of buttons. Only the player who rolled can press; the roll must be the hero's
  latest, within 30 minutes, with no Luck spent on it and not already replaced; a part is used once per chain
  of rolls. A replaced roll earns no improvement check and `/rolls` shows it as replaced; Luck can then be
  spent on the new roll as on any roll. A private campaign roll stored before private rolls ended for players
  (see section 7) keeps its replacement private too, logged for the Keeper like the first roll, with the same
  subject label.
- **The Keeper's-choice parts** (Scary, Shadow, Handy: one difficulty level easier or a bonus die, p. 26). The
  book leaves the choice between them to the Keeper. The owner's decision: these three are used before the roll
  only, and the Keeper picks the effect when they can. So such a part gets no button after the roll (the service
  refuses applying it then too), and the roll message says to name it in `declare` before the next roll. Named
  in `declare` (just the talent, `scary`, or talent and part, `scary:intimidate`; an effect may be added),
  it is settled before anything is rolled:
  - neither effect possible on this roll (a Regular roll already at two bonus dice): refused;
  - one possible (a Regular roll: only the bonus die; a roll already at two bonus dice: only easier): that
    effect, nobody is asked;
  - both possible: **the Keeper picks** when the roller plays in this channel's campaign, the campaign's rule
    says the Keeper picks (`/keeper rules talent_pick:`, `keeper` or `player`; `keeper` by default, also for
    campaigns made before the rule existed; a Pulp campaign's rules summary shows it). Otherwise the player names
    the effect in `declare`, as before (without one, the refusal lists both). A participant cannot hide a roll in
    the campaign's channels (`hidden:true` is refused there), so a request is never hidden.

  When the Keeper picks, `/check` rolls nothing and posts a request in the channel: who asks, the talent, the skill, the difficulty required, the bonus or penalty dice asked for (when
  not zero), and that a Keeper picks (an effect the player typed anyway is not used, and the request says so). The
  names in it are plain text: no message of the bot notifies anyone, so a hero named "@everyone" pings nobody. A
  Keeper or assistant of the campaign presses one of the effect buttons (anyone else is told only a Keeper can; it
  is checked on each press) and may press the other to change the pick until the roll is made. The roller has
  **Roll without the talent** and **Cancel** from the start, and **Roll with it** once a Keeper has picked; nobody
  else can press them. Each press takes its place in the request's line as soon as the bot receives it, before
  anything can hold it up, and is acknowledged to Discord at once. The presses on one request are then handled one at
  a time, in the order they arrived, each starting only once the one before it has finished (its answers included)
  and seeing what it left. A press that fails gives up its turn as it ends, but never before the presses ahead of it
  have finished, so it neither holds up the presses after it nor lets them jump ahead; one whose acknowledgement fails
  does nothing at all (also when Discord in fact took the acknowledgement: the presser then sees nothing more).
  - A request is for the campaign and the investigator it was made for. If, at a Keeper's pick or at either roll
    button, the channel is no longer that campaign's (unlinked, linked to another campaign, the campaign archived),
    or, at a roll button, the roller no longer plays that investigator there (they left, or joined again with
    another hero), nothing is rolled, whoever pressed is told why, and the request closes with a line saying it no
    longer applies; a new `/check` starts afresh.
  - The request fails closed. A roll, a Cancel, or a request found to no longer apply closes the request first and
    only then changes its message; if that change fails, the request is closed all the same. A pick, or a pick
    cleared because whoever made it is no longer a Keeper (below), counts only once the change of the message showing
    it has come back from Discord. If anything fails while the message is being redrawn, from drawing its buttons to
    Discord's answer, and whether or not Discord in fact showed the change, the request closes and nothing is rolled;
    whoever pressed is told privately, when that still works, that the request could not be updated and is closed,
    and to start a new `/check`. So after any failed change of its message, the request is closed.
  - **Roll with it** checks the displayed effect and picker against the latest stored choice. If another copy
    changed the choice, the bot rolls nothing and shows the current pick for the player to confirm.
    If whoever picked is no longer a Keeper or assistant of the campaign, nothing is rolled, the pick is cleared and
    the request waits for a Keeper again.
  - Otherwise the roll goes through `/check` itself with the options asked, planned again at that moment: the
    hero's values and talents and the campaign's rules (who picks) are as they are then, so a talent lost or an
    effect no longer possible is refused and the request stays open. It carries the effect picked, is recorded as
    declared, and is made once (a second press makes no second roll). The roll turns the request into the roll's
    result message, with its usual buttons. A roll confirmed from a private recovery reply is posted in the
    campaign channel with those same buttons. Cancel rolls nothing.
  - A roll press that fails, from its first reading of the database to its last answer, otherwise than by one of
    these refusals (the database failing, say, or Discord not taking the result) closes the request, since the
    roll may already be recorded (a failure before the roll closes it too, with nothing rolled): no later press on it
    rolls or cancels, and the roller is told that something failed, that the roll may have been recorded, and to
    look at `/rolls` and start a new `/check` if needed. That warning is sent once: if it fails too, the request
    stays closed. Either way `/rolls` shows the player whether the roll was made. A refusal
    whose private answer does not reach the presser leaves the request as it was; when a public change came before
    that answer and landed (the line that the request no longer applies, a pick cleared), the change stands and only
    the explanation is lost. A request never makes a second roll.
  - The request and the Keeper's pick survive a restart. Rolling or cancelling settles every copy.
    A pick on a private copy posts the choice and **Roll with it** in the channel.
    The request ends 30 minutes after posting. Recovering it does not extend that window.
  The `declare` list shows one entry for such a part where the Keeper picks ("the Keeper picks the effect"),
  the two effects where the player does, and the one effect where only one is possible, read from the
  options already filled in (a difficulty given after `declare` is not seen by the list).
- Where a talent has two parts a player chooses between (Night Vision, Beady Eye), each part has a short label
  of ours; the buttons, the `declare` list and `/rolls` show it.

Our reading: the automatic talent die stays at most one per roll; a declared or applied effect comes in
addition to it, within the limit of two dice. A declared die is counted before the automatic one, so at the
limit it is the automatic die that is not added (the line says so).

What is recorded: every talent part that acted on a roll, automatic, declared or applied (and an automatic
die the bot could not add), is stored with the roll it acted on, with the Luck paid and, for an applied part,
the roll it replaced. The roll message, its update after a Luck spend, and `/rolls` (a Talents field with
these rows and the link between a roll and its replacement, each row tagged 🤖 Auto or ✋ Manual like every
other surface, and said once in bilingual mode) read them; the improvement check reads them too. The Keeper's
history line for a private roll (one stored before private rolls ended for players, section 7) adds, from the same rows, each part declared on it and, for a replacement, the part
applied and the roll it replaces, each tagged. It is worked out when the Keeper opens the history, on the roll as it
stands then, with the same decision as the player's message: a consequence is shown for the Keeper to apply exactly
when the player's message for that roll shows it (after a Luck spend, and judged against a part's own number such as
Insane language's 75). A roll that was replaced keeps its own result and declared parts as history but says which
roll replaced it and gives no instruction; the roll that replaced it carries the consequence of a part declared on
the earlier roll when it is still due.
Manual lines for parts not used are worked out when the message is built: a part with a button says to press
it if it applies, a part that must be declared names the `declare` option, any other part keeps what the
player does by hand. The Master of Disguise die can still be paid for with `/pulp talent_luck` away from a
roll; the bot then adds no die, and the table applies it.

| Talent | Part (our words) | Tag | Where | Status |
|---|---|---|---|---|
| Keen Vision (p. 24) | Bonus die on Spot Hidden rolls. | automatic | `/check` (spot hidden) | The bot applies it |
| Quick Healer (p. 24) | A day of natural healing gives 3 hit points instead of 2 (4 with a successful Medicine roll that day, our reading). | automatic | `/pulp heal` | The bot applies it |
| Night Vision (p. 24) | In darkness, Spot Hidden rolls are one difficulty level easier. | manual | `/check` (spot hidden) | A button applies it after the roll (or `/check declare:` before it) |
| Night Vision (p. 24) | In darkness, shooting adds no penalty die for the dark. | manual | `/check` (every firearm) | A button applies it after the roll (or `/check declare:` before it) |
| Endurance (p. 24) | Bonus die on CON rolls, including the CON roll that sets speed in a chase. | automatic | `/check` (CON) | The bot applies it |
| Power Lifter (p. 24) | Bonus die on STR rolls made to lift things or people. | manual | `/check` (STR) | A button applies it after the roll (or `/check declare:` before it) |
| Iron Liver (p. 24) | The bot takes the 5 Luck and records the spend. | automatic | `/pulp talent_luck` | The bot applies it |
| Iron Liver (p. 24) | Heavy drinking puts no penalty on the hero's skill rolls. | manual | `/pulp talent_luck` | Shown, not applied; costs 5 Luck, paid with `/pulp talent_luck` |
| Stout Constitution (p. 24) | The bot takes the 10 Luck and records the spend. | automatic | `/pulp talent_luck` | The bot applies it |
| Stout Constitution (p. 24) | The damage and other effects of one poison or disease are halved. | manual | `/pulp talent_luck`, `/pulp wound` | Shown, not applied; costs 10 Luck, paid with `/pulp talent_luck` |
| Tough Guy (p. 24) | The bot takes the 10 Luck and records the spend. | automatic | `/pulp talent_luck` | The bot applies it |
| Tough Guy (p. 24) | Up to 5 points of the damage taken in one round of a fight are ignored. | manual | the hit's own post, `/pulp talent_luck`, `/pulp wound` | Costs 10 Luck. Batch 15, lane T: on the post of a hit to a hero holding it (a damage post before or after **Apply to…**, the public post of `/keeper adjust hp:-N`, `/adjust hp:-N`, a relative loss on the Console or `/pulp wound`), with no payment open **Tough Guy (10 Luck)**, with one open **Apply Tough Guy (N left)** and **End of Tough Guy round**. Paid or applied on a damage post before the Keeper's Apply, the payment is held for that post and its points come off at that post's Apply (fix run FX15T: not at another post's; a payment made with `/pulp talent_luck` at or after the attack roll and not yet held or drawn on anywhere comes off at the next Apply); after it, the hit's own hit-point lines are reverted (the History's revert, wound marks following) and the hit written again with the points off, in one transaction, refused in words while a later hit-point change of the hero stands or the hit was reverted. One payment takes off at most 5 in all, spread over the hero's hits until used up or ended (the owner's rule: no round clock); End gives up what is left. Fix run FX15T: a hit draws on one payment only: once it has, its post offers only what that payment has left (no buttons once it is used up or ended), never a new payment, and a hero has one payment open at a time (`/pulp talent_luck` is refused while one is). Each button acts on the payment it was drawn for and is refused in words, nothing written, when that is no longer what the post offers; at Confirm everything is read again and the Luck, the hold or the hit written again, and the use are one transaction (a hit applied while the confirmation was open is taken again). A post keeps every hit-point line its Apply wrote for the hero (a hit at 0's line too) and does not count them as a later change. A Keeper's History revert of a line Tough Guy wrote gives the points taken off that hit back to the payment while it is open, and the revert's post says so. `/pulp talent_luck` and its receipt's **Enter the damage** (0 to what is left) draw on the same payment; every use is recorded (migration 132). Fix run FX15Y: a payment or **Apply Tough Guy** confirmed on a post that was applied whole with none of its hits to the hero is refused in words and takes no Luck. Apply leaves a payment out while the hero's talents are suspended or the campaign does not play Pulp Cthulhu |
| Keen Hearing (p. 24) | Bonus die on Listen rolls. | automatic | `/check` (listen) | The bot applies it |
| Smooth Talker (p. 24) | Bonus die on Charm rolls. | automatic | `/check` (charm) | The bot applies it |
| Hardened (p. 25) | No Sanity loss from attacking other people or from seeing horrific injuries or the dead. | manual | `/check`, `/pulp sanity` (SAN) | Shown, not applied |
| Resilient (p. 25) | Luck cancels Sanity loss one point for one point; the bot takes the Luck and works out the smaller loss. | automatic | `/pulp sanity` | The bot applies it |
| Resilient (p. 25) | Used on the loss after the Sanity roll, not on the roll itself. | manual | `/check` (SAN) | Shown, not applied |
| Strong Willed (p. 25) | Bonus die on POW rolls. | automatic | `/check` (POW) | The bot applies it |
| Quick Study (p. 25) | Initial and Full Readings of Mythos tomes, and reading other books, take half the time. | manual | - | Shown, not applied |
| Linguist (p. 25) | Can tell which language is being spoken or written. | manual | `/check` (language foreign, language own) | Shown, not applied |
| Linguist (p. 25) | Bonus die on Language rolls (own and other languages). | automatic | `/check` (language foreign, language own) | The bot applies it |
| Arcane Insight (p. 25) | Learns spells in half the usual time. | manual | - | Shown, not applied |
| Arcane Insight (p. 25) | Bonus die on rolls to cast a spell. | manual | `/check` (POW) | A button applies it after the roll (or `/check declare:` before it) |
| Photographic Memory (p. 25) | Remembers many details of what the hero has seen or read. | manual | - | Shown, not applied |
| Photographic Memory (p. 25) | Bonus die on Know rolls (the bot counts every EDU roll as a Know roll). | automatic | `/check` (EDU) | The bot applies it |
| Lore (p. 25) | Knows one Lore specialization (for example Dream Lore); occupation or interest points go into it. | creation | - | Applied when the hero is made |
| Psychic Power (p. 25) | Gains one psychic skill (Clairvoyance, Divination, Medium, Psychometry or Telekinesis); skill points go into it. | creation | - | Applied when the hero is made |
| Psychic Power (p. 25) | Each use of the power costs magic points. | manual | `/check` (the named power only) | The check's **Pay the cost** button rolls the cost and lowers MP, after a failed roll too; a cost above the MP left goes to **Roll CON**: a success takes the rest from HP, a failure leaves the hero unconscious and MP at 0 (p. 83; MP at 0 on a failure is ours) (item 4.4) |
| Sharp Witted (p. 25) | Puts facts together quickly. | manual | - | Shown, not applied |
| Sharp Witted (p. 25) | Bonus die on INT rolls, but not on Idea rolls. | automatic | `/check` (INT) | The bot applies it (not on Idea rolls) |
| Alert (p. 25) | Cannot be caught by surprise in a fight. | manual | - | Shown, not applied |
| Heavy Hitter (p. 25) | The bot takes the 10 Luck and records the spend. | automatic | `/pulp talent_luck` | The bot applies it |
| Heavy Hitter (p. 25) | One more damage die, of the weapon's own type (1D3 unarmed, 1D6 for a sword...), on a melee hit. | manual | `/pulp talent_luck` | Costs 10 Luck, paid with `/pulp talent_luck`. Sweep D, fx13c: the payment belongs to one melee hit, named in the confirmation (the newest combat roll; refused in words before any Luck is taken when there is no melee hit to go to, it is already paid, or its damage is rolled); **Roll damage** on that hit adds one die of the weapon's first die's sides, and the post says whether Heavy Hitter was used (docs/ROLLS.md section 13); fx13y: given back, logged, when a tie broken with Luck or a Keeper's swap of the attacker takes the hit away before its damage is rolled |
| Fast Load (p. 25) | Pick one Firearms specialization for this talent. | creation | - | Applied when the hero is made |
| Fast Load (p. 25) | With that firearm, loading and shooting in one round adds no penalty die. | manual | `/check` (every firearm) | A button applies it after the roll (or `/check declare:` before it) |
| Nimble (p. 25) | Keeps the next action after diving for cover against firearms. | manual | `/check` (dodge) | Shown, not applied |
| Beady Eye (p. 25) | Aiming at a small (Build -2) target adds no penalty die. | manual | `/check` (every firearm) | A button applies it after the roll (or `/check declare:` before it) |
| Beady Eye (p. 25) | No penalty die when firing into a melee. | manual | `/check` (every firearm) | A button applies it after the roll (or `/check declare:` before it) |
| Outmaneuver (p. 25) | Counts as one Build higher when starting a combat maneuver. | manual | `/check` (every melee skill) | Shown, not applied |
| Rapid Attack (p. 25) | The bot takes the 10 Luck and records the spend. | automatic | `/pulp talent_luck` | The bot applies it |
| Rapid Attack (p. 25) | One more melee attack in this round. | manual | `/pulp talent_luck` | Shown, not applied; costs 10 Luck, paid with `/pulp talent_luck` |
| Fleet Footed (p. 25) | The bot takes the 10 Luck and records the spend. | automatic | `/pulp talent_luck` | The bot applies it |
| Fleet Footed (p. 25) | For one fight, foes get no outnumbering bonus against the hero in hand-to-hand fighting. | manual | `/pulp talent_luck` | Shown, not applied; costs 10 Luck, paid with `/pulp talent_luck` |
| Quick Draw (p. 25) | Gets the +50 DEX of a readied firearm in the DEX order without having it readied. | manual | - | Shown, not applied |
| Rapid Fire (p. 25) | No penalty die for firing several handgun shots in one round. | manual | `/check` (handgun) | A button applies it after the roll (or `/check declare:` before it). Sweep D: `/check shots:` takes no penalty die for a hero holding it; fx13c: not under standard 7e rules, while talents are suspended, or with `talents:False`, and the post says so |
| Scary (p. 26) | Intimidate rolls are one difficulty level easier or get a bonus die (picked before the roll). | manual | `/check` (intimidate) | Named before the roll with `/check declare:`; in a campaign whose rule says so the Keeper picks the effect (no button after the roll) |
| Gadget (p. 26) | Starts play with one weird science gadget. | creation | - | Applied when the hero is made |
| Gadget (p. 26) | Can also build weird science gadgets, where the Keeper allows them (p. 86). | manual | - | Shown, not applied |
| Lucky (p. 26) | Luck Recovery rolls regain 1D10 more Luck. | automatic | `/pulp recover`, `/keeper luck_recovery` | The bot applies it |
| Mythos Knowledge (p. 26) | Starts play with Cthulhu Mythos 10. | creation | - | Applied when the hero is made |
| Mythos Knowledge (p. 26) | Awarded later: Cthulhu Mythos rises to 10 if it is lower. | automatic | `/pulp talent_add` | The bot applies it |
| Mythos Knowledge (p. 26) | Awarded later: current SAN drops to the new maximum (99 minus Cthulhu Mythos) if it is above it. | automatic | `/pulp talent_add` | The bot applies it |
| Weird Science (p. 26) | Can build and repair weird science devices (p. 86). | manual | - | Shown, not applied |
| Shadow (p. 26) | Stealth rolls are one difficulty level easier or get a bonus die (picked before the roll). | manual | `/check` (stealth) | Named before the roll with `/check declare:`; in a campaign whose rule says so the Keeper picks the effect (no button after the roll) |
| Shadow (p. 26) | While unseen, can make two surprise attacks before being located. | manual | `/check` (stealth) | Shown, not applied |
| Handy (p. 26) | Operate Heavy Machinery, Electrical Repair and Mechanical Repair rolls are one difficulty level easier or get a bonus die (picked before the roll). | manual | `/check` (electrical repair, mechanical repair, operate heavy machinery) | Named before the roll with `/check declare:`; in a campaign whose rule says so the Keeper picks the effect (no button after the roll) |
| Animal Companion (p. 26) | Starts play with a loyal animal companion (a dog, a cat, a parrot...). | creation | - | Applied when the hero is made |
| Animal Companion (p. 26) | Bonus die on Animal Handling rolls. | automatic | `/check` (animal handling) | The bot applies it |
| Master of Disguise (p. 26) | The bot takes the 10 Luck and records the spend. | automatic | `/pulp talent_luck` | The bot applies it |
| Master of Disguise (p. 26) | Bonus die on one Disguise or Acting roll, bought with the 10 Luck. | manual | `/check`, `/pulp talent_luck` (disguise, acting) | Declared before the roll with `/check declare:`, then applied by the bot; the bot takes the 10 Luck then; no improvement check |
| Master of Disguise (p. 26) | Can throw their voice a long way, so it seems to come from somewhere else. | manual | - | Shown, not applied |
| Master of Disguise (p. 26) | Anyone trying to see through the disguise makes a Hard Spot Hidden or Psychology roll. | manual | - | Shown, not applied |
| Resourceful (p. 26) | The bot takes the 10 Luck and records the spend. | automatic | `/pulp talent_luck` | The bot applies it |
| Resourceful (p. 26) | Finds a useful piece of kit (a flashlight, rope, a weapon...) where the hero is, with no Luck roll. | manual | `/pulp talent_luck`, `/check` (LUCK) | Shown, not applied; costs 10 Luck, paid with `/pulp talent_luck` |
| Insane strength (insane, p. 77) | Bonus die on one STR roll. | manual | `/check` (STR) | Declare for the die. On failure the Keeper chooses a broken object or the injury rolled here (1D3 plus the hero's damage bonus). **Apply** takes the HP. |
| Insane dexterity (insane, p. 77) | Bonus die on one DEX roll. | manual | `/check` (DEX) | Declare for the die. On failure the Keeper chooses a broken object or the 1D4 injury rolled here. **Apply** takes the HP. |
| Insane power (insane, p. 77) | Bonus die on one POW roll. | manual | `/check` (POW) | Declare for the die. On failure the Keeper chooses fainting or a dangerously amplified effect. |
| Insane constitution (insane, p. 77) | When damage is taken, may roll CON to bear it: a success halves the damage. | manual | `/pulp wound`, `/check` (CON) | Choose **Roll CON** before a hit is saved. Failure leaves the full hit and rolls 1D3 rounds of incapacity. A wound preview has a separate **Apply**. |
| Insane appearance (insane, p. 77) | For one scene or meeting, bonus die on APP rolls and on rolls looks can sway (Charm, Fast Talk...). | manual | `/check` (skill or characteristic accepting dice) | Declare directly on APP, Charm or Fast Talk. Otherwise a campaign Keeper approves the die before the player rolls. On a personal roll the table judges whether looks matter. Failure brings a social setback chosen by the Keeper. |
| Insane recall (insane, p. 77) | Bonus die on an EDU, Know or skill roll to remember something the hero could once have heard or seen. | manual | `/check` (EDU, any skill) | Declare for the die. On failure the Keeper's **Roll the bout** takes 1 SAN and resolves the bout, including temporary insanity if needed. |
| Insane speed (insane, p. 77) | Bonus die on the CON roll that sets speed at the start of a chase: a success adds 1 to speed, an Extreme success 2. | manual | `/check` (CON) | Declare for the die. Failure rolls 1D3 as the minimum number of rounds without movement. |
| Insane driver (insane, p. 77) | Bonus die on every Drive roll for one chase. | manual | `/check` (drive auto) | Declare for the die. On failure the Keeper describes how the driver loses control. |
| Insane language (insane, p. 77) | For a short while, every modern language, or one archaic or Mythos language, at 75%: long enough for one conversation, one speech, or an initial reading of a tome. | manual | `/check` (language foreign) | Declare to check against 75. Failure rolls 1D6 days during which the new language displaces the hero's own. |
| Insane accuracy (insane, p. 77) | Bonus die on every Firearms roll until a shot misses or the gun is empty. | manual | `/check` (every firearm; one shot, `shots:`, `bullets:`) | Batch 16, lane T: declared before the roll with `/check declare:` on one shot, several shots or automatic fire, its die then carried by the bot onto each following Firearms roll of the hero until a shot misses or the counted gun is empty; the missed shot's **Stray shot damage** is rolled as an Extreme success ("Insane talents in a fight") |
| Insanely intimidating (insane, p. 78) | Bonus die on Intimidate rolls. | manual | `/check` (intimidate) | Declare for the die. On failure the Keeper chooses a violent outburst or humiliation. |
| Insanely hard to hit (insane, p. 78) | Bonus die on every Dodge roll this fight until one fails. | manual | `/check` (dodge; either side of an opposed roll) | Batch 16, lane T: declared before the roll (`/check declare:`, or the **Roll against** form's talent field), its die then carried by the bot onto each following Dodge of the hero until one fails; an attack that hit that failed Dodge has its damage rolled as an Extreme success ("Insane talents in a fight") |
| Insane sense of direction (insane, p. 78) | The Keeper tells the hero which way leads to a place or thing the player names. | manual | `/check` (LUCK) | Declare on Luck. On failure the Keeper puts danger along the route. |
| Insane understanding (insane, p. 78) | Once only: one specific question about the plot, answered honestly by the Keeper. | manual | - | On `/pulp talents`, after the Keeper answers at the table, the player or Keeper can use the button to remove the talent. A Keeper can revert the use in History unless a later change to that talent still stands. |
| Insane vision (insane, p. 78) | Bonus die on one Spot Hidden roll; for it, even total darkness counts as twilight. | manual | `/check` (spot hidden) | Declare for the die. On failure the Keeper chooses the rolled 1D10 rounds of blindness or an hour of delusions. |
| Insane hearing (insane, p. 78) | Bonus die on one Listen roll; the faintest sound can be picked out through any noise. | manual | `/check` (listen) | Declare for the die. On failure the Keeper chooses the rolled 1D10 minutes of deafness or an hour of auditory delusions. |
| Insane stealth (insane, p. 78) | Bonus die on one Stealth roll; the hero may even try to hide in plain sight. | manual | `/check` (stealth) | Declare for the die. On failure something breaks or the hero makes a racket. |
| Insane brutality (insane, p. 78) | Melee damage is rolled twice and the higher result kept. | manual | `/check` (every melee skill) | Sweep D: **Roll damage** on a melee hit rolls it twice and keeps the higher, showing both (docs/ROLLS.md section 13); fx13c: not on a roll made under standard 7e rules, said in a line |
| Insane brutality (insane, p. 78) | Once striking, the hero cannot stop until a killing blow, unless knocked out or talked down by someone who succeeds at a Hard roll of Charm, Fast Talk or Intimidate; only one person may try that each round. | manual | `/check` (every melee skill) | The Keeper runs the frenzy and any Hard social check after a hit. A miss has no separate cost. |
| Insane skill augmentation (insane, p. 78) | One skill (the player picks, the Keeper agrees) is widened by the Cthulhu Mythos, so its goals can be supernatural. | manual | - | Shown; the skill and the goal are agreed at the table (batch 15 J-3: the bot does not keep which skill is augmented, section 7) |
| Insane skill augmentation (insane, p. 78) | One roll is compared with a fifth of the skill and with Cthulhu Mythos: meeting one gives a partial or flawed result, meeting both the full goal. | manual | `/check` (any skill) | Batch 15 J-3 (pp. 78-79): declared before the roll with `/check declare:` (nothing changes on the dice); the roll's post compares its number as it stands (after any bonus or penalty die and any Luck) with a fifth of the skill (rounded down) and with the hero's Cthulhu Mythos, both saved when the roll was made and says which it met and what that means (neither; one: a partial or flawed result; both: the goal); the Keeper rules what the goal becomes |
| Insane skill augmentation (insane, p. 79) | A sane hero loses 1 SAN each time the skill is augmented; a failed pushed augmented roll costs at least 1D6 SAN. | manual | `/check` (any skill) | Batch 15 J-3: in a campaign the declared use takes 1 SAN off a hero who holds no insanity mark (temporary, indefinite or permanent) through `/adjust`'s writer, once per roll, logged and revertible, with the day's Sanity lines as for any loss; a hero holding one loses none, and the post says which. A push of the roll is the same use (no second point: ours); a failed push rolls 1D6 for the minimum additional SAN loss, which the Keeper enters. Fix FX15C: the point and what it sets (the day's indefinite insanity, permanent insanity at 0) are written before any Discord call (in `run_check` or the transaction for the run), so a failed send loses only the message. On a declared use "failed" means neither number met, whatever the skill's own result: Push is offered then and a failed push shows the loss (37 on Medicine 60 with Mythos 10 is a failure of the use). The post heading, roll history and all offers use the final verdict, including **Heavy Hitter**, **Heal** (offered, and read again at the press), the fatal choice on failed pushed First Aid or Medicine for a dying patient (p. 66, Keeper Rulebook p. 69), **Treat** and **Roll damage** (for an augmented shot in a run, see below). Luck is priced against the two numbers, the roll less a fifth of the skill or less Cthulhu Mythos (the lower meets both), not against the skill's levels (ours); the improvement tick follows the skill's own result, the book being silent on it (ours). Outside a campaign the bot holds no insanity marks, so the post says what a sane hero loses and the player takes it off (section 7) |

#### Resolving a failed declaration

The Keeper chooses between alternatives in the table above. The post rolls the possible cost even when the
Keeper can choose another outcome. On a combined check only the declared subject counts. Our reading is one
cost per declaration. A Push or after-roll talent keeps the same dice if the failure stands. A first failure on
the Push rolls the cost then. Luck that clears the failure removes the line and the damage button.
Once the Keeper applies the injury or rolls the Recall bout, even an open Luck menu refuses the change.
Reverting the injury in History reopens that failure with its original dice. The revert post offers **Apply**
and any Push, after-roll talent or Luck choices still available under the usual rules.

On a public campaign check **Apply** lets a Keeper charge the named hero once, using the normal HP change,
wound rules and history. An eligible hero can use **Tough Guy** on that hit (p. 24). Reducing or absorbing
the damage leaves the failure settled. History can undo any remaining injury.
Strength and Dexterity injuries bypass armour. Choosing the injury still offers Insane constitution
before taking HP. If the damage bonus is unknown, the
Keeper finishes the sum by hand. Outside a campaign the player enters any injury. The table tracks durations.

Insane constitution (p. 77) is offered on every hit, including a table injury and HP paid
for a psychic power (our reading). For the latter, the player chooses before the cost
check, or before changing a failed check. The resistance roll is made only if HP is due. The player or a Keeper chooses **Roll CON** or **Take it as it is** once. A success saves half
(rounded down, our reading), a failure saves the full hit and reports 1D3 rounds of incapacity.
For several hits applied together the choice covers the group, with a separate roll for each hit left
after armour and any prepaid Tough Guy reduction. A later CON roll to stay conscious is separate.
We count an MP shortfall paid from HP on a typed adjustment as a hit too (Keeper Rulebook p. 176,
Pulp pp. 66, 77). The talent has no exception for this damage. If the entry also deals HP damage,
one choice covers both hits, with the typed hit rolled first. A success against a one-point shortfall
leaves no wound. The available MP are still spent.

For a preview, `/pulp wound damage:8 apply:False` and **Roll CON** leave HP alone. **Apply** then saves
4 on success or 8 on failure. In a campaign a Keeper applies the failure. For a standalone
`/check CON declare:insane_constitution`, enter the final amount once with **Take it as it is**.
Never enter a saved hit again.

#### Insane talents in a fight

Batch 16, lane T (Pulp Cthulhu pp. 77-78; `cocbot/pulp/runs.py`, migration 139). Insane accuracy and Insanely hard to
hit give their bonus die not on one roll but on a run of them, so a declaration starts a **run**, kept with the rolls it
was used on; roll outcomes follow Luck. Migration 143 records Keeper rulings and explicit ends of fights and days.

- **Starting.** Insane accuracy is declared on a Firearms roll: one `/check`, `shots:` or `bullets:`. Insanely hard to hit is declared on a Dodge: a lone `/check`, `/check Dodge
  opposed:True`, or the **Roll against** form's third field (the talent's name or key). The roll's post says the run starts there. Declaring it while a run stands joins that run.
- **Carrying on.** Every following roll of the hero that the part names (any Firearms skill; Dodge), made through
  `/check`, a set of shots or volleys, a side of an opposed roll, a Keeper's request or a concealed check, gets the
  talent's bonus die from the bot, within the bot's limit of two dice, recorded as an automatic talent die; its post
  says "on since roll #n", and a set's post lists the shots or volleys that took it. Except while a ruling is
  pending, `talents:False` leaves a roll out. A combined roll always stays out (ours: one roll against two
  subjects is no Dodge or shot of the run; it takes no die and ends nothing); either post says the run goes on and the
  roll took no part in it. On automatic fire the run's die, like any bonus die, takes away one of a later volley's
  penalty dice before the penalty dice past two raise the difficulty (Keeper Rulebook p. 116; fix FX16T); every die is
  counted before the roll is held to the two-dice limit.
- **A set's shots** (fix FX16T). Every shot or volley of a set after the first one in the run belongs to its record,
  whether it took the die or not, so that after Luck on the set the first shot that still misses ends the run (its
  post's **Stray shot damage** moves to it). An empty magazine ends the run at the shot or volley that emptied it.
- **Ending.** Insane accuracy: at the first shot or volley that misses (a fumble too), or when the sheet's round count
  reaches 0 after a shot. Firing a one-round gun empties it even though the next shot needs no Reload press.
  If **Add to the sheet** later shows that an attack emptied the gun, the confirmation names the roll that ended the run. Dice already
  rolled stand. With a weapon picked, the missed roll's post or the set's carries **🎯 Stray shot damage: weapon** for the weapon's
  damage as for an Extreme success with an impale (p. 77 names it, a shotgun's shot too), posted with **Armour** and
  **Apply to…** for the Keeper to give to whoever it hit (p. 77: an ally or something of value; the Keeper says what).
  It is rolled once, by the roller or a Keeper, and only while that roll stands as the miss; after it, Luck on the roll
  is refused as after any damage. Without a weapon pick, including a concealed Keeper check, the Keeper decides
  what was hit and the table adds the weapon's maximum damage to one normal weapon damage roll by hand.
  Insanely hard to hit ends at the first Dodge that fails. When that Dodge answered an
  attack that hit, the comparison says so and the attacker's **Roll damage** is rolled as for an Extreme success,
  with a line saying why. **Roll NPC damage** does the same for a typed value.
- **Augmentation during a run** (pp. 77–79, our ruling). Declare Insane skill augmentation on a shot or Dodge,
  including either side of an opposed Dodge. On `shots:` or `bullets:` the declaration applies to the first shot or
  volley. Meeting both numbers counts as a hit or successful Dodge. Meeting neither means a miss with stray damage
  or a failed Dodge. For one number the campaign Keeper chooses **Hit** or **Miss** (Dodge succeeds or fails) once
  on the post. Until then the result and its damage wait. The bot records later shots, volleys and Dodges
  without the run die, even on separate posts. On a favourable ruling the first subsequent miss, empty gun
  or failed Dodge ends the corresponding run. The ruling names the roll. Use `/rolls roll:<id>` in the original
  channel for a pending ruling, **End of fight** or stray damage.
  On an opposed Dodge compare the successful Dodge against the attack as usual, with at least a Regular success.
  Long rulings continue in the next message. The last part carries the comparison buttons, with the hero
  and roll number on each run control.
  This combination requires a campaign so a Keeper can decide. Combat rolls cannot be pushed (Keeper Rulebook p. 85).
  Luck can reach both numbers before or after the decision, subject to the usual damage and timing limits.
  The skill and Mythos values stay fixed at declaration. Sheet changes cannot overturn a ruling.
- **Fight boundaries** (ours). The hero's player or a Keeper can press **End of fight** on an active run's post.
  This ends both runs for that hero in that campaign and announces it publicly. An old button cannot end a new
  fight. `/keeper day` ends every run in its campaign. A run applies across that campaign's channels only.
  A concealed check for a participant uses and can end only that campaign's run. Personal
  runs include rolls in a campaign channel where the hero does not participate. Only the player can end
  those runs. Joining later gives no campaign bonus from them. Three hours without a roll in the run ends it as a fallback.
  Luck can undo a miss until damage is rolled, but cannot reopen a fight or day. A jam ends nothing.
- **Standard 7e.** Talents are not in force: declaring either is refused as any talent is, and no run carries on.
- **The other insane talents in a fight** (checked by running): Insane brutality's two damage rolls follow any melee
  hit, an opposed one too (sweep D). Insane constitution is offered on the hit before it is saved.

### The rest of the sheet

The bot also supports the following parts of the paper sheet (migration 112).
`cocbot/characters/sheet_values.py` reads them and `cocbot/characters/sheet_edit.py` handles edits.

- **Pages.** The sheet has three pages, turned with buttons under it (`/character view`, the editor's **Story & gear**
  button, and the Keeper's sheet from `/keeper sheet` or the Console): **Sheet** (as before, plus money, the first
  three weapons, the fellow investigators and the portrait as its picture), **Backstory** (the ten boxes) and **Story
  & gear** (the player's story, pronouns, gear and possessions, every weapon). Each page stays within Discord's
  limits on its own. **More** flags shortened or omitted fields, including in the editor.
  The Keeper's first field is **Sanity today**.
  The other pages show backstory and gear. Improvement ticks have no continuation page.
- **Backstory.** Ten boxes, one paragraph each (at most 500 characters): personal description; ideology and beliefs;
  significant people; meaningful locations; treasured possessions; traits; injuries and scars; phobias and manias;
  tomes, spells and artifacts; strange entities met. Four forms edit them, two or three boxes each. "My story" is a
  longer free text (1,500), gear and possessions a list as text (800). The book's backstory tables (1.22) are not
  rolled.
- **Key connection** (Keeper Rulebook p. 45; Pulp Cthulhu pp. 38, 41, 69; sweep P, migration 126). The Backstory page's
  menu marks one filled box as the investigator's key connection, or none. The page shows it starred with a line
  naming it, the PDF's box starts with "* ", and Review notes once while none is marked (a note, never a stop). A box
  emptied later carries no mark. The mark is the box (ours: the book asks for one entry; the bot marks the box that
  holds it, not a part of its text). Self-help uses it (fix run FX13K): its button names the marked box, and a failure with it
  clears the mark ("Self-help in the development phase"). Closing sweep P: emptying the marked box clears the mark (the
  form's reply says so), so text written there later is not starred until it is chosen again; taking the mark off a
  finished investigator in a campaign (the menu's "none", or emptying its box) adds one reminder line: if the
  connection was lost in play, the player first gets a roll to save it and losing it calls for a Sanity roll, 1/1D6
  (Keeper Rulebook p. 45). Nothing is rolled or charged (**ours**: the bot cannot tell a loss from a correction). A
  draft gets no reminder. Batch 14, D-3: marking a key connection where none was marked, on a finished standard 7e
  investigator in a campaign, adds one line: a key connection lost in play is replaced through a later development
  phase's successful self-help with that backstory entry, or a Sanity roll of 01 (Keeper Rulebook p. 169). A reminder
  only, nothing refused (**ours**: the bot cannot tell a replacement from a first mark, so the line says "if"). A Pulp
  hero gets no such line.
- **Weapons.** Any number up to 20, each with a name, the skill it uses (one this investigator's ruleset offers),
  damage as text (`1D8+DB`), range, attacks, ammo and a malfunction number (1-100, and "00" is read as 100, as the
  Pulp table writes it: p. 257); attacks, ammo, malfunction, impales and (batch 15, lane A) the magazine's size share
  the form's last box, in that order. Sweep P: the parts
  are separated by `;` (also "；" and "|"), or by a slash with a space on at least one side (`1 / 6 / 100`, as
  before); a slash with no space beside it belongs to the value, as the weapon tables write attacks (`1/2`) and
  magazines (`20/30`), so `1/2 ; 1 ; 96` and `1/2 / 1 / 96` both give attacks 1/2, ammo 1, malfunction 96, and
  "1(3)", "1 or 2" and "Full auto" are kept as typed (an attacks text naming full auto makes the weapon automatic,
  section 13 of docs/ROLLS.md). A box with no separator is one value, except that unspaced slashes making three or
  more pieces (`1/6/100`) are refused as unclear, saying to use `;`. The edit form shows a weapon's parts again
  joined by " / " (or " ; " when a part holds a spaced slash), which reads back the same. Each is shown with the
  skill's value (the investigator's own, else the base) and its half and fifth.
- **Money** (Keeper Rulebook p. 47, the 1920s column; Pulp Cthulhu p. 42 gives the same figures for the 1930s): spending level, cash and assets
  follow Credit Rating (0: $0.50 cash and spending, no assets; 1-9: cash x1, assets x10, spending $2; 10-49: x2,
  x50, $10; 50-89: x5, x500, $50; 90-98: x20, x2000, $250; 99: $50,000, $5 million or more, $5,000). The player can
  type over cash and assets (they change in play); until then each says "from Credit Rating", and a blank box goes
  back to it. Spending level always follows Credit Rating.
- **Portrait and pronouns.** The portrait is an http(s) image link shown as the sheet's picture; the bot keeps only
  the link and never downloads or stores the image. Pronouns are edited on the same form and shown on the sheet.
- **Fellow investigators.** In a campaign, the sheet lists the other active participants' investigators.
- **Who may change it.** Only the owner, from any channel: none of it is HP, MP, Sanity or Luck, so a participant
  needs no campaign channel and nothing is written to the campaign's history. A saved copy (`/character copy`, the
  copy kept at Finish) takes all of it. The creation steps do not ask for any of it yet.

### Importing a filled-in sheet

Batch 16, lane I (`/character import`; `cocbot/export/sheet_import.py`, `apps/discord_bot/sheet/sheet_import_command.py`,
migration 133). The player attaches a filled-in copy of one of the two form-fillable sheets the bot fills on export
(standard 7e or Pulp Cthulhu). The import is the export's field map read backwards (`cocbot/export/sheet_pdf.py`:
the same fixed lines, named lines, check boxes, backstory boxes and flows), so the two cannot drift.

- **The file.** At most 8 MB (ours); a PDF; not encrypted; with the form fields of one of the two sheets. Anything else
  (a scan, a printed-to-PDF copy, another layout, a damaged file) is refused in words naming what is accepted. The bot
  reads the field values and occupation key from memory with pypdf. It never renders, runs or keeps the file.
  At most 1,500 fields and 4,000 characters per field are read. Reading stops after 30 seconds (ours).
  Which sheet it is (and so the ruleset) is decided by the fields only that sheet has, never by the file's name.
- **What comes across, into a new draft, through the writers the bot's own screens use** (so everything derived is
  derived by the bot): name and personal details; the characteristics and Luck as typed; current hit points, magic
  points and Sanity (fix run FX15I: a value that does not fit the draft yet, because a characteristic was not imported
  or the value is above the maximum, is kept with the import; Review lists it, and Finish writes it as typed if the
  corrected draft fits it and the player has not typed another; otherwise the line says what the sheet had and what
  the draft has; fix FX16N: magic points above the maximum are kept at Finish, up to the Keeper's ceiling of 999, and
  the line says they are above the maximum, Keeper Rulebook p. 176); every skill line's value (fixed lines at
  base follow the base, named specializations keep the name and value even at base) and its improvement tick; the own language's name; the
  weapons rows (fix run FX15I: a weapon whose name is a weapons list entry's takes the list's magazine size, impale
  and damage-bonus share for the sheet's ruleset; the sheet has no box for them, so the list match is the rule); the
  ten backstory boxes with the starred key connection, My story and gear (less the lines the export
  itself writes there: the marks line and the experience package line; fix run FX15I: the marks line is listed for
  the Keeper without creating marks from prose); cash and assets where they are not what
  Credit Rating gives; for Pulp the archetype and the talents with their choices (every talent as a creation talent, **ours**: the
  sheet does not say which were awarded later; an insane talent is listed for the Keeper, not imported).
  Talents set their starting values before skills are read. The bot then matches choices against the draft's
  skills, so Fast Load can name a custom Firearms specialisation on the sheet. A standard 7e sheet's
  characteristics already hold its age's effects, so the Age step is recorded as skipped (its own Skip).
- **Not imported, compared.** Maximum hit points and magic points, damage bonus, Build, Move, maximum and starting
  Sanity: the bot works them out, and a value the sheet prints otherwise is a warning ("the sheet says 15, the bot
  works out 12"). Halves and fifths that do not follow their value are one line. The Dodge and Language (Own) bases
  follow DEX and EDU; a value set below them is a warning.
- **Belief.** PDF metadata preserves current belief through import and Finish, including a Scholar who
  has converted. Without that information the import notes give the creation default and point the Keeper
  to `/keeper change` for corrections.
- **Occupation.** The export records the catalogue key in PDF metadata. A homebrew occupation uses its local
  entry ID to keep the owner's ID private. Import uses the hint only for a visible entry matching the field.
  Without a matching hint a Pulp hero takes the Pulp entry when both lists have the same name. The warning names
  both entries and explains how to switch. A hand-entered group heading such as Pilot or Photographer takes
  the exact entry with a warning. The command and search menu ask which entry instead (Handbook pp. 86–87).
- **Names typed by hand** go through the name matching the bot already has, English and Chinese: the occupation
  through the catalogue's (its names and the books' other names; a title the export wrote as "Title (rules:
  Occupation)" keeps the title), a skill through `/character skill`'s (a name on a family's line, Language, Art/Craft,
  Science, Pilot, Survival, Fighting, Firearms, is that family's specialization; lane B16 P2: read whole first, so
  "Psychology" on a Science line is Science (Psychology) and "Disguise" on an Art/Craft line Art/Craft (Disguise), as
  the export writes them; the bare name only when it is no specialization of that family and is a skill of that line's own), a talent through `/pulp talent`'s, the archetype by its name, a weapon's skill from the weapons list (an
  entry of that name, or every entry the name finds using one skill), else the name read as a skill's. What matches
  nothing is listed on the reply and on Review with what it was, where it was on the sheet and what to do; nothing is
  dropped silently and nothing is guessed. An archetype with a choice of core characteristic is not set (the sheet
  does not say which): the player chooses it. Fix run FX15I: an import writes nothing outside its own draft. A skill
  definition is shared (section "Specializations": one in use is offered to every player), so a specialization or
  custom skill the bot does not hold yet is not defined by an import: it is listed with its value, and the player
  adds it in Skill points (where `/character skill` defines it as it does for any draft). Occupations, talents,
  weapons and aliases are only matched, never added.
- **Improvement ticks** are kept with the import and set at Finish (a draft holds none), on the skills the
  investigator can hold. A ticked skill that was not imported (a name the bot does not hold) says it was ticked; if
  the player adds a skill of that name to the draft before Finish, Finish sets its tick too (fix FX15X). The sheet's starting Luck is kept as the investigator's starting Luck at Finish.
- **Warnings, not refusals** (the owner's decision). A sheet that breaks the creation rules imports as it is. Review
  says the draft was imported and lists each problem as a warning with a button to the screen that fixes it, read
  from the values as they stand (**ours**: an imported sheet's values were not bought with points, so the points
  checks read the values): the points above the skills' bases against the budgets (occupation, personal interest
  INT x 2 (Keeper Rulebook p. 36; Pulp Cthulhu p. 34) and, for Pulp, the archetype's), a standard skill over 99, a
  skill over the campaign's cap, Credit Rating outside the occupation's range, Cthulhu Mythos above its starting
  value; the creation check's own errors (talents, archetype) are warnings too, and the occupation's choices are not
  asked (they only matter when values are turned into points). The import's notes count as warnings. Without an
  occupation the points are not checked, and one line says so. The hand-entered values can still be turned into
  points from Review's menu. Fix run FX15X: a Pulp draft whose characteristics are the quick-fire array (with any
  core while the core is not chosen) is not judged by the budgets; one warning says its skill values were taken as
  they are and not checked (**ours**: Pulp Cthulhu p. 41 adds the archetype's points on top of the nine values and
  the five +20s, and a sheet does not say which points are which, so no reading of the values can say a quick-fire
  hero spent too much or too little); the quick-fire step's own checks, which read occupation and interest points an
  import does not hold, are not asked and are not kept as notes. A characteristic of 0 other than CON is a warning. The
  points warnings open Skill points with the values typed on the sheet listed (Skill points shows points, not
  hand-entered values); the Credit Rating warning first holds Credit Rating's typed value as points (Review's own
  Convert), so Skill points shows it and its form changes it.
- **Finish** stays possible with warnings, after one confirmation naming how many remain and listing them (cut with
  "and N more"; Review's Finish button, or the editor's for a draft without an occupation, whose 📥 Imported sheet
  field lists them too); the warnings left are kept as the creation notes the Keeper sees on
  the sheet, and the join's note names the import and how many it finished with. What stops every draft's Finish
  still stops it, including missing characteristics or Luck, CON 0, starting Sanity 0, a mismatch with the
  campaign’s creation talent count, a missing required archetype
  talent (1.9) and psychic skill points without the matching talent (1.17). An imported investigator is
  marked as such (migration 133), on its sheet while a draft and in the join's note.
- **All or nothing** (fix run FX15I). The import is one transaction: each writer's own refusal becomes a note and
  undoes only its own writes; anything else leaves nothing written, and the reply says the import stopped and nothing
  was kept. The stored record is bounded so it always fits its column: a printed derived value is kept to 60
  characters, and the last notes give way when there is no room, counted in one line Review shows.
- **No overwrite.** An import only ever makes a new draft. A name the player already uses gets " (imported)" after it,
  and the reply says so. Even an investigator already playing in a campaign keeps its own sheet and marks.
- **Status boxes.** The reply names the ticks saved with the draft. Major Wound, Unconscious, Dying, Temporary
  Insanity and Indefinite Insanity each travel once when ticked (see “Marks that travel”). Joining sets the marks
  that campaign uses and announces them. A Keeper can remove them on the Console. An imported Major Wound,
  including one added beside Dying in standard 7e, counts as having had its CON roll. We treat Unconscious at
  0 HP as the kind that clears on healing and otherwise leave it for the Keeper. The temporary insanity box
  gives no duration, so the bot shows it as unknown.
- **Said, never silent** (lane B16 P2, the owner's decision: import with a warning and the editor to fix it). The
  Talents box is read one talent a line; on a line, commas and semicolons separate talents only before a choice's
  colon, so "Gadget: Jet Pack, Lucky" is the Gadget with that choice, kept whole, and a warning names Lucky in case it
  was a talent of its own (**ours**). A weapons row with a value, damage or ammunition but no name is a warning naming
  the row. A name longer than the bot keeps (64 characters), or a box longer than the 4,000 read, is a warning with
  what was kept. A text the export ran over two boxes (My story, gear) is joined with a space (between two Chinese
  characters with nothing, as the export cuts such text anywhere). Once weapons are imported, one warning says the
  sheet has no box for armour, a magazine's size or impaling, to be set again on the editor's Weapons page (a list
  weapon still takes the list's). Filled fellow investigators' or players' names, and a spending level that is not
  the one Credit Rating gives, are each a warning that the box is not read. A round trip of the bot's own export
  (a Pulp hero and a standard investigator with specializations, a Gadget choice, weapons and long text, on the
  publisher's blank sheets) gives back every value once the draft is finished.

### Experience packages

The optional experienced-investigator packages of the standard game (Investigator Handbook pp. 61-62; data in
`data/experience_packages.json`, rules in `cocbot/characters/experience.py`, migration 115). The Pulp book does not
mention them: offering them to Pulp heroes as well is **ours**.

- **Taking one.** On the skill-point step, **Experience package** (also on Review) lists War (rank and file, or
  officer), Police, Organized crime, Medical and Mythos; an investigator takes at most one, or none. The age is
  checked when a package is taken (Police 25+, Organized crime 20+, Medical 30+; War names no number, so nothing is
  checked; Mythos none) and again on Review. A finished investigator cannot take one.
- **Sanity.** The package's roll (War 1D10+5, the others 1D10) is made the first time that package is taken on the
  investigator and kept: it is shown, re-opening the screen does not re-roll it, and taking the same package again
  (War's two kinds share it) reuses it. While current Sanity is still the starting value the loss is taken from it
  as it follows POW; a current Sanity already stored is lowered, and gets back what was taken when the package is
  dropped or changed.
- **Points.** The package's points (War 70, the others 60) are a fourth pool beside occupation, interest and
  archetype points, spent only on its skills and counted on Review (left unspent: a note, and Finish asks, as for the
  other pools); a skill's total and the campaign's cap count them like any points. The book settles the points of a
  higher EDU first; here the package's pool is simply its own, spent after the others. "One of" and "two of" choices
  (an officer's Charm, Persuade or Intimidate; Police's Handgun or Rifle/Shotgun and two of the talking skills;
  Organized crime's one talking skill; Medical's two Sciences) are kept by refusing
  points on more of the group's skills than it allows. **Ours:** a skill the package also lists on its own (Police's
  Intimidate) does not count against a group; Language (Other) and War's Survival take any specialization the
  investigator names; Organized crime allows multiple Fighting and Firearms specializations (our reading of
  Investigator Handbook pp. 50, 61).
- **Mythos.** A form takes the Cthulhu Mythos agreed with the Keeper (1-99; blank rolls the book's suggestion,
  1D10+5) and whether the investigator is a believer. The bot sets Cthulhu Mythos (higher than a talent's starting
  value only when it is higher: **ours**), Maximum Sanity falls with it, and a believer loses as much current Sanity.
  A Pulp Scholar starts as a non-believer (p. 21). The form says so in place of the question (item 1.10). Review counts
  Cthulhu Mythos as Finish writes it: the package's (or a talent's) value with an Occultist's elective points on top.
  A total above 99 stops Finish at Review with its parts and the maximum Sanity it would leave (99 minus Mythos,
  never below 0; fixes FX12B).
  Spells are the Keeper's call; the bot only says so.
- **Backstory and the note.** Review says what the package still asks of the backstory (an injury or scar, or a phobia
  or mania; Medical a phobia or mania; Mythos two of those or an entity met, and how the investigator knows of the
  Mythos), with a button to the backstory form: a reminder, never a block. The package, its Sanity roll and its note
  (which sights cost no Sanity) are on the player's and the Keeper's sheet and go with copies, and (sweep K) at the head
  of My Story on the sheet PDF. The Keeper's Sanity loss tool does not apply the note: its form shows the note in one
  line above the boxes, and the Keeper decides.
- **The Keeper's permission.** A campaign's rule `/keeper rules packages:` (allowed unless the Keeper turns it off)
  governs drafts made for it; a draft made for no campaign gets a Review line saying a package needs the Keeper's
  agreement. Joining (or being approved into) a campaign that does not allow packages is refused with the reason; a
  hero with one that joins is named with its package in the join notes.
- Changing or dropping a package returns its points and undoes its Sanity change. A change of occupation or ruleset
  keeps the package (a ruleset switch that drops the occupation takes every point, the package's too; closing sweep P:
  its confirmation lists each pool it clears with the points spent in it now, occupation, personal interest,
  experience package and archetype, and says the package itself stays taken). Sweep P
  (Investigator Handbook pp. 61-62): with package points spent, choosing another package or none first says what goes
  ("discards the 60 package points already spent: Law 60") with **Discard them and go on** and **Keep the package**,
  and, for a change, what happens to starting Sanity: the current package's cost is given back and the new one's
  taken (its kept roll, a roll still to make, or for the Mythos package only a believer's), or that it stays when
  both cost the same (`cocbot/characters/experience.py::swap_sanity`). With creation logging on, the campaign
  sees the package taken, replaced or dropped and the starting Sanity cost charged or removed, including
  when there was no cost. The total can reveal a single roll or a believer's Mythos value. The log gives
  no dice breakdown. An Age undo's line lists the hit points it gives back, as its panel does.
  Use **Edit Mythos answer** to reopen the form when Mythos is already selected.
  A Cthulhu Mythos entered by hand that the Mythos package replaced (a lower one) comes back as it was typed when
  that package is changed or dropped, and the reply says so; and after a change or a drop current Sanity is never
  above POW, so a Sanity typed while the package was held cannot end above POW less what the next package takes
  (ours: the give-back stops at POW).

## 2. Game system (chapter 4)

| # | Rule | Page | Status |
|---|---|---|---|
| 2.1 | Luck may adjust a skill or characteristic roll after it is made, 1 Luck per point, limited only by current Luck; a hero spends Luck only on their own rolls, not another hero's | 60 | auto (existing Luck flow, which spends only the roller's Luck; on by default in Pulp, and switching a campaign to Pulp turns it on unless the Keeper sets it in the same change) |
| 2.2 | It's Only a Scratch: 20 Luck for an immediate 1D6 hit points, not above maximum | 61 | assist (refused at maximum hit points) |
| 2.3 | Avoiding Certain Death: all Luck, needs at least 30; regain 1D6+1 hit points; Luck is 0 afterwards | 61, 67 | assist (the post says a Sanity roll follows and carries **Roll Sanity**, an ordinary SAN check; in a campaign the Keeper's **Sanity loss** follows as on any SAN check. Our reading: the near-death Sanity roll of 2.17 applies) |
| 2.4 | Ignore a melee weapon fumble or firearm malfunction: 10 Luck; the roll itself is unchanged and still fails | 61 | assist (a Pulp hero's fumbled Fighting or Firearms check carries **Ignore the fumble**, once, where the campaign allows it; the roll's message then says it was ignored. Lane Wn: `/pulp shrug_fumble` typed when the hero's latest roll in the last 30 minutes is not a fumble, or there is none, or its fumble was already ignored, says so on the confirmation and is still allowed; B14 L-7 (pp. 61-62): when that latest roll is a fumble of anything but a Fighting or Firearms skill (a natural 100 on a non-combat skill, Dodge included), the spend is refused in words and nothing is taken (the bot reads the latest roll only: a weapon's fumble rolled before it is not looked for, section 7); a Firearms roll that is not a fumble says nothing, the confirmation not reading the weapon's malfunction number (section 7). Sweep C, batch 15: the malfunction number of the weapon picked before the roll is judged at the roll, whose post says the shot does not fire, that Luck cannot buy it and that this spend stops the jam (docs/ROLLS.md section 13). Batch 15, lane L: the button is on a malfunction's post too, on a fumbled or jammed side of an opposed roll (the comparison) and on a fumbled or jammed shot or volley (the set's post, which then says what was not fired); fix run FX15L: there it keeps ordinary Luck's limits (the latest roll or newest set, 30 minutes, no hit applied, no damage rolled), read at the press and at the confirmation |
| 2.5 | Halve a Sanity loss after a failed Sanity roll: Luck equal to twice the loss; Resilient may then reduce the remainder 1 for 1. Resilient can also be used alone on the full loss (`/pulp sanity halve:False`): the talent's own entry (p. 25) asks for no halving first | 61, 25 | assist (the bot subtracts the remaining loss from SAN, never below 0, with the reminder for a loss of 5 or more; in a campaign it is logged as a Sanity change the Keeper can revert, the Luck as before. Lane Wn: with no Sanity roll by the hero in the last 30 minutes, after a reduction already made since it, or (in a campaign) when the Keeper's **Sanity loss** already took it, the confirmation says so first and the spend is still allowed; B14 L-7 (p. 61): when the hero's latest Sanity roll in the window succeeded, halving is refused in words and nothing is taken, Resilient alone staying open). Sweep S: on a Sanity roll's loss in a campaign, **Reduce with Luck** is offered only after a failed roll, or after a success for a hero with Resilient, whose points it then takes with no halving (p. 25); fix FX13S: with the campaign's halving switched off, only to a hero with Resilient; the reduction gives back the difference between the loss as made and as reduced, added to SAN as it is now, whatever changed it since (never above the maximum); closing sweep S (the bot's own rule): once a later Sanity loss of that investigator stands (a Sanity line logged after this loss that lowered SAN and is not reverted, whatever wrote it: `/adjust`, `/keeper adjust`, a loss post, self-help, a Keeper's `/keeper change` or the player's own sheet edit, a Cthulhu Mythos gain capping Sanity, a Pulp table result (fix run FXCLS); or a later loss entered on another Sanity roll), the reduction is refused in words and no Luck is taken, since giving Sanity back could undo what that later loss did (a permanent insanity at 0); the Keeper corrects by hand |
| 2.6 | Stay conscious: 1 Luck for the current round, doubling each further round (2, 4, 8...) | 61 | assist (the spend answers a failed CON roll to stay conscious, or being knocked out: 0 hit points, dying included (ours). A failed wound **Roll CON**'s post, and a post that knocks a Pulp hero out at 0 without dying, carry **Stay conscious (Luck)** for round 1, for that player, once; `/pulp conscious` does the same. In a campaign the round paid lifts the Unconscious mark the bot holds; the public post of the round paid offers the next round at its cost (for the player) and **Falls unconscious** (for the player or a Keeper): the bot does not follow rounds, so one of them presses it when the hero stops paying, and the mark comes back where it still fits; pressed again, it says the mark is already back. Cancelling the next round's confirmation leaves that post's buttons working; a next round the hero has not the Luck for is said, and the bot puts the mark back itself. Nothing is offered before the CON roll is made. A paid round keeps the hero awake only while the wound it answers stands: once the hit that set the mark, the mark or its lifting is reverted, or the mark no longer fits the sheet, the next round's button and Confirm spend nothing and say so. The confirmation says first when the hero holds no Unconscious mark and no paid round keeps them awake, or is marked Dead, or when the round typed is not the one the bot believes (one more than the last round paid since the mark was lifted, else 1), naming that round and why; on the personal sheet the bot keeps no marks: the confirmation says so (the Luck is taken and nothing else changes) and names the round, after a round paid in the last 30 minutes. Still allowed. B14 L-1: standard 7e has the same spend as an optional rule that comes with the optional rule for spending Luck (Keeper Rulebook p. 125): in a standard 7e campaign with Luck spending on, `/pulp conscious`, **Stay conscious (Luck)** on a failed Major Wound **Roll CON**'s post and on a post that knocks an investigator out at 0 without dying, the next round and **Falls unconscious** work as in Pulp, on the same marks; with Luck spending off, `/pulp conscious` is refused in words that name `/keeper rules luck_spending:True` and no button is offered; a 7e personal sheet may always spend it, as it may spend Luck on its rolls) |
| 2.7 | Luck cannot be spent on Luck rolls, damage rolls, pushed rolls, Sanity rolls or experience checks | 62 | auto (existing) |
| 2.8 | A success made with any Luck spent earns no experience check | 62 | auto (the same rule as standard 7e, Keeper Rulebook p. 99: batch 16) |
| 2.9 | Luck recovery at the start of each session: roll 1D100; above current Luck gain 2D10+10, otherwise gain 1D10+5; Luck never exceeds 99 | 62 | assist |
| 2.10 | Only a natural 01 is a critical; a roll lowered to 01 with Luck is an Extreme success. A natural 100 on a non-combat skill cannot be bought off | 62 | auto (existing). Closing sweep C: so 01 is offered at a required Hard or Extreme whose threshold rounds down to 0, as at Regular. Fix run FXCLC: not on a target of 0 (Cthulhu Mythos 0, Credit Rating 0), which has no success level to buy (docs/ROLLS.md, "Target values"; p. 62 does not settle it: ours). Sweep D: in an opposed attack where both sides hold an Extreme success, the side the tie goes against is offered the Luck to lower its roll to 01 and win (docs/ROLLS.md section 13) |
| 2.11 | Skills over 100%: allowed; 100 always fails | 60 | auto (existing) |
| 2.12 | NPC Luck (equal to POW for major NPCs), NPC Luck spends, Look Out Master | 62-63 | none |
| 2.13 | Mooks are out of the fight at half hit points; average mook statistics | 63 | ref |
| 2.14 | Combat tweaks: escaping melee (Dodge opposed by Fighting), knockout maneuver (1 damage), shooting through cover, prone modifiers, suppressing fire | 63-65 | ref |
| 2.15 | Natural healing 2 hit points a day (3 with Quick Healer, or after a successful daily Medicine roll); First Aid and Medicine each restore 1D4 (4 on an Extreme success, optional for ordinary First Aid). Our reading, not the book's words: Quick Healer and a Medicine success together give 4 a day | 37-38, 66 | assist (applied to the sheet; in a campaign too, logged in its history. A Pulp hero's successful First Aid or Medicine check carries **Heal**, once: the healing `/pulp heal` gives for that kind, Extreme read from the roll. Outside a campaign it heals the roller's own investigator; in a campaign's channel it asks whom to heal, the roller's own investigator or another active participant, listing only those below their maximum HP (no button when nobody is), and the healing goes through `/adjust`'s writer with the roller as actor, posted and in the history; a standard 7e participant's success carries it too, with 7e's amounts (docs/CAMPAIGNS.md). Lane Wn: a typed `/pulp heal` First Aid or Medicine whose post finds no success of that skill in the last 30 minutes (the caller's own outside a campaign, any participant's in it) says so and asks whether the table rolled it another way; a success whose **Heal** was used, or is still on offer, is named (a concealed check the Keeper revealed carries no **Heal**, so nothing is said of it). In a campaign, natural healing a second time in one game day, or after the Keeper's **A day's rest** that day, says so on its post; the Keeper takes the extra back with `/keeper adjust` (the rest's line cannot be reverted from the history once a later healing has changed hit points). Those are said, not refused. Pp. 66-67 and 61: in a campaign a hero marked Dead is healed by none of these, nor by It's Only a Scratch (refused, and left out of the **Heal** chooser); a hero marked Dying gets no Medicine and no natural healing until a First Aid success has stabilised them (refused, said); It's Only a Scratch on a dying hero is the Keeper's call (p. 61 allows that it can still save one), so its confirmation says to ask first and it is not refused. Keeper Rulebook p. 120: a second First Aid **Heal** on a participant with no hit taken since the last one asks before it is given (another attempt is a push of that roll). Closing sweep S (pp. 66-67; Keeper Rulebook p. 65): in a Pulp campaign, a Medicine **Heal** on a hero who had a Medicine heal since their last hit gives 1 hit point, the day's Medicine point added to natural healing, not another 1D4, and its post says why and that the day's own natural healing comes from **A day's rest** or `/pulp heal natural`. On the treatment day `/pulp heal natural` with Medicine gives only base healing, including Quick Healer. From the next `/keeper day` the Medicine option and continued Medicine share one extra point per patient per game day in either order. If the point was given already, natural healing still gives its base amount, including Quick Healer where applicable; in a standard 7e campaign a second Medicine **Heal** with no hit since asks first, as First Aid does. Fix run FXCLS (pp. 66-67; Keeper Rulebook p. 120): a Pulp hero's Medicine is counted once for the **Heal** button and `/pulp heal medicine` in a campaign: the first Medicine healing since the last hit that stands is the treatment (1D4); a healing whose hit points the Keeper reverted does not count; after it, a Medicine **Heal** is the +1 of one game day (the campaign's `/keeper day`), once a game day, and is refused in words on the treatment's own game day (**ours**: the book's daily point follows in the days after the treatment) and for a second point that day; `/pulp heal medicine` after a treatment is refused and points to the **Heal** button. Luck is not offered on a First Aid or Medicine roll once its **Heal** was given, as Luck after a roll's damage is not) |
| 2.16 | No major wounds for heroes. One hit for the hero's full maximum kills; one hit for half the maximum or more that also takes the hero to 0 means dying; otherwise 0 hit points is unconscious; half or more in one hit while still above 0 needs a CON roll to stay conscious | 66 | assist (`/pulp wound` lowers HP by the damage, never below 0, and says what the hit means: in a campaign through `/adjust`'s writer, posted and revertible by the Keeper; `apply:False` only says what it would mean; the outcome is also shown when `/adjust` or `/keeper adjust` lowers HP by a relative amount in a Pulp campaign, exactly when `/pulp wound` would answer. In a campaign the outcome is also held: dead, dying and unconscious become conditions the bot sets, see "States the bot holds" below) |
| 2.17 | Dying: a CON roll when the next round ends and each round after, or death; First Aid stabilizes; near-death costs 0/1 SAN | 66-67 | assist (the post for a dying hero carries **Roll CON (dying)** and **Avoid death (all Luck)** for that player; a First Aid heal ends Dying, and its post says a Sanity roll follows (0/1) and carries **Roll Sanity** for the patient's player (a typed `/pulp heal` says it), the loss being the Keeper's; Medicine and natural healing wait for First Aid (2.15); any other gain above 0 (an adjust, Scratch, Avoiding Certain Death, reverting the hit) also ends Dying; batch 16 S-5 (pp. 61, 66-67: the Sanity roll follows any near-death survival): Scratch that ends Dying in a campaign says the Sanity roll follows and carries **Roll Sanity**, as First Aid and Avoiding Certain Death do (an adjust or a revert does not: the Keeper's own change). A First Aid roll that fumbled, or a pushed one that failed (batch 16 S-1: on a declared Insane skill augmentation, its own result), in a Pulp campaign with a participant marked Dying says the book's consequence (the dying patient cannot be saved, p. 66) and carries **Choose dying patient…**: a Keeper names whom it was for and the bot marks them Dead in place of Dying (ours: the bot does not know the patient). See "States the bot holds" and "Rolls the bot judges") |
| 2.18 | Blaze of Glory: one final action with a bonus die, then the hero is dead | 69 | ref (the death post names it, including after a typed dying CON roll. The same follow-up offers Avoid death where eligible or, on success, the next round’s CON roll. The Keeper may also allow a last act at zero Sanity. Type the bonus die on the roll.) |
| 2.19 | Development phase: self-help success +1D10 SAN, failure -1 SAN; a successful key connection ends indefinite insanity. The usual bonus die can become two at the Keeper’s discretion for a well-played recovery scene. A new talent is a rare award | 69, 72, 98 | assist (a Keeper or assistant can give and remove ordinary or insane talents through `/keeper change` and **Change sheet**, including a choice with the award. History can reverse these changes. See docs/CAMPAIGNS.md. Players can still add and remove their own talents with `/pulp talent_add` and `/pulp talent_remove`, on finished heroes only. A draft’s talents belong to the Talents step. Each change is written to the history of every active campaign the hero plays in, and announced at the table when made in a campaign channel; the receipt says it was written to the history (lane Wn)) |
| 2.20 | Optional Luck limits: cap of 10 or 25 Luck per roll; fumble/malfunction avoidance off or 25 Luck; Sanity halving off; Avoiding Certain Death off | 70 | auto (campaign rules; the per-roll cap also works as a house rule in a standard 7e campaign) |
| 2.21 | Optional flat Luck in place of recovery, or an award during play | 69-70, 98 | assist (`/keeper party Luck` → **Set an award**, number or dice, capped at 99. See docs/CAMPAIGNS.md) |
| 2.22 | Optional: dual wielding (penalty die on every attack; fumble on 96-100 with a target of 50+, 90-100 below 50) | 71 | yes: `/check dual:True`, one hand per check (docs/ROLLS.md "Dual wielding") |
| 2.23 | Optional Dodge outcomes | 71 | assist. In a Pulp campaign or for a standalone Pulp hero, a fumbled Dodge leaves the character poorly placed for their next action (one penalty die). A critical Dodge gives them an opening (one bonus die). The check and opposed comparison name the character and remind the Keeper to apply the die. This includes a Keeper rolling for an absent player and posting a concealed check. The bot never adds the die. |
| 2.23a | Other options including the extra benefits of a critical success (p. 72), alcohol table, alternative NPC Luck, Mythos gain in development | 70-73 | none |

### States the bot holds

On a failed pushed First Aid or Medicine check, a healer or Keeper can name a dying patient in the campaign.
Naming a second patient withdraws the earlier question. Both ruling buttons name the patient, including
when reopened through `/rolls`. The death ruling marks them Dead. **Other ruling** leaves their state alone.
Only a Keeper can settle the roll. The original Pulp First Aid picker still lets a Keeper apply death directly
(Pulp Cthulhu p. 66). In standard 7e the temporary hit point from First Aid still counts as dying for this purpose
and is lost on death (Keeper Rulebook pp. 69, 120–121). Extending the Medicine ruling to standard First Aid and
Pulp Medicine is our reading. Reverting **Dead** in History undoes the whole ruling, restores Dying or
Stabilised with its temporary HP, leaves Unconscious in place and offers the Keeper the decision again.

For a Pulp hero playing in a Pulp campaign (pp. 66-67; items 2.16, 2.17, 2.3; a standard 7e campaign holds the 7e
states instead, docs/CAMPAIGNS.md section 3), wherever an applied hit's outcome is
worked out (`/pulp wound`, Tough Guy's **Enter the damage**, `/adjust`, `/keeper adjust`, the Keeper Console's
Adjust, a table's **Apply**) the bot keeps what the hit did as conditions it sets on the participant (migration 117
marks them as the bot's, so a Keeper's own free-text condition is never taken for one; the bot's two kinds of
condition, these and the insanities of "Sanity over a day", are described together in docs/CAMPAIGNS.md section 3,
"Conditions the bot sets"):

| State | Set when | Removed when |
|---|---|---|
| Dead | one hit of at least the maximum (on a hero at 0 too); a dying hero's CON roll fails (in place of Dying); or a Keeper rules death after fumbled Pulp First Aid or failed pushed First Aid or Medicine on a dying patient (2.17) | by the Keeper (Remove condition, or Revert of its history line), by reverting the hit, by Avoiding Certain Death, or by the dying roll turned into a success ("Rolls the bot judges") |
| Dying, with Unconscious | one hit of at least half the maximum that takes the hero to 0, or that lands on a hero already at 0 | any gain that takes hit points above 0 (a First Aid heal, Scratch, Avoiding Certain Death, an adjust, reverting the hit); Medicine and natural healing are refused while it is held (2.15) |
| Unconscious (from 0) | 0 hit points from a smaller hit | the same as Dying; lifted while Luck keeps the hero awake (2.6) |
| Unconscious (CON roll) | the wound's **Roll CON** (to stay conscious, above 0) fails, or a typed CON check read as that roll fails (batch 16 S-2) | by the Keeper (the post that set it says so; batch 16 S-8: a heal or a day’s rest that leaves it above 0 HP offers **Wakes up (Keeper)**, which removes it: ours, Keeper Rulebook pp. 65, 69 say a success can rouse, so a heal alone removes nothing; fix FX16C: the press reads the patient again and refuses in words at 0 hit points, Dying or Dead, or after a hit since that heal), by reverting the hit, or by the roll turned into a success; lifted while Luck keeps the hero awake (2.6) |

- Each state set or removed is a condition line in the campaign history, under whoever made the change; the post
  that made it says so, and the sheets (the player's and the Keeper's), the Console's roster and detail show the
  states beside hit points.
- In Pulp, a hit on a hero already at 0 hit points writes no hit points but is judged, by every route that applies a hit: at
  least the maximum marks Dead in place of Dying, at least half the maximum marks Dying, a smaller one changes nothing
  and the public post says so (it never adds Unconscious to a dead hero, nor calls a dying one "not dying"); it still
  leaves its history line, with nothing tied to it (ours: so a judged roll's Luck sees that a later hit stands). A change
  is logged as a history line of its own ("a hit of N at 0 HP"), which the Keeper can revert to take the state away
  again; reverting one that put Dead in place of Dying puts Dying back (the hero is at 0 as before), and the revert's
  post says so.
- A dying hero's post carries, for that player, **Roll CON (dying)** (an ordinary CON check: a success holds on
  for the round and posts the button again; a failure marks Dead; a Keeper or assistant may press it for them, see
  "Rolls the bot judges") and **Avoid death (all Luck)** (the player's only: it spends their Luck), offered when the
  hero has 30 Luck or more and the campaign allows it; a dead hero's post carries **Avoid death (all Luck)** under the
  same conditions. The dying roll does not depend on the button: an ordinary CON check (`/check CON`) made by a hero
  marked Dying in that campaign is the dying roll, and its result says so (a failure marks Dead in place of Dying).
  The Keeper's concealed `/keeper check` CON is not read as it (ours: the dying roll is made in the open), and its
  result says so and how the dying roll is made. A concealed skill success explains why the bot offers no
  tick. If a bonus die or spent Luck rules out a tick, that reason takes priority (Keeper Rulebook pp. 94, 99).
- Batch 16 S-2 (p. 66): the CON roll to stay conscious does not depend on its button either. An ordinary CON check
  (`/check CON`, or a party prompt's CON roll, the player's press or a Keeper's) made by a hero whose roll is due is
  that roll, read once as the button reads it: a failure marks Unconscious and its follow-up carries **Stay conscious
  (Luck)**, on every one of those paths. Due means (fix FX16C, ours: the book says nothing of a later check): the hit is
  in the hero's newest HP adjustment (a later adjustment or revert ends it, except for a hit fully
  absorbed by armour or Tough Guy, including the reversal that cancels it), still standing, of at least
  half the maximum, leaving the hero above 0, written by a hit (`/adjust`, `/keeper adjust`, the Console, `/pulp
  wound`, damage **Apply**, a table injury or a cost paid from HP, excluding Battered) on the campaign's
  current game day, with no such CON roll judged since, and the hero above 0 and not marked Unconscious, Dying or Dead
  now; a combined roll is never read as it. A CON check typed for another reason inside those bounds is still read as
  it (ours). Once it is read, the hit's own **Roll CON** refuses in words.
- A written hit of at least half the maximum that leaves the hero above 0 carries that player's **Roll CON** from
  every writer (`/pulp wound`, `/adjust`, `/keeper adjust`, the Console's Adjust, a table's **Apply**); its failure's
  post carries **Stay conscious (Luck)** (2.6). The Battered bout's halving (p. 76; batch 15 J-2: the standard 7e
  Battered too, Keeper Rulebook p. 159, no Major Wound) is not a hit: its **Apply** asks no CON roll and sets no mark,
  and its post says so (batch 16 S-3: and it never takes the last hit point). The Console's relative input (`-3`, `+2`) stops at 0 or the
  maximum as `/keeper adjust`'s does.
- Every press of these buttons reads the state as it is now and changes nothing, saying why, when its reason is gone:
  the hero left the campaign, the campaign no longer plays Pulp, the hit it belongs to was reverted, the hero is no
  longer dying (or, for Avoid death, neither dying nor dead), or, for a hit's **Roll CON**, the hero is at 0 hit
  points or marked Unconscious, Dying or Dead (a later hit took them there; on the personal sheet, at 0 hit points),
  or, for **Stay conscious (Luck)** and the next round's button, the hero holds no Unconscious mark and none is lifted,
  or is marked Dead. A confirmation opened
  from one of them and cancelled leaves the buttons live; its Confirm reads the same reason again, inside the
  transaction that spends the Luck, and spends nothing when it is gone. A hit's **Roll CON** is never read as the
  dying roll. Batch 14 S-5 (Keeper Rulebook pp. 120-121): after the campaign switches to standard 7e, an old dying
  post's **Roll CON (dying)** makes the standard 7e dying roll, as a plain `/check CON` is read then (a success posts
  the 7e dying button for the next round; a failure marks Dead); only its **Avoid death** refuses, being Pulp's.
- A hero who returns to a campaign (a join after leaving it) brings the marks taken out with them, and they arrive as
  they were, whatever the hit points now (fix run FX14X, correcting this line: see "Marks that travel"). Dying, or the
  Unconscious from reaching 0, at hit points above 0 is set anyway and named on the join note for the Keeper to
  correct; Unconscious beside Stabilised at the 1 hit point First Aid gave is not named (Keeper Rulebook pp. 120-121).
  Reverting the removal of Dying
  while Dead is held, or of Dead while Dying is held, restores nothing (it is refused). The Heal chooser of a First Aid or Medicine roll lists dying
  participants first, marked, and a heal that ends Dying says the hero is stabilised (First Aid's 1D4, or 4 on an
  Extreme success, as item 2.15 gives). Batch 14 S-4: the roller's own investigator is not the roll's patient while
  marked Unconscious or Dying (left out of the chooser, refused in words when nobody else is hurt, and refused again
  at the pick); another participant's roll may still heal them. Outside a campaign the marks the investigator carries
  are the ones in force (see "Marks that travel"), so the same refusal holds there for a carried Unconscious or Dying.
- A roll by a participant marked unconscious, dying or dead carries one line saying so; nothing is refused, the
  Keeper decides. Avoiding Certain Death for a hero not marked dying or dead says first that it spends all their
  Luck for no effect on their state; it is still allowed.
- Dead is not removed by a gain: the post of a gain says it is still marked. Avoiding Certain Death is the exception
  the wound text names (only it changes death): used on a dead hero (30 Luck or more, the campaign rule on), it removes
  Dead as it removes Dying.

### Marks that travel

Batch 14, lane M (the owner's decision, 2026-12-19; code: `cocbot/campaigns/carried.py`, migration 129). The marks a
campaign holds on a participant belong to the investigator, not the campaign:

- When the membership ends (`/campaign leave`, a Keeper's `/keeper remove`, `/keeper end`), every wound mark (Dead,
  Dying, Unconscious, and in standard 7e Major Wound and Stabilised), every insanity the bot set (temporary with its
  hours, indefinite, permanent) and every condition a Keeper typed (a phobia, a mania, anything else) leaves the
  campaign with the investigator. One history line there names them ("marks taken out with the investigator"), and the
  leave, remove or end post says what the hero carries.
- When the investigator joins a campaign (directly, or by a request a Keeper approves), each mark is set there by that
  campaign's own writer, as if it had happened there: a wound mark as the campaign's ruleset sets it, an insanity as the
  day's rules set it (tied to the join line, so a later loss brings another bout as it would for one set there), a
  typed condition as the Console's **Add condition (Keeper)** adds it. A wound mark or a typed condition arrives as a condition line in the
  new campaign's history, which the Keeper can revert; an insanity arrives as an insanity line, which cannot be
  reverted. Any of them is removed with **Remove condition** on the Console. A mark already held there is not set
  twice, so leaving and rejoining one campaign gives each mark back once; several marks of one kind (two temporary
  insanities with their own hours, two phobias) all leave and all arrive.
- Fix run FX14M: a carried mark arrives as the mark it was. Nothing at or after the join works it out again from the
  sheet's numbers or treats it as something that happened today (ours, the bot's reading of the owner's rule):
  - The join's check of the wound marks against the hit points (lane S1) runs before the carried marks arrive, so it
    judges only marks the campaign held already. A Major Wound at half the maximum, a Stabilised hero and their
    Unconscious all arrive and stay (the book removes a Major Wound when hit points recover to half, Keeper Rulebook
    p. 120, not when they stand there), and so does the stabilised hero's hourly CON roll.
  - A Major Wound whose CON roll was made in the campaign it came from arrives with that stored, so a later small hit
    asks for no second roll (p. 120: once made, it is made). Ours: the Major Wound set beside a Pulp Dying owes no
    roll either. Healing above zero and taking another small hit do not reopen that roll.
  - An arrived insanity is not one of the day's: reverting or reducing one of today's losses never withdraws it, and
    its arrival does not use up the day's one indefinite insanity (once a Keeper lifts it, a loss reaching today's
    threshold sets a new one). It still brings another bout with a later loss.
  - A sheet whose numbers contradict an arrived mark (hit points typed above 0 over a Dying, Sanity above 0 beside
    Permanently insane) gets the mark anyway, and the join note names it and says the Keeper corrects it.
  - Reverting a history line from before the hero's latest join leaves the marks that arrived with it; the revert's
    reply names them and says a Keeper removes them on the Console.
- The join reply, the Keeper's approval and the join post name what arrived; a Keeper's request screen names what will
  arrive. A hero who was Dead is still Dead, and the post says so plainly; the Keeper removes it on the Console.
- Translation between rulesets (ours): a Pulp campaign has no Major Wound (Pulp Cthulhu p. 66) and no Stabilised: those
  are named on the join post as not set there, and they stay carried with the investigator (fix run FX14M, the owner:
  "it should all travel"), so they are set when the hero next joins a campaign whose ruleset uses them. A standard 7e campaign has no Dying
  without a Major Wound (Keeper Rulebook p. 120); a Pulp hero's Dying came from one hit of at least half the maximum,
  which is a Major Wound in 7e, so one is set beside it and the post says why.
- What does not travel: Sanity lost today and the day's threshold for an indefinite insanity (both read from that
  campaign's game day; the next campaign's day begins at the join), and Talents suspended by Amnesia (bound to rounds
  or a crisis in that campaign; it stays there).
- Outside any campaign the carried marks are in force (fix run FX14M; `carried.in_force`: the campaign's marks for a
  participant, the carried ones otherwise). No Sanity gain is written while one is Permanently insane (the personal
  development phase's gain and the personal resources form refuse in words and say a Keeper lifts the mark in a
  campaign), and a First Aid or Medicine **Heal** refuses the roller as their own patient while Unconscious or Dying.
  The player's own sheet (`/character view`) shows the carried marks in one read-only line.
- The sheet PDF shows the marks in force (the campaign's for a participant, else the carried ones; fix run FX14M): it
  ticks the blank sheet's own boxes for Major Wound, Unconscious, Dying, temporary and indefinite insanity, adds a
  phobia or mania held as a condition (identified by the same English or Chinese prefixes as roll reminders)
  after what the player wrote in the Phobias and manias box, includes meanings when they fit, and names the rest
  (Dead, Stabilised, Permanently insane, any other typed condition) as the first line of its story box.
- Existing data: marks of participants who were already in a campaign when this was built stay there; marks left
  behind in a campaign before it (by a hero who left earlier) stay in that campaign and are not carried.

- Batch 16 N-4: the Mythos Hardened mark (docs/CAMPAIGNS.md "Mythos Hardened") travels too and arrives as the bot sets
  it, once; it halves losses only in a campaign whose switch is on.

### Rolls the bot judges

Keeper Rulebook p. 99; Pulp Cthulhu pp. 60-61. Code: `cocbot/pulp/judged.py`. The bot reads these CON rolls when they
are made and writes what a failure sets: the dying roll (both rulesets: Dead in place of Dying), the Pulp wound's CON
roll to stay conscious and the 7e Major Wound's CON roll (Unconscious), and the 7e hourly roll of a stabilised
investigator (the hit point lost, Dying in place of Stabilised). The roll's own text says the outcome, so a press gives
one answer.

When a typed check settles a pending roll, the bot makes and saves it at Regular and explains any change
of difficulty. This covers dying, staying conscious after a Pulp hit, hourly CON and INT after Sanity loss
(Keeper Rulebook pp. 120–121, 155–156 and Pulp pp. 66–67). Typed bonus and penalty dice still count.
Luck on those pending checks can buy a pass only. The 7e Major Wound, weekly recovery and psychic cost rolls use their own buttons.

- The outcome follows the roll's final result. Luck spent on a failed judged roll, or an
  after-roll talent that makes it a success takes back what the failure set (each line with a revert line of its own
  in the history, under the player) and says so in public and on the roll: Dead goes and Dying returns, with **Roll
  CON (dying)** again; Unconscious goes; the hourly roll's hit point and Stabilised come back. What the sheet changed
  since can no longer be taken back (a mark held again or no longer fitting, hit points changed): that part is left
  and the post asks the Keeper to look. This is offered only while nothing later stands (ours, the idea of History's
  newest first): once any later line that is not itself reverted changes that investigator's hit points or the wound
  marks the bot holds (a hit, a hit on a hero already Dead or at 0 that changes nothing, which still leaves its history
  line, a heal, an adjust, a revert of such a line, a wound mark set or removed by anyone, a round of staying
  conscious; not a condition the Keeper typed, nor a Sanity, Luck or magic-point change), or a line the failure wrote
  was reverted, Luck and an after-roll talent on the roll are refused in words before anything is spent, and the failure stands for the
  Keeper to correct.
- Batch 15 J-1 (Keeper Rulebook pp. 84-85: only skill and characteristic rolls are pushed, not Luck, Sanity or combat
  rolls; a CON roll is a characteristic roll): each of these rolls, the psychic cost's CON roll and the week's recovery
  roll below may be pushed by its player, under the conditions Luck is (not once something later stands, as above),
  with the line the Push form asks for. A successful push takes back what the failure set and applies the success, as
  a Luck spend does, in the push's one transaction (and the post says the push did it); a failed push stands, takes no
  Luck (Keeper Rulebook p. 99), and its post reminds the Keeper to make the consequence worse. Push or Luck, never both
  on one roll. A push pressed on an older message is refused, saying why.
- B14 L-3 (Pulp Cthulhu p. 83): the psychic cost's CON roll (4.4) is judged too. Luck and Push are offered on it as on
  any CON check (batch 15 J-1: a successful push settles the cost once, from the pushed result, and the stored payment
  names the pushed roll). Luck that makes its failure a
  success takes back the Unconscious the failure set (as above, while nothing later stands), then takes the rest of
  the cost from hit points through `/adjust`'s writer (one hit, with its wound lines and buttons) and the stored
  payment says passed; the power works if the skill roll as it stands succeeded. On a personal sheet the hit points
  come off the sheet (the bot holds no marks there; section 7). Fix run FX14L, FL-5 (ours): Luck on it is refused in
  words, nothing spent, once the magic points its failure took are not what the sheet holds now (that line reverted,
  or the magic points changed since), as a settlement from it would start from a state that is gone.
- B14 L-2 (Keeper Rulebook p. 121): the week's recovery CON roll (`/keeper recovery`) is the investigator's own CON
  check, stored and posted with its Luck and Push buttons (batch 15 J-1: a successful push heals as Luck's success
  does, below); what it heals follows its final result.
  Luck that raises a failure to a success rolls the 1D3 then, to an Extreme success 2D3 and removes the Major Wound,
  and a success raised to Extreme rolls one more D3 (2D3 is 1D3 and one more: the bot's reading), posted in a public
  line and logged in the history. Luck is offered while nothing later stands on that investigator's hit points or
  wound marks, as above.
- Fix run FX14L, FL-1: the Luck spent on any of these rolls (batch 15 J-1: or a push of one) and everything its new
  result settles (a failure taken back, the week's healing, the psychic cost's hit points and stored payment) are
  written in one transaction before
  anything is sent to Discord, and a refusal of any part spends nothing. A confirmation that Discord fails to show
  loses only the message: pressing Luck again says what was spent, and the roll's post and the history show the rest.
  Fix run FX15Y: that reply carries the buttons the settled result earns (a single attack bought into a hit: its
  **Roll damage**).
- A Keeper or assistant may press a participant's **Roll CON (dying)**, **Roll CON (hourly)**, the 7e Major Wound's
  **Roll CON** and the Pulp wound's **Roll CON** for them (as `/keeper recovery` allows). B14 L-4: it is still the
  investigator's own roll (the bot's reading of "own rolls", Keeper Rulebook p. 99): the participant's CON check, its
  roller the participant's player, made at the Keeper's press, posted at once with the roll's own buttons and a line
  naming the Keeper who pressed it, read as the player's would be. The player may spend Luck on it afterwards where
  the campaign allows Luck, or push it (batch 15 J-1); the Keeper cannot (those buttons answer the roller only). The week's recovery roll
  pressed by a Keeper is the same. Anyone else is told who may press it. A Keeper's concealed `/keeper check` is
  unchanged: the Keeper's roll, with no Luck (an offer would reveal it).
- Standard 7e, Keeper Rulebook p. 120: a later hit does not cancel a Major Wound's CON roll that is still owed. The
  later hit's post offers it again while the investigator is above 0 and not unconscious, dying or dead; once made on
  either post, the other refuses.

## 3. Sanity (chapter 5)

| # | Rule | Page | Status |
|---|---|---|---|
| 3.1 | Bout of madness, real time: 1D10 table, 1D10 rounds | 74-75 | assist (table roll; duration rolled, a condition; a new phobia or mania can be rolled on its list) |
| 3.2 | Bout of madness, summary: 1D10 table | 75-76 | assist (table roll; hours rolled, Battered applied, a condition; a new phobia or mania can be rolled on its list) |
| 3.3 | Insane talents: 1D20 table, gained at the Keeper's discretion when a hero goes insane, kept afterwards | 75-78 | assist (table roll; can be added to the sheet; batch 16 S-7: offered to the Keeper on the post that says a hero goes insane) |
| 3.4 | Augmented skills: one roll compared with a fifth of the skill and with Cthulhu Mythos; a sane user loses 1 SAN each use | 76-80 | assist (batch 15 J-3: declared with `/check declare:`, the roll compared with both and the result named, a sane user's 1 SAN written in a campaign; "Talents in play") |
| 3.5 | Permanent insanity at 0 SAN | 74 | assist (in a campaign the bot posts it and sets the condition: "Sanity over a day" below) |
| 3.7 | Psychoanalysis: anyone may use it on a hero; a success gives 1D3 SAN and halves a temporary insanity's duration; a fumble costs 1D6 SAN and that healer may never treat that patient again; never above 99 minus Cthulhu Mythos. Standard 7e: formal therapy once a game month, a success 1D3 SAN and a fumble 1D6 lost, with no halving of a temporary insanity (that is Pulp's), and no treatment for the permanently insane (Keeper Rulebook p. 164); in play a success can let an insane investigator ignore a phobia or mania, or see through a delusion, briefly | 38; Keeper Rulebook 72, 164-167 | assist in a campaign, both rulesets ("Psychoanalysis" below) |
| 3.8 | Standard 7e bouts of madness: real time (1D10 rounds) and summary (often 1D10 hours) tables; phobia and mania lists rolled on 1D100 | Keeper Rulebook 156-161 | assist (sweep S: a standard 7e campaign's bout buttons roll these tables; `/pulp table` rolls them and the two lists; names and our own one-line summaries, in English and Chinese) |
| 3.6 | Temporary insanity, a rule of the *Keeper Rulebook* (chapter 8) that Pulp does not change: losing 5 or more SAN from a single source calls for an INT roll; on a success the investigator is temporarily insane, for 1D10 hours; on a failure they are not. The book's other threshold: a fifth of SAN lost in one game day makes the investigator indefinitely insane (p. 156); the first insanity the Mythos causes adds 5 to Cthulhu Mythos, each later one 1 (p. 164) | Keeper Rulebook 155-156, 164 | assist in a campaign, both rulesets: the day's total, **Roll INT** and its reading, the conditions, **The Mythos caused it** ("Sanity over a day" below); outside a campaign the reminder line only |

### Belief in the Mythos

The sheet’s Status and `/keeper party SAN` show current belief. Finish keeps the Mythos experience answer.
A Scholar starts as a non-believer even without that package (Pulp Cthulhu p. 21). For other characters
without a recorded choice we assume belief. Migration 148 (`148_belief_and_magic.sql`) applies the same rule to existing sheets.
The Keeper can correct the flag without changing Sanity with `/keeper change`, **Believer** set to
`yes` or `no`, or with **Change sheet** in the Console.

- **Books** (Keeper Rulebook pp. 173, 179). For a non-believer, enter the Mythos skill gain and skip the
  tome’s Sanity cost. The maximum still falls with the skill. The bot has no tome command.
- **First-hand experience** (Keeper Rulebook p. 179). Call for a Sanity roll. A loss of at least 1 to the
  Mythos compels belief, even on a success. Only the Keeper knows the source. On the loss post press
  **First-hand Mythos: now a believer** only for direct Mythos encounters. Leave it alone for mundane horrors.
  A roll with zero loss offers no button. Enter the loss from the roll, a party prompt or a typed adjustment.
  The loss warns that conversion closes **Reduce with Luck**. If the player can still use it, the Keeper
  must confirm **Convert now** while that reduction is available. The button checks the remaining loss, current game day, participant and
  Keeper again. A reverted loss cannot trigger belief. The conversion posts where the player confirmed it, even if the original loss was quiet.
- **Player choice.** On a finished sheet use `/character edit` → **Become a believer** and confirm the
  displayed cost. Use a linked channel for a campaign investigator. The post reports any change to the cost at confirmation.
- **Cost.** Keep the skill and deduct its value from Sanity, stopping at zero. For a first-hand encounter
  use the score in History at the original loss, before any later talent, reversal or insanity award (Keeper
  Rulebook pp. 164, 179). The post explains any difference from the sheet. A voluntary conversion uses
  the score at confirmation. At skill 0 only belief changes. Our reading of the optional Mythos Hardened
  rule (Keeper Rulebook p. 169) includes this deduction because it covers all subsequent losses.
  With the option on, halve the deduction once, rounding down, if the hero held the mark before
  the encounter. Hardening from that loss or its Mythos award only affects later encounters.
  Voluntary conversion uses the mark at confirmation. The creature cap applies only to the encounter loss.
- **Running bout** (Keeper Rulebook pp. 156, 179). We charge forced belief as part of the original
  encounter, even if its bout was rolled first. Only a bout already running before that loss prompts
  the Keeper. Voluntary belief asks about any running bout. **Still in the bout** leaves belief and
  Sanity unchanged. Press again when it ends. **The bout is over** ends that bout and applies the cost.
- **Consequences** (Keeper Rulebook pp. 155–156). In a campaign, belief and its Sanity change share a History
  line linked to the encounter when there was one. Each point counts once toward the day’s fifth. Combine
  the two losses for a single INT roll at 5 or more, unless Sanity has reached 0. Use the belief post for
  that roll. At 0 the bot marks permanent insanity. Reverting the encounter undoes its conversion too,
  even at zero cost. A later Keeper correction or explicit **Believer** confirmation stands. Reverting
  just the conversion leaves the encounter. If the encounter alone still costs
  at least 5, its INT result and any temporary insanity stand. A second INT roll is never offered for the
  same encounter. When conversion brings the total back to 5 or more, a temporary insanity withdrawn
  by the revert returns with the original duration. Even a free conversion has its own
  reversible line. A standing encounter can trigger belief again after a revert while its button is live
  that day. For expired posts or earlier days use `/keeper change` for belief and `/keeper adjust` for
  any Sanity still owed. Outside a campaign the sheet change posts where it was made and the player handles the
  consequences by hand.

### Sanity over a day

Keeper Rulebook pp. 155-156 and 164; the Pulp book uses the same rules. For investigators playing in a campaign, in
both rulesets. Code: `cocbot/campaigns/sanity_day.py` (the record), with `sanity_int.py` (INT rolls),
`sanity_mythos.py` (Mythos gains) and `sanity_revert.py` (what a revert or reduction takes back) beside it;
`apps/discord_bot/play/sanity/sanity_day_views.py` (the posts and buttons); migration 118.

- **The game day.** A campaign has a current game day. `/keeper day` (a Keeper or assistant, in one of the campaign's
  channels) begins the next one and posts it, with each participant's SAN now and the total that would reach a fifth
  of it. Creating a campaign begins day 1 (migration 118 gave every older campaign its day 1). What a day is, is the
  Keeper's call (the book: usually until the investigators reach a place of safety and rest). The day is a
  `game_day` line in the campaign's history.
- **The day's total.** The Sanity a participant has lost since the day began, read from the campaign's own record of
  Sanity changes, which every writer leaves: the Keeper's **Sanity loss** button, `/pulp sanity`, `/adjust`,
  `/keeper adjust`, the Console's Adjust, belief, a table's **Apply** and a bout's fixed loss. It is on every loss's post, on
  the Console's participant view, on the Keeper's sheet and on the player's own sheet in the campaign: "Sanity lost
  today 7 · indefinite insanity at 9 (a fifth of 45)".
- **Indefinite insanity** (p. 156): the loss that takes the day's total to a fifth or more of the Sanity at the day's
  start says so on its post (the total and the threshold) and the bot sets the condition *Indefinitely insane*.
  Once a day: later losses that day do not repeat it. The Keeper removes it when the table says the investigator has
  recovered, including at development. Self-help with the key connection can also end it. Sweep S: becoming insane begins with a bout of madness (Keeper Rulebook p. 156; Pulp
  Cthulhu p. 74), so the post says so and carries the two bout buttons for the Keepers, in either ruleset: a Pulp
  campaign rolls Pulp's tables (items 3.1, 3.2), a standard 7e campaign the Keeper Rulebook's (item 3.8).
- **The INT roll** (pp. 155-156): a loss of 5 or more from one change carries **Roll INT: <name>** for that player, an
  ordinary INT check posted as `/check` posts it. Batch 14 S-3: a Keeper or assistant of the campaign may press it for
  an absent player, as the CON buttons; the roll is an open check with the investigator's INT in the campaign, read
  for the investigator as the player's would be, and its post names the Keeper who pressed it. Closing sweep S: a loss that leaves Sanity at 0 (permanently insane)
  carries no **Roll INT**, and its post says why; a **Roll INT** pressed once Sanity is 0 is refused in words. The
  INT line says a failure avoids only the temporary
  insanity of this shock. The bot reads its result for them: a failure holds together (no
  temporary insanity; fix FX13S: when the investigator already holds an insanity the bot set, the result says that one
  stands); a success is temporarily insane, for 1D10 hours that the bot rolls and posts, with the condition
  *Temporarily insane (N hours)*; the Keeper is offered the bout-of-madness buttons, Pulp's tables in a Pulp campaign
  (items 3.1 and 3.2), the 7e tables in a standard 7e one (item 3.8; sweep S). Once per loss. Fix FX13S (ours): one
  horror, one bout, read from the present state: every bout a loss's buttons roll is recorded against that loss, so
  whichever post carries them (the loss's own, the INT success's, a revert's), a second is refused in words and a post
  made after it says the bout was rolled already; fix FX13Z: the bout is recorded before it is shown, under the write
  lock, so two presses at once on the loss's two posts give one bout and the second is told it was rolled already; the INT success post carries the bout buttons unless it was. A bout
  button refuses only when the loss was reverted, its bout was rolled, or the investigator holds no insanity from that
  loss (nor one held before it) at the press. Batch 16 S-10 (Keeper Rulebook p. 99 does not exclude this roll from
  Luck, and pp. 84-85 and 155 do not forbid pushing it; the owner's rules): the INT roll carries **Spend Luck** (where
  the campaign's Luck spending allows it) and **Push** as any roll the bot judges, and one line on it says that a
  success is what brings the temporary insanity. The final result decides: Luck or a successful push that turns its
  failure into a success makes the investigator temporarily insane then (1D10 hours, with the Keeper's buttons, in the
  spend's or the push's own transaction); both are refused in words once the loss was reverted or reduced below 5, or
  a later Sanity line or insanity of that investigator stands. A Keeper's press rolls the player's own INT check for
  them (the player's Luck and push, as on the CON buttons; the lines on its post name only the Luck and Push buttons it
  carries), and a typed `/check INT` while the loss's roll is due is that roll and is posted the same way. Due means
  (fix FX16C, ours): the check is typed as INT itself (never an Idea roll, pp. 90, 199-200), is not a combined roll and
  not a party prompt's roll (a prompt cannot say the Keeper asked for this one: a prompted INT or Idea roll is never
  read, and its post says so while one is due); the loss is the investigator's newest Sanity line, not reverted, 5 or
  more, its INT roll not made, written on the campaign's current game day, with no later change to that investigator's
  Sanity or insanity (a Sanity line of any kind, an insanity set for another loss or taken back, a Mythos gain, a
  Keeper adding or removing an insanity). Not such a change (fix FX16 L-2, ours): the loss's own lines whatever wrote
  them (a Psychoanalysis fumble's note, a line repeating the loss's numbers), a line that changed no number (an
  Insane skill augmentation point that Mythos Hardened halved to nothing), and a Luck reduction of that same loss
  while what is left is still 5 or more (the Sanity it gives back and the insanity it withdraws). Outside that the
  check is an ordinary one and its post says nothing of the loss, and a loss's post read again then no longer tells
  the player to type the check (the Keeper sets the condition from an INT roll's result). Luck and Push on the INT roll close on the same later changes whatever its result (fix FX16C: a success too).
- **Zero** (p. 156): a loss that takes Sanity to 0 says the investigator is permanently insane and sets *Permanently
  insane*.
- **The Mythos** (p. 164): where the bot has just set an insanity, the post carries **The Mythos caused it** for the
  Keepers: the first time for an investigator it adds 5 to Cthulhu Mythos, after that 1; Maximum Sanity falls with it
  (and a current Sanity above the new maximum comes down to it); posted and in the history. Once per insanity, and
  once per loss (sweep S): the indefinite insanity and the INT roll's temporary one of a single loss are one horror,
  one episode (p. 164), so the second button refuses in words once either was pressed.
- **They inform, they never lock.** Nothing is refused because of these states (one exception, next point): the
  Keeper decides what happens, and removes a condition from the Console as any other.
- **No Sanity gain while permanently insane** (Keeper Rulebook pp. 156, 164, 167; Pulp Cthulhu p. 74; batch 14 S-1,
  both rulesets). While a participant holds *Permanently insane*, no writer raises their current Sanity: `/adjust`,
  `/keeper adjust` and the Console's Adjust (a gain or a higher total typed) and a Pulp table result are refused in
  words naming the way back, a Psychoanalysis **Treat** is refused, self-help was already refused, and the 2D6 for a
  skill reaching 90 in the development phase is rolled and shown but not written, and the post says why. A Keeper who
  brings the hero back into play removes *Permanently insane* on the Console first; gains work again then. A revert of
  a mistaken loss and Pulp's Reduce with Luck are corrections, not gains: they work as before (they handle the mark
  themselves). The conditions the bot sets carry a key
  (`campaign_conditions.bot_key`; the wound states of "States the bot holds" have their own, `state_key`); the
  Keeper's own have neither (docs/CAMPAIGNS.md section 3, "Conditions the bot sets").
- **With a wound.** One change that lowers hit points and Sanity together (`/adjust`, `/keeper adjust`, the
  Console's Adjust, a table's **Apply**) is one post: the hit's outcome and states, then the day's lines, and one row
  of buttons holding the dying hero's (that player's) and the loss's (**Roll INT** for that player, **The Mythos caused
  it** for the Keepers), each refusing the wrong presser as on its own.
- **Ours:** the fifth is taken of the Sanity the investigator had when the day began (SAN before the first change of
  SAN since then, else SAN now). A talent that lowers the maximum preserves that starting value.
  History includes both award routes and the Keeper’s reversal (migration 181). A cap costs no points
  toward the day's fifth. Treatment and augmentation notes that change no SAN leave that starting value
  and any pending INT roll alone. Round the threshold up (a total of 9 reaches a fifth of 45, 8 a fifth
  of 36); the total counts losses only (a gain during the day does not lower it) and not a loss the Keeper reverted;
  a loss reduced with Luck afterwards (**Reduce with Luck** on a Sanity roll's loss) counts as what is left of it; a
  new participant's day begins when they join (a returning one too); "the first time" counts this button's own
  record for the investigator, across campaigns, not Cthulhu Mythos gained another way; **Roll INT** requires a loss
  of at least 5 with Sanity still above 0 (Keeper Rulebook pp. 155–156). One loss that sets two insanities at once (indefinite and
  permanent) is one episode, so it carries one **The Mythos caused it** (one Mythos gain per loss).
- **Reduced or reverted (ours).** A loss reduced with Luck (**Reduce with Luck**, halving or Resilient) counts as what
  is left of it, on the day the loss was made (yesterday's loss reduced today changes yesterday's total, not today's).
  Fix FX13S: a reduction that withdraws the insanity a loss began takes its bout buttons off the post (an INT success
  afterwards carries its own); a revert that puts an insanity back (the reduction's give-back reverted from History, or
  a gain reverted) carries its bout buttons on the revert's post, unless that horror's bout was rolled already.
  Undoing the Sanity returned by Luck on the loss's game day offers **Roll INT** for a loss
  of at least 5 with Sanity above zero if the roll is still due. An insanity restored this way
  gets **The Mythos caused it** if no gain for that loss still stands. A Pulp hero newly back
  under indefinite insanity in a Pulp campaign gets **Roll an insane talent** only if the
  Keeper hasn't already drawn for that loss's indefinite insanity. A temporary insanity has
  its own draw. A talent that was drawn but never added before the reduction is not drawn again (its
  **Add** stays closed and `/pulp table` refuses for that insanity): the player adds it with
  `/pulp talent_add`. The first-hand belief choice stays on its own post.
  After any revert or reduction of a Sanity loss one rule decides what is taken back, for the day, not per loss:
  - *Temporarily insane* from an INT roll goes when the encounter’s remaining loss falls below 5.
    Count the encounter and its belief deduction together, even when Maximum Sanity caps the refund.
  - *Indefinitely insane* or *Permanently insane* set today (the current game day) goes when today's total is now under
    today's fifth (indefinite) or Sanity is now above 0 (permanent), whichever of today's losses was touched.
  - An insanity from an earlier game day is never taken back automatically. A change of an earlier game day (for a
    reduction's give-back, the day of its loss), reduced or reverted, changes no insanity and announces none, whichever
    way it moves that day's total: the post lists the marks the investigator holds now and says that correcting an
    earlier day's is the Keeper's. The one exception is Sanity 0, which is about the present: when the change leaves
    Sanity at 0, *Permanently insane* holds (next point) and the same line says "no insanity is changed for an earlier
    day, except that Sanity is now 0".
  - *Sanity 0 means permanent.* After any revert or reduction that leaves Sanity at 0, *Permanently insane* is held
    and the post says so, whatever was withdrawn or removed on the way (it is set again if it is not held).
  - Fix run FX13X: a revert of a Sanity line counted toward no game day (self-help, a Keeper's sheet change) that
    leaves Sanity above 0 withdraws the *Permanently insane* the bot set for that line, and the revert's post says so;
    a mark set by anything else stays (our reading: the mark follows the line that caused it). One that leaves Sanity
    at 0 while the mark is held writes no second line; when it sets the mark, its post says so.
  - Whenever the hero still holds an insanity the bot set, the post says so in one line with the day's total and
    fifth now ("still marked *Indefinitely insane* (set on day N): the Keeper removes it if it no longer applies").
    A line says "withdrawn" only when a condition was removed.
  - The Mythos gain made for a withdrawn insanity is given back (Cthulhu Mythos and Maximum Sanity) only while Cthulhu
    Mythos still has the value that gain left it with; otherwise nothing is changed and the post says the Keeper
    adjusts it by hand. It never goes below what it was before the gain.
  - The other way: a revert that raises today's total (a Pulp gain undone, a reduction's give-back undone) is judged
    as a loss is, so *Indefinitely insane* is set when the total is at the fifth and nothing holds it yet; an
    insanity already held is listed as held, not announced as set.
  - A condition the Keeper removed by hand is left as it is (nothing is withdrawn), so it is not set again the same
    day, after a revert too (Sanity 0, above, is the one exception); a crossing while an earlier day's *Indefinitely
    insane* is still held says the investigator is still insane and sets nothing new. One removed by hand on a later
    day is set again when that day's own losses reach that day's fifth: a new day's crossing.
  - A revert of a quiet adjustment stays private to the Keeper. Other reverts post where the Keeper confirms them. The reply includes any insanity withdrawn and any Mythos gain returned or left to adjust by hand.
  **Roll INT** goes when what is left is under 5, **The Mythos caused it** when its insanity is withdrawn. The INT roll
  comes last: once it is made the loss can no longer be reduced (the INT line says so while both are offered). **Roll
  INT** and **The Mythos caused it** refuse in words once their loss was reverted, reduced under 5, or their insanity
  withdrawn or removed by hand. Every button on a loss's post checks its own loss at the press: the bout buttons refuse
  once that loss was reverted or nothing is left of it (after an INT roll's success, also once its *Temporarily insane*
  is gone); **Reduce with Luck** acts only on its own post's loss, so after the Keeper reverts the loss and enters it
  again, the old post's button refuses and the new post carries its own. A refused press spends, rolls and grants
  nothing. A loss whose post went out as more than one message, reduced: the earlier messages are replaced by a line
  saying the loss was reduced (or, when one cannot be edited, a line in the channel says it still shows the old loss).
- **Another bout while insane** (Keeper Rulebook pp. 156-158). While a participant holds an insanity the bot set
  (*Temporarily*, *Indefinitely* or *Permanently insane*, still on the Console), any further loss of Sanity, however
  small, brings another bout of madness: the loss's post says so in one line ("already insane: this loss brings another
  bout of madness"), by every route that posts a loss. In a Pulp campaign the post carries the two bout buttons for the
  Keepers (items 3.1 and 3.2), once per loss (a `sanity_bout_again` line in the history marks it): a loss read again or
  a private post offers no second set (the line then points to `/pulp table`); the INT roll's reading of the same loss
  carries them only while no bout was rolled for that loss (fix FX13S, above).
  In a standard 7e campaign the post carries the 7e bout buttons the same way (sweep S, item 3.8). Not on a loss of 0,
  nor once a reduction leaves nothing of it. **Ours:** a Keeper's own free-text condition ("mad", "raving") does not
  count because the bot cannot read it.
- **Recovery** (Keeper Rulebook pp. 159, 164, Pulp pp. 72, 74). Temporary insanity ends when its hours have
  elapsed or after a good night's sleep in safety. The Keeper judges elapsed time and rest. In both rulesets
  `/keeper day` and `/keeper rest` list the marks and their durations. At `/keeper development` the Keeper
  may end indefinite insanity. A permanently insane investigator gets no **End insanity** offer.
  A press names the mark removed and any insanity still held. History restores that exact mark
  even when another has the same duration. It refuses if the corrected loss or day no longer
  qualifies for that insanity.
  Opening a day, rest or phase alone clears nothing. Successful
  self-help with the key connection can also end indefinite insanity.
- **No Sanity lost during a bout** (Keeper Rulebook p. 156; sweep S). Every bout rolled for a participant (the bout
  buttons of a loss's post, Insane recall's **Roll the bout**, a Keeper's `/pulp table` bout naming them) is a line in
  the history. The bot keeps no round clock, so (ours) a bout is taken as possibly still running for the rest of that
  participant's game day, until the Keeper says it is over. A loss the Keeper enters with a Sanity roll's **Sanity
  loss** button in that time (one whose side for the roll's result could lose anything) is not written yet (fix FX13Z,
  ours): the form's answer is a private question to that Keeper, saying no Sanity is lost during a bout: **The bout is
  over** marks the bout over (later losses ask nothing) and enters the loss exactly as the form does without the
  question (one post, all its buttons, Reduce with Luck included); **Still in the bout: no loss** writes nothing and
  says so in one line in the channel (the roll's **Sanity loss** button stays, so the loss can still be entered).
  A Keeper or assistant answers once. An expired button reopens the original question.
  The answer applies only to the bout shown. If a newer bout is open, the bot refuses the old answer
  and leaves Sanity alone. A Sanity loss typed with
  `/adjust`, `/keeper adjust` or the Console's Adjust form (a relative `-N`, or a total below the current value) asks
  the same question before anything is written; **The bout is over** then writes the whole change as typed (on the
  Console it stands for the form's confirmation) and posts it, **Still in the bout: no loss** writes the other values
  typed (hit points, magic points, Luck) without the Sanity loss, and the post names the loss not entered (fix run
  FX14L, FL-4). A value that is not a number is refused before the question is asked, and either answer writes in one
  transaction with the bout's end, so an entry the writer refuses closes nothing and says nothing in public. A
  Keeper's question is private, as the form's; a player's `/adjust` asks in the channel (ours), where a Keeper or
  assistant answers it, and the loss is then written as that player's. Fix run FX14L: the question is for the
  investigator and player it was asked about; answered once that investigator is no longer that player's active
  participant in the campaign, both answers are refused in words and nothing is written (FL-2). A quiet `/keeper
  adjust` keeps the result with the Keeper. Otherwise the change posts where the answer was given. Unanswered, nothing is written and the change is typed again. A therapy fumble also asks (below).
  A player's **Confirm** on `/pulp sanity` asks in the channel if a bout is open at that press. **Still in the bout**
  costs neither Sanity nor Luck. **The bout is over** closes that bout and applies the confirmed spend together.
  A newer bout makes the question stale. A table's **Apply** also waits for the Keeper before a
  Sanity loss. For Power surge, **Still in the bout** applies only the POW gain. **The bout is over**
  ends that bout and applies both changes together (Pulp Cthulhu p. 83).
- **Getting used to a horror** (Keeper Rulebook p. 169). The Keeper's Sanity-loss form has an optional second box,
  **Creature**. Left blank, nothing changes. Filled, the loss is tagged with that creature (matched without regard to
  capitals or surrounding spaces; the box's placeholder lists the names already used in the campaign, and a new name
  close to one of them is named on the post with a line to revert and enter again). The total lost to one creature
  never passes the most it costs in one encounter, the maximum of the failure side of the formula entered (`1/1D8`: 8):
  the loss is cut to what is left under it and the post says so ("Ada has lost 6 of 8 to *Deep ones*: this loss of 5
  becomes 2"); at the cap, the investigator is used to them and no Sanity is lost (one who has already lost more than a
  later, smaller formula's most is said to have lost more than this encounter's most, never "15 of 8"; a development
  phase lowering such a tally says "15 → 14 (more than the latest encounter's most, 8)"). Reverting such a loss's
  Sanity line in the history lets the roll's **Sanity loss** button (it stays on the roll) take it again; the reverted
  loss then counts for nothing, its name and cap included. A loss the player has reduced with Luck is not entered
  again from the button: pressed, it shows the loss as reduced and says the Keeper corrects it with `/keeper adjust`,
  and it leaves the roll's message when that message is next redrawn. The tally is not a stored counter:
  it is added up each time from the tagged losses on the rolls' stored Sanity-loss records, each counting what is left
  of it (0 once reverted, what is left after **Reduce with Luck**), in order with the campaign's development phases,
  each of which lowers the running total by 1 (never below 0). `/keeper development` counts the phase and its post
  says which tallies fell ("Ada: Deep ones 6 → 5/8"). The Keeper's sheet and the Console's participant view list the
  tallies above 0 ("Used to horrors: Deep ones 6/8"). **Ours:** the loss dice are still rolled and shown when the
  investigator is already at the cap (the Sanity roll was made before the form); the cap is the failure side's
  maximum, or the one side's when only one is typed; the cap shown is the one entered with the latest tagged loss; a
  tally is per investigator and campaign; a development phase is counted when `/keeper development` opens it, once in
  12 hours (running it again to revive its buttons does not count twice); a loss entered by a plain adjustment
  (`/adjust`, `/keeper adjust`, the Console, `/pulp sanity`, a table) names no creature and counts toward none.
- **Names.** A condition the bot set is shown by its key in the reader's language wherever conditions are listed
  (the sheets, the Console's roster and detail, the history), whatever language it was set in.
- **Long posts.** A post that would pass Discord's 2,000 characters goes out as more than one message, split at a line
  end, the buttons on the last.

### Psychoanalysis

Item 3.7 (`cocbot/pulp/psychoanalysis.py`), for a participant's own roll in its campaign, both rulesets:

- **Treat**, recording a failed month and checking whether Luck can help the recorded patient all use the
  same final result, including any declared augmentation. On success the roller picks a patient from the campaign's other
  active participants (never oneself: ours; the chooser marks a temporary insanity and a patient this healer can no
  longer treat). The patient gains 1D3 Sanity through the campaign's writer (posted, in the history under the roller,
  revertible, never above the maximum: one at the maximum is posted as already there). In Pulp the bot halves
  the patient's recorded hours of temporary insanity, rounds up (our reading), updates the mark and logs it.
  If the duration is unknown, the post asks the Keeper to halve the time left (Pulp p. 38).
  Once per roll. In a standard 7e campaign the post adds that formal therapy is once a
  game month and what a success can do in play (words only). Batch 16 S-9 (Keeper Rulebook p. 72: the patient's
  therapy, whoever the analyst): it is counted by the campaign's game days (`/keeper day`; ours: a month is 30 game
  days). Success and fumbles count even at a Sanity limit. Reverting the Sanity change cancels that
  treatment for the count. For an ordinary failure the Keeper can **Record this month’s treatment** and
  name the patient without changing Sanity (Keeper Rulebook pp. 72, 167). If Luck makes that roll a success,
  **Treat** gives the recorded patient the benefit once, with no further choice or month check.
  The original course still counts even if its later gain is reverted. A separate course within 30 game days asks
  "Treat anyway?" with the game day of that treatment, and treats only on that second press. A campaign that keeps no
  game days says the rule in words only. Counting begins with the first `/keeper day` and includes treatments on day 1. Pulp has no monthly
  limit. Its success post also offers brief clarity about a delusion or 1D6 minutes of relief from a phobia
  or mania (p. 38). The table handles these effects. Sweep S: in a standard 7e campaign
  a Treat is read as that month's therapy roll (Keeper Rulebook p. 72: 1D3 Sanity), with no halving of a temporary
  insanity (Pulp's dime-store benefit, p. 38), and a patient the bot holds as *Permanently insane* is refused in words
  before anything is rolled (p. 164). Batch 14 S-1: in a Pulp campaign too, a **Treat** of a patient holding
  *Permanently insane* is refused before rolling the gain, even at maximum Sanity 0. No treatment is recorded
  and any temporary insanity keeps its hours ("No Sanity gain while permanently insane", below).
- A fumble carries **Apply the fumble** for the Keepers. Cancel the monthly question to leave this patient
  untouched and the fumble unassigned. After any monthly confirmation, if a bout may still be running, answer
  the same question before anything is written (Keeper Rulebook p. 156). Either answer counts the treatment and
  bars the analyst. During the bout the patient loses no Sanity. Otherwise they lose 1D6 Sanity through
  the same writer (so the day's total, the insanity checks and **Roll INT** follow), and a history line records that
  this healer can no longer treat this patient. The bot refuses both **Treat** and **Apply the fumble** for that pair
  (ours: within the campaign). Once per roll.

### Self-help in the development phase

Sweep K (`cocbot/campaigns/self_help.py`, `apps/discord_bot/play/rolls/improvement_views.py`). Keeper Rulebook p. 169 (pp. 95
and 167 point there) for standard 7e, Pulp Cthulhu p. 69 for Pulp; both rulesets, chosen by the campaign's ruleset.

- **When.** After a participant's skill rolls in `/keeper development` (their button), their post carries
  **Self-help**, **Self-help with the key connection** and **Skip self-help**, for that player (a Keeper may press
  them). Once per phase: a use or a skip is logged, and a second one in the same phase (the latest
  `/keeper development` run that was logged) is refused, after a restart too. Fix run FX13K: `/keeper development` run
  again in the same phase (its buttons live in memory only) posts the self-help offer again for each participant who
  has not taken or skipped it; the skill rolls are not offered again by it.
- **Who.** A permanently insane investigator (the bot's mark, or Sanity 0) is refused in words, in both rulesets
  (Keeper Rulebook pp. 156, 164; for Pulp, **ours**). Nothing is written to an ended campaign.
- **The roll.** A Sanity roll, 1D100 against current Sanity with the campaign's check rules; with the key connection
  the bot adds one bonus die automatically. Typed Sanity dice are refused (Keeper Rulebook pp. 154, 167, 169).
  In Pulp, a Keeper can roll with two bonus dice for a well-played key connection when recovering from
  indefinite insanity (p. 72). The offer belongs to that phase, connection and insanity. Success gives 1D6 Sanity (standard 7e) or 1D10
  (Pulp), never above the maximum (99 less Cthulhu Mythos). Failure: 1 Sanity lost (halved to 0 for a Mythos Hardened
  hero, fix FX16N), and the post reminds the table to
  revise that backstory entry. With the key connection, a success also ends an indefinite insanity the bot set (the
  mark is removed, an ordinary condition removal) and a failure means the investigator has no key connection any more
  (said; the sheet's mark is cleared, so the star leaves the Backstory page and the PDF; a new one can be marked at a
  later phase). A roll of 01 says a lost key connection may be replaced now (Keeper
  Rulebook p. 169; applying that to Pulp too is **ours**).
- **The key connection.** Where the sheet marks one (a filled backstory box, sweep P), the button names it; where none
  is marked, the player says whether the time was spent with one (the button as before). The backstory text is not
  changed. Closing sweep P: the button acts only for the connection it was offered with; if the sheet marks another
  one (or none) since, it refuses, rolls nothing and says a Keeper runs `/keeper development` again to offer
  self-help with the one marked now. Fix run FXCLS: the same when the text in the marked box was replaced since (another
  connection in the same box, marked again). A Pulp hero in a standard 7e campaign rolls 1D6 (the campaign's rules; **ours**).
- **Downtime** (Keeper Rulebook p. 169; fix run FX13K). The Sanity is written as a `san_outside_day` line: posted, in the
  history and revertible like a resource change, but counted toward no game day, so a failure brings no insanity check
  and no bout (the post says so in a line). The one exception: a failure that leaves Sanity at 0 sets *Permanently
  insane* (p. 156), as every writer of Sanity in a campaign does.
- **Money** is a reminder only: the phase's opening post says in one line that Credit Rating and cash are reviewed
  between adventures (Keeper Rulebook pp. 95-97); nothing is computed.

## 4. Magic, psychic powers, weird science (chapter 6)

| # | Rule | Page | Status |
|---|---|---|---|
| 4.1 | Faster reading and spell learning (1D6 hours from a book, 1D4 from a teacher) | 81-83 | ref |
| 4.2 | Casting roll is a Hard POW roll, needed only until the spell has been cast once; failed pushed casting multiplies the cost by 1D6 | 83 | A failed pushed Hard POW check mentions Table 13 conditionally because the bot cannot tell whether it was a spell. In a campaign the Keeper can roll the effect for that hero from the post. |
| 4.3 | Failed casting effects, 1D20 | 82–83 | Each result includes a possible 1D10+5 yard radius. The Keeper decides who is exposed and who rolls Sanity, including the caster. Our reading applies this reminder to the whole table because p. 83 gives no list of exceptions. Apply still affects just the named investigator. |
| 4.4 | Psychic skill costs in magic points: Clairvoyance 1D6+1 (5 more to push), Divination 1D6, Medium 1D10, Psychometry 1D6+4, Telekinesis 1 per object or per point of armour | 83-85 | assist (the costs are data beside the talent, `data/pulp/talents.json` `psychic_costs`; a check of the one power named by Psychic Power (p. 25), success or failure, carries **Pay the cost** for its roller, 30 minutes, once: the bot rolls the cost in the open, lowers MP (in a campaign through `/adjust`'s writer, posted and in the history; otherwise on the sheet) and posts the cost and MP old → new. Telekinesis's cost depends on the task, so the button asks for the amount. A failed skill roll still costs (p. 83): its button stays, and the roll's message and the payment say the power did not work. A cost above the MP left (p. 83) takes nothing at first: the post gives the cost, the MP left and the part that would come from hit points, and carries **Roll CON** for the roller (an ordinary CON check, posted as `/check` posts it, its result read once; B14 L-3, batch 15 J-1: Luck and Push are offered on it as on any CON check, and a failure Luck or a push makes a success is settled again as a success, once, "Rolls the bot judges"). A success: MP to 0 and the rest off HP, in a campaign through the same writer in one transaction (logged, revertible, and one hit for the wound states and their buttons); the power works (after a failed skill roll the post says the HP were lost for nothing). A failure: the hero falls unconscious (in a Pulp campaign the bot marks Unconscious, as a failed wound CON roll does; on a personal sheet in words only), the power fails, and the hero can use **Stay conscious (Luck)** (p. 61) without rescuing the power. No HP are lost and MP go to 0 (ours: the book says the points are exhausted and does not say they are kept). The roll's message, its `/rolls roll:N` detail and the history reasons say what was paid in MP and HP, or that the hero passed out. A pushed Clairvoyance roll's button charges the 5 for pushing; a pushed roll of a power with no push cost has no button, the use being paid from the first roll: ours. Lane Wn: a psychic-skill check by a Pulp hero without Psychic Power is rolled as before, gets no button, and its message says the talent is missing; in a campaign it also writes one history line for the Keeper, a pushed roll too. Batch 14, D-2: a failed Telekinesis check that can still be pushed says in one line that its use as armour is not pushed (p. 85); **Push** stays for its other uses, the bot not knowing which use was meant, section 7) |
| 4.5 | Psychic attacks (POW against POW, 1D10 magic points), possession | 85-86 | ref |
| 4.6 | Weird science gadgets: build difficulty tiers and sample gadgets | 86-88 | none |

The Console reminds the Keeper while the player can pay. A Dead investigator owes nothing.
For a living investigator, an unrolled cost past 30 minutes requires `/adjust` in a campaign
or a sheet edit outside one. A cost already awaiting CON can still be settled through the
power's `/rolls roll:N`.

Marking a hero Dead closes pending psychic costs, including a cost awaiting a resistance choice.
A cost opened while Dead closes immediately. Neither spends MP nor rolls CON. The roll detail
keeps the reason for closure even if the Keeper later removes Dead.
Reopening a pending payment shows the current MP balance. After the hero is deleted, `/rolls` shows
only the unpaid cost. **Roll CON** keeps the rolled cost
and checks that balance again (p. 83).
If MP now cover the cost, the button spends just that amount and skips CON. Otherwise the current
shortfall determines the HP cost on success. A later Luck spend or push of CON uses that same shortfall.

A successful psychic check includes a reminder for that power (pp. 83–85). If Clairvoyance reveals a Mythos
presence or makes mental contact with it, roll Sanity for that creature. The Keeper judges exposure and
other risks. The reminder alone changes no scores.

For a psychic power declared with **Insane Skill Augmentation** (pp. 78–79), the roll, the Telekinesis
reminder and **Pay the cost** use the augmented result. Meeting one target gives a partial effect.
Passing CON, including by Luck or a push, preserves that result. It cannot rescue a power that missed
both targets. The cost is due either way (pp. 83, 85). For powers with one payment, settlement
uses the pushed skill result even if the cost was rolled before the push. Clairvoyance charges
the push separately (p. 84).

### Magic points above the maximum; POW and SIZ above 99 (batch 16 N-2, N-3)

- **Magic points** (Keeper Rulebook p. 176: points gained from outside may stand above a fifth of POW; they can be spent,
  and what is above the maximum does not come back by itself). A Keeper's change (`/keeper adjust mp:`, the Console's
  Adjust form) may take magic points above the maximum, up to 999 (three digits, as the adjust grammar reads them: the
  bot's own ceiling); its post says they are above the maximum and will not come back once spent. A player's own
  `/adjust` gain still stops at the maximum (above it already: at the points held), and spending from above it works as
  usual. Every place that shows magic points shows the number held (the sheet, the Console, the PDF), `12/9`; a psychic
  power's cost is paid from them; a History revert puts back the value the line replaced, above the maximum too. A
  characteristic change keeps points already above the old maximum (the bot's reading); points at or below it are
  lowered to a lower new maximum as before. The bot does not regenerate magic points, so it never refills above the
  maximum.
- **POW and SIZ** (Keeper Rulebook p. 37: human POW can exceed 100, some humans exceed SIZ 99; p. 179: POW rises in play).
  Creation keeps 0 to 99. After creation, a Keeper's `/keeper change` and the sheet editor take POW and SIZ up to 200
  (the bot's ceiling: above the heaviest human the page lists, SIZ 180, and well past any human POW, keeping three
  digits); the other characteristics stay at 99. What follows from them follows as for any change: magic points and their
  maximum, hit points, damage bonus and Build (the table's step of one more D6 and Build per 80 points continues), MOV.
  The PDF prints them, and `/character import` reads them back (an imported sheet's draft takes them up to 200: the bot's
  reading, an imported sheet being one made elsewhere). Fix FX16N: every writer after creation uses the same ceiling
  (`cocbot.mechanics.generation.investigator_max`): a Pulp table result's POW change, the Age step's undo, the forms
  (which show 0-200 for a finished hero's POW and SIZ); none lowers a value above 99.

## 5. Keeper-side material (chapters 9 and 15)

NPC hit points stay at (CON+SIZ)/10; NPC versions of talents cost 10 Luck (p. 121). Weapon and
equipment tables (pp. 254-262). Not modelled: the bot has no NPC sheets. Sweep D: the weapon tables (pp. 256-261, with
the Keeper Rulebook's pp. 401-405) are a list to pick from on the weapons page (docs/ROLLS.md section 13).

## 6. Counts used by the tests

22 archetypes; 40 pulp talents (4 tables of 10); 20 insane-talent rolls (19 entries, the last
covers 19-20); 68 pulp occupations; 10 + 10 bout-of-madness entries; 20 failed-casting entries;
5 psychic skills. Sweep S, from the Keeper Rulebook: 10 + 10 standard 7e bout entries, 100 phobias, 100 manias.

## 7. Known limits

Saving a new answer for the same Mythos package logs another take. After a refused menu pick
or a private reply alone, Discord may ignore the same choice until you reopen that screen.

Accepted differences a standard 7e user can see (the Pulp support is otherwise invisible to them):

- the `/pulp` command group and `/keeper luck_recovery` are listed for everyone. The lookups work for
  anyone, whatever the ruleset, and change no sheet: `/pulp reference`, `/pulp table` (it rolls on a
  Pulp table and posts the result in the channel) and the talent-name autocomplete. `/pulp recover` and
  `/keeper luck_recovery` roll the standard 7e Luck recovery for a 7e investigator or campaign (lane Lk;
  docs/CAMPAIGNS.md section 5). Every other `/pulp` command refuses politely for a standard 7e hero or campaign
  and changes nothing;
- `/check` has a `talents` option, which does nothing without a Pulp hero;
- the message after `/character create` names the rules the investigator uses;
- `/keeper rules` lists the Pulp options among its parameters (on a standard 7e campaign only the
  Luck limit per roll has an effect, as a house rule, item 2.20);
- `/check` and `/roll` have a `hidden` option (not from any book: the fork's own). A hidden result is
  shown only to the person rolling, and a hidden `/check` is stored as a private roll. A campaign
  participant cannot hide a `/check` or a `/roll` in the campaign's channels: the Keeper sees a participant's rolls there,
  so it is refused and nothing is rolled; a roll the table should not see is made in the player's private
  channel with the Keeper, linked to the campaign (docs/CAMPAIGNS.md, "Rolls are open to the Keeper;
  private channels"). A Keeper's, an assistant's, a non-participant's and anyone's outside a campaign
  stay hidden, written to no campaign history. `/roll` is never stored, hidden or not. Hiding covers the roll and Luck spent on it
  with the button under the result; a separate `/pulp` Luck spend made afterwards is announced as usual;
- private rolls for a campaign's players ended (the owner's decision: the Keeper sees a participant's rolls). A
  campaign's stored `roll_visibility` "private" still reads and validates (it is one of the four fields
  upstream's profile stores, and every stored roll keeps its own copy of the rules) but nothing follows it:
  such a campaign plays as public, `/keeper rules` no longer offers the setting and the service refuses
  setting it. What was stored before keeps working: a roll stored private stays private (its message, its
  Luck prompt, a talent applied to it, its `/rolls` tag), and the "private roll" lines already in a
  campaign's history are shown as before;
- a campaign's stored "private" rule is copied unchanged into every later rules version (a change of another
  rule keeps it), and no command sets it back to public; everything reads it as public;
- an ordinary `/check`, or a request's "Roll without the talent", delivered twice with the same interaction id
  stores two rolls: only a declared part makes a roll safe to repeat (by its request id). Discord delivers an
  interaction once, so this needs a fault outside the bot;
- a participant's `/pulp heal` in a campaign is logged in its history as Pulp healing, which the Keeper cannot
  revert (as Scratch); a wrong heal is corrected with `/keeper adjust`;
- the states the bot holds cover participants of a campaign only, by the campaign's ruleset (a Pulp hero in a
  standard 7e campaign gets the 7e states, and the reverse); a personal hero outside a campaign holds no states (the
  wound post still says what the hit means), only the marks it carries from a campaign it left ("Marks that travel"). Standard 7e wounds and healing: docs/CAMPAIGNS.md section 3 and
  docs/ROLLS.md section 10;
- A hit that changed no points or marks can be reverted on its own, even after later wounds.
  A hit tied to an MP spend still restores those MP and follows the usual order.
- hit points are reverted newest first (ours, fix run X; both rulesets): the Keeper's Revert of a change to an
  investigator's hit points (an HP line, or a hit at 0) is refused, in words, while a later line changing that
  investigator's hit points or wound marks still stands: a later HP line of any kind, a later hit at 0, or a later line
  that set or removed a wound mark by itself (the Keeper's own Remove condition, a ruleset change's removal). The
  refusal names those lines as History shows them and says what to do: revert them first, newest first, or set the hit
  points with `/keeper adjust` and correct the marks on the Console. The marks a change set itself, and the removals
  it made, are its own lines and go with it: a dying roll's death is tied to the hit that made the hero dying, so
  reverting that hit takes the death too. Because nothing later stands, reverting a change takes away the marks it
  set and puts back the marks it removed, in both rulesets (Pulp: the heal that ended Dying, Dying again; 7e: the First
  Aid that stabilised, Dying again, with **Roll CON (dying)** on the revert's post; the hit point lost on a failed hourly
  roll, Stabilised again; a Medicine or a gain to half the maximum, Stabilised, Unconscious or the Major Wound again;
  the week's recovery that removed the Major Wound on an Extreme, the Major Wound again). Each removal the bot writes
  names its change (the removal line's new value); removals written before this were tied to no change, so reverting
  an older change puts back nothing of them (the Keeper reverts the removal's own line). A mark the Keeper has put
  back by hand is not doubled, nothing comes back beside Dead, one Unconscious mark at most is held, and nothing comes
  back that would not fit the sheet (below). Reverting a mark's own removal line by hand is refused when the mark
  would not fit now: Major Wound or Stabilised in a Pulp campaign, Dying (or the Unconscious from 0) above 0 hit
  points; except (fix run FX12A) when the removal was written by a hit-point change that still stands and could be
  reverted now (a 7e First Aid's 1 hit point that ended Dying): then that change is reverted, the hit points first,
  and the mark comes back with it;
- a wound mark is never judged stale (ours, fix run X): where a mark is about to cost something (the dying roll, from
  its button or a plain `/check CON`; Avoid death from a dying hero's post; the standard 7e hourly roll), the bot
  first checks that the mark still fits the sheet as it is now. Dying means 0 hit points, in both rulesets; so does the
  Unconscious from reaching 0, except beside Stabilised in standard 7e (First Aid leaves it); Stabilised means below
  half the maximum (First Aid leaves 1 hit point, and every other gain ends it). A mark that does not fit (hit points
  set some other way, a rejoin, anything the history does not show) is removed with one public line naming the hit
  points, and nothing is rolled, spent or killed for it: a plain `/check CON` stands as an ordinary check and its
  message says so. Dead, the Unconscious of a failed CON roll and the Major Wound are not judged this way;
  When a campaign moves to Pulp, Major Wound and Stabilised are removed (the Keeper's reply names whom) and are not
  marked again if it moves back. When it moves to standard 7e, the reply names those marked Dying with no Major
  Wound (7e cannot produce that, Keeper Rulebook p. 120); the marks are kept for the Keeper to correct. The week's recovery knows no weeks: posted again within twelve hours it asks first,
  and after that it posts without asking. The hourly and the dying CON rolls are offered on each post, not tied to a clock;
  the table tracks hours and attempts.
- In both rulesets, an injury from an earlier game day requires Hard Medicine and rules out ordinary First Aid
  (Keeper Rulebook pp. 65, 69, 120–121, Pulp pp. 37–38, 66–67). This applies to **Heal** and `/pulp heal`.
  For late Medicine use **Heal** on the qualifying roll or declare an Extreme success with `extreme` if
  rolled at the table. Emergency stabilisation and Pulp's daily follow-up point keep their own rules.
  The table judges unknown dates and hours. We use the last hit still standing in History, with its
  original date if Tough Guy reduced it. HP lost in place of MP for an adjustment or a psychic power counts
  as an injury on the day of payment (Keeper Rulebook p. 176, Pulp p. 83). Losing a temporary hit point, Battered and a changed
  HP maximum do not start a new treatment period. Older History entries without a recorded cause can look
  like damage. The Keeper judges those at the table.
- **A day's rest** in a Pulp campaign gives the Pulp day's natural healing (2, or 3 with Quick Healer), without a
  daily Medicine roll's extra point; a hero whose day was already healed with `/pulp heal` is healed twice, and the
  Keeper reverts one (the rest's post says so);
- A failed judged CON roll can be pushed while eligible for Luck ("Rolls the bot judges"). A successful
  push settles the result again, including the CON roll for a psychic cost.
  Luck is not offered on a Keeper's concealed `/keeper check` (an offer would reveal it) nor on a bare `/roll`
  (no target, nothing stored: B14 L-8); the Evil Eye spell's ban on its victim spending or gaining Luck (Keeper
  Rulebook p. 259) is the Keeper's to enforce, the bot not tracking spells; `/pulp shrug_fumble` reads only the hero's
  latest roll, so after a later fumble of another skill a weapon's earlier fumble is refused with it (B14 L-7); on a
  personal sheet Luck that makes a psychic cost's CON roll a success takes the rest of the cost from hit points
  whatever changed the sheet since (the bot holds no history there; B14 L-3); a dying hero's **Roll CON (dying)** is offered
  on each post again, not tied to rounds, so the table says when the round ends (any CON check the dying hero makes in
  the campaign is read as the dying roll, except the wound's own **Roll CON** and **Roll CON (psychic cost)**, which are
  never read as it, and a Keeper's concealed `/keeper check` CON, which is not read as it either); a CON check to stay conscious typed with `/check` is read as that roll only while the hit that asked for it has no answer (batch 16 S-2);
- The bot cannot tell when a typed wound duplicates a hit already saved. Use the original post and check History
  before correcting a hit.
- when a roll was stored but its message could not be shown (the warning that points to `/rolls`), the roll's
  detail in `/rolls` can still say Luck may be spent through the roll's button, though no message carries one;
- the `declare` list still offers the Keeper's choice for Scary, Shadow and Handy while `hidden:True` is typed
  in; the command is then refused, with nothing rolled;
- when Discord refuses the public post of a participant's campaign action (a Pulp Luck spend, say), the player
  still gets the result privately, and the Keeper's history keeps the change;
- the text Discord fixes when commands are registered (command and option descriptions, the choices
  of an option) is English only. Upstream shows English and Chinese together there, so a
  Chinese-language user no longer gets Chinese in those places.
- The investigator list and most editor buttons stay English, as do some character replies.
  `/language` selects
  entries from the text catalogue (`cocbot/catalogue.py`) for creation, skills, many `/check` lines and parts
  of the sheet, including Pulp, belief, specialisation names and the campaign note.
- `/check` accepts Chinese names and aliases. A typed Chinese name stays Chinese, a picked skill
  normally shows in English and a specialisation uses the player's language. An occupation's Keeper note exists in Chinese only and is shown only when the
  language is Chinese or both. The remaining import notes on standard occupations (the "approximation"
  lines, for Art/Craft and a few others) still quote the Chinese source terms. The message after creating a standard
  7e investigator begins with a paragraph in English only; its lines on the ruleset and the campaign follow the
  language.

Other limits:

- If database damage leaves an active investigator without a sheet, Leave, Remove and End refuse until the sheet is repaired. The same refusal answers every other campaign action that reads the cast (the Keeper's roster panel, group wound and Sanity-day reads, joining) until the sheet is repaired.
- History can revert a talent given or removed with `/keeper change`. For skill or characteristic corrections,
  run the command again with the old value shown on the post. An ended campaign (`/keeper end`) cannot be reopened by the bot, and is
  reached only by its number (`/keeper panel campaign:<id>`), where nothing more can be written; a Keeper's change of
  DEX or EDU that raised a trained Dodge or Language (Own) to its new base is not undone by running the change again
  with the old value (fix run FX13K; the skill is changed back with `/keeper change`);
- combat (docs/ROLLS.md section 13): enemies are not tracked, so damage to them is shown on the post (with the
  armour a Keeper types), not applied; only a campaign's participants can take a damage post through **Apply to…**.
  Full auto can split fire with `targets:` and `yards:` (Keeper Rulebook pp. 114–117, 410). The Keeper still
  handles the firing arc and picks the targets for Pulp suppressing fire (Pulp pp. 64–65). A damage post's
  Armour and Apply buttons, like a roll's own buttons, go after 30 minutes; `/keeper adjust` still applies a hit by
  hand. Automatic fire uses the weapon picked before it (batch 15), and reads its ammo only when it is a plain number on
  the sheet. An Apply interrupted partway (a refusal on a later hit) keeps the hits already written and is
  not offered again: the Keeper finishes by hand;
- opposed rolls (`/check opposed:True`, docs/ROLLS.md section 9) take no after-roll talents on either side (ours).
  Each side gets the automatic talent die, as `/check` gives it; the starter's `talents:False` takes it off the first
  side, and the side that answers cannot turn it off (ours). Luck (batch 15, lane L): each side's own, as on any roll;
  after a restart it comes back from the old button or `/rolls roll:N`, inside the roll's 30 minutes;
- combat, sweep C (docs/ROLLS.md section 13): an opposed roll of Fighting against Fighting is read as an attack by the
  side that started it (ours), said on the comparison, and a Keeper can say the other side attacked, once, until damage
  is rolled from it; Fighting or Throw answered with a typed value asks a Keeper whether the defender dodged or fought
  back. A Firearms or Bow skill in an opposed roll is not judged at all: the comparison says how the book resolves a
  shot (the shooter's own `/check`; diving for cover). An opposed roll using a Firearms skill is always read as a shot,
  even when the other side rolled something that is not a defence (a characteristic, say).
  A Throw made with a weapon picked (or unarmed) cannot be pushed (ours: read as an attack). Which
  weapons the tables treat apart from their family is a short name list (`data/combat_weapons.json`); a weapon not
  on it takes its family's defaults, and every damage post says what it assumed;
- combat, batch 16 lane C2 (docs/ROLLS.md section 13): a malfunction is not tracked: the post says what clearing a
  jam takes and the next `/check` fires as rolled; which guns only had a dud round and which jam is told by words
  on the post, not by the weapon; Roll damage on a participant's campaign roll is open to every Keeper and assistant
  of the campaign (the bot does not record which Keeper made a roll for an absent player); two barrels whose
  hit-point lines are reverted come free again only together; a Pulp jam ignored with Luck still shows the clearing
  line on the roll's own post (the payment's post says the trouble was ignored);
- combat, batch 15 (the weapon picked before the roll, docs/ROLLS.md section 13): a Keeper's concealed `/keeper check`
  asks no weapon, so nothing is judged from one there (no malfunction, no chainsaw fumble, no damage). The private
  weapon question on a player's check survives a restart for its original window. A weapon cannot be changed
  after the roll. A plain number roll takes a list weapon. For an opposed NPC hit the Keeper enters the
  dice on the comparison. Fighting back deals ordinary damage even on an Extreme (Keeper Rulebook p. 103).
  The sheet matches a list weapon by name and skill, including English and Chinese aliases for blasts. A copy
  renamed beyond those names is offered again. For
  the same reason a list pick is taken as the sheet's own gun only by that name (batch 16, lane C1: a gun renamed on
  the sheet and picked from the list fires as a borrowed gun with no count);
- combat, batch 15 lane A (ammunition, docs/ROLLS.md section 13): a gun already on a sheet has no magazine size until
  the player gives it (Reload asks once, or the weapon form's fifth part). A Throw, Artillery or Demolitions weapon
  needs only a numeric count. A Shuriken starts with two uses. Its plain 2 allows two throws without a rate
  penalty (pp. 257, 261, Keeper Rulebook pp. 401, 405). The bot leaves nonnumeric counts
  (`20/30`) alone and starts counting
  a list gun when it joins the sheet. The bot assumes a reusable one-shot gun is loaded for each attack.
  A disposable LAW remains empty until replaced (Keeper Rulebook p. 406).
  A Keeper's concealed `/keeper check` takes no round (it asks no weapon). Reload offers **Full** and, for guns
  loaded round by round, **+1** and **+2**. The Keeper tracks rounds and applies the load-and-fire penalty
  when appropriate (Keeper Rulebook pp. 113, 405). **+1** reminds the table immediately and on that gun's next shot.
  The weapon menu and Reload survive a restart for their original windows. If the bot restarts while asking
  about shotgun targets, use `/check` again for unrolled shots. If Add expires after a roll, add the weapon
  on the sheet and account for shots already fired. A hidden check keeps the resulting sheet changes private.
- Tough Guy, batch 15 lane T (the bot's own readings): only the hero's newest payment in the campaign is drawn on (an
  older one is not reopened); a payment of another round's leftover comes off a later hit only when its player presses
  **Apply Tough Guy** (on the post, before or after the Apply), while a payment made with `/pulp talent_luck` at or
  after the attack roll and not yet held or drawn on anywhere comes off at the next Apply by itself (one paid on a
  post's button is held for that post); a Keeper may press for an absent player only once the hit is applied to one hero with
  Tough Guy, and the Luck is then recorded as the player's spend (as a Keeper's CON press is the player's roll); a
  damage post that cannot tell whose hit it is (before the Apply with several heroes holding Tough Guy, or hits on
  several of them) carries one **Tough Guy** button answering each player privately with their own hero's buttons; a
  hit is taken again only while no later hit-point change of the hero stands (refused in words: the Keeper reverts
  the later change first); the buttons live as long as the post's other buttons (30 minutes) and not across a
  restart; payments made before migration 132 were closed by it (fix run FX15T: accepted as it is: a payment open when
  the update is deployed is closed, its Luck kept spent; finish or end open payments before the update); fix run
  FX15T: the receipt's **Enter the damage** uses only what the hit really lost (a hit of 2 uses 2; the rest stays
  open); after a Keeper's History revert gives a hit's points back, that hit's own post is not drawn again by the
  revert (its next press, or any later hit's post, offers them);
- combat, sweep D (docs/ROLLS.md section 13). The modern switch adds the Keeper Rulebook's modern weapons.
  The period pipe bomb and blasting cap remain off the list. A choice of magazine sizes defaults to the first.
  **Full** uses the Minigun's listed capacity of 4,000 when the editable size is blank. Burn and stun are the
  Keeper's. For blasts the Keeper picks each hero's ring (pp. 260–262, Keeper Rulebook pp. 405–406).
  The Keeper can resume with `/rolls roll:N` in the original channel, even after a restart.
  We use one total including any Extreme damage and round fractions down before armour (our reading).
  A shotgun's two shots asked to go at one target go to one participant on one post
  (batch 15, lane A); other shots can be split between targets at Apply, hit by hit. Heavy Hitter is paid after its melee hit and before its Roll damage (ours: the book ties the die to
  dealing the damage); a payment with no such hit is refused, nothing spent. fx13y: when a tie broken with Luck or a
  Keeper's swap of the attacker takes that hit away before its damage is rolled, the payment is given back (a Luck
  line "Heavy Hitter's Luck given back" in the campaign's history, and a pulp_events row the other way, once) and the
  new comparison says so (ours: the book ties the die to dealing the damage). Insane brutality is rolled twice even on a
  roll made with `talents:False` (ours: the talent is not optional), but not under standard 7e rules. Luck on a tied Extreme is offered only between two
  rolls the bot holds (an opposed `/check`), not between a roll and the Keeper's dice;
- combat, batch 15 lane L (Luck on opposed rolls, several shots and automatic fire, docs/ROLLS.md sections 2, 9 and
  13): a set of shots or volleys rolled with `hidden:True` offers no Luck on its rolls (its post is private, and the
  Luck button goes on the public post only); a volley of a post made before this batch takes none (its bullets were
  not kept by volley); once a hit of a set is applied, its post's **Spend Luck on a roll…** stays until the post's
  buttons go and refuses in words; a jam on a set ignored with Luck does not fire the shots it stopped (the player
  fires them with a new `/check`; ours); a single attack's **Ignore the fumble** button keeps that name on a jam, its
  confirmation naming both; fix run FX15L: what a comparison last posted is kept in memory only, so after a restart a
  comparison Discord refused after a Luck spend is not posted again by a press (its buttons no longer answer anyway;
  `/rolls` shows both results); an Apply menu opened before Luck changed its set is refused and drawn again, not
  applied as it stood;
- making a character for a campaign ("Making a character for a campaign"): the campaign lists (the `campaign`
  option's list and the Campaign screen) show at most 24 campaigns besides "No campaign" (the Campaign screen holds
  the draft's own campaign whenever the player may choose it there, and says how many it leaves out; the option's list narrows as a name is typed); a campaign with no channel
  linked anywhere is offered only to its invited and active members. A change of characteristics can raise a skill's
  base above the cap after points were spent on it, which shows as an error at Review and is put right by lowering its
  points. A 7e campaign's cap above 99 leaves 99 in force. The cap and the talents number follow only the campaign the
  draft was made for: joining another campaign checks nothing more than the join notes. The join note kept in the
  campaign history is stored in English, whatever the reader's language. Once a Keeper sets a cap other than 80 (0
  included), the campaign's rules carry a setting the code before the cap cannot read: going back to an older version
  of the bot needs those campaigns' caps set back to 80 first (the rules versions saved before that, and the rolls
  made under them, keep the setting). A points form that refuses several skills at once, in bilingual mode with a
  long campaign name, can show its last refusal cut short to fit one message; nothing is saved, and the refusals
  before it are whole. The join line in the campaign history is fitted to its 200 characters by naming fewer skills;
  the helper that does it is used only where a bare count of the skills fits, since given less room than that it
  would return more than the room. The ruleset of a new investigator is decided when `/character create` is used: a
  Keeper's change to the campaign's ruleset or its `other_rulesets` while the form is open is not followed, and a
  line saying the campaign's ruleset replaced the one asked for then names the ruleset the campaign had at the command;
- **Rearrange** judges only the bot's own rolls. The characteristic forms still take any numbers,
  as upstream (they are how dice rolled at the table are entered), a draft can be rolled again as often
  as the player likes, and the sheet does not say whether its numbers were rolled or typed. The limit
  is therefore a guide for players using the bot's dice, with the Keeper as the check;
- typing in a number that was not rolled, or moving a Pulp hero's core characteristic, ends rearranging until the
  rolled numbers and the core are back as they were; re-rolling the core or switching ruleset ends it
  until the characteristics are rolled again. Rearrange first, then apply any typed changes such as
  standard 7e age adjustments. A core moved away and back is still marked as pending on the Archetype
  step, as before;
- Fast Load's choice lists the hero's own Firearms specializations but cannot name a new one (a definition
  exists only while points, a pick or a value use it): give the new firearm a value or points first. Linguist's
  languages are not asked for; note them in the investigator's notes. Fast Load's choice of a specialization whose
  last use goes later shows its key;
- the family's own skill of Fighting and Firearms is listed at 00 (Art/Craft at 05, Science and Custom skill at 01)
  in the full skills list, as the way to name one; a Fighting or Firearms specialization named on a screen and not
  saved yet shows that 00 in a points form's label until the save, which uses the base given;
- two **Choices** panels open at once are not checked against each other: a pick named in an older panel can
  overwrite one saved since in a newer panel, without a warning. Close an old panel before opening another;
- an own language's name can be changed but not cleared;
- `/check` of a Fighting or Firearms specialization no sheet holds is an unknown skill, since its base is not known
  (sweep O): name it with its base and a value first;
- personal interest points on Cthulhu Mythos with the Keeper's agreement (Keeper Rulebook p. 36, Pulp p. 34) are not
  offered in creation; the Occultist's elective is (docs/OCCUPATIONS.md section 8), and any other agreed value is set
  on the finished sheet;
- an occupation's named specialization (Pilot (Aircraft), Latin) is a Review note only where the data names it
  (docs/OCCUPATIONS.md section 8);
- without a campaign deciding the number, guided creation requires at least the hero’s own setting and flags
  extras. Basic and imported sheets can finish with a different count if they meet the archetype requirements.
- a specialization in use is shared with every player and is not renamed by the bot; its spelling is
  the first one saved. The naming menu shows at most 25 (the book's suggestions, then the hero's own,
  then others') and **Type another…** reaches the rest. A name that is not plain ASCII letters and
  digits, or is too long for a readable key, gets a key made from a hash of its matching form;
- the 200-per-family limit is counted without a lock shared between database connections, so two
  saves at the same moment can pass it by one; the bot runs as one process, which makes this unlikely;
- the rest of the sheet ("The rest of the sheet"): at most 20 weapons; with every box, the story and the gear
  filled to their limits and many long weapons, the Story & gear page can run out of room and ends with a line saying
  so (the player's Weapons screen still lists every weapon; the Keeper's pages do not). Cash and assets are text the
  player keeps: the bot does no arithmetic on them;
- the personal-interest management screen's selector lists at most 25 skills; with more holding
  interest points, **Other skill** (whose pages reach every skill) edits the rest;
- a bare domain name or invite text ("example.com") is accepted as a specialization name, and
  Discord may show it as a link;
- specialization names are screened for the invisible characters listed in "Specializations" only.
  Other unusual characters are not screened: letters that show as blank in some fonts, and look-alike
  letters from different scripts (a Cyrillic "о" in a Latin word), which make two names that look the
  same but are different specializations;
- in the English fixed-width skills table, Chinese characters and emoji in a specialization's name
  take more width than one column, so that row's numbers may not line up with the others;
- a skill cannot go above 200 at creation or through development. This is a technical limit, and the book leaves values over 100 to the
  Keeper (item 1.15);
- Lore is offered under standard 7e too, as the Keeper Rulebook's uncommon skill (p. 56, pp. 68-69);
  the bot notes it for the Keeper at Review but does not ask for the Keeper's agreement itself;
- a Pulp hero can be finished with no age entered; an age that is entered is checked (item 1.4);
- a hero holding Psychic Power with no points on a psychic skill gets a reminder on Review, not a
  block, since a power may be left at 0;
- **Show all skills** and the point forms' mode (set, or add and remove) on the Skill points screens are
  remembered per player only until the bot restarts, and apply to every draft that player opens;
- in bilingual mode a few lines put a value already shown in both languages inside each language's
  line, so it reads twice: the number of talents in the message after creating a Pulp hero, the
  ruleset's name in that message, and the hit point formula on the Pulp options panel. The rules summary,
  the role and the ruleset in `/keeper rules`, `/campaign info` and the Keeper panel's footer, and the
  campaign and cap lines, show each language once;
- the skills list is a fixed-width table in English and a plain list in Chinese and bilingual mode
  (Chinese text does not line up in a table). With two-digit points an ordinary English row is at most
  36 characters and a row holding points from all three budgets is 40, which can wrap on a narrow
  phone; three-digit points on a Pulp hero add a character each. To keep its row narrow,
  Credit Rating is shown in the English table as `Credit (10-40)`, with the occupation's range;
- when a screen holds more text than one Discord message allows (bilingual mode with every skill
  shown, or points on nearly every skill), the skills list ends with a count of the skills not shown;
- an untouched skill is listed at the value the sheet holds for it (its base, what a talent gave, or
  a hand-entered value). A skill holding points and a hand-entered value not yet reconciled is listed
  at base plus points, as before; Review lists hand-entered values separately. Review lists occupation
  skills and skills with points only, so a talent's starting value (Cthulhu Mythos 10 from Mythos
  Knowledge) is on the full list and the sheet, not on Review. A base that cannot be worked out because
  a characteristic is empty is shown as `?`, in the list and in the forms;
- the Archetype points screen has no mode button of its own: the mode is switched on the Skill points
  screen and kept;
- any change to an investigator makes every screen open on it out of date ("Out-of-date screens" in
  section 1), even one that changed something the screen does not show (a biography edit, a Luck spend
  at the table); the screen is drawn again as it is now and the press is made again. Most saves that
  change nothing (a biography form submitted unchanged, making the active investigator active again)
  move the number too, so they can make other open screens out of date. A save that finds nothing to
  write does not: a points form with no change (it answers that nothing changed), and choosing the
  occupation, ruleset or campaign the draft already has;
- the revision is a bare number per investigator, not tied to whom the screen was drawn for. A screen
  sends it only with the investigator it was drawn for (each screen and form keeps that investigator's
  id with the number). The writers that find their investigator when they run (the `/pulp` actions,
  the Luck spend and a talent part declared with `/check` that costs Luck, which act on the active hero or the
  roll's, `/character unselect`, and leaving a
  campaign) are reached only from commands and play, which send no number; were a screen to send one,
  it would be compared with whichever investigator they found;
- the tests' guard on writers (tests/test_stale_screens.py) sees only writers some recorded test runs, and checks
  that a revision update came earlier in the same transaction, not that it was for the investigator
  written, nor that it changed a row;
- a specialization name typed with the Turkish dotless ı and the same name with the dotted i (or I)
  are two different names: "Language (Istanbul)" does not find "ıstanbul";
- a Chinese label meaning "native language" (such as 母语) is accepted as a Language specialization:
  it makes a foreign-language skill of that name, separate from Own Language, which `/check 母语` still
  reaches;
- a value lowered on a family's own skill (one held from before specializations) is what `/check`
  rolls against for that skill;
- random talent rolls draw only talents the hero does not hold; when fewer remain than asked for,
  fewer are returned and the message says so;
- `/pulp wound` treats stored hit points above the maximum as the maximum;
- a campaign heal adds what the hero actually gains (never past the maximum);
- a hero whose hit point maximum works out to 0 (very low CON and SIZ) gets a polite refusal from
  `/pulp wound`, Scratch, Avoiding Certain Death and `/pulp heal`;
- a button that has stopped (the next-round button once used, a confirmation the bot refused) can still
  look pressable; pressing it again changes nothing: the bot says privately that the post's buttons no longer work
  and takes them off it (batch 16 B-1, below);
- if Discord refuses the bot's first reply to `/pulp talent_add` or `/pulp talent_remove`, the change is made
  (and written to the history of each active campaign the hero plays in) but no receipt is shown; if it refuses
  the first reply to `/pulp table`, nothing is stored and the result reaches no one, so the player rolls again;
- a long public result goes out in several messages; if a later one is refused, the earlier ones stay in
  the channel while the private notice says the post failed;
- random talents re-roll a talent the hero already holds, as the book says, so the rolling ends with
  certainty only in the probabilistic sense;
- an extreme draft (about 25 skills given hand-entered values before an occupation is chosen, in
  bilingual mode) can make the Review screen larger than Discord allows; lower the hand-entered values
  with `/character edit` to continue;
- keeping a core that moved leaves the previous core's value as it was rolled, and after resuming the
  offer to re-roll the previous core is no longer shown;
- Re-roll and Keep on the Archetype step go on to Talents even when other characteristics are still
  empty; the Characteristics step can be reached from the panel;
- a ruleset-switch refusal that names very many long-named investigators can exceed one message;
- Avoiding Certain Death with stored campaign hit points above the maximum can lower them to the
  maximum;
- the Keeper's history screens show the most recent events that fit (the Recent field about 1,000
  characters, the History screen about 4,000) and have no paging; Pulp history lines carry their outcome,
  so with long reasons or in bilingual mode fewer events fit and the oldest drop off the screen first;
- a Luck recovery line in the history shows the rolled gain, which can be more than the Luck actually
  gained when the result is limited to 99 (the recovery table's row shows both);
- a Sanity roll's **Reduce with Luck** is refused once a later Sanity loss of that investigator stands (docs 2.5); a
  later loss the bot logged no line for (a `/keeper adjust` or `/adjust` on a hero already at Sanity 0, which changes
  nothing) is not seen, so a reduction after it still gives Sanity back;
- Campaign Luck recovery skips heroes marked Dead. A change of ruleset before confirmation
  brings up the current rule for a fresh confirmation before any dice roll. The bot checks the last twelve hours again
  at confirmation and asks **Run it again** before repeating a recovery; a recovery's gain is Keeper-revertible from the history (the
  other Pulp Luck events are not). Our reading: a Pulp hero playing in a standard 7e campaign rolls the 7e
  recovery, without Lucky's die, since the campaign's rules decide;
- the sheet editor's labels aim at 14 characters for a phone; **Review & finish** (15) and
  **Occupation & skills** (19) are longer, within 20. The editor's fixed labels (Bio, Roll,
  Skill and the like) are English in every display language, as upstream's were;
- occupation choices save themselves only when one selection fills the group; ticks that leave it short,
  or a change that would return occupation points, wait for **Save choices** as before;
- the Review notes kept with a finished hero are those of the moment it was finished; nothing updates
  them afterwards. A standard 7e investigator always carries the age-adjustment note, since the bot
  does not apply age adjustments;
- talents suspended by Amnesia ("Talents in play", "Talents suspended"): the condition is set only for a hero
  playing in a campaign (a bout rolled outside one changes nothing); the wound text's reminder lines still show while
  it is held. An expired button can reopen the question for the same Amnesia mark.
- Psychoanalysis: reverting a **Treat**'s Sanity line in the history leaves the halved insanity as it is (the Keeper
  edits it), and the "can no longer treat" line of a fumble is not undone by reverting the fumble's Sanity loss; the
  standard 7e month between therapies counts game days only (batch 16 S-9: a Keeper who does not use `/keeper day`
  gets no question);
- the Keeper-approved option of a psychic attack in place of a hero's talents (p. 86) is not offered: it
  cannot be chosen on the Talents step, and the bot does not run psychic combat;
- the talent buttons under a roll and its Luck menu keep their 30-minute window. An open request
  for a Keeper to choose an effect of Scary, Shadow or Handy keeps the original time limit and
  the last recorded pick across a restart.
- a roll press on such a request that fails in a way the bot did not foresee closes the request and tells the
  roller to look at `/rolls`, as the roll may have been recorded; when showing the result is what failed, the
  request's message can still show its buttons, and pressing them gets Discord's own failure message and rolls
  nothing;
- such a request whose message could not be changed (a pick, a pick cleared, a Cancel, its closing line) is closed,
  even when Discord in fact showed the change: the message can then show a pick or buttons that no longer answer
  (Discord's own failure message); nothing was rolled, so the player makes the `/check` again;
- a press on such a request whose acknowledgement Discord took but whose answer was lost does nothing, and the
  presser sees nothing from the bot;
- what the request is built to withstand (its fault model, written out in `tests/test_keeper_talent_choices.py`): presses in any
  number and order, by anyone; any call to Discord failing, whether or not Discord applied it; any failure of the
  planning, the roll or the database during a roll press; a press abandoned while it waits. The tests cannot verify Discord delivering presses in
  another order than they were made; and what a player's Discord client actually displays, which no test sees;
- a talent applied after a roll cannot be undone: the old roll stays, marked as replaced, and the new one
  stands;
- Luck spent on a roll ends applying talents to it: spend Luck after applying, not before;
- damage rolled for an attack ends applying talents to that roll too, as it ends Luck (docs/ROLLS.md "Luck and
  damage"): one attack, one damage roll; a formula the bot cannot read rolls nothing and ends neither;
- the new roll written by an applied talent opens its own thirty-minute window for Luck and for further
  talents (a roll applied to at minute 29 can take Luck for 30 more minutes);
- applying a talent after a roll follows the rules stored with that roll, even if the campaign's rules (its
  ruleset included) changed since: a roll made under Pulp rules can still have a talent applied within its
  window;
- once a roll is stored the bot no longer knows whether an INT roll was typed as Idea (or an EDU roll as
  Know), so after the roll a part is matched to the roll's characteristic only. Only automatic parts, added
  when the roll is made, use a part's `except` list; Sharp Witted's die is the only part with one;
- a Keeper or outsider rolling in a campaign channel cannot declare a part that costs Luck (their own hero's
  Luck is not touched from there, as for `/pulp` Luck spends), so the `declare` list does not offer it there;
  a hero playing in a campaign that declares one outside that campaign's channels is refused (its Luck changes
  only there; docs/CAMPAIGNS.md);
  free parts can be declared;
- manual lines are worked out from the talents the hero holds when the message is built, so a talent added
  or removed between a roll and a Luck spend on it shows up or disappears on the updated message;
- after Mythos Knowledge lowers the SAN maximum, a campaign's stored SAN can stay above the new maximum: every
  read (the sheet, the Keeper's screens, `/check SAN`) caps it, so play uses the right number, but the stored
  number is only lowered when the Keeper next sets it;
- Luck paid for a talent with `/pulp talent_luck` away from a roll is not tied to any roll, so it does not
  withhold the improvement check (p. 62) of the roll it helps: Iron Liver's payment for the rolls it frees from
  the drink penalty, or Master of Disguise's die paid that way and added by hand. The Keeper withholds the check
  by hand if they read the rule that way. Master of Disguise's die declared on its roll is the only paid benefit
  the bot ties to a roll;
- a Keeper's or an outsider's own hero in a campaign channel is told to change their resources on their own
  sheet, but the `/pulp` commands some talents point to (Resilient's points in `/pulp sanity`, `/pulp talent_luck`
  for Resourceful and other talents that pay Luck, `/pulp wound` for Insane constitution) refuse there and say to
  use them in a channel not linked to a campaign, where their own hero's Luck and sheet are used (a hero in no
  campaign);
- the talent rows stored with rolls are append-only: the database refuses any change to or deletion of a row. An
  `INSERT OR REPLACE` on a request id already used would still replace a row (SQLite runs no delete check for
  it); no code writes one, and a test scans the code to keep it that way;
- `/adjust` and `/keeper adjust` carry no request id: a command delivered twice would apply twice. Discord delivers
  an interaction once, so this needs a fault outside the bot;
- the outcome of a hit shown by `/adjust` and `/keeper adjust` follows the campaign's ruleset: Pulp's (the same test
  `/pulp wound` makes for a participant, so the two always agree) in a Pulp campaign, the standard Major Wound rules
  (docs/ROLLS.md, "Wounds and healing in a standard 7e campaign") in a standard 7e one; an investigator of the other
  ruleset in a campaign that allows them is judged by the campaign's rules on its own hit point maximum. It uses the
  loss asked for, not the part applied;
- Sanity over a day ("Sanity over a day", section 3): the INT roll's result is read when it is posted, and Luck or a
  push changes it only while nothing later stands (batch 16 S-10); a typed `/check INT` is read as the loss's roll only
  on the loss's game day while nothing later has changed that investigator's Sanity or insanity (fix FX16C, ours;
  "Sanity over a day"), so a roll made later is the Keeper's to read; an earlier day's insanity
  stays after its loss is reduced or reverted (the post says it is still marked; the Keeper removes it); a Mythos gain
  is not given back when Cthulhu Mythos was changed after it (the post says so; the Keeper adjusts it); an insanity a
  revert sets (the day's total raised again, or Sanity left at 0) is posted with the revert but carries no **The Mythos caused it** (the
  Keeper adds the Mythos by hand), except one put back by undoing a Luck reduction, which is tied to its loss ("Reduced or reverted"); a `/keeper adjust quiet:` loss shows the
  old reminder line instead of **Roll INT** (only the Keeper sees it); a SAN change no campaign writer made is not in
  the day's total. An open **Roll INT** or bout question follows its original loss. The player
  can also type `/check INT` on the loss's game day.
- migration 108 keeps a stored Sanity above the cap when a participant has Cthulhu Mythos; every screen caps it;
- a Luck confirmation left open while its channel is moved to another campaign still applies to the first campaign;
- lowering a characteristic on the sheet outside the campaign lowers a current value above the new maximum with no
  post or history line (until sheet edits are logged);
- **Roll CON**, **Stay conscious (Luck)** and **Roll Sanity** can be recovered while open.
  Reverting a rescue's **Heal** entry in History stops the patient's **Roll Sanity** button
  from rolling. Older buttons saved without the healing entry cannot check it.
  A dying or hourly roll applies to the exact mark on its post. A wound's CON roll follows
  the campaign rules in force at the press and reports a change of ruleset.
- A psychic cost awaiting a CON roll keeps its original amount. The payment uses current MP
  and HP and reports any change to the shortfall. If MP cover it, no CON roll is needed. The Unconscious a
  failure sets is not tied to the MP change: reverting that change leaves it for the Keeper to remove. Payments made
  before this rule recorded a part still owed, and still show it. A hero already at 0 hit points (ours): nothing more
  can come off them; the CON roll is still made, a success and the power works with MP to 0 and the hit-point part
  judged as a hit at 0, which can mean dying or death (on the personal sheet, where the bot holds no states, the post
  says what that hit means and that the table applies it by hand; a power whose skill roll failed says the magic
  points, not hit points, were spent for nothing). Whether the power worked is read from the skill roll as it
  stands when the cost is settled, so Luck spent on it after the cost was asked counts;
- table entries left to the Keeper's judgement (shown as text, nothing applied): the "0/1D3 SAN" style costs of Green
  slime, Exploding animals, Screaming and Translucent skin (whoever sees it rolls SAN; the Keeper's **Sanity
  loss** button on that roll applies it); Hallucination's cost; Sudden aging's characteristic changes (the years are rolled);
  Withered hand's penalty die or -20. For insane talents the Keeper tracks durations and narrative outcomes.
  A wound preview is independent of a weapon damage post. Apply a given hit on only one of them.
- a table result's **Apply** and a skill's **Tick** can be recovered. A tick still depends on
  the roll's eligibility. Open the sheet again to navigate its pages.
- a talent's choice answered after the creation message has moved on to another step draws the Talents step again
  there (the choice is saved; **Next** leads on as before);
- a Keeper who raises the number of talents while a player's full Talents step is open leaves that message's empty
  lists greyed until it is drawn again (opening the step again does it); nothing is saved wrongly;
- the sheet as a PDF, sweep K: starting Sanity is kept from Finish on as starting Luck is (migration 127), so a later
  POW change does not move it; for an investigator finished before, it is POW less the package's Sanity, what the PDF
  printed until then. The Insane box holds the number the bot enforces: in a campaign, a fifth of the game day's
  starting Sanity, rounded up (section 3, "Sanity over a day"); elsewhere a fifth of current Sanity, rounded up
  (**ours**: what the day would count if it began now). Named specializations and ticked skills keep a line even at base.
  Changed values and improvement ticks get priority. The reply names every skill that did not fit, with
  a notes.txt attachment if the notes exceed the message limit. The package and what it spares head My Story;
- importing a sheet (`/character import`, "Importing a filled-in sheet"): only the two form-fillable sheets the bot
  fills are read; a scan, a printed-to-PDF copy, an encrypted copy or another layout is refused. Not read: the
  portrait (an image), the fellow investigators' and players' names (a campaign's; a warning when filled), the spending
  level (it follows Credit Rating; a warning when it differs), the Insane box (the bot's own number), the experience package (named in the reply when the
  export's line is in the story), and marks described only in the story (listed for the Keeper). An archetype with a choice of core
  characteristic and a Fighting or Firearms specialization the bot has never seen (its base unknown) are listed for
  the player instead of set. Text cut by a sheet viewer that does not keep a box's whole value comes across as the
  viewer kept it. A wrong name typed on the sheet that matches a different real skill is taken as that skill (the
  matching cannot tell). Reading is limited by size, field count and time, not by inspecting the file's structure in
  advance: a hostile file that pypdf reads slowly is stopped by the time limit, and its reading thread finishes on
  its own; a reply lost by Discord after the draft was made loses only the message (the draft stands, in the player's
  investigators), but a second `/character import` of the same file makes a second draft (" (imported 2)"): an import is
  never matched to an earlier one;
- the sheet as a PDF (`/character pdf`, `/keeper pdf`; README "Sheet PDFs"): the filled sheet keeps Chaosium's own scripts,
  so after the player's first edit in a viewer that runs them, the sheet works some values out again its own way: a
  Pulp hero with the low-pulp hit points option gets the full hit points back, Move becomes 9 when STR or DEX equals
  SIZ (the bot gives 8), and Sanity's maximum is cleared when the Cthulhu Mythos box is emptied (the bot always writes
  it, 0 included). A previewer with no form layer (some phone and chat previews) shows the sheet empty. The portrait
  is not placed (the bot keeps only its link). Text is drawn no smaller than 7 points (about 6.7 printed on A4 or
  Letter, the smallest comfortable to read): a box that holds several lines gets one line on each printed rule
  (the rules are read from the blank's own drawing; the rule beside a box's heading is not a writing line), a list
  with more lines than the box's rules runs together ("a; b; c") in the drawing only, and text that still does not
  fit ends at the last whole line with "…", named in the reply (its whole text stays in the field). A one-line value
  too long at 7 points is cut with "…" and the reply gives it in full. A skill on a custom line carries its family
  ("Art/Craft (Forgery)"). The end of the gear list says how many skills and weapons, and whether armour, are only
  on the bot ("More on the bot: 4 skills"; in English when the sheet's font cannot draw the reader's language). A
  viewer that redraws a field itself (Firefox's form mode, any viewer after an edit) uses its own spacing. The
  fellow investigators' player names are left blank (the five status boxes are ticked from the marks in force: "Marks
  that travel"), and skills past the
  sheet's named and custom lines are listed in the reply instead (so are identity boxes left empty for want of a
  value, with where each is set). Neither PDF has an armour box, so the reply lists the armour points when set.
  Starting Luck is kept from Finish on; for an investigator finished before it was
  kept (migration 119), it is the Luck it had then, which is the best record there is (the owner can correct it). Text the sheet's font cannot draw (Chinese) is
  written but shows as blanks unless the bot's operator adds a font (`cjk.ttf`); a player who later types new
  Chinese into such a box gets only the characters the bot put in;
- the Choices step's form (lane U3) cannot empty a group: nothing ticked, or a blank name, leaves the group as it is
  (a group is emptied with **Clear** on its own panel, **One group at a time**). When two groups of one form each
  have a family ticked (Science, Firearms), the naming screen opens for the first; the other stays open on the step;
- getting used to a horror (lane IN, "Sanity over a day"): a creature's name is free text, so a typo starts a
  new tally (the post names a close match; the Keeper reverts and enters the loss again, within the roll's 30
  minutes; a loss the player already reduced with Luck cannot be entered again from the button, and a loss of 0 needs
  no revert: the right name is used next time); a `/keeper development` run
  by mistake still lowers every tally by 1 (it cannot be reverted from the history); a loss entered as a plain
  adjustment counts toward no creature; two tagged losses entered at the same moment for one investigator could each
  read the tally before the other is written. Another bout while insane: a reduction that leaves nothing of a loss
  removes its bout buttons from the post, but a bout already rolled from them stands;
- Luck or a heal spent for nothing (lane Wn, `cocbot/pulp/spend_warnings.py`): the bot informs and refuses nothing.
  A confirmation shows the warning once, first, as Avoiding Certain Death's does; a command with no confirmation
  (`/pulp heal`) says it on its post. A confirmation opened from a result's own button (Ignore the fumble, Stay
  conscious (Luck), the next round, Avoid death, Reduce with Luck) is at its moment and shows none. Ours: "just" is
  the 30 minutes a roll's buttons work, and only the bot's own records count, so a roll made with real dice at the
  table brings a warning the player confirms past. What the bot cannot know, it does not say: a firearm malfunction
  (the confirmation does not read the weapon picked; the roll itself judges it, docs/ROLLS.md section 13); a wound on the personal sheet
  (`/pulp wound` there keeps no record, so staying conscious there is checked only for the round, after a round
  paid); the moments of Iron Liver, Stout Constitution, Tough Guy, Rapid Attack, Fleet Footed and Resourceful (a
  drink, a poison, a round's damage, a fight, an item found). Master of Disguise's Luck buys a die declared on the
  roll (`/check declare:`), so a spend with `/pulp talent_luck` always says it adds the die to no roll; Heavy Hitter
  with no melee hit to go to is refused instead (fx13c), nothing spent. Natural healing on the personal sheet has no game days and is never warned
  about. A roll the player may not see (a concealed check the Keeper made for them, or any private roll not posted)
  is never looked at, so no warning or heal note names or describes it, and a warning may then say no roll was
  found. Luck on a pushed roll was already refused (2.7, docs/ROLLS.md section 8); nothing was added for it;
- things the Keeper should see (lane Wn): a talent added to or removed from a finished hero says on its receipt that
  the campaign history has it (CX6 writes the line); a psychic-skill `/check` by a Pulp hero without Psychic Power is
  rolled as before, its message says the hero lacks the talent and no cost is charged, and in a campaign it writes
  one history line ("psychic skill rolled without the Psychic Power talent") at the roll, a concealed check's and each
  side of an opposed roll's included. Sweep S: a hero whose Psychic Power names another power (p. 25) is treated the
  same way for this skill (its message names the power the talent gives; the history line is the same one), and
  Review stops Finish over a mismatch. An unnamed talent also leaves the skill rollable without a cost.
  The post points to `/pulp talents` and the Keeper gets the same History entry. **Pay the cost** and **Roll CON**
  check the named power again at the press. The CON roll and payment are saved together.
  On a finished hero the Keeper can override the point restriction with a warning (1.17).
- sweep S (Sanity and bouts): a bout counts as possibly still running for the rest of the participant's game day
  until the Keeper answers **The bout is over** (the bot keeps no round clock); a loss entered with a Sanity roll's
  **Sanity loss** button, `/adjust`, `/keeper adjust`, the Console's Adjust form, a table's **Apply** or a therapy
  fumble asks. The 2D6 Sanity a skill reaching 90 rolls while
  *Permanently insane* holds is not kept for later: a Keeper who lifts the mark gives it with `/keeper adjust` if
  the table agrees (batch 14 S-1); a Console's Adjust form whose bout question is answered **The bout is over** writes
  its whole change with no second confirmation (batch 14 S-2, ours: the question names the change); both rulesets allow one answer per
  Battered question. After a restart the Keeper can resume an open question. A rolled phobia or mania keeps its name in the Keeper's language (English in bilingual mode)
  with the meaning shown in the reader's language. Pulp's own bout entries stay English data,
  the 7e tables and the two lists carry Chinese too.
- the rest of character creation (sweep P): a weapon saved before sweep P with attacks typed as `1/2` was saved as
  attacks 1 and ammo 2 and stays so until edited (the bot cannot tell it from a weapon really typed that way); a box
  of two unspaced pieces (`1/6`) is now one attacks value, where it used to be attacks and ammo. A Pulp draft made
  for a Pulp campaign shows on its sheet and editor the hit points that campaign's rule gives it at Finish, with the
  reason on its "Made for" line, and the creation greeting says it (closing sweep K); the other creation steps do not
  repeat it (Review and the Pulp options panel say what Finish sets); a title typed that happens to be a catalogue occupation's name
  ("Pilot" on an Author) is read as not typed, so the sheet shows the rules' occupation alone; a hit-point line logged
  by `/keeper low_hp` can be reverted from History like any other, which puts back the old value up to the maximum in
  force (the maximum itself stays); lowering a finished hero's maximum with `/keeper low_hp` leaves the wound marks the
  campaign holds as they are. The key connection marks a whole box. A Cthulhu Mythos typed by hand comes back
  after the Mythos package is changed or dropped, but while the package is taken again with a value lower than the
  typed one, the package's value is what the sheet holds. A campaign cannot choose which characteristic methods its
  drafts may use (docs/ROLLS.md "Point buy and quick fire"). A Language
  skill named in one language and the own language named in the other ("French" and "法语") are not seen as one, and
  a finished hero that already held both before sweep P keeps both until one is cleared.
- the quick-fire skill step (batch fifteen C, item 1.18) needs the characteristics to be the array now: a draft whose
  characteristics are changed away from the array goes back to the point budgets with its values left as occupation
  points (Review then judges them by the formula), and once a point is written there it stays on the budgets when the
  array comes back (the switch returns it); rolled characteristics that happen to be exactly the array make a
  quick-fire hero if no point was written yet. The values are kept as occupation points, so the Skill points list shows them as
  "+N occupation" beside the base. A placement at or below base saved before migration 141 left no record of which
  value the player used. The bot leaves it unassigned. A draft from before fix FX15X that holds any occupation or
  interest points is on the budgets until its player presses the switch (fix FX15X). A homebrew occupation
  with fewer than eight skills besides Credit Rating cannot place all nine values (Review says which are left), and
  an occupation whose Credit Rating range takes none of the values (none in the catalogue) is set by the Keeper;
- Before the first `/keeper day`, the table counts any daily point for a wound with no recorded
  treatment. A recorded treatment waits for the next game day. An investigator whose CON was set to 0 outside any campaign joins
  without *Dead*, and a day's rest can then heal them.
- batch 14, D-2: the bot cannot tell Telekinesis used as armour from its other uses, so **Push** stays on a failed
  Telekinesis check; the check's message says in one line that neither the armour use nor the combined Telekinesis and
  Throw attack is pushed (Pulp Cthulhu p. 85; fix run FX14L, FL-9).
- marks that travel (batch 14, lane M; "Marks that travel"): a player whose investigator is in no campaign cannot
  remove, change or add a carried mark: the sheet shows them read only, healing outside a campaign does not clear them,
  and they are cleared only by play or a Keeper in the next campaign it joins (a hero who never joins one keeps them).
  After a hero rejoins a campaign, the history lines from before it left no longer touch the marks that came back
  (reverting an old hit does not remove a Dying that arrived with the join; the revert's reply names those marks). A
  condition that arrives is set even past the Console's limit on conditions. Fix run FX14M: a Dying that arrived over
  hit points above 0 (the join note names it for the Keeper) is still removed in words if a dying CON roll is read
  for it before the Keeper corrects it (fix run X's rule for a mark that no longer fits); outside a campaign **Heal**
  is still offered on the roll of a hero carrying Unconscious or Dying and refuses on the press; the PDF knows a
  phobia or mania only by the English or Chinese condition prefixes used for roll reminders.
- For the optional armour Luck roll when armour covers both head and torso (Keeper Rulebook p. 126),
  roll the current Luck value as a plain number with one bonus die because named Luck rolls refuse typed dice.
- Ordinary party prompts show who is waiting on the public post. After a restart or 30 minutes,
  completed rolls stand and anyone still waiting uses `/check`. Awards and preset losses remain
  available through recovery while their saved questions are open (docs/CAMPAIGNS.md "The party
  readout and roll prompts"). For Group Luck, the bot does not know who is in the scene, so with
  no name picked the group Luck roll is the lowest among
  every active participant not marked Unconscious, Dying or Dead (with names picked, among those: fix FX15P), a tie
  going to the first by name; a weapon question opened from a prompt holds that player's roll until it is answered or
  closes (10 minutes), the Keeper's press for that player included; a hidden roll from the readout
  takes no Sanity loss (the Keeper enters it with `/keeper adjust`); only the first 25 participants can be picked by
  name; a Sanity loss set on a prompt is not entered while a bout may still be running, nor where the writer refuses
  (one line says so and the roll's **Sanity loss** button stays).
- batch 15, lane J: a push of a roll the bot judges is offered under the conditions Luck is, so once anything later
  stands on that hero's hit points or wound marks the failure stands for push and Luck alike; the worse consequence of
  a failed push is the Keeper's. Battered uses HP at the onset of insanity (Pulp p. 76, Keeper Rulebook
  p. 159). Read History in order up to that moment. A reversal or Tough Guy reduction before onset
  counts, and one made afterwards does not change the starting HP. With a known onset and no HP change,
  HP has held steady. Only a missing onset or unreadable HP history, including play outside a campaign,
  calls for the stated fallback to HP at the bout roll. Its **Apply** button is held in memory (once, gone after
  a restart). Insane skill augmentation: the bot does not keep which skill the
  Keeper agreed to, so the use can be declared on any skill roll. The comparison uses the original skill and
  Mythos values with the current dice, Luck included. Migration 151 uses the first subsequent logged Mythos
  edit to recover an older campaign roll's value where possible, otherwise the value at upgrade.
  A push is the same use (no second Sanity point). Outside a
  campaign the bot holds no insanity marks, so it writes no Sanity and the post says what a sane hero loses; the further
  loss of a failed pushed augmented roll is entered by the Keeper. A Keeper's press on a party prompt rolls for one
  waiting player per press. A saved weapon question identifies the player and the party post so that two
  people cannot roll for that player twice on the same prompt.
- fix run FX15W (the weapon pick and ammunition; docs/ROLLS.md section 13): a firearm or bow is refused as either side
  of an opposed roll, so shooting at someone who dodges is a `/check` and the target's own Dodge, judged by the
  table. A sheet weapon edited while its question is open is refused at the answer whatever value changed (its round
  count excepted), so a harmless edit asks again too. A roll counts as made before weapons were picked when its weapon
  skill roll has no weapon stored and is older than migration 130's run on that database (ours). The weapon form keeps
  a newer count or magazine size only when the player left that part as the form showed it; one typed again to the
  same number it showed is read as unchanged.
- after the last review of batch fifteen (accepted, not built): a talent's replacement roll uses the weapon's values as
  they were picked when only its damage or other numbers were edited since (a changed name or skill, or a deleted
  weapon, is refused); a Pulp draft made before the quick-fire skill step whose player then takes a new occupation can
  be moved to that step (the switch back clears the points placed); Review can still say a re-imported quick-fire hero
  has values left to give, though Finish keeps its skills and the Keeper's note is the neutral one; an imported skill
  the player re-entered keeps its tick, but its import note still says it was unknown; a damage post applied in full
  can show Apply again after overlapping presses (it refuses a second application); after repeated Discord failures a
  reply can say Apply is on the post when it is not (press the Luck button again); a storage failure in the middle of
  an augmented roll's Sanity loss, or of the quick-fire switch, can leave half of it written.
- **After a restart**, press the old control in its original channel to recover a stored
  question. For a roll, `/rolls roll:N` can also recover pending decisions. A player, Keeper or
  assistant must still be entitled to answer. An answer uses the original snapshot. A form
  may need reopening. Submit Sanity loss within 30 minutes of the roll. A submitted loss can wait longer for a bout answer. For a missed loss use `/keeper adjust`. If the question is already
  closed, check History before entering a correction. The bot identifies expired controls
  through discord.py's internal view store. Recovery has been exercised with simulated
  interactions only. For
  emergency First Aid on a dying standard 7e patient, give 1 temporary HP and mark Stabilised and Unconscious
  in `/keeper panel`. Those labels are manual. Roll CON hourly until Medicine succeeds. A failure removes that HP and restores Dying
  (Keeper Rulebook pp. 120–121). A Keeper can also remove Unconscious in `/keeper panel`. Fix run
  FX16 A: **Roll damage** is given to whoever may press it on the roll's own post (a Keeper of the campaign for a participant's
  roll, such as one rolled for an absent player: that Keeper gets the damage press and a line pointing to the player's
  own `/rolls` for the details, not the roll's details) and to the winning side of an opposed roll; a roll whose
  campaign has ended, or whose hero has left it, gets the reason in words and no press.
- batch 16, lane P1 (the party readout, prompts and wording; accepted): the Idea line on a `/check Idea` post is on
  the post as first sent only, since a redraw (after Luck is spent) draws the roll from its stored record, which does
  not keep the name typed; a party prompt's single line of names longer than 2,000 characters (some 25 long names in
  both languages) is split inside the line, so one name can run across two messages; a party prompt that grows after
  its parts were posted sends the extra part below the post (the **Roll** button stays where it was); a group Luck
  roll's post is redrawn when someone else now has the lowest Luck, but a redraw does not ping them; the Tough Guy
  receipt paid from a hit's own post names no next step, and the points taken off are shown on that post, not on the
  receipt; the roll's heading names the subject as stored (`INT (characteristic)`), in English, in either language.
- insane talents in a fight (batch 16, lane T; "Insane talents in a fight"): a gun whose rounds the bot does not count
  (no numeric count, or borrowed from the list and never added) can run empty without the bot knowing. The Keeper
  or player uses **End of fight**. A forgotten run expires silently after three hours of inactivity or at
  `/keeper day`. A Keeper ruling or Luck that turns a miss into a hit leaves later dice as rolled. The first
  remaining miss in the set ends the run. A volley past Critical has no roll and ends nothing. As before, the stray shot's damage is rolled at any range as an Extreme impale, with the weapon's own damage bonus share.
- combined rolls (batch 16 R; docs/ROLLS.md section 15): the readings past "one roll, two values, both or either" are
  the bot's own. Each subject reads the shared dice with its own talent dice. A declared bonus die must match one
  subject unambiguously. Insane appearance prefers the one printed example if present, otherwise the first
  of two unlisted subjects goes to the Keeper for approval in a campaign. Push repeats that method, Luck covers the shortfall needed for the verdict and ticks follow
  each skill's result and dice. A Keeper's party prompt cannot carry a second subject. Telekinesis with Throw is one roll against
  both (any combined roll with a psychic power needs both: `need:either` is refused, fix FX16 B-2), not pushed, its cost asked as for any Telekinesis roll; the target's Dodge against it and the thrown object's
  damage are the Keeper's (the bot does not compare a combined roll with an opposed one). A combined roll is never an
  opposed roll or an attack and takes no after-roll talent. A combined roll is never read as a roll the bot judges
  (the dying CON roll, the CON roll to stay conscious, a Sanity loss's INT roll; fix FX16C): it stays an ordinary check.
  Only two subjects: three or more are made as two rolls by the Keeper. First Aid, Medicine and Psychoanalysis are
  never part of a combined roll, in either position (fix FX16 L-1, ours): the bot turns their result into hit points,
  Sanity or a death, so the command refuses in words before any dice and the Keeper asks for the second skill as a
  separate roll.
- **Mythos Hardened after a late Luck reduction** (Keeper Rulebook p. 169). The bot uses Mythos at
  reduction and does not replay intervening changes. At SAN 48 and Mythos 45, lose 6, regain 5 SAN,
  raise Mythos to 46, then reduce the loss to 3. SAN becomes 50, but the mark stays because 46
  exceeds the corrected 45 at the loss. The Keeper can remove it on the Console.
- A player's `/adjust` gain on magic points already above the maximum says "already at the maximum"; a hero who becomes hardened through a Mythos
  gain from "The Mythos caused it", a `/pulp sanity` spend or a History revert is marked, but that post does not say
  so (the History does); an award refused while Permanently insane leaves
  the player awaited on the prompt, and the award is rolled again from scratch once the mark is lifted; an award's
  Sanity line is an ordinary `resource` line, so it counts in the game day like any other gain.
- the modern-game switch (batch 16, lane H; docs/CAMPAIGNS.md section 5): the occupations the Investigator Handbook
  marks as modern (including Computer Programmer/Technician and Hacker on p. 74) stay in the occupation list in every game; with the switch
  off their fixed modern skills take no creation points. Pulp keeps Computer Use either way.
  A character imported from a sheet keeps a typed Computer Use or Electronics value, and so shows it. A typed
  `/check Computer Use` still rolls at the base (the skill is not offered, not forbidden). Which campaigns decide is
  ours: the one the character was made for and every active one it plays in; one with the switch on is enough.
- batch 16, lane D (dual wielding, throws, assault rifles; docs/ROLLS.md section 13): a dual-wielded attack is one
  `/check dual:True` per hand; the bot does not check that the two attacks fall in one round or that two weapons were
  used, and it allows any pair of guns (the page leaves which to the Keeper). Rapid Fire does not remove the option's
  penalty die, and the campaign's fumble setting does not narrow the option's fumble band (both ours). A Throw's range
  (fix FX16T, ZT-7) is the firearm's scale from STR/5 yards with a weapon and the skill's entry without one; under the
  entry the object's weight, and so yards or feet, is the table's call; a sheet weapon's typed range is not read for a
  Throw, and a thrown weapon has no point-blank band (ours).
- found by the light review of batch seventeen and not fixed (accepted): a line typed as several of a one-use weapon
  ("Molotov x3") and marked "One use" became 1 of 1 when migration 152 was applied and is corrected by its player.

  Readings of ours in the same batch: a non-believer's deduction is halved for a hero who is already Mythos Hardened
  (Keeper Rulebook p. 169 covers later losses in general); an augmented shot inside an insane-talent run needs a campaign
  (a personal roll has no Keeper to rule on "one of the two").
- found by the light review of batch eighteen and left (accepted): a hand-typed grenade, stick of dynamite or mine with no
  number in its ammunition box counts as ONE use (type the number carried); a roll made in the same second as a
  development phase that was held before migration 179 is still read as older than it; nobody has yet played the
  party prompt through to a waiting roll, pushed a waiting roll to a fumble, or spent Luck on a volley while a damage
  question was open (the reviewers named these as not covered).
- found by the light review of the consolidation (one module each for a roll's outcome, a hit, a waiting question and
  the sheet announcer) and left (accepted): a psychic cost that was waiting when its hero was marked Dead stays closed
  when the Keeper reverts that death (take the magic points with `/keeper adjust`); a "killing blow?" question left
  unanswered for more than 30 days refuses and asks for a new ruling, although the injury still stands; a question
  that was waiting under a release before the question store existed is not offered again after the upgrade (as after
  any restart of those releases); a plain SQLite shell cannot change a finished investigator (docs/ARCHITECTURE.md
  shows the hand repair); nobody has yet submitted the sheet editor from a DM, played a concealed Keeper roll that
  changes a sheet, or pressed two copies of one button at the same moment against the real Discord.
- found when an evening was played through and read, and left (accepted): First Aid is offered whatever the hour of
  the injury (the picker names the one-hour rule; the table judges); a week of rest is a Keeper press for each day;
  the Console's forms have no quiet choice (`quiet:True` on `/keeper change` and `/keeper adjust` is the quiet
  route); a note an imported sheet carries about a weapon it could not read stays after the weapon is added by hand;
  a hero who cannot afford to halve a Sanity loss with Luck is told so and still sees the button, which refuses; a
  failed push and an involuntary action stay on the Keeper's waiting list for 30 minutes whether or not the Keeper
  has ruled; after a restart the bot says nothing until someone presses a button or opens the Console.
- found by the reviews of the report command and of the restart repairs, and left (accepted): a Roll CON button
  pressed after a later small hit that asks for no roll, or after the healing was reverted in History, still answers
  that the roll was made already; a public post made before this release keeps the dead buttons the bot cannot rebuild
  (each press is answered; an old failed roll's Push and Spend Luck answer with the roll number although nothing more
  may be offered there); a recovered damage post whose hits are all applied keeps Apply and Spend Luck, which refuse,
  and an answered "Killing blow?" post keeps its buttons; an insane talent rolled with `/pulp table` under the earlier
  release and never added can be rolled once more from its old post (the old Add then refuses: still one talent), and
  after an insane talent was awarded by hand following an insanity, neither the post nor the command draws for that
  insanity (use Change sheet); a Reduce with Luck confirmation that was open at the upgrade posts a labelled
  correction and does not edit its post; in a report's context file "answerable" says unknown for the kinds the bot
  cannot check cheaply, and the file is built a moment after the report is saved; an issue link whose own query is
  very long is logged as on and never fits the reply; nobody has yet seen a private reply with a file, the wrapped
  form fields or the field hints in a real Discord client.
- a return to the same campaign (docs/CAMPAIGNS.md, "Returning") asks a wound prompt again only by a Keeper's press,
  and applies nothing on the Sanity side: the day's earlier losses, a running bout, the bout, Mythos and insane talent
  choices, a drawn talent's Add, recovery and belief offers and a Battered result are named on the join post with what
  the Keeper does by hand. Where no command does exactly that, the line gives the figure alone: Battered is not a hit,
  while `/keeper adjust` checks a loss for wounds and CON rolls and counts a Sanity loss (belief's cost too) as a new
  shock. A Mythos award added with `/keeper change` is not counted as the hero's first, so the next press gives the
  first award again and the Keeper takes the difference off (Sanity that the lowered maximum cut stays cut). A bout
  rolled by hand after a return reads its insanity as begun at the return, so the join post gives the hit points for a
  Battered result. An insanity set by a loss kept private can be named with a talent roll its post never offered. A mark is paired with the one the hero carries now by its kind, so after a detour through
  another campaign a lookalike set there counts as the same mark; a treatment ruling asked again posts the same lines
  in two messages where the original made one.
- an open build's card that Archive or Finish away from the card has edited keeps that text: after a later Delete it
  still names `/character restore`, since the sharing and its card's address ended at Archive. A card the bot could not
  edit at that moment keeps its live look; its controls no longer work. Neither is edited again.
