# Audit Z — Skills panel

**Verdict: One major finding, three minor findings, and three notes.** No blocker found. The new panel is a substantial improvement over HEAD, and the existing allocation controls survived the interaction checks.

Reviewed working tree against `5b348d8`, including both new Python files. No repository files changed.

## Major

### 1. Show all skills displays an incorrect Cthulhu Mythos value

**Evidence:** `cocbot/ui/skills_panel.py:30–34`, `apps/discord_bot/creation_views.py:679–686`, `cocbot/occupations/service.py:191–212`, `data/pulp/talents.json:539–552`.

Create a Pulp Adventurer with the Mythos Knowledge talent, select Archaeologist, and press **Show all skills**.

The saved investigator has Cthulhu Mythos **10**. The panel displays **0** in all three languages.

```text
  Cthulhu Mythos       0
```

The panel obtains the ordinary skill base without applying the talent's starting value. The allocation synchronizer already applies that adjustment when saving the investigator.

This is a normal, supported character build. The new character-sheet-style display contradicts the actual sheet. I would fix this before shipping.

## Minor

### 2. The toggle and English Key misdescribe the compact list

**Evidence:** `cocbot/i18n.py:1225–1233`, `cocbot/ui/skills_panel.py:30–35,55–61`.

A standard Film Actor with no allocated points can press **Show all skills**, then **Only skills with points**, and still see nine occupation skills.

The resulting list matches the owner's design. The button promises a different filter. The Chinese label makes the same promise.

The English Key also says the base follows each value, although untouched rows display just one number.

```text
» Acting               5
• Credit Rating        0 (20-90)
```

A label such as **Occupation & trained skills** and a Key explaining that unchanged values equal their bases would describe the actual behavior.

### 3. Ordinary English rows exceed the intended phone width

**Evidence:** `cocbot/ui/skills_panel.py:51–61`, `tests/test_skills_panel.py:71–78`, `docs/PULP.md:227–229`.

These are actual rendered rows. The vertical bar marks column 35.

```text
• Credit Rating       25  0 +25o (1|0-40)
• Stealth             60  20 +30o +|10i
• Mechanical Repair   70  10 +30o +|10i +20a
```

The Credit Rating row occupies 40 characters with just one funded budget. A two-budget row occupies 38. The range the owner specifically wanted visible is particularly susceptible to wrapping.

The phone-width test permits 44 characters and omits the Credit Rating range from its ordinary-width check. The documentation mentions three-budget wrapping but understates how often wrapping can occur.

### 4. Pulp still tells players that skills cannot exceed 99

**Evidence:** `apps/discord_bot/creation_views.py:623,639`, `cocbot/i18n.py:252–254`, `cocbot/occupations/service.py:455–458`, `docs/PULP.md:34`.

A Pulp Archaeologist with Spot Hidden base 25, occupation 80 and interest 10 passes creation validation. The screen simultaneously displays:

```text
• Spot Hidden        115  25 +80o +10i
```

And:

> Max 99 per skill

This is **pre-existing**, confirmed from HEAD. It is especially conspicuous alongside the new visible totals. Both languages have the incorrect instruction.

## Notes

### 5. Large valid allocations can lose occupation skills that HEAD displayed

**Evidence:** `apps/discord_bot/creation_views.py:630–637,1142–1147`, `cocbot/ui/skills_panel.py:91–106`, `README.md:29–32`.

I constructed a valid bilingual Pulp Archaeologist with Zoology chosen, INT 90, EDU 80, two interest points in every eligible skill, 25 occupation points in each occupation skill, and three archetype points in each of the Adventurer's 27 eligible skills.

| Screen | Rows displayed | Rows expected | Embed characters |
|---|---:|---:|---:|
| Skill points, compact | 85 | 90 | 4,386 |
| Skill points, all | 85 | 91 | 4,379 |
| Review | 75 | 90 | 4,769 |

Zoology disappeared from both new screens despite remaining on the current occupation form. I rendered HEAD against the same investigator and confirmed that both old screens displayed Zoology.

The omission counts were correct. However, the allocation screen's fixed 1,500-character reservation and Review's three-field ceiling cause avoidable truncation. In-memory repacking accommodated every compact row at 4,520 and 5,363 characters respectively.

This is an extreme allocation, and the forms remain usable. The README's unconditional completeness claim should acknowledge the overflow behavior.

### 6. Missing derived bases silently remove skills from Show all

**Evidence:** `cocbot/ui/skills_panel.py:33–34`, `cocbot/occupations/service.py:87–99`, `cocbot/characters/service.py:278–300`.

After clearing DEX and EDU on a draft Pulp Archaeologist, Show all displayed 89 of 91 skills. Dodge and Language (Own) disappeared without an omission notice because their bases were unknown.

Displaying `?` would distinguish an unavailable calculation from an unavailable skill.

### 7. Extreme Review drafts can show a dash instead of an omission count

**Evidence:** `cocbot/ui/skills_panel.py:97–106`, `apps/discord_bot/creation_views.py:1143–1147`, `docs/PULP.md:248–250`.

A bilingual Pulp draft with 25 hand-entered skill values, a 64-character investigator name and four long talent names produced a 5,580-character Review embed. Its entire Skills field was `—`, despite having eight occupation rows.

The existing documentation warns about extreme hand-entered drafts exceeding Discord's limit. I could not reproduce that overflow with the new reservation logic, but I could reproduce silent loss of the skills field.

## Confirmed sound

### Rendering and Discord limits

I used independent Python scripts with an in-memory SQLite database, the real bootstrap and creation services, and actual Discord embed and component serialization.

- **4,728 catalogue renders** across 113 standard occupations and 181 occupations available to Pulp investigators, all three languages, both toggle states and applicable form pages.
- **288 additional renders** at progressively larger valid point allocations.
- **192 additional renders** with between one and 50 hand-entered skill values.

No supplied Discord limit was exceeded.

| Measurement | Observed maximum across those runs | Limit |
|---|---:|---:|
| Embed characters | 5,616 | 6,000 |
| Description | 4,096 | 4,096 |
| Field value | 1,024 | 1,024 |
| Fields | 4 | 25 |
| Component rows | 5 | 5 |
| Buttons per row | 5 | 5 |
| Select options | 25 | 25 |
| Option text | 79 | 100 |
| Button label | 44 | 80 |

All selects occupied their own rows.

For ordinary completed builds, I confirmed alphabetical ordering, unique skill rows, occupation marks, page-specific form marks, Credit Rating ranges, derived bases, ruleset-specific skills, and archetype-only allocations.

Chinese and bilingual lists distinguish occupation and current-form marks correctly. Their Keys omit the point-source abbreviations and the neutral `·` mark, but I found no incorrect mark assignments.

### Interactions

I exercised both rulesets, all three languages, and Set and Add modes using mocked Discord interactions.

**780 owner interactions and 12 non-owner checks each received exactly one response.**

The checks covered:

- Both toggle directions, forward and backward paging, and mode changes.
- Occupation and interest forms, including invalid numbers and rejected allocations.
- Formula-stat selection and Edit one skill.
- Interest management, editing, removal confirmation, category selection, search and picker paging.
- Archetype forms, paging and return navigation.
- Creation-step navigation and returning to the sheet.

The toggle survived edits and paging, persisted across drafts belonging to the same player, and remained isolated between players. The Pulp Edit one skill descriptions correctly included archetype points in their totals.

### Documentation and tests

The new `docs/PULP.md` statements about per-player memory and language-specific presentation agree with the implementation. Review consistently uses the compact list, regardless of the allocation toggle.

All **five pure panel unit tests passed**. `git diff HEAD --check` reported no whitespace defects.

## Limitations and denials

- The sandbox had no writable temporary directory. Automatic approval review rejected the request to run the full pytest suite with temporary storage outside the repository. Consequently, the seven database-backed panel tests and the complete suite remain unverified by pytest. The independent database-backed checks above ran entirely in memory.
- PowerShell denied changing the console encoding under Constrained Language Mode. I used escaped Unicode output for the rendering checks. Git also reported denied access to its global ignore file, although the requested repository status and diffs were available.
- I measured phone-width text and inspected serialized Discord components. I did not test native Discord clients, live API acceptance, or actual phone font metrics.

The bot was never started, dotenv loading was disabled, and no repository files were modified.
