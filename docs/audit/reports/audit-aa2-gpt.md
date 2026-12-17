# Audit AA — Skills panel and point forms

**Verdict: No blocker. One major finding, three minor findings, and four notes.** The original archetype spending bug is fixed. Two paths remain that could explain the owner's confusion about modes and zero values.

Reviewed the working tree against `5b348d8`, including the untracked Python files and audit papers. No repository files changed.

## Major

### 1. The single-skill Interest form still shows “now 0” without the skill's value

**Evidence:** `apps/discord_bot/creation_views.py:895-906,947-961,1061-1065`, `cocbot/i18n.py:281-284`, `README.md:29-34`.

Give Archaeology 50 occupation points. Its value is now 51. Switch to Add mode and choose **Other skill → Archaeology**.

The picker describes Archaeology as `Base 1`. The resulting form displays:

| Language | Field label |
|---|---|
| English | Add or remove (now 0, 150 left) |
| Chinese | 增减点数（当前 0，剩余 150） |
| Bilingual | Add or remove (now 0, 150 left) |

The skill's value of 51 appears nowhere in this form. Set mode has the same omission.

This is the same `InterestPointsModal` used by **Interest skills → Add skill**, **Edit**, and **Edit previous**. Its constructor receives the interest allocation and remaining budget but no skill total.

The five-skill Interest form correctly displays `Archaeology = 51 · interest 0`. The two ways of spending interest points consequently give different information about the same skill.

The underlying allocation is correct. I verified that submitting `+6` produces Archaeology 57 with 50 occupation and six interest points.

**Recommendation:** Carry the actual skill total into both interest-management views and display it in the single-skill modal, alongside the interest allocation. Add a regression test that enters through the picker with an already-funded skill.

## Minor

### 2. Visiting Review resets Add mode to Set

**Evidence:** `apps/discord_bot/creation_views.py:154-166,603-606`, `apps/discord_bot/pulp_creation_views.py:114-120`, `cocbot/ui/creation_text.py:237-250`.

I reproduced this sequence in all three languages:

1. Give Climb 20 archetype points.
2. Switch to Add mode and advance to occupation page two.
3. Visit Review, then return to Skill points.
4. Open Archetype points and enter `+10` for Climb.

The saved archetype allocation becomes **10**, reducing the skill from 40 to 30.

Returning through the step navigation resets the mode to Set and the occupation page to one. The full-list preference survives. Selecting Skill points through the Pulp navigation menu from the archetype screen also resets the mode.

The returned overview correctly announces Set mode. The archetype modal itself has the same title in either mode, and Set accepts `+10` as an absolute allocation.

This behavior predates the change. It remains a plausible explanation for the owner's experience. With no intervening navigation, I independently confirmed that Add mode changes 20 to 30 correctly.

### 3. Unknown derived values become zero again in the forms

**Evidence:** `cocbot/occupations/rules.py:226-231`, `cocbot/ui/skills_panel.py:40-41,70-71`, `apps/discord_bot/creation_views.py:665-666,724-728,855-859,1114-1116`.

Create a standard Film Actor, select Dodge as an occupation skill, then clear DEX.

| Surface | Display |
|---|---|
| Skills panel | `Dodge ?` |
| Occupation form | `Dodge = 0 · occupation 0` |
| Edit one skill menu | `occupation 0 · interest 0 · total 0` |
| Edit one skill title | `Dodge = 0` |

With ten existing interest points, the panel instead shows `?  ?+10i`, while the forms report a skill value of 10.

I reproduced both variants in all three languages. The panel recovers the missing-base information from `skill_bases`. The forms calculate their totals from the creation check, which has already converted the missing base to zero.

The unknown-base fix therefore closes the panel issue but leaves inconsistent presentations on the same screen.

### 4. The revised help makes two promises the controls cannot fulfill

**Evidence:** `cocbot/i18n.py:244-254,1240-1242`, `apps/discord_bot/creation_views.py:895-896,947-961,1001-1002`.

- **Interest skills** says the whole form is checked together so points can move between skills in one go. Every edit form opened from this screen contains exactly one skill. A player with a fully spent interest budget must refund points in a separate submission before spending them elsewhere.
- **Other skill** says it picks any skill. Both rulesets explicitly exclude Cthulhu Mythos. Searching for it returned no choices, including for a Pulp hero whose Mythos Knowledge talent had already made the skill visible at 10.

The English and Chinese versions agree on both statements. The inaccuracies are shared between languages.

## Notes

### 5. The documented English row widths are slightly understated

**Evidence:** `docs/PULP.md:227-230`, `cocbot/ui/skills_panel.py:77-81`, `tests/test_skills_panel.py:89-96`.

These are actual rows from a Pulp Archaeologist that passed creation validation.

```text
» Mechanical Repair  120  10+100o+10i
» Mechanical Repair  150  10+100o+10i+30a
```

They occupy **37 and 41 characters**, respectively. The documented bounds are 36 and 40. The width test's purported worst case uses two-digit allocations throughout.

The new layout is substantially narrower than Round Z's version. Three-digit Pulp allocations account for the remaining difference.

### 6. A hand-entered value can appear differently in two lists

**Evidence:** `cocbot/ui/skills_panel.py:40-50`, `apps/discord_bot/pulp_creation_views.py:467-474`, `docs/PULP.md:233-236`.

Before choosing an occupation, manually enter 61 for Climb, Archaeology and Accounting. Then choose Adventurer and Archaeologist.

The full panel displays Climb 61, Accounting 61 and Archaeology 1. The archetype screen displays Climb 20. Review correctly identifies all three manual values as 61.

The full panel uses stored values for additional non-occupation rows, including unreconciled manual entries. The documentation says unreconciled values are presented at base plus points.

Reconciliation remains available, and I found no evidence that this presentation changes the saved values.

### 7. Dense Interest skills lists still truncate silently

**Evidence:** `apps/discord_bot/creation_views.py:981-1005,1018-1024`.

With two interest points on each of 26 eligible skills, the bilingual Interest skills list ends halfway through a row at character 1,024. Its selection menu contains only 25 skills. Diving was absent from the menu in my Pulp example.

This is pre-existing. The main panel shows those skills correctly, and the picker provides another way to edit them.

### 8. Packing is conservative, and its no-room fallback can exceed its argument

**Evidence:** `cocbot/ui/skills_panel.py:95-129`, `apps/discord_bot/creation_views.py:1168-1175`, `tests/test_skills_panel.py:134-137`, `docs/PULP.md:231-232,255-257`.

With a 64-character name, four long talent names and 25 manual values, my bilingual Review screen measured 5,788 characters and reported two omitted skills. Both remaining rows could fit within Discord's 6,000-character allowance. The implementation reserves space for unused continuation-field names and an omission note.

Separately, `pack` with a ten-character limit and 60 input rows returns the 30-character text `… and 60 more skills not shown`. The new test explicitly expects that result, despite the function's documented length guarantee.

I found no actual Discord overflow from either behavior. The existing documentation warning about an oversized 25-manual-value Review also appears worth revisiting.

## Confirmed sound

### Spending and interactions

I drove the real Discord views and modal callbacks with an independent in-memory SQLite harness, mocked interactions, real creation services and separately tracked expected allocations.

The principal interaction run covered standard Film Actors and Pulp Archaeologists in English, Chinese and bilingual mode.

| Check | Result |
|---|---:|
| Owner interactions, exactly one response each | 603 |
| Accepted five-skill submissions | 96 |
| Rejected five-skill submissions | 90 |
| Panel rows compared against expected values | 52,611 |
| Five-skill form fields checked | 8,685 |
| Unexpected allocation or display mismatches in those runs | 0 |

The comparisons included repeated renders after individual actions.

I exercised Set and Add across all three budgets, signed and unsigned additions, refunds, blank fields, moves between skills, overspending, negative allocations, excessive removal, junk input, both paging directions, both toggle directions, Edit one skill, interest search, interest editing and removal confirmation.

Rejected submissions preserved all allocations, including valid changes submitted alongside invalid ones. The mode survived ordinary paging, form submission, list toggling, interest management, formula selection and the archetype Back button.

### Round Z fixes

I independently confirmed:

- Mythos Knowledge displays Cthulhu Mythos **10** in the full panel.
- Archetype Add mode correctly changes 20 to 30 with `+10`.
- The five-skill forms distinguish the skill's total from the selected budget's allocation.
- Edit one skill includes archetype points in its totals.
- Pulp help no longer states the standard 99 cap.
- The Credit Rating range appears in the English name column.
- The compact toggle and English Key describe the revised display correctly.
- Chinese and bilingual rows use three distinct marks.
- The previously truncated dense bilingual Archaeologist displays all **90 compact rows and 91 full-list rows**, including Zoology. Review displays all 90 compact rows.

The changed English and Chinese catalog entries convey equivalent meanings. Bilingual mode sometimes uses English-only labels where space is limited, consistent with the existing fallback mechanism.

### Discord limits

I serialized **4,554 screens and 18,630 modals** in a separate catalogue sweep covering all 113 standard occupation choices, 181 Pulp occupation choices and 22 archetypes, across all three languages. I also exercised 188 additional dense-allocation and manual-value screens.

No rendered component exceeded the supplied limits.

| Measurement | Observed maximum | Limit |
|---|---:|---:|
| Embed characters | 5,788 | 6,000 |
| Description | 4,096 | 4,096 |
| Field value | 1,024 | 1,024 |
| Fields | 5 | 25 |
| Component rows | 5 | 5 |
| Buttons per row | 5 | 5 |
| Select options | 25 | 25 |
| Option text | 83 | 100 |
| Button label | 57 | 80 |
| Modal title | 45 | 45 |
| Input label | 45 | 45 |
| Input placeholder | 61 | 100 |
| Inputs per modal | 5 | 5 |

Every select occupied its own row.

### Tests

- Six pure panel tests passed normally.
- All **19 panel tests**, including 22 subtests, passed with an in-memory substitution for the temporary database fixture.
- Both existing Discord-layer refund and Add-mode overflow tests passed with the same substitution.
- `git diff HEAD --check` reported no whitespace defects.

## Limitations and denials

- The ordinary focused pytest invocation timed out at its explicit 255-second deadline. The automatic approval review rejected the full-suite execution request requiring temporary database access outside the read-only sandbox. I did not verify the complete 691-test suite.
- PowerShell denied changing its console encoding under Constrained Language Mode. Git reported permission denied for its global ignore file. Repository status and diffs were available.
- I inspected serialized Discord components and rendered text. I did not test native Discord clients, actual phone wrapping, or live API acceptance.
- The catalogue sweep covered every available occupation and archetype, without enumerating every possible occupation skill-choice combination.

The bot was never started. Dotenv loading was disabled, and no repository files were modified.

**Closing recommendation:** Address the single-skill Interest modal before closing the owner's zero-value complaint. The arithmetic fixes are sound. The navigation reset deserves attention as a separate explanation for the reported mode behavior.
