# Closing review — 4dd6adc against 4c78718

**Verdict: fix before deployment.** I found no blocker, but I reproduced major defects in both lanes. The ordinary creation paths work, and the automatic talent dice genuinely affect the stored rolls. The remaining problems include incorrect specialization resolution, an unsafe refund confirmation, misleading SAN receipts and incomplete talent instructions during play.

I used only the frozen exports, the permitted review papers, the supplied Python environment and the owner's book extract. All databases and review scripts were in memory.

## 1. Findings

### Major

#### F-M1. Equivalent specialization names can still resolve to different skills

**Class:** Inconsistent identity checks between naming, alias collision detection and roll resolution. GPT M2 and Opus m4 remain open.

**Invariant:** Every accepted spelling with the same normal form must identify one skill. A specialization must never acquire an existing skill's alias.

**Locations:** `cocbot/specializations.py:79-90,108-131,144-166,246-253`, `cocbot/db/repo_skill_defs.py:46-76,94-119`.

**Reproduction**

1. Create a Doctor with EDU 75.
2. Open Other skill → Language → Type another.
3. Enter `Ówn` with 5 interest points.
4. Repeat with `Fóreign`.
5. Run the following checks.

| Input | Stored subject | Target |
|---|---|---:|
| `Language(Own)` | `language_own` | 75 |
| `Language (Own)` | `language_foreign__own` | 6 |
| `Language(Foreign)` | `language_foreign` | 1 |
| `Language (Foreign)` | `language_foreign__foreign` | 6 |

I reproduced these results in all three languages. The exact unaccented names are correctly refused during naming. Accented equivalents pass because collision detection uses SQL `lower()` on the literal name, while specialization lookup uses the broader normalization rule. Existing aliases win before normalized lookup.

There is a second failure of the same invariant. Naming `ıstanbul` with a leading Turkish dotless i saves `Istanbul`. Repeating the original spelling in `/check` returns **Unknown skill or characteristic**. The unconditional first-letter capitalization changes the identity used to generate the key.

The original mixed Chinese/digit collisions are repaired. This remaining class can still make a valid command roll against the wrong target.

#### F-M2. Confirm remove refunds the current amount without rechecking the displayed amount

**Class:** Stale confirmation. F5 is partly closed.

**Invariant:** A confirmed refund must equal the refund the player reviewed.

**Locations:** `apps/discord_bot/creation_views.py:1399-1430,1491-1497,1508-1528`, `cocbot/occupations/service.py:516-571`.

**Reproduction**

1. Give Survival (Raft) 10 interest points.
2. Open the interest screen in two panels, selecting Raft in each.
3. In A, press Remove and leave its confirmation open.
4. In B, edit Raft to 33 points in Set mode.
5. Return to A and press Confirm remove.

A displayed **Remove all 10 interest points**. The resulting receipt said:

```text
Saved.
Survival (Raft): Personal interest 33 → 0 (-33)
```

The database went from `(0, 33)` to no point row. The definition was also deleted because its last use disappeared.

This is a real, player-reachable loss of an allocation. The points return to the budget, so it is recoverable. The original occupation-choice version of this reproduction now correctly refuses the stale save.

#### T-M1. Mythos Knowledge can silently lower SAN or announce the wrong sheet's SAN

**Class:** The receipt compares nullable personal storage values instead of the effective SAN shown in the relevant play context.

**Invariant:** An automatic talent award must accurately report every resulting resource change.

**Locations:** `cocbot/pulp/service.py:216-228,355-385`, `cocbot/characters/models.py:96-107`, `cocbot/ui/pulp_text.py:510-540`, `apps/discord_bot/pulp_cog.py:294-309`.

**Reproduction A — implicit starting SAN**

1. Finish a Pulp hero with POW 95, Mythos 0 and no explicitly edited current SAN.
2. Verify the sheet shows SAN 95.
3. Run `/pulp talent_add mythos_knowledge`.

The receipt shows only the automatic Mythos increase from 0 to 10. Effective SAN drops from 95 to 89, with no SAN line. Both underlying `san_current` values are `None`.

**Reproduction B — campaign and personal values differ**

| Personal SAN | Campaign SAN before | Award receipt | Next campaign `/check SAN` |
|---:|---:|---|---:|
| 45 | 95 | Current SAN 45, no change | 89 |
| 95 | 45 | Current SAN 95 → 89 | 45 |

The first case is particularly misleading. The public award receipt reports **no change** while the campaign's effective target decreases by six.

The campaign's raw database value remains 95 in that case. The model correctly caps the displayed value at 89. The Keeper's detail screen and actual campaign roll agree with each other. The receipt is the defective part.

The existing test covers explicitly stored personal SAN. It misses both reproductions above.

#### T-M2. Wound reminders make paid benefits look free

**Class:** A manual effect is presented without its prerequisite payment.

**Invariant:** A player must be able to distinguish an available benefit from one already purchased, and know what to do next.

**Locations:** `data/pulp/talents.json:195-220,226-251`, `cocbot/ui/pulp_text.py:162-176,192-199,412-422`. Printed p. 24.

**Reproduction**

1. Give a finished hero Tough Guy and Stout Constitution, with 50 Luck.
2. Run `/pulp wound damage:10`.
3. Read both manual reminders and inspect the sheet.

The reminders instruct the player to subtract up to five damage or halve the applicable damage. Neither mentions the 10 Luck prerequisite or directs the player to `/pulp talent_luck`.

Luck remains 50. The wound command is correctly read-only, but the displayed instructions are sufficient to encourage applying either benefit for free.

Explicitly running the payment command works. The confirmation and receipt correctly distinguish the automatic charge from the manual damage adjustment.

#### T-M3. Insane talent reminders can disappear precisely when the player follows their instructions

**Class:** The configured check subjects do not cover the stated use of the talent.

**Invariant:** A relevant benefit and its failure consequence must be available at the roll where the player uses them.

**Locations:** `data/pulp/tables.json:303-318,372-385`, `cocbot/pulp/rules.py:357-375`, `cocbot/characters/check_target.py:91-97`. Printed p. 77.

**Insane recall**

Give the hero Insane recall. Use `/check history` or another appropriate skill to recall information. Neither a success nor a failure shows the talent, its benefit or its failure consequence.

The parts data mentions skill rolls, but registers only `check:EDU`. I exercised all 91 catalogue skills, two named specializations and the characteristic and numeric controls. The reminder appeared only on EDU and Know.

**Insane language**

Give the hero Insane language and a foreign language at its base value.

- Roll the language skill and obtain 55. The bot emphasizes a failure and its consequence, alongside an instruction to use `/check 75`.
- Follow that instruction and obtain 87. The resulting failed check has no talent text or consequence.
- A 55 would have succeeded against the talent's stated target.

The bot cannot infer what an arbitrary numeric roll represents. Nevertheless, its own instruction directs the player to a path that loses the necessary context. This needs an accurate manual handoff even before stage 2.

### Minor

#### F-m1. The interest screen offers a retry that cannot succeed

**Class:** A view retains a specialization key after its definition has been discarded.

**Invariant:** An offered edit must still have enough information to save the named skill.

**Locations:** `apps/discord_bot/creation_views.py:880-905,1360-1392,1458-1465,1488-1489,1527-1528`.

Enter Survival (Raft) with `abc`, `0` or `999` points. The refusal or no-op correctly leaves no shared definition. Press the offered **Edit Survival Raft again**, then enter 12.

The response is **Unknown skill 'survival__raft'**.

The same broken retry appears after removing the last interest allocation from a specialization. I reproduced it under both rulesets. Returning through Add skill and typing the name again works.

This is a regression exposed by F2's otherwise successful cleanup.

#### F-m2. A multi-family group can be saved halfway through naming

**Class:** Premature commit during a queued naming flow.

**Invariant:** A group entered through one multi-selection should remain unsaved until its naming sequence is complete or expressly abandoned.

**Locations:** `apps/discord_bot/creation_views.py:794-821,836-856`.

Choose Doctor's unrestricted two-skill group. Tick Language and Lore together, name the first Arabic, then press the enabled **Save choices** on the Lore naming screen.

The database contains only:

```text
(6, 0) → language_foreign__arabic
```

Lore has no saved pick. The ordinary path through both naming screens saves both skills, and Back after Arabic saves neither. The premature Save button is the remaining hole. Existing support for partially filled groups makes this recoverable.

#### F-m3. Some specialization names still lose their display identity

**Class:** Display names are resolved after cleanup, or localized according to the query instead of the viewer.

**Invariant:** The player's stored spelling and the viewer's family language should survive every screen and receipt.

**Locations:** `apps/discord_bot/pulp_creation_views.py:246-259`, `apps/discord_bot/characters_cog.py:193-204,317-327`, `apps/discord_bot/views.py:61-70`, `cocbot/characters/check_target.py:101-105`.

- Give an Adventurer 30 archetype points on Pilot (Aircraft) and 20 on a Chinese-named Language. Change to Beefcake. The receipt displays `pilot__aircraft 30` and `language_foreign___5428d5a4391b000f 20`. The cleanup removed their display names before the receipt queried them.
- Remove the last interest allocation through `/character allocate` using the autocomplete key. The receipt says `Survival  Raft` instead of `Survival (Raft)`.
- In Chinese mode, the sheet still displays English family names. Typing an English family in `/check` also produces an English title. In English mode, `/character skill` with a Chinese label can produce a Chinese family in the receipt.

The original `UFO` → `Ufo` example is fixed on the two reviewed surfaces. F10's wider invariant remains unmet.

#### F-m4. Some invisible and control-character labels still pass

**Class:** Incomplete raw-input validation.

**Invariant:** Naming must refuse invisible labels and control characters before transforming them.

**Location:** `cocbot/specializations.py:108-131`.

The original five control-character probes were refused in all six creation journeys. However, I successfully named and allocated points to the following:

```python
"\u3164"       # Hangul filler
"\u115f"       # Hangul choseong filler
"tab\tname"    # an explicit Cc exception in clean_label
```

Both filler characters became independently selectable options with visually empty-looking labels. The tab was converted to a space. Discord's actual glyph rendering was not tested.

#### T-m1. Several in-play surfaces still show untagged effects

**Class:** Legacy summary, reference and history renderers bypass the parts renderer.

**Invariant:** An effect shown in play should identify who applies it.

| Surface | Reproduction | Location |
|---|---|---|
| Insane talent table | Roll any entry with `/pulp table` | `cocbot/ui/pulp_text.py:448-456` |
| Random talent table | Roll Quick Healer and Tough Guy | `cocbot/ui/pulp_text.py:458-468` |
| Pulp reference | Open healing, psychic or sanity | `cocbot/i18n.py:1052-1068` |
| Keeper campaign history and recent changes | Spend Resilient or Tough Guy Luck, then open investigator detail | `cocbot/ui/pulp_text.py:583-613` |
| Campaign sanity confirmation | Disable halving and use Resilient | `cocbot/ui/pulp_text.py:284-292`, `cocbot/i18n.py:894-901` |

All 60 insane table results and 60 random talent messages I generated across the three language modes lacked tags.

The Keeper history finding concerns existing campaign action records. It does not depend on the deferred stage-2 roll-history attribution feature.

#### T-m2. Sharp Witted remains unfinished

**Class:** An alias is discarded before the modifier decision.

**Invariant:** Under T6, INT receives the automatic die and Idea receives no talent reminder.

**Locations:** `cocbot/characters/check_target.py:50,106-118`, `data/pulp/talents.json:548-565`. Printed p. 25.

With INT 80 and Sharp Witted, `/check INT` and `/check Idea` both stored zero bonus dice and showed the identical manual reminder. This confirms the builder's disclosed stop condition.

#### T-m3. Campaign instructions direct players to resources they cannot edit

**Class:** Manual instructions ignore resource ownership.

**Invariant:** Instructions must identify the actor capable of applying the change.

**Locations:** `data/pulp/talents.json:523-532`, `data/pulp/tables.json:631-638`, `apps/discord_bot/views.py:319-322`.

In a campaign, `/check clairvoyance` tells the player to deduct magic points personally. Insane skill augmentation similarly directs the player to deduct SAN. The campaign editor disables the resource control and labels it **Keeper-managed**.

The existing Resilient and campaign healing messages correctly identify the Keeper. These instructions should follow the same distinction.

#### T-m4. A held insane talent is reported as absent

**Class:** A Pulp-only catalogue lookup is used to determine ownership.

**Invariant:** A refusal should accurately explain why the command cannot use a held talent.

**Location:** `cocbot/pulp/service.py:644-653`.

Add `insane_strength`, verify it through `/pulp talents`, then enter `/pulp talent_luck talent:insane_strength`.

The response says **The hero does not have insane_strength.** The same defect occurred for all 19 insane talents in the campaign and personal checks. The refusal itself is appropriate because there is no fixed payment.

#### T-m5. Mixed talents and long lists are still difficult to interpret

**Class:** Tag association is ambiguous on compact summaries and across message boundaries.

**Locations:** `cocbot/ui/sheet_text.py:59-97`, `cocbot/ui/pulp_text.py:35-59,491-507`.

The sheet combines the two icons beside a single summary. For Tough Guy, the player sees both icons and a sentence describing payment and damage reduction, without a per-effect association. `/pulp talents` supplies the necessary separation.

The ten-talent Chinese list also split between an insane talent's heading and its manual effect. The follow-up began with a manual line containing no talent name. No text was lost, but reading the second message independently is difficult.

### Notes

- **Cross-connection occupation refunds.** At `cocbot/occupations/service.py:425-455`, validation occurs before the first write when the proposed specialization already exists. I used a SQLite trace callback to commit a second connection's change from 10 to 33 immediately before the first connection deleted its picks. The first connection then refunded 33. This is a deterministic service-level reproduction. I did not establish a normal single-process Discord interleaving.
- **Luck rerender.** A failed Insane vision roll upgraded from 32 to 25 correctly displayed success, alongside the retained bold statement that the roll failed. The consequence is conditional, so it does not explicitly instruct the player to suffer it after the upgrade. The emphasis is potentially confusing. See `apps/discord_bot/roll_views.py:152-169`.
- **Keeper note localization.** The Chinese Doctor detail screen correctly translates the heading and generated Lore and age warnings. The remaining occupation-catalogue approximation text stays in English. Its source is `cocbot/occupations/rules.py:301-302`. The brief expressly excludes unrelated catalogue issues.
- **Contextual reminders.** Quick Study, Alert, Quick Draw, Weird Science and several other situational parts remain available through the talent list only. For actions without a corresponding bot command this is reasonable. Fast Load's reminder could more clearly say it applies only to the previously chosen firearm. That choice is already an accepted manual limit.
- The bilingual sanity confirmation repeats the manual SAN instruction in both language blocks. This also occurs with a talent-free hero. The receipt itself is clearer.

## 2. Lane F closure

| Item | Verdict | Evidence |
|---|---|---|
| F1 | **CLOSED** | Same archetype, changed core and another eligible archetype preserve points. An ineligible archetype removes them. Display issue recorded under F10. |
| F2 | **CLOSED** for persistence | Invalid, abandoned and no-op naming leaves no definition. Last-use cleanup works, including clear archetype and ruleset switch. The retry control regressed, F-m1. |
| F3 | **CLOSED** | Sheet and slash-command family-value attempts refused on drafts and finished heroes under both rulesets. New named values work. Legacy Review warning covered. |
| F4 | **PARTLY CLOSED** | Mixed scripts, accents, ordinary aliases and bounded keys improved. Equivalent reserved aliases, dotless i and invisible fillers remain. |
| F5 | **PARTLY CLOSED** | Original two-panel occupation reproduction passes. Interest removal still refunds undisclosed amounts. |
| F6 | **PARTLY CLOSED** | Ordinary queued naming works. Save remains enabled midway. |
| F7 | **CLOSED** | Direct catalogue comparison found exactly 11 removed strings across the expected 10 occupations and no added issue strings. |
| F8 | **CLOSED** | Actual finished Doctor's stored notes appeared in Keeper detail in all three modes, within limits. Catalogue-language caveat above. |
| F9 | **CLOSED** | Both autocomplete callbacks retained Own and Foreign at 49, 50, 60, 199 and 200 other-player definitions. Own specialized skills are offered. |
| F10 | **PARTLY CLOSED** | UFO spelling repaired. Deleted-key receipts and viewer-language inconsistencies remain. |
| F11 | **CLOSED** | Both basic-sheet flows remained drafts after the first click and finished after Confirm unchecked. |
| F12 | **PARTLY CLOSED** | `docs/PULP.md` records the requested accepted limits. The manual checklist does not cover all four limits, and the identity and confirmation claims exceed observed behavior. |

### Original reproduction cross-check

| Original finding | Current result |
|---|---|
| GPT M1, Opus m1 | Generic trained-value bypass refused. Pilot rolls at 1, Survival at 10, Lore at 1. |
| GPT M2 | Original Chinese/digit collisions repaired. Equivalent reserved-name collisions remain. |
| GPT M3 | The 24-character Roman-numeral input produced a 35-character key and usable controls. |
| GPT M4 | Stale occupation choice rejected and refreshed with the current 33-point refund. |
| GPT m1 | Original invisible controls refused. Additional fillers accepted. |
| GPT m2 | Both families saved when the naming sequence is completed. |
| GPT m3 | Stale generic-specialization warnings removed. |
| GPT m4 | Keeper creation notes present. |
| GPT m5, Opus m2 | Autocomplete crowding repaired. |
| GPT m6 | Invalid interest submission leaves no row. Retry control fails. |
| GPT m7 | UFO preserved on the reviewed saved message and interest listing. Other display paths remain inconsistent. |
| Opus M1 | Adventurer retained Aircraft 30 and Language 20 when retaken and re-cored. |

## 3. Talent marking coverage

I confirmed **40 Pulp talents, 19 insane talents and 86 parts**, comprising 21 automatic, 59 manual and six creation parts. All 86 part texts appear in `docs/PULP.md`.

I compared the parts against printed pp. 24–26, 62, 77–79 and 86. The ten previously omitted details identified in audit T-06 are represented in the parts. The main remaining defects concern when those parts appear and what their instructions imply.

### What the player sees

| Talents or action | Observed behavior |
|---|---|
| Keen Vision, Endurance, Keen Hearing, Smooth Talker, Strong Willed, Linguist, Photographic Memory, Animal Companion | Automatic tag and one actual bonus die on their registered subjects. Off and capped variants give manual explanations with no additional die. |
| Night Vision, Power Lifter, Arcane Insight, Fast Load, Nimble, Beady Eye, Outmaneuver, Rapid Fire, Scary, Shadow, Handy | Manual reminders on the configured subjects, with no automatic modifier. |
| Iron Liver, Stout Constitution, Tough Guy, Heavy Hitter, Rapid Attack, Fleet Footed, Master of Disguise, Resourceful | Correct fixed payment on confirmation. Automatic payment and manual benefit are separated on the receipt. |
| Hardened and Resilient | Both appear on SAN checks. Resilient payment and loss calculation work. SAN remains for the appropriate player or Keeper to adjust. |
| Quick Healer | Personal natural healing applies the additional recovery. Campaign healing calculates it and asks the Keeper to apply HP. |
| Lucky | Additional recovery die included in personal and Keeper recovery arithmetic and tagged. |
| Mythos Knowledge | Skill increase correct. SAN reporting defects above. |
| Sharp Witted | Manual on both INT and Idea. |
| Lore, Psychic Power, Gadget | Creation effects distinguished in the full talent list. Relevant manual parts available, with campaign instruction caveat. |
| Quick Study, Alert, Quick Draw, Weird Science | Manual talent-list guidance. |
| Insane talents | No automatic dice. Configured check reminders and consequences appear, subject to the Insane recall and Insane language gaps. Insane understanding and skill augmentation are list-only. |

The registered-subject matrix passed its stored modifier, campaign scope, hidden visibility and resource-change checks. I separately searched for missing subjects because a test generated from the parts cannot establish that the declared subjects are complete.

## 4. Commands and results

Python 3.12.15, discord.py 2.7.1, `PYTHONDONTWRITEBYTECODE=1`, dotenv loading disabled. I used `python -B -c` with in-memory review drivers, the real cogs and registered callbacks, the tests' fake interactions, and shared-memory SQLite connections.

### Targeted tests

The expanded pytest argument list was:

```text
-s -q -p no:cacheprovider -k "not MigrationTests"
tests/test_lane_f.py
tests/test_specializations.py
tests/test_pulp_discord_play.py
tests/test_pulp_talent_parts.py
tests/test_creation_flow_ui.py
tests/test_pulp_discord_creation.py
tests/test_pulp_fix2_discord.py
--tb=short --disable-warnings
```

```text
155 passed, 1 deselected, 49 warnings, 2199 subtests passed in 8.97s
```

I separately ran the deselected migration test using a virtual directory containing references to the 19 frozen migrations through 103. Its SQLite database was in memory.

```text
test_on_a_database_at_103_with_rows_twice_and_fresh ... ok
Ran 1 test in 0.081s
OK
```

This exercises the original migration assertions, including preservation of legacy data, reapplication and a fresh database.

### Independent simulated play

| Run | Result |
|---|---|
| Single-talent command matrix | 14,592 rolls, zero unexpected modifier, scope, visibility or resource-state mismatches |
| Talent add, listing, wound, payment attempt, sanity, healing and recovery | 354 invocations of each |
| Fixed-cost talent confirmations | 48 |
| Sanity confirmations | 354 |
| Keeper recovery confirmations | 177 |
| Actual `/character view` and `/character edit` | 354 of each, covering every talent, language and channel scope |
| Additional subject census | 9,792 rolls across 102 subjects with 18 contextual talents held |
| Stacked talent runs | 84 checks, 12 wounds and 12 successful Luck upgrades |
| Random and insane talent tables | 120 messages, all untagged |
| Full creation journeys | Six finished investigators, 432 views, 306 embeds, 48 hostile-name refusals |
| Cross-export controls | Three language modes for both the no-family creation and talent-free hero |

The check matrix used talents enabled and disabled, zero and five starting bonus dice, public and hidden responses, controlled low and high rolls, and both personal and campaign channels. I used before-and-after sheet queries and stored roll rows to distinguish a correctly rendered claim from an applied effect.

### Discord limits

I found **no over-limit payload or duplicate component ID** in the measured valid journeys and stacked talent runs.

| Measurement | Largest observed | Limit |
|---|---:|---:|
| Message content | 1,991 | 2,000 |
| Embed title | 57 | 256 |
| Embed description | 1,481 | 4,096 |
| Embed field value | 996 | 1,024 |
| Embed fields | 6 | 25 |
| Embed total | 2,105 | 6,000 |
| Button label | 57 | 80 |
| Select/autocomplete label | 75 | 100 |
| Select/autocomplete value | 35 | 100 |
| Options | 25 | 25 |
| Rows / row width | 5 / 5 | 5 / 5 |
| Modal title | 39 | 45 |
| Input label | 45 | 45 |
| Custom ID | 32 | 100 |

These are measured maxima for the principal runs, not theoretical maxima across arbitrary character biographies.

The handgun run with Night Vision, Fast Load, Beady Eye, Rapid Fire and Insane accuracy displayed all seven applicable manual lines. The ten-talent list fit in two messages, with no lost part text. The 59-talent stress case fit in seven or eight messages depending on language.

The compact sheet deliberately omitted some talents and displayed an omission count. The ten-talent English example showed eight and `… +2`.

### Creation results

Both rulesets completed in English, Chinese and bilingual mode.

| Check | Standard Doctor | Pulp Adventurer / Archaeologist |
|---|---|---|
| Named occupation language after two-panel rename | 中文1 | 中文1 |
| Occupation / interest on that language | 17 / 3 | 17 / 3 |
| Additional named languages | Old 中文1, History, 日语1, Roman numeral label | History, 日语1, Roman numeral label |
| Suggested specialization | Lore (UFO) | Survival (Arctic) |
| Archetype allocation | — | Arctic 20 |
| Final status | ready | ready |
| New post-creation language | Ancient-Gréek 63 | Ancient-Gréek 63 |

English, case-varied, accented, punctuation-varied and Chinese-family/full-width spellings of the newly added language reached the same target of 63.

### Before-copy regression controls

The fixed-characteristic Accountant finished identically in both exports with Accounting 25, Credit Rating 40 and Listen 28.

The hashes cover the choices, allocation, Review, confirmation and finished sheet embed/control outputs.

| Language | Creation hash, both exports | Talent-free sheet and five check hash, both exports |
|---|---|---|
| English | `a855e95609d4e7` | `0554442e14364b` |
| Chinese | `054cc42ec93f17` | `f54142e125ef0a` |
| Bilingual | `6007a9eeed373a` | `5b155a520b5bd1` |

The talent-free hero's listing, wound, personal healing and recovery outputs also matched. The sanity messages changed because they now carry manual tags. Both exports finished the control sequence at HP 7, SAN 45 and Luck 51.

## 5. Coverage limits and denials

- I did not run the entire project suite. The targeted tests and independent command drivers covered the requested review areas.
- All simulated interaction databases used shared-memory SQLite. The migration test used virtual file staging. I did not test filesystem locking, process crashes or a live concurrent bot.
- I did not contact Discord. Actual client rendering, HTTP rejection, mobile layout, RTL behavior and invisible-glyph appearance remain unverified.
- The subject census cannot establish every possible narrative use of a situational talent. I distinguished observed missing book-supported uses from optional contextual reminders.
- I did not test the deferred stage-2 mechanisms or treat their absence as a finding.
- I did not independently reproduce the previously documented 200-definition cross-connection cap race. I did verify refusal at 200 live definitions and clean rollback when the last place was taken between naming and saving.
- PowerShell constrained language mode denied setting `Console.OutputEncoding`. I continued with the existing output encoding and Python UTF-8 output. Two wildcard `rg` invocations and two guessed configuration paths also failed with ordinary path errors. I used explicit permitted paths thereafter. No filesystem, network or escalation approval was requested or denied.

No files were changed, no bot was started, and no background jobs remain.

**Recommended priority:** repair F-M1 and F-M2 first, then the Mythos Knowledge receipt and the paid wound instructions. Close the remaining talent-context gaps before using the stage-1 parts as the basis for automatic stage-2 decisions.
