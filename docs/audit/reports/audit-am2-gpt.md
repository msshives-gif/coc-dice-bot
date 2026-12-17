# T4 closing check — REOPEN W10

**No blocker. One major, two minor findings and four notes.** The original dice-choice defect is closed. Roll storage, replacement arithmetic and Luck payments held up. The remaining major concerns what the Keeper is instructed to do after a private roll is corrected.

## 1. Findings

### Major

**M1 — Keeper history still instructs the Keeper to apply cancelled consequences.**  
`cocbot/pulp/roll_talents.py:121–137`, `cocbot/ui/pulp_text.py:435–443`, `cocbot/i18n.py:1518`

Reproduced in English, Chinese and bilingual mode.

1. In a private Pulp campaign, give the participant French 70 and Insane language.
2. Declare Insane language, roll 78, then spend 8 Luck.
3. The player sees 70, success against 75, explicitly no consequence.
4. Open `/keeper panel` → History. The Keeper sees the original failure and an instruction to apply its consequence. A separate Luck entry shows 50 → 42 without identifying the roll or its corrected result.

The many-talent scene reproduced the same problem three ways:

| Declaration | Correction | Player | Keeper history |
|---|---|---|---|
| Insane accuracy | Four applies, then 55 → 50 | Cleared | Apply consequence |
| Insanely intimidating | Scary changes Hard to Regular | Cleared | Apply consequence |
| Insane vision | Hard 32 → 25 with Luck | Cleared | Apply consequence |

All **9/9** history checks retained obsolete instructions. The historical natural result is legitimate. The unconditional instruction to act on it is misleading. The history needs to distinguish an original failure from a consequence still due.

### Minor

**m1 — Applied Beady Eye receipts lose the part identity.**  
`cocbot/ui/pulp_text.py:333,354–355`

Handgun 40, two penalty dice, units 5 and tens 2, 7, 8. Press melee, then small target. Results are correctly 85 → 75 → 25. Both applied lines on the final message give the same talent name and effect. Neither names the part. Reproduced **24/24**. Buttons, autocomplete, `/rolls` and Keeper history distinguish them correctly.

**m2 — The improvement field still repeats bilingual text and lacks a talent tag.**  
`cocbot/ui/roll_text.py:101–110`

Declare Master of Disguise on Disguise 50, roll 23, open `/rolls roll:1` in bilingual mode. The improvement field repeats the talent name four times, nesting both translations inside each translation. The separate Talents field is correctly tagged and rendered once.

### Notes

- **n1 — Unavailable follow-up commands.** `data/pulp/talents.json:347,1160`, `data/pulp/tables.json:268`, `cocbot/pulp/service.py:477–484`. A Keeper's or outsider's personal hero is correctly told to edit their own resources. Following Resilient, Resourceful or Insane constitution instructions in that channel nevertheless produces a refusal directing them elsewhere. **36/36**. The redirect is usable.
- **n2 — Undeclared language reminder.** `cocbot/ui/pulp_text.py:248–250,360`. At skill 1, rolling 55 without declaring still emphasizes the conditional failure consequence despite meeting 75. Declaring correctly resolves it. The reminder is conditional, so this is less serious than the original GPT M1.
- **n3 — W11 sweep qualification.** `data/pulp/occupations.json:4487,6839`, `cocbot/ui/creation_text.py:79`. Two displayed occupation notes contain a seven-token match consisting of characteristic abbreviations, numbers and an alternative in a formula. The longest prose match in the talent and table files is six. Excluded `skills_as_printed` lists contain matches up to 16 tokens at `occupations.json:5673`. I found no evidence that list is displayed.
- **n4 — Manual checklist inconsistency.** `docs/MANUAL_TESTING.md:410–414`. Step 1 grants Insane strength, step 4 removes Power Lifter, and step 5 calls Insane strength unheld. Following the steps produces the localized wrong-subject refusal.

## 2. W1–W13 verdicts

| Item | Verdict | Evidence |
|---|---|---|
| W1 | CLOSED | 648 command cases across Scary, Shadow and Handy. No double offer. Independent 3,267-case monotonicity check passed. |
| W2 | CLOSED | 144 declared language cases, including all four GPT rows and Hard boundaries. Constitution and direction instructions retained. |
| W3 | PARTLY CLOSED | All requested choice controls and history rows distinguish parts. Applied receipts still ambiguous, m1. |
| W4 | CLOSED | 48 SAN/MP checks identified the correct person and stored Luck scope. |
| W5 | CLOSED | Standard campaign suggestions suppressed. Paid declarations absent without scope. Free choices retained. Documented affordability and dice-limit exceptions work. |
| W6 | CLOSED | Localized refusals with unchanged counts. Twenty-four 2,100-character declaration probes produced at most 155 characters. |
| W7 | CLOSED | 456 held insane-talent key/name payment lookups passed. English display names work in all three modes. |
| W8 | CLOSED | Cancel → Power Lifter correctly produces 25 with cleared content. Public and private Luck edits passed. |
| W9 | PARTLY CLOSED | Talent rows are tagged and rendered once. Separate improvement field remains defective, m2. |
| W10 | REOPENED | Replacement links, subject labels and declaration names fixed. Obsolete Keeper instructions remain, M1. |
| W11 | PARTLY CLOSED | No seven-word talent or table matches. Two displayed formula matches remain, n3. |
| W12 | CLOSED | Transactional recheck and replacing-insert source checks passed. The original direct-SQL exception remains outside the application guard. |
| W13 | PARTLY CLOSED | Required section 7 limits present. Manual checklist has n4. |

## 3. Execution and results

All commands used the supplied Python 3.12 environment, frozen working directory, bytecode disabled, dotenv loading disabled and a 240-second subprocess timeout. Databases were shared in-memory SQLite with separate connections and foreign keys enabled.

| Run | Result |
|---|---|
| `pytest -q -p no:cacheprovider --capture=sys --disable-warnings --tb=short` on T4, roll talents, T3, Discord play, roll Discord and talent parts | **133 passed, 1 deselected, 4,618 subtests passed** |
| Same on Pulp data, fix2, fix3 and hidden/English | **91 passed, 597 subtests passed** |
| Independent migration 104 → 105 | Only 105 applied, repeat empty, 12 schema objects unchanged, foreign-key check clean |
| Role/language reproduction matrix and additional controls | 1,167 rolls, 636 applies, 183 refusals, 456 payment lookups |
| Twelve 59-talent scenes | 168 roll details, 240 unauthorized detail attempts refused, 24 Keeper-history inspections |
| Before/after regression | 24 paired scenarios, 276 payloads per version, identical normalized digests |
| Book comparison | 4,527 JSON string values across four files |

The scenes reproduced the original ten-roll sequence, then added Shadow and Handy. Each original sequence produced twelve talent records, two roll-Luck spends and one talent payment. Luck went **50 → 28** in the correct scope. Campaign personal Luck stayed 50.

For the regression comparison I reversed the supplied diff in memory and verified all 15 affected runtime/data files against both diff blob hashes. Talent-free Pulp and standard 7e behavior matched.

**Discord limits:** no measured violation.

| Surface | Maximum | Limit |
|---|---:|---:|
| Content | 2,000 | 2,000 |
| Embed description / total | 3,705 / 3,737 | 4,096 / 6,000 |
| Field length / count | 445 / 6 | 1,024 / 25 |
| Button label | 79 | 80 |
| Components / rows / per row | 6 / 2 / 5 | 25 / 5 / 5 |
| Autocomplete name / value / count | 100 / 35 / 25 | 100 / 100 / 25 |

## 4. Coverage limits and denials

- Temporary-directory creation was denied by the read-only environment. I used in-memory fixtures. The directory-dependent migration test was deselected and its migration checks run independently.
- One PowerShell brace-expansion command was rejected by the parser. Rewritten successfully. No other access denials.
- I did not run the entire repository suite, exercise live Discord delivery, restart the bot or wait for real view expiry.
- No files changed, no bot started, no Discord connection, no secret file inspected.

**Recommended closing gate:** replay the three private corrections in M1 through the actual Keeper History button and require agreement with the player's final consequence status in every language.
