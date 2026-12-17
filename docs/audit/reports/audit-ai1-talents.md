# Audit T: are the Pulp talents wired for play, and does the player see automatic vs manual?

The frozen copy (export of ea36f54) is at `<scratch>/talent-audit-src`; paths below are relative to it. Book pages are printed pages.

**Short answer:** The parts that work mechanically are correct. I found no WRONG part and no MISSING part. But the owner's requirement is not met, because the bot has no "manual" marking anywhere. The only "automatic" wording is on the `/check` bonus-die line. Of 59 parts across the 40 pulp talents, 22 are shown as "may apply here" hints or Luck receipts that never say the bot did not apply them. Another 13 pulp parts and all 19 insane talents are not shown at the moment they matter.

## How I looked

- **Tests first.** I ran 4 existing test files with `-p no:cacheprovider` and `PYTHONDONTWRITEBYTECODE=1`: `test_pulp_discord_play`, `test_pulp_engine`, `test_pulp_actions`, `test_pulp_data`. Result: **107 passed, 466 subtests passed**. `data.validate()` on a fresh DB returned `[]`, so every talent skill key exists.
- **Driver script.** `<scratch>/audit_t/driver.py` uses a temp DB and the same mocked-interaction pattern as `tests/test_pulp_discord_play.py`. It gives a finished Pulp hero exactly one talent at a time. For each of the 40 pulp and 19 insane talents it:
  - runs the real `/check` callback on 38 subjects (all characteristics, LUCK, SAN, `idea`, `know`, and every skill named in `bonus_die`/`reminder` plus related ones), recording the talent lines and the `bonus_penalty` actually stored in `rolls`;
  - runs `/pulp talents`;
  - for each fixed-cost talent, runs `/pulp talent_luck` and presses Confirm.
- **Separate runs:**
  - `/pulp heal natural` with and without Quick Healer;
  - `/pulp recover` with and without Lucky;
  - `/pulp sanity` with Resilient alone, with halving, and without the talent;
  - `/check SAN` for a hero holding Hardened and Resilient;
  - Tough Guy's HP before and after the spend, and `/pulp wound`;
  - the sheet (`build_sheet_text`), all 10 `/pulp reference` topics, a Chinese-language `/check`, `talents:False`, and a `/check` in a campaign channel.
- **Mythos Knowledge and Lucky:** `audit_t/driver2.py` drives Mythos Knowledge on a draft, on finalize, and as a later award, and runs the Keeper's campaign Luck recovery table with Lucky. Raw output: `audit_t/out.json`.
- **Book:** talent tables on pp. 24-26 (PDF pages 25-27), insane talents on pp. 75-78.

## 1. Table, one row per talent part

### Physical (Table 3, p. 24)

| Talent (roll) | Part | Class | What the player sees | Mechanism |
|---|---|---|---|---|
| Keen Vision (1) | Bonus die on Spot Hidden | AUTO-TOLD | "🎯 Keen Vision: +1 bonus die (talent, added automatically)"; `bp=1` stored | rules.py:322-346; main.py:132-138 |
| Quick Healer (2) | Natural healing 3/day | AUTO-TOLD (no "automatic" word) | "Natural healing … 3 a day (Quick Healer) = 3 hit points … Saved on your sheet." | service.py:792; rules.py:174; pulp_text.py:321 |
| Night Vision (3) | Spot Hidden one level easier in darkness | MANUAL-UNMARKED | "💡 Night Vision may apply here: …"; `bp=0` | talents.json:72-80 |
| Night Vision (3) | No penalty die when shooting in the dark | MANUAL-UNMARKED | same 💡 line on the 7 shooting skills | same |
| Endurance (4) | Bonus die on CON rolls (chase MOV too) | AUTO-TOLD | 🎯 line, `bp=1` | talents.json:93 |
| Power Lifter (5) | Bonus die on STR when lifting | MANUAL-UNMARKED | 💡 on every STR check | talents.json:109 |
| Iron Liver (6) | 5 Luck | AUTO-TOLD | confirm, then "✨ Ada used Iron Liver: Luck 99 − 5 = 94." | service.py:636-643 |
| Iron Liver (6) | Ignore drinking penalties | MANUAL-UNMARKED | summary in the confirm only; no hook on any roll | pulp_text.py:209-212 |
| Stout Constitution (7) | 10 Luck | AUTO-TOLD | as above | same |
| Stout Constitution (7) | Halve poison/disease damage | MANUAL-UNMARKED | summary in the confirm; nothing at `/pulp wound` | — |
| Tough Guy (8) | 10 Luck | AUTO-TOLD | "✨ Ada used Tough Guy: Luck 99 − 10 = 89." | same |
| Tough Guy (8) | Shrug off up to 5 damage in a round | MANUAL-UNMARKED | HP stays 10 → 10; no line saying so; `/pulp wound` shows no Tough Guy line | — |
| Keen Hearing (9) | Bonus die on Listen | AUTO-TOLD | 🎯 line, `bp=1` | |
| Smooth Talker (10) | Bonus die on Charm | AUTO-TOLD | 🎯 line, `bp=1` | |

### Mental (Table 4, p. 25)

| Talent (roll) | Part | Class | What the player sees | Mechanism |
|---|---|---|---|---|
| Hardened (1) | No SAN loss from attacking humans, gore or the dead | MANUAL-ELSEWHERE | `/check SAN`: no line; text only on the sheet and `/pulp talents` | — |
| Resilient (2) | Luck 1:1 cancels SAN loss | AUTO-TOLD, but the player must know to use `/pulp sanity resilient:N` | "Resilient: 4 more points removed for 4 Luck." | service.py:617-623 |
| Resilient (2) | Applying the reduced loss to SAN | MANUAL-SHOWN | "The bot does not change SAN: subtract the loss on your sheet." | i18n.py:909 |
| Strong Willed (3) | Bonus die on POW | AUTO-TOLD | 🎯, `bp=1` | |
| Quick Study (4) | Half reading time | MANUAL-ELSEWHERE | sheet and `/pulp talents` only | — |
| Linguist (5) | Tell which language is used | MANUAL-ELSEWHERE | the 🎯 line on a language check omits the summary | pulp_text.py:149 |
| Linguist (5) | Bonus die on Language rolls | AUTO-TOLD | 🎯 on `language_foreign` and `language_own` | |
| Arcane Insight (6) | Half spell-learning time | MANUAL-ELSEWHERE | — | — |
| Arcane Insight (6) | Bonus die on casting rolls | MANUAL-UNMARKED | 💡 on every POW check | talents.json:265 |
| Photographic Memory (7) | Remembers details | MANUAL-ELSEWHERE | — | |
| Photographic Memory (7) | Bonus die on Know | AUTO-TOLD | 🎯 on `EDU` and `know` | check_target.py:52 |
| Lore (8) | Unlocks a Lore skill for creation points | CREATION-ONLY | applied through the unlock in the points step | occupations/service.py:168-176 |
| Psychic Power (9) | Unlocks one psychic skill | CREATION-ONLY | same; magic-point costs are in `/pulp reference psychic` | same; service.py:579 |
| Sharp Witted (10) | Collates facts | MANUAL-ELSEWHERE | — | |
| Sharp Witted (10) | Bonus die on INT except Idea | MANUAL-UNMARKED | 💡 on both `INT` and `idea`, because "idea" is an alias for INT | check_target.py:50 |

### Combat (Table 5, p. 25)

| Talent (roll) | Part | Class | What the player sees | Mechanism |
|---|---|---|---|---|
| Alert (1) | Never surprised | MANUAL-ELSEWHERE | the bot has no surprise or initiative step | — |
| Heavy Hitter (2) | 10 Luck | AUTO-TOLD | ✨ receipt | |
| Heavy Hitter (2) | Extra damage die | MANUAL-UNMARKED | summary in the confirm; no damage-roll hook | |
| Fast Load (3) | No penalty die for load and fire | MANUAL-UNMARKED | 💡 on all shooting skills; the chosen firearm is not recorded (PULP.md §7) | |
| Nimble (4) | Keeps next action after diving for cover | MANUAL-UNMARKED | 💡 on Dodge | |
| Beady Eye (5) | Small target, no penalty | MANUAL-UNMARKED | 💡 on shooting skills | |
| Beady Eye (5) | Firing into melee, no penalty | MANUAL-UNMARKED | same | |
| Outmaneuver (6) | +1 Build when starting a maneuver | MANUAL-UNMARKED | 💡 on the 8 melee skills | |
| Rapid Attack (7) | 10 Luck | AUTO-TOLD | ✨ receipt | |
| Rapid Attack (7) | Extra melee attack | MANUAL-UNMARKED | summary in the confirm | |
| Fleet Footed (8) | 10 Luck | AUTO-TOLD | ✨ receipt | |
| Fleet Footed (8) | Not outnumbered for the fight | MANUAL-UNMARKED | summary in the confirm | |
| Quick Draw (9) | +50 DEX order without a readied gun | MANUAL-ELSEWHERE | `/check DEX`: no line | |
| Rapid Fire (10) | No penalty die for multiple handgun shots | MANUAL-UNMARKED | 💡 on Handgun | |

### Miscellaneous (Table 6, p. 26)

| Talent (roll) | Part | Class | What the player sees | Mechanism |
|---|---|---|---|---|
| Scary (1) | Intimidate one level easier or a bonus die (Keeper's choice) | MANUAL-UNMARKED | 💡 on Intimidate | |
| Gadget (2) | Starts with a gadget | MANUAL-ELSEWHERE | sheet text only; nothing applied | |
| Lucky (3) | +1D10 on Luck recovery | AUTO-TOLD | "Lucky talent: +1D10 (6)."; Keeper's table: "1D10+5 + 1D10 Lucky (10 + 5 + 9) = +24" | service.py:805; rules.py:63; pulp_text.py:272-273, 291-293 |
| Mythos Knowledge (4) | Cthulhu Mythos 10 | CREATION-ONLY | draft sync gives 10; when awarded later: "• Cthulhu Mythos: 0 → 10" | occupations/service.py:144-151; service.py:430-442 |
| Mythos Knowledge (4) | Consequence when awarded later: current SAN lowered to the new maximum | AUTO-SILENT | SAN 95 → 89 with no line saying so | service.py:213-222 |
| Weird Science (5) | Build and repair devices | MANUAL-ELSEWHERE | no hint on the repair skills | |
| Shadow (6) | Stealth easier or a bonus die | MANUAL-UNMARKED | 💡 on Stealth | |
| Shadow (6) | Two surprise attacks while unseen | MANUAL-ELSEWHERE | text appears on Stealth checks only, never on attack rolls | |
| Handy (7) | Three repair/operate skills easier or a bonus die | MANUAL-UNMARKED | 💡 on all three skills | |
| Animal Companion (8) | Has a companion | MANUAL-ELSEWHERE | | |
| Animal Companion (8) | Bonus die on Animal Handling | AUTO-TOLD | 🎯, `bp=1` | |
| Master of Disguise (9) | 10 Luck | AUTO-TOLD | ✨ receipt | |
| Master of Disguise (9) | Bonus die on Disguise or Acting, plus voice throwing | MANUAL-UNMARKED | 💡 on Disguise and Acting, `bp=0`; the Luck spend and the roll are not linked | |
| Master of Disguise (9) | Others' Spot Hidden or Psychology to see through it is Hard | MANUAL-ELSEWHERE | | |
| Resourceful (10) | 10 Luck | AUTO-TOLD | ✨ receipt | |
| Resourceful (10) | Find a useful item | MANUAL-UNMARKED | summary in the confirm | |

### Insane talents (Table 12, pp. 77-78; `tables.json` `insane_talents`)

All 19 entries are **MANUAL-ELSEWHERE**. The bot's matching code deliberately skips them (rules.py:329-330, check_modifiers). With each insane talent held, none of the 38 subjects showed any line. Their text appears only in `/pulp talents` ("(insane talent)") and on the sheet ("🌀 … (insane talent)", sheet_text.py:72-73).

That includes the dice-bearing ones, which have no hint on their roll:
- strength (STR), dexterity (DEX), power (POW), recall (EDU/Know);
- speed (CON in a chase), driver (Drive Auto), accuracy (firearms);
- intimidating (Intimidate), hard to hit (Dodge);
- vision (Spot Hidden), hearing (Listen), stealth (Stealth).

The rest have no hook at all: constitution (halve damage, nothing at `/pulp wound`), brutality (damage), language, sense of direction, understanding (the bot does not remove it after its one use), and augmentation (1 SAN per use when sane).

## 2. Count per class

There are 59 parts across the 40 pulp talents, plus 19 insane talents.

| Class | Count |
|---|---|
| AUTO-TOLD | 19 |
| AUTO-SILENT | 1 |
| MANUAL-SHOWN | 1 |
| MANUAL-UNMARKED | 22 |
| MANUAL-ELSEWHERE | 13 pulp + 19 insane |
| CREATION-ONLY | 3 |
| MISSING | 0 |
| WRONG | 0 |

**Judgment call:** I counted "💡 … may apply here" as MANUAL-UNMARKED, not MANUAL-SHOWN. It appears at the right moment, but it never says the bot did not apply it or how to apply it by hand.

## 3. Findings, ranked

There are no blockers. (Major and minor are the brief's scale; in the skill's terms they are should-fix and nit.)

**F1 (major). Effects that depend on the situation have no "manual" tag (22 parts).**
- **Class:** the hint line carries the talent's text but not its status.
- **Invariant broken:** every talent effect shown in play should say whether the bot applied it, and if not, what the player does (the `difficulty` option or `bonus_penalty`).
- **Where:** i18n.py:861 `"💡 {talent} may apply here: {summary}"`, built at pulp_text.py:152-153.
- **To reproduce:** give a hero Scary, run `/check intimidate`. The result shows the 💡 line, the stored bonus is 0, and nothing marks it as manual.

**F2 (major). Luck-cost talents charge Luck but never say the effect itself is left to the player (9 talents).**
- Affects Iron Liver, Stout Constitution, Tough Guy, Heavy Hitter, Rapid Attack, Fleet Footed, Master of Disguise, Resourceful.
- The confirm (i18n.py:921) shows the summary plus "This changes your personal sheet." (i18n.py:877), which is true only for Luck. The post (i18n.py:923) is "✨ X used Y: Luck a − b = c."
- **Tough Guy repro:** HP 10 → `/pulp talent_luck tough_guy` → Confirm → HP still 10, Luck 89, and no line tells the player to take 5 off the damage themselves.
- **Master of Disguise repro:** `/check disguise` stores bonus 0 and says "Spend 10 Luck for a bonus die". `/pulp talent_luck master_of_disguise` charges 10. Neither tells the player to re-roll with `bonus_penalty:1`. This die is a mechanical effect the bot could apply.
- **Invariant broken:** a Luck receipt for a talent should state which part was applied (Luck) and which part is up to the table.
- The SAN wording already shows the pattern to follow: "The bot does not change SAN: subtract the loss on your sheet."

**F3 (major). Insane talents are not shown at their moment of use (19).**
- rules.py:329-330 skips them on purpose, so `/check STR` for a hero with Insane strength shows nothing.
- The failure consequences these talents carry are not shown after a failed roll either.
- **Invariant broken:** a held talent whose book text names a roll should show at that roll.

**F4 (major). Sanity-moment talents are not shown at the Sanity roll.**
- A hero with Hardened and Resilient gets no line on `/check SAN` (`bp=0`, lines empty).
- Hardened appears in no play output at all.
- Resilient works only through `/pulp sanity resilient:N`. Its `/pulp talents` line has no command pointer (pulp_text.py:375-376 adds one only for fixed costs).
- `/pulp talent_luck resilient` answers "⚠️ Resilient has no fixed Luck cost." (i18n.py:658) and does not point to `/pulp sanity`.
- **Repro:** give a hero Resilient, then run `/pulp talents` and `/pulp talent_luck resilient`.

**F5 (minor). `/pulp wound` mentions no damage-reducing talent.**
- Holding Tough Guy, the output for 8 damage has no Tough Guy line. Stout Constitution and Insane constitution are absent too. This is the moment damage is worked out (pulp_text.py:306-312).

**F6 (minor). Sharp Witted's INT die could be automatic.**
- `/check INT` and `/check idea` both resolve to INT (check_target.py:50), so the bot cannot exclude Idea rolls and shows a 💡 hint instead of adding the die.
- **Repro:** give Sharp Witted, `/check INT` → stored bonus 0.

**F7 (minor). `talents:False` also hides the manual hints.**
- The whole talent block is skipped (main.py:132-138), so opting out of automatic dice also removes the text the player needs to apply by hand.
- The option itself is clear: on by default, described as "add talent bonus dice automatically (default on)" (main.py:113). No opt-in is needed.

**F8 (minor). Mythos Knowledge awarded later lowers current SAN silently.**
- Repro: POW 95, SAN 95 → `/pulp talent_add mythos_knowledge`. The receipt says only "• Cthulhu Mythos: 0 → 10"; SAN becomes 89 (driver2).
- The rule itself is right (maximum SAN = 99 − Mythos); only the notice is missing.

**F9 (minor). The automatic marking is inconsistent.** See section 4.

**Notes (not defects):**
- The data fields `healing_per_day`, `luck_recovery_bonus` and `sanity_luck` are never read. The code hardcodes them (rules.py:25-26; service.py:618, 792, 805), so the data and the code could drift apart.
- `/pulp sanity`'s description says "After a failed Sanity roll" (pulp_cog.py:136). The book's Resilient entry (p. 25) has no such limit. The command accepts any loss, so this is wording only.
- The 🎯 line omits the talent summary, so narrative parts such as Linguist's language identification are not shown at the check.

## 4. Is there consistent "automatic" / "manual" marking today?

No.

**Automatic:** only the `/check` die line says so: `"🎯 {talents}: +1 bonus die (talent, added automatically)"` (i18n.py:857; zh "已自动加上"). The other automatic effects name the talent but never say it was applied automatically:
- Quick Healer: `" (Quick Healer)"` (i18n.py:977);
- Lucky: `"Lucky talent: +1D10 ({die})."` (i18n.py:933) and `"1D10 Lucky"` (i18n.py:1106);
- Resilient: `"**Resilient** talent: {points} more Luck removes…"` (i18n.py:903);
- Mythos Knowledge: only the skill-change line.

**Manual:** there is no tag. The nearest things are:
- `"💡 {talent} may apply here: {summary}"` (i18n.py:861), a hint rather than "not applied";
- the explicit "the bot does not do this" sentences for SAN (i18n.py:907/909) and wounds (i18n.py:963/965), which are not used for talents.

**Talent lists:** neither the sheet (`pc_tal_line` "**{name}**: {summary}", i18n.py:810) nor `/pulp talents` (`pp_talent_line`, i18n.py:1001) marks any talent or part as automatic or manual. The only addition is "· costs N Luck: `/pulp talent_luck`".

**`/pulp reference`:** described as "Short reminders of Pulp rules the bot does not automate", but no topic covers talents. Only "healing" names Quick Healer, and "psychic" and "sanity" mention talents in general.

## 5. Not covered, and denials

**Not driven:**
- the creation Talents screen and Review;
- the Keeper Console Pulp field;
- campaigns with private roll visibility;
- the Luck-button re-roll path (code read only: roll_views.py keeps `extra_lines`);
- the campaign `/pulp heal` path (code read only: the result is a number for the Keeper);
- the Keeper Luck-recovery table through the cog (I drove it through the service and the text function);
- bilingual mode (I ran one Chinese-language check);
- the book's healing pages (I relied on PULP.md 2.15's stated reading for Quick Healer plus Medicine).

**Denials:** none. Nothing in the frozen copy or under `<home>` was changed. My files are in `<scratch>/audit_t/` (`driver.py`, `driver2.py`, `out.json`, temp databases). No bot was started and no `.env` file was read.
