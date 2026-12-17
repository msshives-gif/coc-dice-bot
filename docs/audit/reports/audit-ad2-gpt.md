# Screen review — 4c78718 against e43450b

**Verdict: fix before deployment.** I found no blocker that prevents ordinary creation, but I reproduced four major defects involving skill identity, point enforcement, Discord limits and refund confirmation.

Both complete creations succeeded. The existing targeted tests passed with an in-memory database fixture. The findings below come from additional simulated interactions and database checks.

## 1. Findings

### Major

#### M1. Bare family skills can still become trained skills

**Invariant broken:** D5, I4 and D12. A family itself must stay at base and require a named specialization.

**Locations:** `cocbot/characters/service.py:551–575`, `apps/discord_bot/views.py:253–264`, `apps/discord_bot/characters_cog.py:181–195`, `cocbot/characters/check_target.py:146–150`.

**Reproduction**

1. Create either a standard investigator or a Pulp hero.
2. Roll characteristics, before choosing an occupation.
3. Open **Skill** and enter `Pilot`, value `75`.
4. Use `/character skill` to set `Survival` to `65`.
5. Finish unchecked and make the investigator active.
6. Run `/check Pilot`.

The result is a trained Pilot check with **target 75, base 1**. I also set generic Lore to 61 and rolled against 61.

I reproduced the same bypass on an investigator finished through occupation-based Review, setting Pilot to 77 after Finish.

The distinction matters. Creation-point allocations correctly refuse generic increases, but manual trained values bypass that restriction. No creation-point row is needed to obtain the elevated roll target.

The Keeper's adjustment interface did not provide another bypass. It rejected `pilot` as an unknown resource, and a Keeper attempting to edit another player's investigator through `/character skill` was refused.

#### M2. Distinct specialization names can silently spend points on the wrong skill

**Invariant broken:** I1 and D12. Different names need distinct identities, and a name accepted by the naming screen must remain usable for checks.

**Locations:** `cocbot/specializations.py:82–107, 125–131`, `cocbot/db/repo_skill_defs.py:47–73, 89–109`.

The slug algorithm discards non-ASCII characters whenever any ASCII letter or digit survives normalization. Existing slugs are accepted without checking whether the original labels are equivalent.

| Names entered | Observed result |
|---|---|
| `中文1`, `日语1` | Both become `language_foreign__1` |
| `Sámi`, `Sami` | Both become `language_foreign__sami` |
| `Straße`, `STRASSE` | Different definitions despite case equivalence |
| `Français`, `FRANÇAIS` | Same definition, but the uppercase spelling fails direct name resolution |
| `中文`, `日语` | Correctly produce distinct hashed keys |

**Player-visible reproduction**

1. Choose Doctor and name one occupation language `中文1`.
2. Allocate 25 occupation points to it.
3. Open Other skill → Language → Type another.
4. Enter `日语1` and 10 interest points.

The receipt says **Language (中文1): Personal interest 0 → 10**. The database contains just one skill with 25 occupation and 10 interest points.

`/check Language (中文1)` rolls against 36. `/check Language (日语1)` reports an unknown skill.

There is a second identity problem with existing aliases. Naming a Language specialization `Own` creates two visually near-identical checks. In my run:

- `/check Language (Own)` used the specialization at 20.
- `/check Language(Own)` used the investigator's Own Language at 70.

The same ambiguity exists for `Foreign`. The shared aliases are inserted with `INSERT OR IGNORE`, so conflicting aliases silently remain attached to the original skill.

D3 explicitly specifies reuse of matching slugs. That design conflicts with I1's requirement that different names remain distinct.

#### M3. Accepted Unicode input produces Discord-invalid select values

**Invariant broken:** D7 and I9. Every accepted name must produce a usable screen.

**Locations:** `cocbot/specializations.py:77–95`, `apps/discord_bot/creation_views.py:213, 1051, 1365`, `apps/discord_bot/main.py:206`.

**Reproduction**

Enter this Python-generated string into the Language naming modal:

```python
"Ⅷ" * 24
```

The name satisfies the modal's 24-character limit. Each Roman numeral expands to four ASCII characters during slug normalization.

The resulting key is **114 characters**, exceeding Discord's 100-character select-value limit.

I measured the following failures in both rulesets and all three languages:

| Screen | Actual value length | Limit |
|---|---:|---:|
| Allocation single-skill selector | 114 | 100 |
| Other skill picker | 114 | 100 |
| Interest management selector | 114 | 100 |
| `/check` autocomplete choice | 114 | 100 |

The specialization and occupation pick are committed before rendering the invalid screen. A player could therefore save a choice that prevents Discord from displaying subsequent point screens.

The invalid payload is reproduced locally. Discord's HTTP rejection itself was not tested.

A related normalization problem occurs with `"ß" + "a" * 23`. Uppercasing the first letter stores a 25-character label. Selecting that existing specialization again produces the bot's own too-long error.

#### M4. A stale confirmation can refund different points from those shown

**Invariant broken:** U3 and D7. The player must see the consequences of a refund before confirming it.

**Locations:** `apps/discord_bot/creation_views.py:601–609, 759–777`, `cocbot/occupations/service.py:400–423`.

**Reproduction**

1. Give French 10 occupation points.
2. Open Choices in two separate creation panels.
3. In panel A, choose Latin. Leave its refund confirmation open.
4. In panel B, choose Italian, confirm, and allocate 33 occupation points to Italian.
5. Return to panel A and press Save choices.

Panel A had advertised a refund of **10 French points**. Its confirmation instead removes **33 Italian points**.

The database changed from:

```text
language_foreign__italian   33   0   0
```

to no allocated language row. Latin became the saved occupation skill.

The service revalidates the current picks but discards the freshly calculated refund information. The confirmation carries no expectation about the state the player reviewed.

This mechanism also exists in the live-version copy at `creation_views.py:568–575` and `occupations/service.py:375–384`. Lane S exposes it through the new naming screens.

### Minor

#### m1. Invisible and directional-control names enter the shared catalogue

**Invariant broken:** D3's requirement for a cleaned, sensible name and D11's readable display.

**Locations:** `cocbot/specializations.py:68–79`, `apps/discord_bot/creation_views.py:644–675`, `cocbot/ui/skills_panel.py:55–61, 84–91`.

Enter any of these in the naming modal:

```python
"\u200b"       # zero-width space
"\u200d"       # zero-width joiner
"\u202e321"    # right-to-left override
"\u2066"       # directional isolate
"\x07"         # control character
```

All were accepted, persisted and offered in the shared naming menu.

The zero-width labels make options appear empty. Directional controls are reproduced in the fixed-width table and message content, where they can interfere with reading the name and surrounding numbers.

The table also pads using Python character counts. Chinese characters and emoji therefore do not reliably occupy the intended visual column width.

I found no successful mention injection.

#### m2. Multi-select silently drops additional family choices

**Invariant broken:** D6–D7 and U3. A completed selection should carry forward everything the player ticked.

**Location:** `apps/discord_bot/creation_views.py:565–573`.

1. Choose Doctor.
2. Name its fixed Language.
3. In its two unrestricted occupation choices, open Knowledge.
4. Tick Language (Foreign) and Lore together.
5. Name the language Arabic.

Only the first family is processed. The resulting draft contains:

```text
('language_foreign__arabic',)
```

The screen shows **Selected (1/2)**. Lore has disappeared, and no Lore naming screen follows.

Selecting Lore again separately works. The problem is the loss of the original multi-selection.

#### m3. Occupation warnings still describe specializations as generic

**Invariant broken:** U5 and I9. Keeper notes should accurately describe the finished character and respect the viewer's language.

**Locations:** `cocbot/occupations/rules.py:301–302`, `cocbot/characters/service.py:622–638`, `apps/discord_bot/views.py:71–88`, `data/occupations/occupations.json:3425,3986,4069,5376,7030,7669,7921,8011,8928–8929,9024`.

Finish an English-language Doctor with a named Language.

Review and the finished sheet both report that a language specialization was kept as generic `language_foreign`. They also include Chinese catalogue text in the English note.

I found **11 stale issue strings across 10 occupations**:

- Smuggler, Diver, Doctor, Forensic Doctor
- Mountaineer, Pharmacist, Pilot, Aerobatic Pilot
- Both seafarer occupations

The underlying catalogue warnings predate this change. Specializations make their generic-skill explanation obsolete, and lane U now preserves that explanation permanently on the finished sheet.

#### m4. The Keeper cannot independently read the new Keeper notes

**Invariant affected:** U5's campaign-view requirement.

**Locations:** `apps/discord_bot/views.py:61–78`, `apps/discord_bot/characters_cog.py:91–98,118–130`, `apps/discord_bot/keeper_views.py:71–76`, `cocbot/ui/keeper_text.py:149–165`.

1. Finish a character with creation notes.
2. Invite and join it to a campaign.
3. Open the owner's sheet in the campaign channel.
4. Open the same investigator through the Keeper console.

The owner's campaign sheet correctly contains the notes. The Keeper's detail screen contains session resources, conditions, recent changes and, for Pulp, the hero summary. It contains no creation notes.

The Keeper's `/character view` attempt returned “Investigator not found in your collection.”

The owner can post their sheet publicly. The dedicated Keeper interface provides no independent route to the notes.

The U5 test at `tests/test_creation_flow_ui.py:446–461` exercises the owner's campaign-channel sheet only. The narrower implementation matches that test.

#### m5. Other players' specializations crowd general autocomplete results out

**Invariant broken:** D4. General skill lists should remain independent of other players' specializations.

**Locations:** `cocbot/db/repo_skill_defs.py:135–154`, `apps/discord_bot/characters_cog.py:81–89`, `apps/discord_bot/main.py:212–216`.

Create shared Language specializations named `0` through `199`. Query `language` for an investigator without any of them.

| Shared definitions | `/character skill` autocomplete | `/check` autocomplete |
|---:|---|---|
| 0 | Foreign, Own | Foreign, Own |
| 49 | Foreign | Foreign, Own |
| 50 | Empty | Foreign, Own |
| 199 | Empty | Foreign |
| 200 | Empty | Empty |

The database applies its search limit before the caller filters out specializations.

The ordinary catalogue counts remain correct. The autocomplete results still shrink as the shared catalogue grows.

#### m6. Failed interest submissions publish permanent shared names

**Invariant affected:** D7's combined name-and-points submission and the accuracy of the failure receipt.

**Locations:** `apps/discord_bot/creation_views.py:694–701,815–831`, `cocbot/specializations.py:119–131`.

Open Other skill → Survival → Type another. Enter `Raft` and `abc` for points.

The response says **Nothing was saved**. The next naming screen offers Raft as **Named already**.

The definition has been committed before point parsing. Failed and abandoned submissions can permanently consume the shared family allowance.

D1 permits creation when first named. The misleading failure message remains a user-facing defect even under that reading.

#### m7. Some rendered names lose their spelling

**Invariant broken:** D11.

**Locations:** `cocbot/ui/creation_text.py:223–228`, `apps/discord_bot/creation_views.py:1333–1340`, `cocbot/i18n.py:1389–1409`.

Select the supplied UFO suggestion and allocate points.

The select menu and allocation table say `Lore (UFO)`. The saved message and interest-management listing say `Lore (Ufo)`.

I reproduced this in English, Chinese and bilingual mode. A display name is passed into the localization machinery as though it were a canonical skill key, causing the fallback title-casing operation.

A further language inconsistency occurs with `/check Language (中文)`. Even with English explicitly selected, the check title uses the Chinese family name. `guess_lang` at `cocbot/db/repo_skill_defs.py:24–25` infers the language from the player's label.

### Notes

- **Finish unchecked confirmation is Pulp-only.** Standard 7e finished immediately on the first click. Pulp remained a draft until **Confirm unchecked**. This matches the existing behavior at `us-review-base/apps/discord_bot/views.py:422`, although the supplied change summary implies confirmation more generally.
- **The 200-child cap has a race.** At 199 children, I interleaved a second SQLite connection's insertion after the first connection's count and before its insertion. Both succeeded, producing 201 children. See `cocbot/specializations.py:112–123`. This was a deterministic service-level interleaving. I did not establish that normal callbacks in the single running bot can produce that interleaving.
- **Interest management stops at 25 selectable skills.** With 27 held languages, the dedicated selector omitted two. The general Other skill picker still reached them through pagination. The bilingual listing also truncated at 1024 characters. See `creation_views.py:1333–1349`. This is an existing screen limitation made more relevant by specialization support.

## 2. Complete creation playthroughs

I drove the actual Discord command callbacks, views, selectors and modal submissions with fake interactions.

### Standard 7e — Doctor

| Screen | Observed behavior |
|---|---|
| Create | Bio modal, then standard sheet editor. Creation message identifies 7e. |
| Roll | Standard generation message. Rearrange becomes available. |
| Occupation | Doctor opens the fixed Language naming screen. |
| Choices | Typed French. Immediate save. Chose suggested Pilot (Aircraft) and typed Arabic in the two unrestricted positions. |
| Allocation | Nine occupation rows including Credit Rating. French, Arabic and Aircraft each occur exactly once. |
| Occupation points | French 20 in Set mode, then +4 in Add mode. Aircraft 12, Arabic 9, Credit Rating 30. |
| Changed choice | Greek replaces French. Screen previews the 24-point refund. French remains allocated until Save choices. |
| Single-skill edit | Greek receives 17 occupation and 3 interest points. |
| Interest | Suggested Lore (Dream) receives 10, then typed Dream receives +5. |
| Navigation | Review → Choices → Review preserves the saved choices and budgets. |
| Review | Amber, five notes, including unspent budgets, occupation issues, age and uncommon Lore. |
| Finish | Two presses because points remain. Three non-budget notes stored. |
| Finished sheet | Arabic 10, Greek 21, Dream 16, Aircraft 13, Credit Rating 30. |
| Checks | Named skills resolve using their trained values. |

The recorded point totals were **68/220 occupation and 18/100 interest**.

A subsequent manual edit of the Lore value preserved the original serialized creation notes byte-for-byte. That is consistent with a historical creation snapshot.

### Pulp — Adventurer / Archaeologist

| Screen | Observed behavior |
|---|---|
| Create | Bio modal → Archetype step directly, with Pulp identified in the creation message. |
| Archetype | Adventurer preview, DEX core selected. |
| Roll | Pulp characteristics generated, followed by Talents. |
| Talents | Linguist and Lore accepted together. |
| Occupation | Pulp Archaeologist opens the fixed Language naming screen. |
| Choices | Typed French, then selected Astronomy. Both save automatically. |
| Allocation | Separate occupation, interest and 100-point archetype budgets. |
| Changed choice | French 20 plus 4 changed to Greek. The 24-point refund was previewed and confirmed correctly. |
| Interest | Greek 3 and Dream 15. |
| Archetype points | Suggested Survival (Arctic) 20 in Set mode. Greek +12 in Add mode. |
| Review | Amber with three unspent-budget warnings. No missing-Lore-talent warning. |
| Finish | Confirmation followed by the finished sheet. No stored creation notes because all warnings concerned unspent points. |
| Checks | Greek 33 with one Linguist bonus die. Own Language also received one bonus die. Dream 16 received none. |

The recorded totals were **47/200 occupation, 18/120 interest and 32/100 archetype**.

I repeated the check path in an actual simulated Pulp campaign. The roll records contained the expected subject keys:

```text
language_foreign__french
language_own
lore__dream
```

The campaign check footer identified the campaign and rules version.

## 3. Lane U and Discord limits

### Sheet editor

All reachable editor callbacks tested successfully across the fresh, rolled, occupation, finished and campaign states, subject to their expected disabled states.

| Row | Standard draft | Pulp draft |
|---|---|---|
| 0 | Roll, Rearrange when eligible, Occupation & skills | Archetype, Roll, Rearrange when eligible, Talents, Occupation & skills |
| 1 | Bio, STR-APP, INT-Luck, Skill, HP·MP·SAN | Same |
| 2 | Make active, Rules, Archive, Finish unchecked | Make active, Pulp options, Archive, Finish unchecked |

An occupation changes the last button to Review & finish and disables manual Skill editing. Finished investigators lose the creation controls. The campaign sheet correctly disables Keeper-managed resources and finished Pulp options. The archived-state test passed.

The supplied U2 brief originally specifies Finish before Archive. The implementation follows the later requirement in your review request, placing Finish last.

### Limits sweep

The ordinary and populated-catalogue sweep made **938 validation passes** across English, Chinese and bilingual mode, including modal and callback responses.

| Measurement | Largest observed | Limit |
|---|---:|---:|
| Sheet button label | 19 | 20 |
| Other button label | 74 | 80 |
| Select option label | 67 | 100 |
| Select option value | 42 | 100 |
| Options per select | 25 | 25 |
| Component rows | 5 | 5 |
| Row width | 5 | 5 |
| Modal title | 45 | 45 |
| Text-input label | 45 | 45 |
| Custom ID | 32 | 100 |
| Embed title | 61 | 256 |
| Embed description | 4096 | 4096 |
| Field name | 42 | 256 |
| Field value | 1024 | 1024 |
| Fields | 7 | 25 |
| Embed total | 5852 | 6000 |

No duplicate custom IDs were found within a view.

The separate hostile Unicode run produced the **114-character exception in M3**.

I also exercised 30 long Lore specializations with outstanding warnings. The finished Keeper-note fields stayed within 1024 characters and ended with a count of omitted notes in all three languages.

### Occupation census

I read both frozen catalogues and exercised every explicit family occurrence.

| Check | Result |
|---|---:|
| Catalogue occupations examined | 181 |
| Occupations containing fixed or explicit family options | 68 |
| Fixed family screens across three languages | 192 |
| Explicit family-choice screens across three languages | 39 |
| Fixed specialization picks verified | 64 |
| Explicit family-option picks verified | 13 |
| Final census failures | 0 |

Each fixed family slot contributed exactly one named occupation skill. The generic key was absent.

The two soldier occupations correctly retained partial two-choice groups until explicitly saved.

No built-in occupation combines a fixed Language and a separate explicit Language choice. I used Doctor's unrestricted slot for the second language and separately exercised all nine explicit Language options.

## 4. Hostile and awkward names

| Input class | Result | Assessment |
|---|---|---|
| Markdown emphasis, underscores, strikethrough, backticks | Refused | Good |
| `@everyone`, role and user mentions | Refused | Good |
| Conventional HTTPS links | Refused because of colon | Good |
| Bare domain or Discord invite text | Accepted | Shared text, potentially linkified by Discord |
| CR and LF | Refused | Good |
| Tabs and repeated spaces | Collapsed | Sensible |
| Zero-width and directional controls | Accepted | Defect m1 |
| Emoji | Accepted and selectable | Works, table alignment caveat |
| Chinese-only labels | Stable hashed keys | Works |
| Chinese labels containing digits | May collide | Defect M2 |
| Accented and case variants | Inconsistent equivalence and lookup | Defect M2 |
| 25- and 3000-character input | Refused with length message | Good |
| Uppercase-expanding first character | Can exceed stored limit | Defect M3 |
| Punctuation only, e.g. `...` | Accepted | Poor name, no direct formatting break observed |
| Existing skill name, e.g. History | Family-qualified and selectable | Good |
| Family name, e.g. Language | Family-qualified and selectable | Redundant but functional |
| Own and Foreign | Alias ambiguity | Defect M2 |
| SQL punctuation and quotes | Stored literally | No unintended database operation observed |

No tested mention reached a stored specialization or generated an active mention in a saved message.

## 5. What I ran

I used the specified Python 3.12.15 environment with discord.py 2.7.1, the frozen copy as the working directory, bytecode disabled, and dotenv loading disabled.

### Targeted pytest run

The following was the pytest argument list, invoked through `pytest.main` with an in-memory SQLite fixture:

```text
-s -q -p no:cacheprovider -k "not MigrationTests"
tests/test_specializations.py
tests/test_creation_flow_ui.py
tests/test_pulp_discord_creation.py
tests/test_skills_panel.py
tests/test_creation_ux.py
--tb=short --disable-warnings
```

Result:

```text
98 passed, 1 deselected, 95 warnings, 469 subtests passed in 6.26s
```

The fixture replaced temporary directory allocation and database connection routing with isolated shared-memory SQLite databases. It preserved the application services, migrations, views, callbacks and test assertions.

### Independent checks

| Run | Result |
|---|---|
| Full creation playthroughs | Standard and Pulp both reached Finish and `/check` |
| Generic point-form attempts | 72/72 refused, zero point rows created |
| Generic `/character allocate` attempts | All four families refused under both rulesets |
| Manual family value attempts | Accepted outside occupation-based draft creation |
| Editor callbacks | 147 edit responses, 138 modals, 3 message responses, 21 expected disabled controls |
| Occupation census | 64 fixed and 13 explicit family-option picks verified |
| Ordinary screen validation | 938 passes, zero violations |
| Unicode expansion validation | 18 select-value violations across three screens, two rulesets and three languages |
| Campaign checks | Correct roll subject keys and Linguist behavior |
| Migration from frozen 102 schema | 103 and 104 applied, second run applied nothing, foreign-key check empty |
| Migration catalogue counts | 86 general definitions, 5 Pulp-only definitions |

The generic point-form test deliberately supplied family keys to the real modal handlers even where normal menus prevent selecting them. It covered occupation, interest, single-skill, interest-picker and Pulp archetype forms in both point modes.

### Live-version comparison

I created an identical Accountant with fixed characteristics in both exports, selected Charm and Psychology, then spent 40 Credit Rating points, 15 occupation and 5 interest on Accounting, and 8 interest on Listen.

Both versions finished with:

```text
Occupation       55 / 300
Interest         13 / 160
Accounting       25
Credit Rating    40
Listen           28
Status           ready
```

The short skills-panel output was byte-identical across both versions in all three languages. The full panels also matched after removing the newly available standard Lore row.

| Panel | Matching SHA-256 prefix |
|---|---|
| English short | `0a8b71d735f77ec1` |
| Chinese short | `58b07462d3f49b78` |
| Bilingual short | `dc995dbd4e900b4f` |
| English full, excluding Lore | `c945a30cdecf99bf` |
| Chinese full, excluding Lore | `a500bc1ee572b853` |
| Bilingual full, excluding Lore | `a834aac4cfe5b228` |

The expected visible changes were automatic saving, amber Review and persisted Keeper notes.

## 6. Design and baseline discrepancies

- **D1/D3 and I1 disagree** about whether slug collisions constitute identical names.
- **D5/D12 are too broadly stated** for the implemented manual trained-value path.
- **D4's catalogue isolation is incomplete** because autocomplete filtering occurs after the SQL limit.
- **D7/I9 fail for normalization-expanded keys.**
- **D11 is incomplete** because some messages re-titlecase previously rendered display names.
- **U5 covers the owner's campaign sheet**, leaving the Keeper's own investigator-detail screen without creation notes.
- **Baseline B4's fixed-family counts are correct.** The catalogue also contains stale generic-specialization warnings that the design did not account for.
- **Baseline A5 correctly identifies the autocomplete readers**, but filtering after search limits has consequences once specialization definitions accumulate.

## 7. Limitations and denials

- PowerShell's constrained language mode refused construction of a UTF-8 encoding object. I used ASCII-escaped Python source for Unicode probes instead.
- The sandbox provided no writable temporary directory. Ordinary pytest initialization failed with `FileNotFoundError: No usable temporary directory found`.
- The subsequent approval request for the five targeted test files was rejected with `approval request failed`. I made no further attempt to obtain filesystem access.
- The original file-copy migration test was deselected. I independently exercised the upgrade from the frozen base migrations through 104 in memory.
- I did not run the full suite, contact Discord, start the bot, inspect the live database, or inspect the working repository beyond the three permitted design files and specified Python environment.
- Actual phone layout, Discord rendering of unusual Unicode, linkification and HTTP rejection behavior remain unverified.
- The cap race was reproduced by controlled interleaving, not through simultaneous live Discord events.
- No files were changed. No background jobs remain running.

**Recommended priority:** fix specialization identity and generated-key bounds first, then enforce the generic-skill rule consistently and make refund confirmations validate the state they advertised. Those four defects have the clearest direct consequences for play.
