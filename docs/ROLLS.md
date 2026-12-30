# Persistent rolls, required difficulty and Luck spending (M3B1)

Status: draft for review on `feature/roll-interactions` (based on `feature/keeper-console`).

## 1. The starting point (before rolls were stored)

This section describes the bot as this design found it; the sections after it are the design that answered it.

* `/check` (`apps/discord_bot/play/rolls/check_command.py`) calls `plan_check()` (`cocbot/campaigns/checks.py`), which picks the target, investigator, rule profile and visibility. It then rolls with `d100_check_details()`, builds an embed and posts it (ephemeral when the campaign's rolls were private; this fork no longer has that setting, section 6).
* Nothing about the roll is stored, except a one-line `campaign_events` row of kind `roll` for private campaign rolls (`record_private_roll`). That row is free text and cannot drive later decisions.
* Luck lives in `investigators.luck`, one value per investigator. While it plays in a campaign it changes only through `CampaignService` in that campaign's channels (audited; a typed Luck change is Keeper-revertible, a Luck spend on a roll is not: the Keeper corrects it with **Adjust**, section on Luck spending below); otherwise through the player's own sheet and rolls.
* `success_level()` already takes a `CheckRules` (critical range, fumble rule).

Gaps: no roll identity, no record of dice/target/rules, no required difficulty, no way to attach later actions (Luck, pushing) to a roll.

## 2. Rules basis and how far it is verified

Luck spending is an **optional rule** in the 7th-edition Keeper Rulebook (p. 99, "Spending Luck"). The rows below separate what a Chaosium publication confirms from what is still our interpretation. I have not read the Keeper Rulebook itself.

### Publisher-confirmed

| Rule as implemented | Source |
|---|---|
| Luck may not be spent on Luck rolls, damage rolls or Sanity rolls | Keeper Rulebook p. 99, quoted on Chaosium's official forum (BRP Central, "A question re spending Luck") |
| A player may only spend Luck on their own dice rolls | same |
| Luck can upgrade an existing success: Regular → Hard, Hard → Extreme | Chaosium, *The Lightless Beacon*, p. 7 (identified by the project owner; I could not open the scenario from this environment) |
| 100 is always a fumble; 96–99 also fumble when the number the roll had to reach (the target for Regular, half for Hard, a fifth for Extreme) is below 50. `roll_level` decides it for the result, the Luck offer, talents and `/rolls` | Keeper Rulebook pp. 90–91 (checked against the book) |
| A success earns an improvement check only when the roll used no bonus die (the net dice as rolled, after talents); Credit Rating and Cthulhu Mythos never earn one | Keeper Rulebook p. 94; p. 61 (checked against the book) |
| Enter up to two bonus or two penalty dice. Count opposing dice against one another before keeping at most two in either direction, including dice from talents, range and extra attacks. A talent used after rolling changes that same count before the limit. If the dice stay capped, keep the original dice. On automatic fire each penalty beyond two instead raises the required difficulty one step, through Critical to impossible. | Keeper Rulebook pp. 91, 116. We use two as the general ceiling. |
| Sanity and Luck rolls refuse typed bonus and penalty dice before rolling. Self-help with the key connection adds its own bonus die. | Keeper Rulebook pp. 154, 167, 169, Investigator Handbook p. 220, Pulp Cthulhu p. 72 (a Keeper can grant the optional second die for recovery from indefinite insanity) |
| Sanity and Luck rolls take no difficulty level: they are made against the current value. A `/check` (or the Keeper's concealed `/keeper check`: fix FX13S) of SAN or Luck asked at Hard or Extreme is rolled at Regular and its post says so (sweep S; before, a Hard success short of the level was read as a failure and took the failure's loss) | Keeper Rulebook p. 154; Investigator Handbook p. 220 |

### Unresolved rulebook interpretations (check against a licensed Keeper Rulebook before release)

| Rule as implemented | Basis | Why it is still open |
|---|---|---|
| 1 Luck point lowers the roll by 1 | Roll20 "Using Luck" (Pulp text), secondary summaries citing KRB p. 99 | no primary core-rules text read |
| A success can be upgraded by more than one step (Regular → Extreme) in one spend | follows from the 1:1 cost; *The Lightless Beacon* describes one-step upgrades | multi-step not explicitly confirmed |
| A failure can be bought up to any level at or above the required one | same 1:1 reasoning | not explicitly confirmed |
| A pushed roll cannot be changed with Luck | Roll20 "Using Luck"; secondary summaries | no primary core text read |
| Criticals and fumbles cannot be altered by Luck (natural fumbles, including 96–99 when the number to reach is below 50) | secondary summaries; Roll20 says a natural 100 cannot be avoided on non-combat skills | no primary core text read |
| Luck lowered into the critical range is at most an Extreme success | Roll20 "Using Luck" (Pulp text) | Pulp source only — conservative reading |
| Only skills earn improvement checks; characteristic, Luck, SAN and numeric rolls never do | the improvement rules apply to skills (the investigator sheet has check boxes only beside skills) | not a quoted source (the Credit Rating and Cthulhu Mythos exceptions are in the publisher-confirmed table) |
| One Luck spend per roll, only on the latest roll, within 30 minutes | project choice ("spent right after the roll") | not a rulebook figure |

### What Luck cannot be spent on (B14 L-8)

The books' lists, by ruleset (checked against the books):

* **Standard 7e** (spending Luck is an optional rule, the campaign's `/keeper rules luck_spending`; Keeper Rulebook p. 99): Luck changes no Luck roll, no roll for damage, no Sanity roll and no dice of a Sanity loss, and no roll that was pushed; a critical, a fumble or a gun's malfunction stands whatever Luck is spent; only on one's own rolls. Staying conscious (p. 125) comes with the same optional rule.
* **Pulp Cthulhu** (spending Luck is standard; pp. 60-62): not on Luck rolls, damage rolls, a pushed roll's result, Sanity rolls (the loss may be halved after a failed roll, p. 61) or skill experience checks; a weapon's fumble or a firearm's malfunction in combat may be bought off for 10 Luck (the roll still fails), a natural 100 on any other roll cannot; a roll lowered to 01 is an Extreme success.

Every other skill or characteristic roll can take Luck, combat rolls included (batch 15, lane L; the owner's rule; Keeper Rulebook p. 99 and Pulp Cthulhu p. 60 both spend it on a Dodge in a fight): either side of an opposed roll of any kind the bot judges, each shot of several in a round and each volley of automatic fire (section 13). A side typed as a number (a non-player character) has no Luck.

The bot's own protective limits (ours, not the books'): Luck once per roll, on the latest roll only, within 30 minutes (every roll of the roller's newest set of shots or volleys counts as the latest); not after a roll's damage was rolled from it (on an opposed roll, from either side) or its Heal given; not on a roll of a set of shots or volleys once any hit of the set was applied, nor on a volley that needed a critical (Luck never buys one); not on a roll the bot judges (a wound's or a recovery's CON roll) once a later hit-point or wound change stands; not on a typed number (`/check 40`), a Keeper's concealed check or a bare `/roll`; on the INT roll after a Sanity loss only while nothing later stands on that loss (batch 16 S-10, docs/PULP.md "Sanity over a day": its success brings the temporary insanity, and its post says so); a campaign participant's Luck only in the campaign's channels. A side of an opposed roll or a shot or volley of a set takes Luck only from its post's own button, which settles the comparison or the set again with it; it has no **Spend Luck** or **Roll damage** of its own anywhere (a cancelled prompt shows nothing more), and its damage comes from that post only (fix run FX15L). A firearm attack answered in an opposed roll, which the bot does not judge, offers no Luck. The Pulp spends of their own on combat rolls (a tied Extreme bought down to 01, the 10 Luck on a fumble or a jam on a comparison or a set's post) keep the same limits: the hero's latest roll or newest set, within the 30 minutes, no hit of the set applied, no damage rolled from the comparison, read at the press and again at the confirmation.

For a failed insane talent, applying its injury or rolling the Recall bout closes Luck, including menus already open.
Reverting that injury in History restores the usual choices. The bot checks the stored outcome at the press
alongside the eligibility rules in `cocbot/rolls/rules.py`.

If Luck turns a recorded monthly Psychoanalysis failure into a success, **Treat** applies to that patient
once without a new month check. Luck is refused if the recorded patient can no longer receive treatment.

### Improvement checks

`Roll.improvement_eligible` is decided by the **natural** result: a skill roll earns a check when the dice alone met the required difficulty and no Luck was spent on it. Batch 16 (the owner chose the books, Keeper Rulebook p. 99 and Pulp Cthulhu p. 62, over a Chaosium staff ruling on BRP Central that let a raised success keep its check): any Luck spent withholds the check in both rulesets, and the roll's **Tick** press says so, as does the **Spend Luck** prompt on a skill roll in both rulesets (fix FX16C). So:

| Roll | Improvement check |
|---|---|
| Skill, natural success at the required level | ✔ |
| Same, then upgraded with Luck (Regular → Hard) | ✘ (KRB p. 99; Pulp p. 62) |
| Skill, natural failure turned into a success with Luck | ✘ (KRB p. 99) |
| Skill, natural Regular success when Hard was required, raised to Hard with Luck | ✘ (the required level was bought) |
| Skill, a pushed roll that succeeds | ✔ (judged like any roll) |
| Characteristic, Luck, SAN or numeric roll | ✘ (only skills improve through checks) |
| Skill success made with a bonus die (net, as rolled) | ✘ (KRB p. 94) |
| Credit Rating or Cthulhu Mythos | ✘ (KRB p. 94; p. 61) |
| A roll replaced by another (a Pulp talent applied after the roll) | ✘ (the replacement is judged on its own dice) |
| A Pulp roll made with a talent part that withholds the check (Master of Disguise's die) | ✘ (docs/PULP.md "Talents in play") |

`/rolls roll:N` shows the result for skill rolls ("Improvement check: earned / not earned").

### Improvement: ticks and the development phase (lane B3, `cocbot/rolls/improvement.py`)

* **Restricted skills.** When a hero lacks the matching Psychic Power talent or the modern-game switch bars a skill, the player cannot set a tick by hand. A roll on a positive value already on the sheet can still earn a tick, replacing a manual tick that no longer qualifies. Rolling at an untrained base cannot give the character a restricted skill. The bot checks again at development and explains any tick it clears without rolling. The Keeper can assign points with `/keeper change` (docs/PULP.md 1.17 and docs/CAMPAIGNS.md section 5).

* **The tick.** A successful skill roll explains why it earned no tick on its own post, including a bonus die from a talent or a typed die, Luck and the campaign’s improvement rule. Each skill on a combined roll uses its own dice. A roll that earns a check offers its roller a **Tick <skill>** button for 30 minutes (once: a ticked skill offers nothing and the message says it is ticked). It is never set without the press. It is stored in a table of its own (`investigator_ticks`, migration 114), never as a skill value: ticking a skill at its base writes no value, so the skill stays untrained and a derived base (Dodge from DEX) still follows its characteristic; a tick outlives its skill's value being changed or cleared; `/character copy` starts with no ticks. Only for the roller's own finished investigator, on a skill it can hold. A specialization rolled untrained (`/check Survival (Sea)` with no sheet holding it: at its family's base, docs/PULP.md "Specializations") can be ticked too: the tick names it again if a save tidied its definition away meanwhile (sweep O). On an opposed roll the comparison message carries it: under the book's rule for the winning side only (no side on an impasse, no tick or reason for missing one before the answer). Batch 16: a roll made before its campaign's latest development phase (the one `/keeper development` logs) earns no tick afterwards: its button, pressed later, refuses in words and changes nothing (KRB p. 94: an adventure's checks are rolled in its development phase; reading the phase from the campaign's history is the bot's). When timestamps tie, the phase records the last roll already made (migration 179). Older phases without that record still exclude ties. A campaign’s development phase also closes earlier personal rolls for investigators who are playing in that campaign when the phase opens.
* **Taken back.** A tick set by a roll's button is withdrawn when that roll stops earning it (Luck spent on it afterwards under Pulp, or under the house rule; a talent applied after it, which replaces it), and the Luck receipt or the roll's message says so. A tick set by hand or by another roll is not touched. Once development rolls a tick, the bot remembers its source roll (migration 142), even when the skill gains nothing. Luck and talent replacement can no longer change that roll. This covers either tick of a combined roll and a change to the other side of an opposed roll that would cost the winner its tick.
* **The campaign's rule** (`/keeper rules improvement:`, `CampaignRules.improvement_on`): `success` (the default and the book's rule, KRB p. 94) or `failure`, a house rule: a FAILED skill roll offers the tick and a success does not, with the same exclusions (no bonus die, never Credit Rating or Cthulhu Mythos) and, our reading, never on a fumble or a roll that took any Luck. Ours too: under the house rule an opposed roll is judged like any other, once answered: a side whose own roll failed earns the tick whoever won, on an impasse as well, and a side that succeeded but lost earns nothing. The rule is part of the roll's stored rules snapshot, so `/rolls roll:N` reads the rule the roll was made under (and, on an opposed roll, the comparison). Outside a campaign the book's rule.
* **By hand.** `/character tick skill: ticked:` sets or clears a tick on a finished investigator; setting one is refused where `/character skill` would refuse the skill (another ruleset's skill, such as a Pulp-only skill on a standard 7e investigator; a family's own skill such as the generic Survival) and for Credit Rating and Cthulhu Mythos. The sheet and the Keeper's sheet mark ticked skills with 📈 and list every tick with its value in an "Improvement ticks" field.
* **The development phase.** If earned ticks remain unmarked, the bot asks the Keeper to confirm before opening a new phase, listing investigators and skills for public campaign rolls and giving only a general reminder for private or personal rolls. `/keeper development` (Keeper or assistant, only in a channel linked to the campaign) posts public messages with a **Roll my improvements** button per active participant (25 to a message), for its player or a Keeper; a press in a channel no longer linked is refused. Outside a campaign the player runs `/character development` (refused while the investigator plays in a campaign: its Keeper runs the phase there). In a campaign, each skill gets one improvement roll per investigator per phase, even if it gains nothing (Keeper Rulebook p. 94). Mark it again and the mark waits for the next phase. The Keeper’s repeat post and the result name any skills held over. History records each attempt, including one without a gain. Known limit: attempts are counted inside the campaign, so an investigator who leaves it and develops alone, or develops alone and then joins, can roll the same skill a second time in that phase; the leave or the join is in the campaign’s history. For each eligible ticked skill 1D100 against its value (its base when it has none): over it, or over 95, adds 1D10 up to the bot’s limit of 200. If the limit cuts the gain, the result shows the roll and the actual gain. The bot clears the marks it processed. A tick the investigator cannot hold is not rolled and the post says so. A skill that reaches 90 or more this way gives 2D6 Sanity, up to the maximum (KRB p. 94); the post says what was given and when the maximum stopped the rest. The post includes the rolls and one sheet change line per investigator, split across messages when needed. Each press checks the marks and records the results in one transaction. In a campaign the post then offers self-help, once per phase (sweep K; docs/PULP.md, "Self-help in the development phase"), and the opening post offers to end indefinite insanity at the Keeper’s discretion (Keeper Rulebook p. 164). It also reminds the Keeper to review Credit Rating and cash (KRB pp. 95-97).

### Target values

Stored targets range from 0 to 999: skills and Luck can be 0, and improved skills can exceed 100. A typed target for `/check` or an opposed answer can be 1 through 999. Use the full value for ties and for calculating half and fifth. For example, 140 gives Hard at 70 and Extreme at 28 (Keeper Rulebook p. 91). Numeric rolls have no Luck.

A roll above the full value fails, including 01 against 0. The book gives no specific exception at zero (Keeper Rulebook pp. 82–83, 89–91). We apply the critical range (01, or 01–N in a campaign) only within the full target. A critical still meets any difficulty. 100 is always a Fumble, and 96–99 are Fumbles under the RAW fumble rule when the number the roll had to reach (target, half or fifth, by the required difficulty) is below 50. A target of 0 has no reachable success level, so Luck is never offered for it (under Pulp rules too: fix run FXCLC, ours, Pulp Cthulhu p. 62 not settling it). Closing sweep C (Pulp Cthulhu p. 62): under Pulp rules a roll Luck lowers to 01 is an Extreme success, so a required Hard or Extreme level whose threshold rounds down to 0 (a skill of 1 to 4, or 1 to 9 for Extreme) can still be bought, with 01; two levels bought with the same 01 are one offer.

**Luck recovery** (standard 7e, Keeper Rulebook p. 99, part of the optional rule for spending Luck; lane Lk): after each session 1D100 for each investigator, as for an improvement check: above current Luck adds 1D10, equal or under adds nothing; Luck never passes 99, and starting Luck plays no part. In a campaign the Keeper skips Dead investigators and rolls for the others with `/keeper luck_recovery` (only while the campaign's Luck spending is on; docs/CAMPAIGNS.md section 5); outside campaigns the player rolls it with `/pulp recover`. Pulp's own recovery (2D10+10 or 1D10+5, at the start of a session) is in docs/PULP.md 2.9.

Out of scope here: Luck to halve Sanity loss, Luck in combat (fumble/malfunction ignore), Luck rolls themselves.

**Idea rolls** (batch 16; Keeper Rulebook pp. 90, 199-200). `/check Idea` (or `灵感`) is rolled against INT as an INT roll is, with no mechanism of its own; the roll's post carries one line in our words saying how an Idea roll differs (the clue comes either way, the result says how; the highest INT rolls; Hard by default, Regular or Extreme by how plainly the clue was given). The difficulty stays the one the player asks. The line is on the post as first sent (a redraw after Luck is spent draws the roll from its stored record, which does not keep the typed name: docs/PULP.md section 7).

Batch 16 N-3: POW and SIZ can stand above 99 after creation (docs/PULP.md, "Magic points above the maximum; POW and SIZ
above 99"); a check against them is made against the value as it stands, so only a fumble fails a Regular POW roll at 100
or more.

The printed names Forensics and Language (Other) resolve to the existing skills (Keeper Rulebook
pp. 56, 75, Investigator Handbook pp. 98, 118, migration 163). Their bases stay the same.

## 3. Required difficulty

`/check … difficulty:Regular|Hard|Extreme` (default Regular, so existing commands are unchanged).

* The rolled level is computed as today (critical/extreme/hard/regular/fail/fumble) under the roll's rule profile.
* "Met" means the level is at least the required one. A Critical meets every difficulty; a Fumble meets none.
* The embed's headline, mark and colour say whether the required level was met: a success short of it is headed **FAILURE**, with "Rolled: Hard success" and "Required: **Extreme** — not met" underneath. `/rolls` lists it as "Failure (Hard success) ❌".

## 4. Data model

`rolls` — one row per check, never rerolled:

| column | meaning |
|---|---|
| `roll_id` | identity shown in the embed footer (`Roll #12`) |
| `user_id`, `investigator_id` (nullable, `SET NULL` on delete) | who rolled, with which investigator |
| `campaign_id` (nullable), `channel_id`, `guild_id` | context |
| `luck_scope` | `campaign` (participant, logged in the campaign) / `personal` / `none` |
| `subject_kind`, `subject_key`, `subject_label` | skill / characteristic / number |
| `target`, `base_value`, `difficulty` | original target and required difficulty |
| `bonus_penalty`, `dice_json` | bonus/penalty count, tens candidates, units die, all candidate results |
| `natural`, `natural_level` | the chosen d100 result and its level — **immutable** |
| `rules_json`, `rules_version` | the exact rule profile used (campaign version, or RAW outside campaigns) |
| `visibility` | `public` / `private` |
| `attempt`, `parent_roll_id` | `original`, or `pushed` pointing at the failed first roll (section 8) |
| `luck_spent`, `effective`, `effective_level` | the result after Luck (`effective = natural − luck_spent`) |
| `state_version` | bumped on every state change (optimistic concurrency) |
| `created_at`, `updated_at` | timestamps |

Triggers make `natural`, `natural_level`, `target`, `difficulty`, dice, subject, rules, visibility, context, `attempt`, `parent_roll_id` and `created_at` immutable, forbid deleting rows, and require a `pushed` row to reference an `original` one.

`roll_events` — append-only state changes of a roll (now: `luck_spent`), with actor, before/after effective result and Luck, and `request_id UNIQUE` (the Discord interaction ID), so a replayed interaction cannot apply twice.

`roll_talents` (migration 105, the fork's; `rolls` and `roll_events` are not altered) — append-only, one row per Pulp talent part that acted on a roll: `auto` (the automatic talent die, or one the bot could not add), `declared` (asked for with `/check declare:`, with the Luck paid) or `applied` (a button after the roll). A roll row still never changes apart from Luck, so applying a talent after a roll writes a **new** roll row, copied from the old one with the changed dice or required difficulty, and the `applied` row on the new roll names the roll it replaces (each roll can be replaced once). `request_id` is unique here too. The improvement check above reads these rows (`Roll.no_improvement_talent`, `Roll.replaced_by`). Details: docs/PULP.md "Talents in play".

`insane_failures` (migration 146) saves the failure dice against the first roll of the chain. The current result decides whether the line and **Apply** still belong on the post. The Keeper's damage press records its request and roll IDs with the HP change. See docs/PULP.md under “Resolving a failed declaration”.

## 5. Luck spending flow

1. After `/check`, if the roll is eligible (a failure that Luck can raise, or a Regular/Hard success that Luck can upgrade), the result carries a **🍀 Spend Luck…** button.
2. Clicking it (owner only) shows a private confirmation with each reachable level: "Spend 17 Luck: 62 → 45, Hard success · Luck 50 → 33". Only levels the current Luck can pay for are offered.
3. **Confirm** runs one `BEGIN IMMEDIATE` transaction that:
   * re-checks eligibility against the stored roll and the *current* state (ownership, investigator still active/participating, campaign rule still on, latest roll of that investigator, within 30 minutes);
   * updates the roll only `WHERE state_version = <seen> AND luck_spent = 0`;
   * deducts Luck only `WHERE luck = <value just read>`;
   * appends a `roll_events` row (unique `request_id`) and, in a campaign, a `campaign_events` row of kind `luck_spend` (not Keeper-revertible, since the roll depends on it).

   Any mismatch rolls back everything: no Luck lost, roll unchanged.
4. The original message is updated to show `62 → 45 (🍀 −17)` and the new level; the natural roll stays visible. When that message cannot be edited (deleted, no permission), a short correction naming the roll and its new result is posted in the channel instead; if that fails too, the player is told privately that the table did not get it.

Other next steps on a result (a Pulp hero's): a fumbled Fighting or Firearms check carries **Ignore the fumble**, a successful First Aid or Medicine check **Heal** (docs/PULP.md 2.4, 2.15; `apps/discord_bot/play/combat/fumbles.py`, `apps/discord_bot/play/wounds/heal_views.py`).

In either ruleset a natural 01 on Luck offers **Roll POW improvement** or instructions for rolling by hand
(Keeper Rulebook pp. 179, 419). The player or a Keeper can press once. A 1D100 above current POW or at least
96 adds 1D10 POW permanently, up to the sheet limit. Maximum MP follows POW. A failed attempt also uses the
button. History can undo a campaign gain while POW still matches, without reopening the roll (migration 165).
Only the investigator rolling for a group gets the chance. A personal roll is the player’s to use.
A gain on a personal roll goes into the sheet’s active campaign History, if any. A natural 01 on Sanity reminds the player that a
lost key connection can be replaced (p. 169).

Eligibility (`luck_eligibility`): investigator-linked skill or characteristic check; not Luck, SAN or pushed; natural result not a fumble and not already Extreme or Critical; Luck spending allowed by the rule profile; one spend per roll; enough Luck for at least the cheapest level. The offered levels are those at or above the required difficulty **and** better than the natural result, so a failure can be bought up to the requirement and an existing success can be upgraded.

**Where is Luck spending allowed?** Campaign rule `luck_spending` (new, default **off**, primary Keeper sets it with `/keeper rules luck_spending:True`). Outside campaigns there is no Keeper, so it is on and spends the investigator's Luck — the player's own sheet, their own decision; an investigator playing in a campaign cannot spend Luck outside that campaign's channels. In a campaign channel only participants spend Luck; anyone else rolling there (a Keeper, a non-member) gets no Luck option, so a campaign table never touches someone else's sheet.

### Implementation map

| Concern | Module |
|---|---|
| Schema | `data/sql/001_coc.sql` |
| Difficulty, eligibility, costs (pure) | `cocbot/rolls/rules.py` |
| Records, reads, atomic spend | `cocbot/rolls/service.py` (`RollService`) |
| Luck deduction on a campaign roll + audit | `CampaignService.spend_luck_in_tx` |
| Text (no Discord) | `cocbot/ui/roll_text.py` |
| `/roll` | `engine/discord/roll_command.py` |
| `/check` and its suggestions | `apps/discord_bot/play/rolls/check_command.py`, `apps/discord_bot/play/rolls/check_subjects.py` |
| Keeper talent request | `apps/discord_bot/play/rolls/keeper_pick_views.py` |
| Check result | `apps/discord_bot/play/rolls/check_post.py` |
| Check buttons and Push form | `apps/discord_bot/play/rolls/roll_views.py` |
| Luck confirmation and receipts | `apps/discord_bot/play/rolls/luck_offers.py` |
| `/rolls` and its embeds | `engine/discord/rolls.py`, `apps/discord_bot/recovery/roll_controls.py`, `cocbot/rolls/history.py` |

## 6. Privacy and history

* `/rolls` (ephemeral) lists the caller's own recent rolls; `/rolls roll:<id>` shows one with dice and state changes. Nobody can read another user's rolls through it.
  The post heading and both history views show the final verdict. For an augmented use they show the
  augmented grade separately. A partial result during a run waits for the Keeper. The ruling and any
  subsequent Luck spend count for damage. The improvement tick still uses the skill's own dice.
  A Keeper can reopen an available Sanity loss on a success too. Reverted damage remains
  available through `/rolls` after it leaves the Console. For a psychic cost, the roller can
  recover **Pay** within 30 minutes or finish a pending CON roll afterwards.
* Private rolls: the result, the Luck prompt and the updated result are all ephemeral to the roller. In this fork a roll is private only when made with `hidden:True`, and a campaign participant cannot hide a `/check` in the campaign's channels (refused: the Keeper sees a participant's rolls there; docs/CAMPAIGNS.md, "Rolls are open to the Keeper; private channels"). The campaign rule that made rolls private is no longer read. A participant's private roll stored before that change keeps its `roll` campaign event, which references the roll ID, and Keepers see it in the campaign history. A roll made since then never writes one; the one way a new line is still written is a talent applied, by a button still on screen, to a roll stored private before the change: the replacement is a new private roll with its own history line, logged for the Keeper like the first roll (docs/PULP.md, "Talents in play").
* Public rolls: the Luck confirmation is private; only the updated public result is visible to others.

## 7. Single source of truth

* Luck on a campaign roll is deducted inside `CampaignService.spend_luck_in_tx()` — the same column and event log as the Keeper Console, so the panel, sheet and `/check` agree immediately. The roll stores the Luck before/after only as history.
* A Keeper revert of a later Luck adjustment works as before; `luck_spend` events themselves are not revertible (Keepers correct Luck with **Adjust**, which is logged).

## 8. Pushed rolls

A failed check can be pushed once: a second and last try at the same goal, for which the player says what extra effort or risk the investigator takes (Keeper Rulebook pp. 84-85). Our reading of the book:

* Only skill and characteristic checks: not Luck or Sanity rolls (p. 85), not a fumble, which happens at once (p. 89), not a roll that is itself pushed, and not a roll that took Luck, since Luck cannot change a pushed roll (p. 99). Combat rolls are made with `/check` (section 13) and a Fighting, Firearms, Artillery or Dodge roll is never pushed (pp. 59, 85); an opposed roll cannot be pushed (p. 90; section 9). Ours: a roll whose Luck went to a talent part declared with it counts as one that took Luck. Batch 15 J-1 (pp. 84-85: a CON roll is a characteristic roll): a CON roll the bot judges or settles (the dying roll, the hourly roll, a Major Wound's or a Pulp wound's CON roll, the week's recovery roll, a psychic cost's CON roll; docs/PULP.md "Rolls the bot judges") is pushed as any check is, while Luck could still change it: a successful push takes back what the failure set and applies the success, as Luck does; a failed one stands.
* Fix FX15C (Pulp Cthulhu pp. 78-79): on a declared Insane skill augmentation the check is failed when neither number it is compared with is met (docs/PULP.md "Talents in play"), whatever the skill's own result, so Push follows that, and its Luck is priced against the two numbers. Batch 16 S-1: so do Heal, the fatal choice of failed pushed First Aid or Medicine on the dying, Treat and Roll damage.
* The bot saves a wound, Major Wound or hourly CON check and its judgement together.
  Applying a talent after a roll settles the same consequences as Luck or a push in
  the transaction that saves the replacement.
* When a psychic power has one cost for both attempts, its payment uses the pushed skill result. This includes an augmented roll. The separate CON roll for a shortfall only decides whether the hero can pay the rest in HP (Pulp Cthulhu pp. 78–79, 83–84).
* **The button.** A failed check of that kind carries **Push** for 30 minutes, the window of its other buttons, in a campaign's channel and outside one. Anyone may press it; only the roller gets the form, everyone else a private refusal.
* **The form** asks for one required line: what the investigator does. Nothing waits for the Keeper; the line is posted with the roll, so the Keeper can object at the table.
* **The pushed roll** is a new `rolls` row, `attempt='pushed'` with `parent_roll_id` the first roll, with the same subject, target, required difficulty and bonus or penalty dice as the first roll stood (after any talent). It is posted with the player's line (privately for a private roll), takes no Luck and cannot be pushed again. Talents follow it: its chain (`cocbot/pulp/roll_talents.py`) continues the first roll's, so a part used there is shown and counted as used here, and a part applied after it writes a replacement that is pushed from the same first roll. A success earns an improvement check as usual. A failure adds a line for the Keeper: the consequence is theirs to make worse (p. 84).
* For failed pushed First Aid or Medicine in either ruleset, the healer can name a dying patient for the Keeper's
  ruling. Naming another patient withdraws the first question. The ruling buttons show the patient's name,
  including after a restart. A standard 7e patient on the temporary HP from First Aid qualifies. Only the Keeper can mark the patient
  Dead (Keeper Rulebook pp. 69, 120–121, Pulp Cthulhu p. 66). See docs/PULP.md, “States the bot holds”.
* **The first roll's message** is redrawn without Push and Luck and says which roll is its second attempt.
* **Once.** `cocbot/rolls/push.py` decides every refusal in one function, for the button and for the form, and decides it again inside the `BEGIN IMMEDIATE` transaction that writes the pushed roll, from the stored rows: a second press, or the form sent again, is told the roll was already pushed and which roll is the result. No column was added: `attempt` and `parent_roll_id` were made for this in migration 014.
* `/rolls` tags a pushed roll "pushed from #N" and its first roll "pushed as #M". A campaign roll is in the campaign's records as any roll is.

Threads under a linked channel use its campaign unless the thread has its own link. Rolls stay in the thread. Open `/rolls` there to recover their buttons.

A campaign hero rolling outside the campaign’s channels can still push eligible personal checks. The post names the campaign in a server channel and omits it in a direct message. Campaign buttons on the roll require a linked channel. Keeper commands that accept a campaign number can still work elsewhere.

## 9. Opposed rolls

Two sides each roll their own skill or characteristic (not necessarily the same one); the better level of success wins, from critical down to regular, with a failure and a fumble level with each other; on the same level the higher skill or characteristic value wins; with the same value too it is an impasse, or both roll again (Keeper Rulebook pp. 90-91). An opposed roll cannot be pushed (p. 90), and bonus and penalty dice are meant mostly for opposed rolls (p. 91). Combat's own opposed rolls (fighting back, dodging) have further tie rules: section 13, "Opposed rolls that are attacks".

* **Starting one.** `/check <subject> opposed:True`, with `bonus_penalty` if wanted, posts **Roll against** for 30 minutes. Someone other than the starter can answer. In a campaign channel the bot checks membership before opening the form. Outside a campaign anyone else can answer. Leave out `difficulty` and `hidden`. Either side can declare a matching insane talent that gives a free bonus die on a characteristic (Pulp pp. 77–78). Each roll's own failure carries its cost regardless of who wins. For a Keeper choice use `/rolls roll:<n>`. Dodge still allows Insanely hard to hit or augmentation during that run (docs/PULP.md "Insane talents in a fight"). The answering side declares in the form's third field.
* **The other side.** The form asks for a subject and bonus or penalty dice (0 by default). The subject is a skill or characteristic of the presser's own investigator, matched as `/check` matches it, or a plain number for a non-player character's value. In a campaign's channel only a Keeper or assistant may type a number; a player answers with their investigator. Outside a campaign anyone may type a number (there is no Keeper there). The bot posts both sides (name, subject, value, dice, level) and the outcome. Long comparisons go in parts with the buttons on the last part. The opening roll loses its button and says which roll answered it.
* **Once.** `cocbot/rolls/opposed.py` decides in the `BEGIN IMMEDIATE` transaction that writes the answer, from the stored rows: an opposed roll already answered gives the presser the stored result, and the starter cannot answer their own. A unique index refuses a second answer row as well.
* **Storage.** Both sides are ordinary `rolls` rows. Migration 110 adds one column, `opposed_of`: the starter's own roll id on the side that started it, the starter's id on the answer. `attempt` and `parent_roll_id` stay for pushed rolls. In a campaign both rows carry the campaign, as any roll does; like any roll made since private rolls ended, they write no line of their own in the campaign history (section 6), and they change no HP, MP, Sanity or Luck. `/rolls` tags the first side "opposed, answered by #N" (or "not answered") and the answer "opposes #N".
* **Luck, no after-roll talents.** Neither side takes the after-roll talent buttons (ours, docs/PULP.md section 7). Batch 15, lane L (Keeper Rulebook p. 99, Pulp Cthulhu p. 60): each side's player may spend Luck on their own roll under the ordinary rules: the starter on its own post before the answer, both sides on the comparison (**Spend Luck: name**) until damage is rolled from it. After a spend the comparison is judged again from the stored results and posted again below, its first line saying whose Luck changed what; once the new comparison is up the old one loses its buttons and gains a note pointing to the new result by roll number, and the old winner's damage button refuses, naming the roll whose Luck changed it. If Discord refuses the new post, the result stands. A private reply points to `/rolls`. Later presses do not retry the post. No Luck is offered on a firearm attack's comparison, which the bot does not judge. A tick the other side no longer earns is taken back and a Heavy Hitter payment whose hit no longer stands is given back, as the tie's Luck does (section 13); the spender's own roll earns no tick. A side typed as a number has no Luck. Luck to break a tie of two Extreme successes (section 13) stays its own offer. Each side gets `/check`'s automatic talent die; the starter's `talents:False` takes it off the first side (sweep C), and the side that answers has no such option (ours).

## 10. Out of scope

Sanity loss beyond the Keeper's **Sanity loss** button on a participant's SAN check (docs/CAMPAIGNS.md section 7), combat. Combined rolls: section 15.

## 11. `/roll`: dice that are not checks

`/roll` rolls an expression and stores nothing: no `rolls` row, no history line, no Luck. Who may see it is decided as
before (`hidden:True` is refused for a campaign participant in the campaign's channels, section 6).

* Every expression is read as a sum or difference of terms (`engine/rolling/expression.py`, the parser of /roll and of typed NPC damage): dice
  (`d6`, `2D6`), whole numbers and `db`, in any case, with spaces allowed (`d20`, `2d6-1`, `1d3+1d4`, `1D10+1D6+2`, `1d8+db`). The
  line shows each term's dice, then the total: `1d8 [5] + DB 1d4 [3] = 8`. A negative total is shown as rolled; the
  Keeper decides any minimum.
* `db` is the damage bonus (`damage_bonus_and_build`) of the investigator `/check` would roll with here (the campaign's
  for a participant): dice such as `+1D4` are rolled and shown, a number such as `-1` is added. With no investigator, or
  one without STR or SIZ, nothing is rolled and the reply says why. Half a damage bonus (`db/2`) is not offered:
  nothing here says how half of a dice bonus is rolled.
* Limits (technical, not rules): at most 100 dice of up to 1000 sides per dice term, at most 10 terms, 100 dice in all (a `db` term's dice not counted), and numbers up to 100000.

## 10. Wounds and healing in a standard 7e campaign (lane S3)

**Treatment dates in both rulesets.** The last injury still standing in History sets the day. This includes
HP lost to an MP shortfall on an adjustment or a psychic power (Keeper Rulebook p. 176). After that
day, **Heal** and `/pulp heal` require Hard or better for the initial Medicine treatment and refuse ordinary
First Aid. A failed hourly CON roll costs the temporary HP without changing the injury date. First Aid can
still stabilise a dying patient. In Pulp, use **Heal** on a qualifying Medicine roll or declare an Extreme
success at the table with `extreme`. Later daily care still needs only a successful Medicine roll for its
extra point (Keeper Rulebook pp. 65, 69, 120–121, Pulp pp. 37–38, 66–67).

What the bot follows for a standard 7e investigator playing in a campaign (Keeper Rulebook pp. 119-121, checked against the owner's copy; in our words). Code: `cocbot/pulp/states_std.py` (every call of `cocbot/pulp/states.py` in a standard 7e campaign is handed there), `cocbot/campaigns/wounds.py`, `apps/discord_bot/play/wounds/wound_views.py` and `apps/discord_bot/play/wounds/rest_recovery_views.py`. For states and commands see docs/CAMPAIGNS.md sections 3 and 7.

| Rule | Page | What the bot does |
|---|---|---|
| One hit of less than half the maximum is regular damage: nothing until 0, then unconscious; regular damage alone never kills | 119-120 | Unconscious at 0, never Dying without a Major Wound |
| One hit of half the maximum or more is a Major Wound: prone, and a CON roll or unconscious; exactly the maximum on an uninjured investigator is a Major Wound | 119 | Major Wound marked; the post says prone and gives half the maximum as a number, with **Roll CON** for that player (a failure marks Unconscious) |
| One hit of more than the maximum is death | 119 | Dead |
| Hit points never below 0; 0 with a Major Wound is dying: unconscious, a CON roll when each round ends, the first failure is death | 120 | Dying and Unconscious; **Roll CON (dying)** for that player, offered again after each success; a failure marks Dead |
| First Aid: within an hour, 1 hit point, once (a second try is a push); on the dying it only stabilises (1 temporary hit point, a CON roll each hour until Medicine succeeds). After a relapse First Aid can be tried again next round without pushing if the patient survives | 65, 120–121 | **Heal** on a success: 1 hit point; on the dying, Stabilised in place of Dying and **Roll CON (hourly)**; another heal since the last hit asks **Heal anyway?** and names the earlier healer and roll; an injury from an earlier game day rules out ordinary First Aid. Emergency stabilisation remains available. The table keeps hours and attempts |
| Medicine: at least an hour, 1D3 on top of First Aid, Hard if not the same day; on the stabilised it ends dying and heals 1D3 | 120 | **Heal** gives 1D3. When History places the last injury on an earlier game day, it checks for Hard before rolling healing. The table judges unknown dates and hours. A Major Wound clears at half maximum HP or more. Treatment ends Stabilised and Unconscious for a stabilised patient. It is refused on the dying (First Aid first); a second Medicine heal with no hit taken since asks first (one successful treatment until further damage, p. 65; closing sweep S) |
| Recovery without a Major Wound: 1 hit point a day | 120 | **A day's rest** on `/keeper day`'s post (or `/keeper rest`), once per game day |
| Recovery with a Major Wound: a CON roll each week (bonus die for complete rest, another for medical care, penalty die for a poor environment or a fumbled Medicine roll): failure nothing, success 1D3, Extreme 2D3 and the Major Wound gone; a fumble is a lasting injury. The Major Wound is also gone once hit points are back to half the maximum or more | 121 | `/keeper recovery`: **Roll recovery** per investigator, the dice chosen in one select, once per post; any gain to half the maximum or more removes the Major Wound. B14 L-2: the roll is the investigator's own CON check, posted with its Luck button for its player (a Keeper's press too); Luck that raises the result adds the dice the better result earns (docs/PULP.md "Rolls the bot judges") |

Our readings, where the book leaves room:

- half of an odd maximum is rounded up (a maximum of 13: a hit of 7 is a Major Wound, and 7 hit points remove one);
- a gain on a dying investigator other than First Aid (a Keeper's adjust, a day's rest is not given to them) ends Dying, as the table has decided; First Aid on a stabilised investigator is refused (Medicine is next);
- Stabilised keeps Unconscious; Medicine ends both;
- a Major Wound's CON roll above 0 is the investigator's own CON check; the Keeper removes the Unconscious it sets (batch 16 S-8, ours: a First Aid or Medicine heal or a day’s rest that leaves it above 0 HP offers **Wakes up (Keeper)**, which removes it, K pp. 65, 69);
- a day's rest skips the dying, the stabilised and the dead as well as those with a Major Wound;
- a Critical on the week's roll counts as an Extreme success;
- one Apply or adjustment asks once for all hits at 0 HP, including while Dying. Apply records the hits through the one that brings HP to zero before asking about the rest. After outright death, remaining hits on that investigator are ignored. A new attack on someone already Dead is refused. **Ignore damage** leaves the wounds alone. **Killing blow** marks Dead regardless of the amount (Keeper Rulebook p. 120). History records either answer and can revert it. Outside campaigns the owner of a standard sheet at zero can enter `/adjust hp:-3` for a hit of 3 and gets the same choices with a personal revert button.
  Each question stays with the injury that brought the investigator to zero. Ignoring another hit or adding an unrelated condition leaves it open. After healing and a new injury, the old question and its personal revert button refuse, even after a restart.
- a `/check CON` posted by a dying or stabilised investigator in its campaign counts as the roll the state calls for (the dying roll, or the hourly one). The bot rolls and saves it at Regular with the requested bonus or penalty dice. The same applies to a pending Pulp consciousness check and INT after Sanity loss. The buttons read the states again at each press and refuse a roll no longer due;
- the dying, hourly and Major Wound CON rolls follow their final result: Luck spent on a failed one takes back what the failure set (Dead, Unconscious, the hourly roll's lost hit point), says so in public and on the roll; a Keeper may press the player's button and roll it for them in the open (it is still the player's roll: the player may spend Luck on it, the Keeper never can). A later hit does not cancel a Major Wound's CON roll still owed (p. 120): the later hit's post offers it again (docs/PULP.md "Rolls the bot judges").

## 12. Age at creation (lane AG)

A standard 7e investigator's age changes its characteristics at creation (Keeper Rulebook p. 32, checked against the
owner's copy; in our words). Only the modifiers of the investigator's own band apply, not those of the bands below
it. Code: `cocbot/characters/age.py` (the table and the arithmetic), `InvestigatorService.apply_age`, `skip_age`,
`undo_age` and `update_bio`'s age check, `apps/discord_bot/creation/age_views.py` (the step); the record is
`investigators.age_band` (migration 120). Pulp heroes do not use the table (docs/PULP.md 1.4).

| Age | Taken off | EDU improvement checks | Other |
|---|---|---|---|
| 15-19 | 5 points split between STR and SIZ; 5 from EDU | none | Luck is rolled twice and the higher kept |
| 20-39 | nothing | 1 | |
| 40-49 | 5 split among STR, CON, DEX; APP 5 | 2 | MOV 1 less |
| 50-59 | 10 split among STR, CON, DEX; APP 10 | 3 | MOV 2 less |
| 60-69 | 20 split among STR, CON, DEX; APP 15 | 4 | MOV 3 less |
| 70-79 | 40 split among STR, CON, DEX; APP 20 | 4 | MOV 4 less |
| 80-89 | 80 split among STR, CON, DEX; APP 25 | 4 | MOV 5 less |

An EDU improvement check is 1D100: over the present EDU adds 1D10, and EDU never passes 99. Outside 15-89 is the
Keeper's call.

What the bot does:

- The **Age** step comes after the characteristics and before the occupation (`CreationService.next_step`), since the
  occupation's points come from EDU. It says what the band does to this investigator; the points to take off are
  split by the player in one form (a box per characteristic the band names, prefilled with an even split), checked
  (exactly the band's number), previewed, then saved; APP and the 15-19 EDU reduction are applied as given; the bot
  rolls the EDU checks and the 15-19 second Luck when the player saves, and shows each roll.
- It is applied once: the record keeps the band, the points taken and every roll. A draft's age moved to another
  band (or cleared) says what would be undone (each characteristic back to its value) and what is then done again,
  and asks first; the undo is exact from the values the sheet has then. **Undo** on the step does the same without an
  age change. New rolls of the characteristics, or a switch of ruleset, clear the record (the numbers are new).
  Characteristics typed (or cleared, or placed anew) after the step was done, changing one it took from (any one, for
  a skip), leave the step to be done again: the step and Review say what was done before, and the player applies the
  band to the new numbers or skips it when they already include age (ours: the bot cannot tell which the typed
  numbers are). When only some were typed over, applying again first puts back every value the earlier application
  changed that is still as it left it (and Luck while it is still the value kept), to its value from before that
  application, keeps every value typed since as typed, then applies the band once with the kept dice; the step says
  what will be put back before the save (its numbers, and the split form's, are the ones after putting back, and say
  so where they are not the sheet's), and the applied step and the campaign log say what was. Undo of that
  application returns to the numbers after the putting back (ours: the numbers before age, as every other Undo of an
  age). A skip of such a stale application, while it still has something to put back, keeps it; undoing the skip
  returns to it if it still has something to put back then (the next Apply puts back first), and otherwise forgets
  the skip as any Undo of a skip does. Known limit: a skip after a partial edit, followed by a further edit, leaves nothing to put back, and Apply
  then works on the mixed numbers as they stand. A value typed over with exactly the number the application left counts as still left (ours: the bot cannot
  tell them apart). A change only to characteristics the band did not touch leaves the record as it is; EDU counts as
  touched whenever the band made EDU checks, even ones that gained nothing (they were judged against the old EDU). An undo never
  writes into a characteristic that is blank now: it is refused, saying what to enter. An application that lowers a
  stored current HP because the maximum fell records the HP before and after; Undo (and its preview) gives the HP
  back while it is still the lowered value and the restored maximum allows it, and keeps an HP typed since (a blank HP
  box keeps following the maximum); an HP typed since that equals the lowered value counts as still lowered (ours:
  the bot cannot tell them apart). The Age Undo runs only on a draft, which never plays in a campaign. An age moved within the band is kept on the record and shown.
- The step can be opened again once done: Review's age line carries a button to it, and the other steps carry
  **Age: applied** (or skipped, or to do) where their screen has room on its fourth row. The step counts ("Step 2 of
  6") leave Age out where the campaign has switched it off, also once the step was applied or skipped. With a
  characteristic blank the step says which one to fill in first and offers no band to apply.
- Characteristics typed by hand (not the numbers the bot rolled) may already include age: the player can skip the
  step; the skip is recorded and Review shows it as a note.
- MOV is never stored: it is worked out from STR, DEX, SIZ and the age wherever it is shown (the sheet, the Keeper's
  sheet, the PDF), so it follows the band by itself, also for a skipped step.
- Review shows the age line ("Age 52: −10 from STR/CON/DEX, APP −10, 3 EDU checks: applied" or "not applied"); an
  unset age is a note with a button to the step, never a stop. Finish keeps the line with the notes for the Keeper.
- A campaign's Keeper can switch the table off for drafts made for the campaign (`/keeper rules age:False`;
  docs/CAMPAIGNS.md).
- Finished investigators are never asked, also those finished before the step existed.

Our readings, where the book leaves room:

- a split leaves every characteristic it takes from at 1 or more; when the characteristics named cannot give the
  band's points above that, the step says so and leaves it to the Keeper (the characteristics are edited by hand);
- APP and EDU reductions stop at 0;
- the even split gives the odd points to the highest values;
- an undo puts back the 15-19 Luck only while Luck is still the value kept;
- a campaign that switches age modifiers off keeps MOV following age (MOV is worked out from age for every standard 7e
  investigator), and a band already applied stays applied;
- an age change within the same band changes nothing else; a skip stays recorded when the age changes.
## 13. Combat: damage, armour, range and automatic fire (lane CB)

`cocbot/combat.py` holds the rules for attacks. The check's weapon and range lines come from
`apps/discord_bot/play/combat/combat_result.py`. The Roll damage button and forms live in
`apps/discord_bot/play/combat/damage_views.py`, and several shots and automatic fire start in
`apps/discord_bot/play/combat/shot_sets.py`. The damage post, Armour form and wound post live in
`apps/discord_bot/play/combat/combat_views.py`. The Keeper picks targets and hits in
`apps/discord_bot/play/combat/apply_views.py`.

Migration 121 adds an investigator's own armour, a weapon's impale yes/no, the range a check was asked at,
and each damage roll.

What decides what:

- **Which kind of attack** (from the weapon's skill): a Fighting skill (skill category `combat`) is melee, a Firearms
  skill (category `shooting`) a firearm, Throw a thrown weapon. Firearms (Bow) takes half the damage bonus like a
  thrown weapon (ours, from the bow's entry in the weapons table).
- **The weapon, picked before the roll** (batch 15, lane W; `cocbot/combat_pick.py`,
  `apps/discord_bot/play/combat/weapon_pick_views.py`): a weapon-skill roll by an investigator (a Fighting or Firearms skill,
  Bow, Throw, Artillery or Demolitions) asks its roller first, privately, which weapon: the sheet's weapons for
  that skill, **Unarmed** for Brawl, **From the full list…** (the weapons list, below in this section, on the shared
  picker: its weapons for that skill in pages with **Previous** and **Next**, or a search by name through the whole
  list, where a weapon for another skill shows the skill it needs and is refused in words naming the skill to roll,
  and a search that finds only modern weapons in a game without them says so; **Back** goes back to the question,
  which answers only in the channel it was asked in and, once answered or past its time, refuses a page or a search),
  or **No weapon**, which warns that the roll gets no damage button and nothing is judged from a weapon, and rolls after
  one more press. Nothing is rolled before the answer, and a question left unanswered (10 minutes) rolls nothing. It is
  asked every time, also with one weapon on the sheet (a weapon picked up in a fight need not be on the sheet). It
  is asked at `/check`, at an opposed roll's start and at its answer when the answering skill is a weapon skill
  (fighting back; a Dodge asks nothing; a Firearms or Bow skill is refused there before anything is asked, below), at `shots:` and `bullets:`; a Keeper's request for a declared talent's effect
  rolls with the weapon picked at its `/check`. `/check weapon:` answers it up front (its suggestions: the sheet's
  weapons for the skill, then the list; batch 16, lane C1: suggestions that fail to load show none, never an error),
  and nothing is asked. The pick is stored with the roll (migration 130,
  `combat_picks`, keyed by the roll chain's first roll), so a talent's replacement roll, a push and a Luck spend keep
  the same weapon; a list weapon is kept as its values for the roller's ruleset. The roll's post names the weapon
  ("Weapon: .45 revolver (from the weapons list)", "Unarmed", "No weapon: no damage button"), and every judgement
  below reads the weapon picked: the malfunction number, the chainsaw's fumble, what impales, the damage bonus share,
  the base range, Push, and the one **Roll damage** button. After a roll made with a list weapon that is not on the
  roller's sheet (no weapon of that name for that skill), the roller is asked once, privately, whether to add it: the
  list's own **Add to sheet** writer, every field filled. Batch 16, lane C1: the offer follows the attack the answer
  just made, whatever else the roller rolled while the question was open; **Add to the sheet** stores the magazine
  less the rounds that attack fired (a lone shot 1, its malfunction 0, a set of shots or a volley its own count) and
  says so (ours). Fix run FX16 A: the rounds are counted at the press, from the attack as it finally stands (a talent's
  replacement of a malfunction fired the shot after all: its round counts; Add pressed before the replacement, the
  replacement's round comes off the gun now on the sheet). When the sheet already holds a weapon the list entry names
  (the name test below: added by hand, or by another offer), Add adds nothing, says it is already there and takes this
  attack's rounds off that weapon if they were not counted (never below 0; at 0 it says the rounds could not come
  off). This includes a count entered while the offer was open, even if the list gives no capacity.
  More rounds fired than the magazine holds (automatic fire): it is stored empty and the post says the magazine
  was changed during the attack, the bot keeping no count of a list gun's reloads. Add also deducts the use just
  made of a weapon with counted charges, such as Mace spray. A list weapon whose English or Chinese name (including a blast weapon's aliases) matches a sheet weapon for the same skill is that sheet
  weapon (the sheet keeps no list id, so the name decides, as for the offer; ours): its count is used and it is
  refused when empty, the refusal adding that a second gun of the same kind goes on the sheet under its own name. The
  question finishes the roll it was opened for: when the roller's investigator or campaign here has changed by the
  answer (another investigator joined, the campaign left or ended), the answer is refused in words, nothing is rolled
  and no round is taken; the shotgun's one-or-two-targets question does the same. Fix run FX15W: a sheet weapon chosen in the question is read
  again at the answer: edited since the question was drawn (any value but its round count) or removed, the answer is
  refused in words, nothing is rolled, and the question is drawn again from the sheet as it is; any roll made with a
  sheet pick is refused the same way if its row changed meanwhile. A Keeper's roll for an absent player (a party
  prompt) gets the same follow-ups as the player's own: an empty gun's refusal carries **Reload** for that Keeper
  (the player's sheet reloaded; batch 16, lane C1: at the press of Reload or Add to the sheet, the presser must own
  the investigator or be a Keeper of a campaign it is active in now, else it is refused in words and nothing changes), and the add-to-sheet question goes to
  that Keeper for the player's sheet (ours). Batch 16, C2-1: that Keeper may also press the roll's **Roll damage**;
  the damage stays the player's (any Luck on it is theirs). The bot keeps no record of which Keeper made the roll, so
  any Keeper or assistant of the roll's campaign may roll the damage of a participant's campaign roll (ours). A weapon-skill roll by an investigator made before this question existed
  (no weapon stored, older than migration 130) offers no damage and no Luck: its damage press and its Luck say so and
  that the attack is rolled again with `/check`; nothing is spent (ours). A Keeper's number roll (`/check 50 weapon:…`, no
  investigator) asks nothing; with `weapon:` naming a list weapon its success carries **Roll damage**, which asks the
  attacker's damage bonus in a small form (blank: none) and rolls; in a campaign's channel by a Keeper there the damage
  post is the campaign's, with Armour and **Apply to…**; elsewhere it is shown without them. Fix run FX16 A, FA-6: once
  that campaign has ended, its **Roll damage** is refused in words and nothing is written, as every other damage press
  of an ended campaign is. A plain number roll without `weapon:` offers no damage. For an opposed NPC hit,
  leave out `weapon:` and enter the dice on the comparison (below).
- **Damage** (Keeper Rulebook pp. 103-104, 401-406): the weapon's dice, and the damage bonus as the weapon takes it.
  A formula that writes its bonus is used as written: `DB` full, `½DB` (or `1/2DB`, `DB/2`, `HALFDB`) half (the
  bullwhip's 1D3+½DB adds half). A formula that writes none takes the weapon's entry by name in
  `data/combat_weapons.json` (a crossbow, a chainsaw, a cavalry lance, a torch, a Molotov, dynamite or a grenade, a
  taser add none; a whip half), else the family's: melee full, thrown weapons and bows half. A firearm never adds it;
  a firearm's formula that writes DB gets none, and the post says so (ours). Half a damage bonus halves an even
  number of dice (2D6 is 1D6), else a die's sides (1D4 is 1D2, 1D6 is 1D3), and a number toward 0 (ours). A total is
  never below 0 (ours).
- **Extreme success** (p. 103). Only a passing attack earns extra damage for its grade, including a
  typed NPC attack. A blunt weapon does its maximum and the maximum damage bonus. A weapon that impales
  does that and adds another damage roll of the weapon: its dice and its fixed numbers, not the bonus (p. 118's worked
  example adds the Thompson's 1D10+2 again in full; before sweep C the bot left the +2 out). A
  subtracted part ("1D6-1D4", "1D6-DB") counts at its least, so the hit is at its most. The post of such a hit says
  that when fighting back an Extreme success brings neither: the Keeper's call (not on a firearm's or a bow's post:
  a shot is never fought back, p. 113).
- **What impales**: the yes/no on the weapon's form when given; else the weapon's entry by name in
  `data/combat_weapons.json` (the weapons the tables treat apart from their family, pp. 401-406 and Pulp Cthulhu pp.
  256-262: shotgun shot, "gauge" and 霰弹 included, does not; a slug does; a crossbow, a chainsaw, a garrote, a
  shuriken, a cavalry lance do; a whip, a torch, a boomerang, explosives, a taser and a bow (not a crossbow: neither
  table marks it, batch 16) do not; English names as a whole
  word or its plain plural, "knives" included, Chinese anywhere, the first entry that matches); else a firearm whose damage goes by range
  (`4D6/2D6/1D6`: shot, ours) does not; else firearms and bows (not a flamethrower or a heavy weapon: ours), Sword,
  Spear and Axe, and any weapon whose name holds one of: knife, dagger, sword, sabre, saber,
  rapier, spear, axe, hatchet, arrow, bolt, bayonet, blade, machete, stiletto, pike, lance, javelin, harpoon,
  trident, cleaver, katana, dart, razor, sickle, scythe (and 刀, 剑, 矛, 斧, 箭, 匕首, 刺刀, 戟), or a plain plural
  of one ("Throwing knives", "Swords"). Ours. On a hand-typed weapon these words decide even where the two books'
  tables differ (the heavy sword or cavalry sabre, the hatchet and sickle, the wood axe). Picking from the list
  sets the mark printed in the investigator's own weapon table.
- **A formula the bot reads**: dice, numbers and `DB` (`½DB`, `DB/2` for half) joined by + or -, any case (a plain
  number, "3", is that damage; "-DB" subtracts the bonus);
  `2D6/1D6/1D3` is damage by range (the normal band takes the first, long the second, very long the third: ours).
  Anything else is shown as typed with "roll it by hand", never guessed.
- **What the post assumed** (sweep C): every damage post says in one line whether the weapon impales and how much
  damage bonus it adds, and why ("impales: no (shotgun, from its name) · damage bonus: none (a firearm)"), so a wrong
  guess is seen at the table and put right on the weapon's form (its impale setting) or in its formula (DB, ½DB).
- **One attack, one damage** (sweep C): a roll's damage is rolled once, with the weapon picked before it (batch 15);
  on an opposed roll, once per comparison (the side that hits rolls it from its own roll). A second press answers with
  that post. An ordinary hit is applied once, a blast once per participant.
- **Blasts** (Keeper Rulebook pp. 405–406, Pulp pp. 260–262). A list weapon with a blast radius, or a sheet
  weapon recognised by its skill and list name or alias, shows three damage amounts in yards. A typed Grenade
  or Dynamite uses the list's impale and damage bonus defaults. A blank count means one use for a single-use
  blast weapon. An unfamiliar explosive name on a Throw warns that the list entry supplies the rings. The Keeper chooses who
  is in each ring. Use full damage through the listed radius, half through twice that radius, a quarter through
  three times it and zero farther out. The books give smaller dice pools for dynamite and hand grenades.
  Our reading uses one roll for everyone, including any extra Extreme damage in that total, then divides and
  rounds down before armour. For example, 23 at three yards gives 11 in the next three yards and 5 in the last three.
  Use **Apply to…** once per hero, including the attacker if caught. Pick the hero and then the ring.
  The post lists the shares and damage after reductions, marking ignored hits and killing blows at zero. After a restart or
  timeout the Keeper can use `/rolls roll:N` in the original channel or press the expired Apply button to
  choose from the remaining heroes. Reverting a hero's HP entry in History frees only
  that share. The Keeper handles NPCs using the displayed amounts. The bot tracks no positions.
- **Malfunction and ammunition on single shots** (pp. 99, 118; Pulp Cthulhu p. 61; sweep C): the malfunction number
  of the weapon picked before the roll (as it was then; batch 15) is judged at the roll, whatever the weapon's skill
  (batch 16, C2-4: the tables' legend, Keeper Rulebook p. 406, Pulp Cthulhu p. 262; a chainsaw, a thrown Molotov or
  stick of dynamite as well as a firearm or a bow): a roll at or above the number does not work, whatever the level:
  the post says so, and it offers no Luck (Luck buys no hit off a malfunction), no tick and no damage. On a weapon that
  is not a firearm or a bow a roll that is also a fumble stays the fumble (the chainsaw's doubled range included:
  ours); a firearm's stays the malfunction (p. 118 lets the Keeper choose otherwise). Batch 16, C2-8: the post adds a
  line on clearing it, in our words: for a firearm what p. 118 says it takes (a revolver, a break-open gun or a
  bolt-action rifle only had a dud round; a gun that jams needs 1D6 rounds, then a successful Mechanical Repair or
  Firearms roll, one try a round), for a chainsaw its stall (p. 406); a set of shots or volleys with a jam that
  stands says the same. Nothing is tracked: the next `/check` fires, and the Keeper says when the gun works again. A Keeper's number roll made with a list gun is judged the same way. The Pulp spend of 10 Luck
  (`/pulp shrug_fumble`) stops the jam's trouble and leaves the shot a miss; since batch 15, lane L, a Pulp hero's post of
  that roll carries it as **Ignore the fumble** (section 13, "The Pulp 10 Luck on a fumble or a jam").
- **Ammunition** (batch 15, lane A; `cocbot/combat_ammo.py`). Guns, bows, Throw, Artillery and Demolitions weapons spend
  one round or use per attack when ammunition is a number, even with a blank capacity. With no number,
  Throw reports uncounted uses and Artillery and Demolitions ask the table to track ammunition
  (our handling of separate ammunition, Keeper Rulebook p. 405 and Pulp Cthulhu p. 261).
  Other weapons need both a count and capacity. This includes
  either side of an opposed roll where the skill allows one. The count changes at the roll, hit or miss, in the
  roll's own transaction, and the roll's post says so ("Ammo 6 → 5 on the sheet"). A firearm or bow
  malfunction spends no ammunition. A thrown item or placed charge is spent even on a
  fumble or malfunction (our reading of Keeper Rulebook pp. 405–406). A talent's replacement roll, a Luck
  spend and **Roll damage** take nothing more: one attack, one round. Fix run FX15W: a talent's replacement of a
  malfunction by a roll that is not one (Beady Eye taking away a penalty die) means the shot was fired, so its round
  comes off with the replacement, once, and that post says so. Fix run FX15Y: the replacement first reads the picked
  sheet weapon again: deleted, or no longer the weapon the roll stored (its name and skill), the talent is refused in
  words and nothing is rolled or written (ours). The weapon form writes back the count and the
  magazine's size only when the player changed them, so a form opened before a shot or a reload does not undo it. At 0 rounds the attack is refused before
  anything is rolled. The private refusal and the sheet's weapons page both offer **Reload**. If the capacity
  is unknown, enter it once. The bot saves it when you choose how much to load. Then roll again.
  **Full** fills the gun between fights or changes its magazine, clip or belt. For loose rounds, **+1** or **+2**
  adds up to that many to the current numeric count. The reply shows what went in and how many rounds the gun holds.
  Charges and single-use items keep their refill button.
  The Keeper tracks time (Keeper Rulebook pp. 113, 405). Allow a round for up to two loose rounds or a clip
  change, and two for a machine gun belt. Both the **+1** reply and the next shot with that sheet weapon remind the
  table of the penalty die if both actions fell in one round. Enter it yourself when it applies. A jam leaves the
  reminder pending. Another reload or a manual change of ammo or capacity replaces it.
  Our reading of the list uses its names in either language and aliases. Revolvers, shotguns, the two generic
  bolt-action rifles, the lever-action carbine, the Marlin and the elephant gun take loose rounds. We treat
  the C96, SKS, Lee-Enfield and Garand as clip or magazine changes. An unfamiliar Handgun or Rifle/Shotgun
  offers all three choices unless its name identifies magazine, clip or belt feeding, including Chinese
  descriptions such as 弹匣供弹, 弹鼓供弹 and 链式供弹. Submachine guns and
  machine guns offer **Full** only.
  A reusable one-shot gun is treated as loaded for each attack,
  even at 0. A disposable LAW stays empty at 0. Use **Reload** for a replacement (Keeper p. 406). Firing it empties it and ends Insane accuracy. A bow or crossbow with capacity 1 keeps no count.
  A single-use marker counts as one. Other nonnumeric counts are left alone. A gun picked from the list that is not on the sheet has no
  count, and the roll's post says so in a line. The magazine's size is filled when a weapon is taken from the weapons
  list (the first capacity shown if several are listed), given as the weapon form's fifth part, or asked by
  Reload; a weapon added with a size and no count starts full (ours). A gun already on a sheet has no size until the
  player gives it.
- **The chainsaw** (Keeper Rulebook p. 406, Pulp Cthulhu p. 262; closing sweep C): a weapon whose whole name is one of
  the names of the `data/combat_weapons.json` or weapons-list entry marked `"fumble": "double"` (fix run FXCLC: by
  identity, so "Chainsaw Charlie's knife" is not one) has twice the usual fumble chance: the
  usual band counted downward from 100 and doubled (96-100 becomes 91-100; 100 alone becomes 99-100: the counting is
  ours). A roll made with a chainsaw picked before it (batch 15) is judged at the roll: in that range it is a fumble
  (no Luck to raise it, as on any fumble), and the post says what the fumble does, for the Keeper to apply (2D8 to the
  wielder; a major wound from a chainsaw takes off a limb). Batch 16, C2-4: its malfunction number (95, an engine
  stall) is judged as any weapon's: from the number up to the doubled fumble range it is a malfunction, and in that
  range the fumble.
- **A Throw made as an attack** (p. 85): it cannot be pushed: a check asked with `range:`, or a Throw made with a
  weapon picked (or unarmed) before it (batch 15; ours: its damage is offered). A Throw rolled with **No weapon** can
  be.
- **Armour** (p. 108): its points come off each hit, each bullet on its own, never below 0. A Keeper types armour on
  a damage post; an investigator's own armour is a number on the sheet (Story & gear → Weapons → Armour). **Apply
  to…** takes off both the typed armour and the participant's own (ours: the typed armour stands for anything else in
  the way) and sends each hit through the campaign's hit-point writer (`quick_adjust`, as `/keeper adjust`) as a
  hit of its own, in order, so the wound rules judge each. Each hit is applied once. Batch 16, C2-2: a hit whose
  hit-point line a Keeper reverts in the History is free on its post again, that hit alone (the others stay applied to
  whom they went), so **Apply to…** stays on the post after the last hit and gives it to another participant (a press
  with nothing free says to whom it went). History identifies a fully absorbed hit or an ignored hit at zero
  by its originating roll number. The Keeper can revert it even after later wounds. Two barrels come free only when
  every line they wrote is reverted (ours). Batch 16, C2-3: Armour and Apply act while the campaign is active and the
  pressing user is one of its Keepers, whether or not the attacker still plays in it; the target must be an active
  participant at the press. The Keeper's other ways of
  hitting (`/keeper adjust`, `/pulp wound`, the Console's Adjust form) take nothing off: their post or confirmation
  notes the armour on the sheet, including after an Insane constitution choice. Costs and table
  results omit the armour line. The Armour form
  asks for what stands between the attack and the target (cover, a monster's hide, a vest not on the sheet); in a
  campaign the post calls what gets through "before the target's own armour", and the Apply chooser says of each
  participant with armour on the sheet that it comes off as well. Closing sweep C: on a post applied hit by hit, each
  hit applied keeps the armour it was applied with, on the post and in its total; armour typed afterwards is for the
  hits still to apply. If a hit was applied after the Armour form opened, open a fresh form.
  At zero HP the Keeper's ruling uses the damage after current armour and Tough Guy. The reply
  reports any change in damage. A hero's player may answer Insane Constitution when a Keeper
  chose the target. Use `/rolls roll:N` in the original channel to resume an ordinary damage
  post, including the outstanding hits of a partly applied volley.
- **Range** (p. 112). On Firearms and Bow checks, `/check range:` requires Hard at long range and Extreme at
  very long range (never lower than the difficulty asked). For Throw see “A Throw's range, split by what is thrown” below.
  Both rulesets use Keeper Rulebook pp. 113 and 127 for `point_blank` (Pulp pp. 64–65 give no exception).
  The difficulty stays as at normal range. Handguns, machine pistols, submachine guns and short or sawn-off
  shotguns get one bonus die. Rifles, full-length shotguns and bows get none. We include assault rifles,
  crossbows, machine guns, heavy weapons and flamethrowers in the latter group. A folding stock alone leaves
  a shotgun full-length. The weapon picked decides this even if automatic fire changes the skill rolled.
  The same rule applies to multiple shots and dual wielding. For unlisted sheet weapons we use the weapon's
  skill. Bows and rifles are always long. A Rifle/Shotgun name must indicate a sawn-off, cut-down or
  short-barrelled shotgun to get the die. “Short” or “shortened” needs a shotgun name (including coach gun),
  gauge or bore. A barrel alone tells us nothing about the weapon type. With **No weapon**
  the bot adds the die and reminds the player of the restriction. Batch 16, C2-5 (Keeper
  Rulebook pp. 65, 406; Investigator Handbook p. 107): a shotgun firing shot (a Rifle/Shotgun weapon whose damage goes
  by range, `4D6/2D6/1D6`) keeps the difficulty asked at long and very long range; only its damage band falls, and
  the range line says so; it needs no Extreme there, so the very-long impale rule below does not touch it. A slug (one
  damage figure) follows the ordinary rule. The bot reads a shotgun's three ranges (10/20/50 yards) as the normal,
  long and very long bands (ours). The post names the range and
  the base range of the weapon picked before the roll (batch 15). At
  very long range an Extreme success impales only on a natural 01; otherwise it is an ordinary hit (ours: not the
  blunt maximum either). A roll that replaces another (a talent applied after the roll) or a pushed roll keeps the
  range of the roll it stands in for, so its difficulty, the very-long impale rule and a damage-by-range band are
  those of the range asked.
- **Automatic fire** (pp. 114-116): `/check bullets:` with Submachine Gun, Machine Gun, or a weapon whose attacks
  text holds the word burst, or auto, automatic or full auto as a word of its own: not as part of semi-automatic,
  semi-auto or autoloading (in Chinese 连发, 点射, 全自动, or 自动 but not 半自动 or 自动装填; traditional forms too).
  The text is read with full-width forms made plain, every hyphen or dash as a hyphen and any spaces as one. Ours.
  Full auto uses the skill's tens digit (at least 3) as the maximum volley. Use `volley:` to choose a smaller
  maximum down to 3. Batch 16, C2-9 (pp. 115, 410): a burst is one volley of the number the weapon's
  attacks give ("burst 3"; a "burst" with no number is 2 or 3: ours), whatever the skill (fix run FX16 A: the number
  is read wherever it stands beside the word, before or after, in brackets, with "round", "fire" or "of" between, in
  English and Chinese, half or full width, including "burst (3)", "3-round burst", "3 burst", "点射3" and "3发点射").
  A weapon listing just burst fire or full auto requires `bullets:` even for the first attack (Keeper Rulebook
  pp. 64–65, 114–115, 404, 410). Both `burst only (3)` and `burst (3) only` require exactly three rounds,
  as do `仅限三发点射`, `點射限定（３發）` and `点射(3)仅限`. Full auto includes `fully automatic fire` and `全自动射击`.
  An entry such as `1 (2) or burst 3` still permits up to two separate shots. The burst size never grants extra shots.
  For several targets (Keeper Rulebook pp. 114–117, 410), use e.g. `/check Submachine Gun bullets:12 targets:3 yards:6`.
  At skill 60 that fires four rounds at each target and spends six more crossing the gaps. Enter the total distance
  once in yards (default 0). Only aimed rounds count toward volleys. Each target starts a new volley, with the
  penalty progression continuing across targets. Our allocation gives each target as close to an equal share as
  legal volleys allow. We divide the distance evenly too, putting spare yards first, and charge only gaps crossed
  before a jam. The default is one target. A fixed burst uses one roll at one target (p. 410).
  The post shows damage by target. Use **Apply to…**, pick a participant, then the numbered target whose hits
  they take. Repeat for another participant. Leave hits on non-player targets on the post.
  The smallest full-automatic
  volley is 3 bullets, so a last volley that would be short takes bullets from the volleys before it, each keeping 3
  (ours: the book lets a volley be up to the tens digit); bullets that fit neither (more than a burst-only weapon's
  burst, 1 or 2 on a full-auto weapon, 4 or 5 at volleys of 3) are refused in words naming the burst and the nearest
  counts full auto can fire, before anything is rolled or a round taken. A weapon of the Submachine Gun or Machine Gun
  skill whose text names neither fires full auto; with no weapon picked both are open (ours). The first at the dice and difficulty asked (range first), each further one a penalty die more (or a bonus die fewer: every bonus die the volley gets, typed,
  from point-blank range or a talent's or a run's, is counted first, fix FX16T); past two penalty dice the roll
  keeps two and the difficulty goes up a step: Hard, Extreme, then Critical (only a critical hits: rolled as
  Extreme and judged on the critical, by the campaign's critical range, 01 unless the Keeper widened it: ours, the
  book's Critical being the critical level; the volley line shows the range); past Critical the volley cannot hit and is not rolled (its bullets are still
  fired) (p. 116). A success: half the volley hits (rounded down, at least 1); an Extreme success: all, the first half
  impaling; with the difficulty already Extreme or Critical the best is the plain hit, half the volley and no impale, a
  natural 01 too (p. 116; the very-long-range single shot's 01 impale is a different rule). Each volley is a recorded
  roll (with the automatic talent die, as any check). Damage is rolled per bullet. A malfunction stops the fire at
  that volley, which fires nothing (its bullets are counted with those not fired): a roll at or above the weapon's
  malfunction number from the sheet (p. 118), and nothing else; a weapon with no number never malfunctions. A fumble
  that is not a malfunction misses, the post says the Keeper says what goes wrong, and the fire goes on (ours). Neither
  a malfunctioned volley nor a Critical one that missed offers the tick, and neither is listed in `/rolls` as a
  success: `/rolls` lists it as a malfunction or as a miss that needed a Critical, with the level the dice reached. A
  single shot that is a malfunction is headed as a failure on its own post and listed as a malfunction in `/rolls`. The weapon picked
  before the volleys is used (batch 15; the post names it): it must fire bursts, and **No weapon** is taken only with
  Submachine Gun or Machine Gun (its rounds counted by hand, no damage). The ammo is taken off when it is a plain number; more bullets
  than it holds is refused in words naming what is left, and at 0 the fire is refused with **Reload**, as a single
  shot (batch 15, lane A); a gun from the list keeps no count, and the post says so. Luck: an ordinary firearm roll can take Luck and cannot be pushed; on automatic fire
  (batch 15, lane L) the post's **Spend Luck on a roll…** lets the roller pick a volley (asked only when more than one
  can take it) and spend Luck on its roll, under the limits of section 2 ("What Luck cannot be spent on") (each volley of the newest set counts as the
  latest roll; refused once any hit of the post was applied, and on a volley that needed a critical). That volley alone
  is settled again by p. 116 (how many of its bullets hit, how many impale, their damage rolled again); the other
  volleys, the bullets fired, a jam and the ammunition stay as rolled, and the post is redrawn with the volley's roll
  shown as natural → bought (🍀 cost). The post names the range and the weapon's base range as a ranged check does. The
  improvement tick is offered for the first volley that earns one. During an Insane accuracy run a declaration of
  Insane skill augmentation applies to the first volley. The only other declaration allowed is Insane accuracy itself.
  With Insane accuracy its die goes on each volley until one misses, and a miss carries **Stray
  shot damage** on the post when a weapon was picked. With **No weapon**, roll the stray hit's damage by hand
  (docs/PULP.md "Insane talents in a fight").
- **Luck and damage** (ours): damage is worked out from the roll that stands when it is rolled (its level after Luck,
  its range). Once damage has been rolled from a result, Luck on that roll is refused in words, and so is a talent
  applied after the roll that would replace it (one attack, one damage roll); the Luck prices of a roll that offers
  damage say to spend Luck first. A weapon whose formula the bot cannot read rolls nothing ("roll it by hand"), so it
  locks neither.
- **Opposed rolls that are attacks** (pp. 103, 106; sweep C): the bot reads the skills rolled. A Fighting skill
  against Dodge, or a typed value against Dodge: an attack against a dodge (the Fighting side, or the value, attacks).
  Closing sweep C: Throw against Dodge too, the Throw side attacking (p. 108: a thrown weapon is dodged as a Fighting
  attack is), so a tie goes to the dodger.
  Fighting against Fighting: an attack against fighting back, the side that started the roll attacking (ours). A
  typed value that started, answered with Fighting: the value attacks and is fought back. Fighting or Throw that started,
  answered with a typed value: the bot cannot tell, so the comparison asks with **Dodged** and **Fought back**, for a
  Keeper of the campaign (outside a campaign, either roller), once. A typed Dodge wins a tie against Throw too.
  The Keeper judges whether the defender is close enough to fight back (p. 108). Where the starter is taken as the attacker
  (Fighting against Fighting; Fighting against a typed value before anyone answers), the comparison says so ("Assumed:
  Ada attacks (started the roll)") and carries **The other side attacked**, for the same people, once, refused once
  damage was rolled from it: the comparison is judged again with the other side attacking (against a typed value: the
  value attacks and is fought back), the old buttons go, and the new outcome is posted below with its own damage and
  Tick buttons; a tick the old judgement let a side set and the new one does not is taken back (fixes FX12B; stored
  as a `combat_damage` row keyed `side:<first roll>`, so no migration). A Firearms or Bow skill on either side
  (pp. 108, 113): not an opposed roll. Since fix run FX15W it is refused at the door, starting the roll or answering
  it, before the weapon question and before any dice, so no round is taken: the refusal says the shooter rolls an
  ordinary `/check` and a target diving for cover rolls Dodge, whose success gives the shot a penalty die. (An
  opposed roll stored before then with a firearm side still shows the FX12B comparison: no winner, no damage.) An
  answer made with a weapon shows on the comparison, under the two sides, the lines that weapon's own attack post
  would carry: the weapon, a malfunction, a chainsaw's fumble and what it does (fix run FX15W). Judged by the book: two failures hit no one;
  against a dodge the attacker hits only with the better level and a tie dodges (no damage); against fighting back the
  attacker hits with the same level or better, and the defender's better level hits the attacker. Fix run FX16 A: a
  side whose roll was its weapon's malfunction (a chainsaw's stall, a Molotov's dud, a fighting-back answer's weapon
  too) counts as a failure there, whatever level the dice reached, and the comparison names it a malfunction (the one
  reading of a malfunction the roll's own post, a shot of several and a volley use; Keeper Rulebook pp. 118, 406, Pulp
  Cthulhu p. 262). Under Pulp rules, either side's critical or fumbled Dodge carries the optional next-action
  reminder (Pulp Cthulhu p. 71). The Keeper applies the die. Batch 16, C2-10
  (Pulp Cthulhu pp. 63-64: getting away from a fight is Dodge opposed by the attacker's Fighting): when the roll was
  started with Dodge and answered with a winning Fighting skill or NPC value, under Pulp rules (fix run FX16 A: in standard 7e
  getting away takes no roll, Keeper Rulebook p. 108, so the line is not shown), the comparison adds one line: if it was an attempt
  to get away, it failed, the hero is still in the fight and no damage is rolled for it. The damage button stays
  available for an ordinary Dodge only. Its post repeats that condition after Luck and in `/rolls roll:<id>`. Any other opposed
  roll is judged as before (section 9). The side that hits gets the same **Roll damage** button an ordinary success
  has (the weapon that side picked before rolling, batch 15; just below the comparison when it carries a Tick), for
  its player or a campaign Keeper. A defender who hits while fighting back gets no Extreme damage (p. 103), and the post says so. A
  side that hits after picking **No weapon** gets one line saying no damage is offered. A successful dodge offers
  nothing.
  When a typed number hits, **Roll NPC damage** asks a Keeper or assistant for the attack dice in `/roll`
  notation. Outside a campaign the number's roller does this. Enter any damage bonus as the last term
  (e.g. `d6+2+d4` for a d4 bonus) and tick **Last term is the damage bonus**. Tick **Impales** for a
  penetrating attack. On older Discord libraries, type X in place of a tick. On an Extreme attack the bonus reaches its maximum once and only the weapon rolls
  again for an impale. The ordinary damage post follows. Recover an unrolled hit with `/rolls roll:<id>`
  using the winning number's roll ID in the original channel. Winning a non-combat comparison gives no NPC damage.
- **The applied post** shows each hit and gives instructions and buttons for the final wound state.
  A killing blow replaces Dying, so no dying roll is due. **Apply to…** lists an active attacker last,
  marked **Attacker**, including on each page of a long roster. A self-hit uses the same armour and Tough Guy
  as any other hit. The Keeper can use this for a blast or a stray shot (ours).
- **Tough Guy and Apply** (Pulp Cthulhu p. 24; sweep C, batch 15 lane T, fix run FX15T): when the target's Tough Guy
  payment was made with `/pulp talent_luck` in the campaign at or after the attack roll and is not yet held or drawn on
  anywhere, or was paid or **Apply Tough Guy** pressed on this post before the Apply (a payment made on another post is
  held for that post and is not taken here), **Apply to…** takes
  what is left of it (up to 5 in all, the talent's data) off this attack's hits after armour, and the applied post
  says so. A hit of 2 leaves 3 of the payment for the hero's next hit. Apply leaves out a payment of a hero whose
  talents are suspended (Amnesia), or in a campaign that does not play Pulp Cthulhu (not taken off, not used up), and
  the applied post says so and why. Migration 132 records every use of a payment (migration 123's table is no longer
  written).
  When a typed HP loss shares an adjustment with an MP shortfall, resolve the typed hit first and the
  shortfall as a separate hit (Keeper Rulebook p. 176, Pulp Cthulhu p. 66). Either can cause a wound or
  require CON. When the shortfall is ignored at zero HP, the post keeps the amount asked for the
  original hit and reports the ignored shortfall separately.
  Insane constitution offers one choice and a roll per hit (Pulp p. 77, our reading).
  Tough Guy reduces only the typed hit and keeps the shortfall damage as resolved.
  If armour or Tough Guy changes the damage while an Insane Constitution question is open, answering it
  uses the current amount for those hits and reports the change.
- **Tough Guy on the hit's own post** (Pulp Cthulhu p. 24; batch 15, lane T, `apps/discord_bot/play/combat/pulp_tough_guy.py`): a
  damage post in a campaign, and the public post of a hit typed with `/keeper adjust hp:-N` or `/adjust hp:-N` (a
  quiet one carries none), carry Tough Guy's buttons for a hero holding it with talents in force: **Tough Guy (10
  Luck)** with no payment open; **Apply Tough Guy (N left)** and **End of Tough Guy round** with one open. Pressed
  after the hit was applied, the bot reverts that post's own hit-point lines for that hero (the History's revert: the
  wound marks follow) and applies the hit again with the points off, in one transaction, then posts the new result
  with its wound buttons, and the post shows what Tough Guy took off. It is refused in words when a later hit-point
  change of that hero stands or the hit was reverted. **End of Tough Guy round** gives up what is left: the hit
  stands. Neither pressed: the hit stands and the leftover waits for a later hit's buttons. The buttons are for the
  hero's own player; a Keeper may press them for an absent player once the hit is applied to one hero. When a damage
  post cannot tell whose hit it is (before the Apply with several heroes holding Tough Guy) it carries one **Tough
  Guy** button that answers each player privately with their own hero's buttons. The receipt's **Enter the damage**
  takes off at most what is left of its payment, and says so when nothing is; it uses only what the hit really lost.
  Fix run FX15T: a hit draws on one payment only, so once it has, its post offers only what that payment has left and
  never a new payment; each button carries the payment it was drawn for and is refused in words, nothing written, when
  that changed; at Confirm the Luck, the hold or the hit written again, and the use are one transaction, read again
  there (a hit applied meanwhile is taken again; a later hit-point change refuses, no Luck taken). The post keeps every
  hit-point line its Apply wrote for the hero, a hit at 0's line too, and does not count them as a later change.
  Buttons are worked out per hero from each hit's own target. A line Tough Guy wrote that a Keeper reverts in the
  History returns its points to the open payment, including a hit entered through **Enter the damage**
  that was partly or fully absorbed. The revert's post says how many points remain.
- **The weapons list** (sweep D; Keeper Rulebook pp. 401-405, Pulp Cthulhu pp. 256-261): the weapon form's page has
  **Pick from list**, the shared picker (`apps/discord_bot/sheet/weapon_list_views.py`, `cocbot/ui/weapon_card.py`):
  every weapon the sheet's game offers in pages with **Previous** and **Next**, by kind (melee and thrown, handguns,
  rifles, shotguns, submachine guns, machine guns, explosives and other) or searched by name (English or Chinese, any
  part, every word; punctuation such as `-`, `,` and `.` separates words, as the old list's search did; a search
  within a kind says so), a card of what will be filled in, and **Add to sheet**, which reads the card and the sheet
  again first: either changed since the card, it adds nothing and shows the card as it is now; pressed twice on one
  card it adds once. Add to sheet is greyed, with the reason, on a full weapons list or an archived investigator. A
  search that finds only modern weapons in a game without them says the campaign is not a modern game. **Type it**
  opens the weapons page's Add weapon form; **Back to the weapons page** goes back. `data/combat_weapon_list.json` holds weapons from both tables and slug loads for every
  listed shotgun. The pipe bomb and blasting cap are omitted. The Chinese names are ours.
  In a modern campaign the list, search, `/check weapon:`, Add and `/pulp reference` (Firearms) include the
  modern-only rows (Keeper Rulebook pp. 401–405, Investigator Handbook pp. 250–255). Both rulesets use the
  modern prices for those rows. The 1930s Pulp chainsaw and pump and semi-auto 12-gauge shotguns have separate
  period entries. Both chainsaws are under melee. In either ruleset their names and aliases select the period entries with the switch off.
  The switch controls list picks and list additions. Sheet weapons stay available by name and in the question,
  even outside a campaign. Both eras offer the 75mm Field Gun (Artillery) and Anti-Personnel Mine
  (Demolitions). Both skills ask for a weapon. The field gun costs $1,500 in either period and the mine
  has no listed price (Keeper p. 405, Handbook p. 254, Pulp p. 261). We read the two unitless base ranges on Keeper Rulebook
  p. 405 as yards, 10 for the flare gun and 20 for the M79. The sheet counts down the Minigun's 4,000 rounds.
  **Full** uses that list capacity when the size field
  is blank (the field holds up to 999). Mace spray (Keeper Rulebook pp. 401, 406, Fighting (Brawl)) appears in
  both eras, unpriced in the 1920s and $10 in a modern game. It starts with 25 uses. Each attack spends one,
  and at zero the bot offers **Reload**. The table handles stun and eye protection. The list also counts the
  single use of a Molotov cocktail, dynamite, a grenade, C-4, either mine or a LAW.
  Cards and attack posts give the table's reminders for the Minigun mount, Mace avoidance, Taser limit,
  garrote escape and damage, chainsaw, Claymore arc, quiet air rifle, fire modes and timing, stun, fire
  and blast distances (Keeper pp. 64, 405–406, Handbook pp. 254–255, Pulp pp. 261–262).
  The Keeper handles the additional effects. Sheet weapons are matched by name and skill. A one-use thrown weapon starts
  with its maximum attacks per round, so a Shuriken starts and reloads at two (Pulp p. 257, our choice of
  starting supply). Adding after an attack deducts the uses just spent. Set the actual supply on the sheet.
  Migration 153 changes only Shuriken at 1 of 1 to 2 of 2. Where both books list a
  weapon the values are Pulp Cthulhu's, and a standard 7e investigator gets the Keeper Rulebook's where they differ;
  fx13c: the chooser's lines show the viewer's book's values too, and the card names the page whose values it shows
  and the other book's page (the double-barrelled 12-gauge is 1 under Pulp, Pulp Cthulhu p. 259, and 1 or 2 under
  standard 7e, Keeper Rulebook p. 403; a thrown spear's and the 10-gauge's damage differ too). A search also finds a
  few other names a table uses (ours: "tommy gun", "Luger", "broomhandle", "BAR"...). The weapon is written with every field, its impale yes/no as the weapon's own setting, and, when
  its formula writes no damage bonus (a crossbow, a chainsaw, a cavalry lance, a torch, a thrown explosive), its share
  as the weapon's own setting too (migration 128: `investigator_weapons.db_share`), which comes after a formula that
  writes DB and before the name list and the family. Every field stays editable (Edit); the hand-typed form stays. A
  magazine with several sizes is entered at the first (ours). The card lists all sizes, including the
  different Lewis Mk I defaults (47 in standard, 27 in Pulp, both also take 97). For Pulp the heavy sword impales and the hatchet/sickle and wood axe
  do not (pp. 256–257). Standard 7e reverses those marks (Keeper Rulebook pp. 401–402). Both tables give the bow
  Firearms with no impale, the lance Fighting (Spear), and a thrown spear Throw. The weapon tables take precedence
  over the skill headings on Pulp p. 36 here. The Keeper Rulebook (p. 405) and Investigator Handbook (p. 254)
  mark the whole explosives, heavy weapons and miscellaneous category as impaling. Pulp pp. 260–261 mark
  only the pipe bomb. Thus a list Molotov, flare gun, dynamite, hand grenade or flamethrower impales in standard
  7e only. Modern weapons taken solely from the standard tables keep those marks in both rulesets.
  For hand-entered Artillery or Demolitions weapons, set impaling on the form. The skill alone does not grant
  an impale, so the fallback can miss the standard table's category mark.
  A grenade's or dynamite's blast radius is in its name. "+burn" and "+stun" in a formula are
  not dice: the bot rolls the rest and the post says the Keeper applies them. The weapon form's last box reads parts
  set apart by " / " as written, so a fraction ("1/2 / 1 / 96") keeps its slash.
  Batch 14, D-1: the card shows the weapon's price in the viewer's book: the Keeper Rulebook's 1920s price (its
  "20s/Modern" column, the first figure) for a standard 7e investigator, Pulp Cthulhu's 1930s price for a Pulp hero
  (`price_k`, `price_p`: numbers only); where that book lists no price, or does not list the weapon, the card says
  so. Our readings: a Keeper Rulebook cell with one figure only (Col. Moran's air rifle, the Garand) is shown as that
  book's price, named by the era its row gives (fix run FX14L, FL-8: the Garand's $400 is the table's WWII-and-later
  price, K p. 403, not a 1920s one; Col. Moran's row is a 1920s weapon, so its $200 is a 1920s price); "Rare", "N/A" and a dash are no price; the Thompson's "$200+" keeps its plus. The price is not written
  to the sheet and nothing is taken from its cash.
- **Several shots in a round** (sweep D, fx13c; Keeper Rulebook pp. 113-114, the attacks column p. 405, Pulp Cthulhu
  p. 261): `/check shots:N` with a Firearms or Throw skill rolls N shots with the weapon picked before them (batch 15:
  from the sheet or the list; its attacks must allow N). The rule, once: one shot alone takes no penalty die for the number of shots. "1 (N)":
  up to N single shots in the round, and when more than one is fired every shot takes one penalty die (p. 113 for
  handguns; p. 114 the same for semi-automatic single shots; the tables' legend). A plain number gives a maximum
  without adding a penalty. Two Shuriken throws each use the usual dice (Keeper Rulebook pp. 401, 405, Pulp
  Cthulhu pp. 257, 261). Multiple handgun shots and single shots from an automatic weapon still take their own
  penalty under pp. 113–114. "1 or 2": a double barrel.
  A shotgun's two shots (batch 15, lane A, item 25; both books' legends, Keeper Rulebook p. 405 and Pulp Cthulhu
  p. 261: a shotgun's second shot at the same target takes no penalty die, at another target one): `shots:2` with a
  shotgun first asks the roller, privately, one target or two (nothing is rolled before the answer). One target:
  neither shot takes a penalty die, and Apply gives both hits to one participant. Two targets: the second shot takes
  one penalty die, the first none, and the hits are applied one at a time. A shotgun is a Rifle/Shotgun weapon whose
  damage changes with range (`4D6/2D6/1D6`, the sawed-off's two bands) or a double barrel (ours: the elephant gun's
  two barrels are read the same way: the books give the exception to shotguns and list the elephant gun among the
  rifles without saying whether its second barrel takes a penalty die, so the bot keeps that reading). Batch 16, C2-6:
  a Rifle/Shotgun weapon whose name says it is a shotgun or fires slugs (`data/combat_weapons.json`'s "shotgun" and
  "slug" names: "gauge", 霰弹 included) is a shotgun too, whatever its damage, so a shotgun loaded with slugs is asked
  the same question. So the semi-automatic 12-gauge ("1 (2)" in the Keeper Rulebook, "2" in Pulp
  Cthulhu) no longer takes a penalty die on both shots at one target. Pulp Cthulhu's table gives its double-barrelled
  12-gauge "1" where the Keeper Rulebook gives "1 or 2"; the list keeps each book's value. fx13y: "1 or 2" is read as
  two barrels only on a weapon of the Rifle/Shotgun skill (the books' double-barrelled guns, the shotguns and the
  elephant gun, are all of it; the bot tells by the weapon's skill); on a weapon of any other skill it is read as
  "1 (2)", each shot with its penalty die (ours). A hero holding Rapid
  Fire takes no penalty die on Handgun shots (Pulp Cthulhu p. 25) when the talent acts on the roll: a Pulp campaign,
  talents not suspended by Amnesia, and not `talents:False`; otherwise the post says in a line that Rapid Fire was
  left out and why (cocbot.combat.talent_off, the question every talent use asks). More than the weapon allows, more than a
  numeric ammo count holds (the words name what is left and how many shots can be fired, with **Reload**: batch 16,
  lane C1; at 0, **Reload** is offered: batch 15, lane A), **No weapon**,
  or `shots` with `bullets` or `opposed` is refused in words and nothing is rolled.
  Each shot is a recorded roll at the dice and difficulty asked (range first, as a single shot); a malfunction (the
  weapon's number, any weapon that has one: batch 16) fires nothing and stops the rest; each hit's damage is rolled at once, as a
  single shot's (its own level: Extreme impales or maxes, very long range only on 01; a thrown weapon's share of the
  damage bonus), in one post shaped as automatic fire's, with Armour and Apply, one hit at a time; fx13c: with more
  than one hit, Apply asks which hits go to the participant picked, and the hits left stay on the post for another
  Apply (several shots can go to several targets), the post listing who took which shot. fx13y: both shots at one
  target (a double barrel's before batch 15; a shotgun's answered "One target" since) go to one participant: their
  Apply asks for one participant and gives both hits to it; and every hit
  is checked again at the press, so a chooser opened before another Keeper applied that hit is refused in words
  ("Already applied: hit 1 (to Erin)") and nothing is written for it. Every shot fired comes off a
  numeric ammo count, hit or miss (not the jammed one), in the shots' own transaction; a gun from the list keeps no
  count. A jammed shot is a malfunction in `/rolls` too and earns no
  improvement check. The tick: the first shot that earns one. Luck (batch 15, lane L): the post's **Spend Luck on a
  roll…** lets the roller pick a shot and spend Luck on it, under the limits of section 2 ("What Luck cannot be spent on") (every shot of the newest set
  counts as the latest roll; refused once any hit of the post was applied). A shot Luck turns into a hit, or raises to
  an Extreme success (an impale, or maximum damage; at very long range the plain hit, as at the roll), has its damage
  rolled then, for that shot only; the other shots' damage stays as rolled, and the post is redrawn. A malfunction
  still ends the set where it did and the rounds taken stay taken. The first shot of a running Insane accuracy set can use Insane skill augmentation.
  Otherwise only Insane accuracy may be declared (batch 16, lane T: its die on each shot until one misses; a run standing carries it on undeclared; docs/PULP.md
  "Insane talents in a fight"). A shot has no
  **Roll damage** of its own anywhere (fix run FX15L). A Keeper's hit menu opened before the Luck names each hit by
  its shot and damage: at the press it refuses in words, applies nothing and is drawn again from the post as it now
  stands. If Discord refuses the edit of the post, it is posted again below with its buttons; when that fails too, the
  next **Spend Luck on a roll…** press shows what was settled and draws the post again (the same holds for automatic
  fire); fix run FX15Y: that press, even with Luck still to buy on another shot, answers with the set as it now
  stands (its Apply on the post drawn again) and opens no purchase. Fix run FX15Y: an Apply, armour or Tough Guy
  press from a menu or confirmation opened before Luck drew the post again draws the post with live buttons built
  from the set as it now stands, never the ones the Luck spend replaced.
- **Heavy Hitter and Insane brutality** (sweep D, fx13c; Pulp Cthulhu pp. 25, 78): a Heavy Hitter payment
  (`/pulp talent_luck`) belongs to one attack: the roller's newest combat roll with that hero in the Luck window,
  named in the confirmation and on the receipt. The melee hit must qualify for **Roll damage** with the
  selected weapon or unarmed attack. The same augmented verdict and opposed winner apply to both.
  The talent must apply, payment must still be due and damage must still be unrolled. Otherwise the payment is refused
  in words and no Luck is taken: before any attack roll, after a miss, after a firearm or other non-melee roll, a
  second payment for one hit, or after the damage. Paying before the roll is refused (ours: the book ties the die to
  dealing the damage, so the bot ties it to a hit). **Roll damage** on that hit adds one die of the sides of the
  weapon's first die (1D3 unarmed, 1D4 a knife), maxed with the rest on an Extreme hit; an impale's further roll is the
  weapon's own damage without it (ours). Every melee damage post of a hero holding Heavy Hitter says whether it was
  used. Closing sweep C: the attack's own post (or the opposed comparison's damage line) says, before **Roll damage**,
  that a hero holding Heavy Hitter pays it first with `/pulp talent_luck`, while it is unpaid and acts on the roll; a
  payment given back (fx13y) no longer hides a later payment for the same roll, which counts once and refuses a third.
  A hero holding Insane brutality has the whole hit rolled twice and the higher kept; the post shows both. Each
  talent acts only where the roll's rules are Pulp, and Heavy Hitter only while the hero's talents are not suspended
  (Insane brutality is an insane talent and stays: ours); a talent left out is said in a line, with why.
- **Luck on a tied Extreme** (sweep D; Pulp Cthulhu p. 62): in an opposed attack where both sides hold an Extreme
  success, the side the tie goes against (the attacker against a dodge, the defender against fighting back), when it
  is a Pulp hero with the Luck, is offered just below the comparison to spend Luck down to 01 (the roll less 1): still
  an Extreme success, but it beats the other. The spend is that roller's only, once, within the roll's 30 minutes,
  refused once either side has damage rolled or that hero has rolled again, and within the campaign's Luck rules
  (spending allowed, the cap per roll). A side that spent no Luck of its own keeps the offer when the other side's
  ordinary spend made the tie (fix run FX15L: each side's spend is its own).
  The comparison is posted again with the new winner and its damage buttons; the old winner's buttons then say that
  side no longer wins because the other side spent Luck and won the tie, and a tick the old winner had set from that
  roll is taken back, the post saying so (as
  a Keeper's attacker swap takes it). A natural 01 is a critical and beats an Extreme success anyway.
- **The Pulp 10 Luck on a fumble or a jam, in context** (batch 15, lane L; Pulp Cthulhu p. 61): a Pulp hero's
  Fighting or Firearms roll that is a fumble or its weapon's malfunction carries **Ignore the fumble** (or **the jam**)
  wherever it is posted: a single attack's own post (a malfunction too, since this batch), a side of an opposed roll on
  the comparison, a shot or a volley on its set's post. It is the `/pulp shrug_fumble` spend keyed to that roll, once;
  it removes the consequence only, and the roll still fails. On a set the post then says so, and for a jam: the shots
  or bullets the jam stopped were not fired and took no rounds; the bot fires nothing by itself, and the player fires
  them with a new `/check` while the round allows (ours). On a comparison or a set's post the offer keeps the limits of
  section 2 (the latest roll or newest set, the 30 minutes, no hit of the set applied, no damage rolled from the
  comparison), at the press and again at the confirmation; once one fails the button refuses in words (fix run FX15L).
- **A Throw's range, split by what is thrown** (batch 16, lane D; fix FX16T, ZT-7, the owner's decision; Keeper
  Rulebook pp. 77, 108, 112, Investigator Handbook p. 119). A Throw made **with a weapon** (the weapon question
  answered with one from the sheet or the list) is an attack, and p. 108 sets a thrown attack's difficulty as for a
  firearm: from its base range of STR/5 yards (every thrown row of both weapons tables, Keeper Rulebook pp. 401-405,
  Pulp Cthulhu pp. 256-261, gives that figure; a sheet weapon's own typed range is not read), `normal` Regular,
  `long` (up to twice) Hard, `very_long` (up to four times) Extreme. `point_blank` stays refused in words: p. 108
  extends only the difficulty, and the point-blank bonus die is a firearm's own modifier (p. 113); the refusal says
  to type a bonus die the Keeper grants (ours). A Throw with **no weapon** (answered "no weapon", or not asked) keeps
  the skill's own entry (p. 77): `normal` the base distance (STR/5 yards), `long` the extended one (up to STR/2
  yards) with one penalty die and the difficulty unchanged; `very_long` and `point_blank` are refused in words. Either
  way the range line says which rule it used and why, with the distances for the thrower's STR (rounded down: ours);
  under the entry it adds that an object over STR/10 pounds goes the same numbers in feet (the bot knows no object's
  weight). Several throws (`shots:`) always have a weapon. An opposed roll takes no range: its refusal tells the
  thrower to type the extended distance's penalty die with no weapon, and that with a weapon the distance sets a
  difficulty an opposed roll does not take. With a weapon a Throw at long range needs Hard, so its fumble range is
  the one for a roll needing under 50 (96-100), and on a weapon with a malfunction number a fumble stays the fumble
  (batch 16, C2-4).
- **Assault rifles and machine guns** (Keeper Rulebook pp. 64–65, 406; Investigator Handbook p. 107;
  `cocbot/combat_skill.py`). Assault rifles and machine pistols fired with `bullets:` (burst or full auto) use
  Submachine Gun for the roll and full-auto volley size. Single shots and `shots:` use Rifle/Shotgun for a rifle
  and Handgun for a machine pistol.
  The mirror case: a weapon of the Machine Gun skill fired as a single shot or `shots:` is rolled with Rifle/Shotgun;
  its bursts stay Machine Gun. The weapon question is answered with the weapon's own skill; the roll, its Luck, its
  tick and the volley size follow the skill used, and the post says which and why. The skill change applies in every era. The modern switch adds the modern rifles to the list.
- **Dual wielding** (batch 16, lane D; Pulp Cthulhu p. 71, an optional rule; `cocbot/combat_dual.py`): `/check
  dual:True` is one hand's attack of a pair: both hands hold guns, or both hold melee weapons (fists count: Unarmed). Each hand is
  its own `/check`, with its own skill and weapon, so the roll, its ammunition and its damage follow their usual rules
  (ours: one weapon question per attack). The option adds one penalty die; with `shots:` every shot takes that one die
  and no other for the number of shots (the page applies the several-shots rule to every bullet: one die each), a
  shotgun's one-target answer and Rapid Fire included (ours: the option's die is not the handgun's several-shots die
  that Rapid Fire removes). The fumble band follows the number the roll has to reach: 96-100 at 50 or more, 90-100
  below 50 (ours: the campaign's own fumble setting does not narrow it); a malfunction stays at the gun's own number.
  The weapon picked is stored marked dual, so a talent applied after the roll keeps the band. The post says which die
  and which band came from the option. Refused in words, nothing rolled: outside a Pulp game (the Keeper Rulebook,
  pp. 112-114 and 127, has no rule for a weapon in each hand), on any roll but a Fighting or Firearms attack (Dodge,
  Throw, a bow, a plain skill), with no weapon, with `bullets:` (the page speaks of single and several shots; ours),
  with `also:`. The Keeper decides which guns may be paired (the
  page leaves shotguns to the Keeper); the bot allows any.
- **Shotgun slugs in the list** (batch 16, lane D; Keeper Rulebook p. 406, Pulp Cthulhu p. 262): for each shotgun,
  the same gun loaded with slugs: 1D10 plus 7, 6, 5 or 4 (for the 10-, 12-, 16- and 20-gauge in that order), base range 50
  yards, impales yes, no price (no table gives one). Their names hold "slug", so they are asked the one-target question
  on two shots, and as one damage figure they follow the ordinary range rule. The sawed-off's slug load takes the same
  50 yards (ours: the line gives one range for every gauge). Each slug entry follows its parent shotgun's
  ruleset and era in the list, search and typed picks. The modern pump, semi-auto, Benelli M3 and SPAS keep
  their own attack rates and capacities with slugs. Search still accepts the sawed-off's longer name.
  A slug gun already on a sheet stays usable.
- **Firearms circumstances** (batch 16, lane D; Keeper Rulebook pp. 112-114, 119, 126-128; Pulp Cthulhu p. 65):
  `/pulp reference topic:Firearms circumstances`, for both rulesets, lists the dice or difficulty each circumstance
  gives (aiming, point-blank, cover and concealment, prone, a moving or small target, loading and firing in one round,
  several handgun shots, firing into a melee and who a fumble hits, diving for cover, bracing) with its page, and
  marks Pulp's differences. `/check` adds only the range band (`range:`, point-blank included) and the penalty die on
  several handgun shots (`shots:`). The table enters every other circumstance itself, with `bonus_penalty` or
  `difficulty` as the Keeper rules: aiming, cover, a prone, moving or small target, firing into a melee and suppressing fire
  (and loading and firing in one round, diving for cover and bracing).

## 14. Point buy and quick fire (sweep P, `cocbot/mechanics/methods.py`)

A draft's sheet editor offers two more ways to set the eight characteristics, beside **Roll** and the typing forms.
Each opens one form with all eight in one box ("STR 60, CON 55, …", the Chinese names too, or eight numbers in the
order STR CON SIZ DEX APP INT POW EDU), then a preview of each value with **Save these**, **Change them** and **Back
to the sheet**. Back offers to save, discard or keep editing. When the values cannot be saved, the preview
explains why and disables Save. Luck is
not part of either: it is rolled or typed as before. The Age step and everything after it work on the numbers as with
any other method.

- **Point buy** (standard 7e only; Keeper Rulebook p. 48, Investigator Handbook p. 60): 460 points, each
  characteristic from 15 to 90. The preview shows the points left; more than 460, or a value outside 15-90, is
  refused; fewer may be saved, and the reply says how many were not used (ours: the book says to share the 460, and
  a player may still be choosing). INT or SIZ under 40 is a note that it needs the Keeper's agreement, not a
  refusal. The Pulp book gives no point buy, so a Pulp hero is not offered one (ours, the plainer reading).
- **Quick fire**: standard 7e assigns 40, 50, 50, 50, 60, 60, 70, 80 (Keeper Rulebook p. 48, Investigator Handbook
  p. 60); a Pulp hero puts 90 in the core characteristic and 80, 70, 60, 60, 50, 50, 40 in the other seven (Pulp
  Cthulhu p. 41), so the archetype comes first. The numbers must be the array, each used once. A Pulp draft whose
  characteristics are that array takes the book's quick-fire skills on the Skill points step (batch fifteen C;
  docs/PULP.md item 1.18): **Quick-fire values** in place of occupation points, five +20s as interest. Lane B16 P2: a standard 7e
  draft whose characteristics, as they were before the Age step (read back from that step's own record: the book
  applies age after the array), are the standard array takes the same step with that book's numbers (Keeper Rulebook
  p. 48, Investigator Handbook p. 60): 70, 60, 60, 50, 50, 50, 40, 40, 40 over eight occupation skills and Credit
  Rating, set as the skill's value, the same Credit Rating rule below 40, and four other skills at +20 as interest.
  In both rulesets a value must exceed the skill's base for this character (**ours**). A refusal names remaining
  values that would raise the skill and empty skills that can take the proposed value. Finish requires
  a placement while any remaining value fits an empty skill. When high bases rule out all remaining
  values, Review explains which can stay unused. Any unshared Credit Rating remainder can then stay
  unused too. Review flags old placements at or below base for moving and still allows Finish.
  The draft keeps its choice of step, with the same switch for a draft holding points.
- A campaign cannot yet limit which methods its drafts use (it would be a new campaign rule with its own checks on
  every creation screen).

## 15. Combined rolls (batch 16 R, `cocbot/rolls/combined.py`)

The Keeper may ask for one roll judged against two skills: ONE percentile roll, compared with each, and the Keeper says
whether both must succeed or either is enough (Keeper Rulebook pp. 55, 92, 407; Investigator Handbook p. 97). The books
say nothing more of such a roll; everything below past that is the bot's reading.

* **Asking.** `/check <subject> also:<second subject> need:` (Both must succeed, the default, or Either is enough). The
  second subject is a skill or characteristic of the same investigator, matched as `/check` matches the first (its
  own list in the box). Refused in words, nothing rolled: a plain number, Sanity or Luck on either side, the same
  subject twice, a weapon skill but Throw (Fighting, Firearms and the like are attacks; Throw without a weapon is not,
  and asks no weapon), and `also:` with `opposed:`, `bullets:`, `shots:` above 1, `range:`, `dual:` or `weapon:`.
  First Aid, Medicine and Psychoanalysis, in either position, are refused too (fix FX16 L-1, ours). The bot turns their result into hit points,
  Sanity or a death, so each is rolled on its own and the Keeper asks for the second skill as a separate roll.
  `need:` without `also:` is refused too. `hidden:` passes through as for any check.
* **The roll.** Both subjects use the requested difficulty and any dice that apply to the whole roll, including
  `bonus_penalty:`. Count a talent die only for the subject it helps, cancelling penalties separately. Roll one
  units die and enough tens dice for the larger pool. Each side uses the first tens die and one more per net
  bonus or penalty die, taking the lowest result for a bonus or the highest for a penalty. With Keen Vision,
  units 5 and tens 8 and 2 give Spot Hidden 25 and Listen 85 in either order. With one typed penalty, Spot Hidden
  uses just the first tens die and Listen uses both. A psychic power goes first so its cost is asked as usual.
  With two psychic skills, the one named by Psychic Power goes first regardless of input order. An unnamed
  talent grants neither skill a payment button.
* **Judging.** Each subject gets its own level, including criticals and fumbles, at the requested difficulty.
  The verdict is the lower level of the two when both are needed and the higher when either is
  enough. The heading, Push, the next-step buttons and
  the Keeper's private record follow the verdict. The post shows the dice once, each subject's dice, number and
  level, then the verdict.
* **Push.** Allowed as for any failed check (the book does not forbid it; the owner's rule for judged rolls): the
  pushed roll is again one roll against both. A fumble of the verdict is not pushed. Refused also where the second
  subject is never pushed on its own (Dodge, a combat skill) and for Telekinesis with Throw (Pulp Cthulhu p. 85).
* **Luck.** For each level, compare each subject's number with its own threshold. Both costs the larger shortfall
  and Either costs the smaller one. The deciding subject can change between levels. Pay once and subtract that
  amount from both readings, stopping at 01. A natural critical or fumble stands. A bought 01 is at most Extreme.
  A fumbled verdict still rules out Luck.
* **Ticks.** Each skill that itself succeeded on the roll earns its check by `improvement_check_earned` (so no tick
  once Luck was spent, in either ruleset: Keeper Rulebook p. 99, Pulp Cthulhu p. 62; the bonus-die rule, the campaign's
  tick rule); one **Tick** button ticks every skill the roll earned, and Luck or a replacement takes back each one it no
  longer earns. A characteristic earns none, as always. At the press both subjects are treated alike: an untrained
  specialization whose definition was tidied away since the roll is named again from the roll for either subject; a
  skill that earned its check but cannot be held now is named in the reply with the reason.
* **What belongs to one skill.** No skill whose result the bot acts on (First Aid, Medicine, Psychoanalysis) can be
  part of a combined roll (above), so no Heal, Treat, fatal choice or Psychoanalysis harm follows one. The code that
  would give such an offer to one skill by its own comparison (`as_skill`) is kept but has nothing to act on. No weapon
  is asked on a combined roll, so no **Roll damage** follows one.
* **Psychic powers.** A combined roll that includes a psychic power succeeds only when both do (Pulp Cthulhu p. 85, for
  Telekinesis with Throw; the bot's reading extends it to every power): `need:either` with one is refused in words,
  in either order.
* **Records.** `/rolls` and the campaign History's Luck line give both readings and the verdict. Migration 137's
  `roll_combined` holds the second subject, value and mode for the original and its push. Each attempt's
  `rolls.dice_json` holds the shared dice, both natural readings, the second net count and the talent assignments.
  Older attempts without those fields keep their original shared reading. Migration 014 requires the stored
  effective number to equal the natural number less all Luck spent. These two columns therefore count down from
  the higher reading. The level columns follow the first subject, whose own numbers are restored when read.
* **Talents.** `talents:false` turns off automatic dice for both. A `declare:` bonus die that identifies one subject,
  including an insane talent's die, applies to that subject alone. Its failure consequence follows that subject.
  Declarations that could apply to both, other effects such as Insane skill augmentation, combat runs and talent
  changes after the roll are refused.
