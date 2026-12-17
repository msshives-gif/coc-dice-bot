# Lane T5 — FAILED

**All 24 gameplay reproductions passed.** One minor finding meets the gate’s explicit criterion for tests that derive expectations from production code. No gameplay finding.

## 1. Gate evidence

Results were consistent across English, Chinese and bilingual mode.

| Reproduction | Player’s final message | Keeper’s History | Agree |
|---|---|---|---|
| M1 Accuracy | Four applies, 55 → 50, consequence cleared | #1–4 each retain 95 and name their replacement. #5 retains 55 and names Rapid Fire. No instruction on any roll. | Yes |
| M1 Intimidating | Scary makes 40 meet Regular | #1 Hard 40 replaced by #2. #2 Regular 40 names Scary and #1. Neither instructs. | Yes |
| M1 Vision | 32 → 25 meets Hard | #1 retains 32 and the declaration, with no instruction. | Yes |
| M1 Language 70 | 78 → 70 meets 75 | #1 retains 78 failure and the declaration, with no instruction. | Yes |
| m1 Beady Eye | 85 → 75 → 25. Both applied lines name their parts. | #1 replaced by #2, #2 names melee and replacement #3, #3 names small target. | Yes |
| m2 Disguise | 23, improvement denied, tagged talent named once | #1 records 23 Hard and the tagged declaration. | Yes |
| n2 Language 1 | 55 fails the skill. Plain conditional reminder, no warning. | #1 records 55 failure without a talent instruction. | Yes |
| F1 Language 80 | 78 → 40 meets 75, explicitly cleared | #1 retains 78 success and the declaration, with no instruction. | Yes |

The Accuracy intermediate checks also passed. Before Luck, only the current replacement carried the consequence.

**Many-talent scene:** Replayed with all 59 talents in all three languages. Ten rolls, twelve talent records, two roll-Luck spends and one talent payment. Campaign Luck went 50 → 28. Personal Luck stayed 50.

I read every displayed History entry. Rolls #1–5 covered Accuracy, #6–7 Scary, #8 Vision, #9 Disguise and #10 declared Language 80 rolling 78. Only #10 required intervention, correctly tagged Manual and judged against 75. No false, missing or untagged instruction.

| Discord surface | Maximum observed | Limit |
|---|---:|---:|
| Content | 118 | 2,000 |
| Embed description | 3,707 | 4,096 |
| Field value | 434 | 1,024 |
| Embed total | 3,739 | 6,000 |
| Button label | 79 | 80 |

## 2. Y1–Y7

| Item | Verdict | Evidence |
|---|---|---|
| Y1 | CLOSED | All corrections agree, including intermediate replacements and standing failures. |
| Y2 | CLOSED | Undeclared 55 against 75 has no failure emphasis. |
| Y3 | CLOSED | Applied receipts and History distinguish both Beady Eye parts. |
| Y4 | CLOSED | Improvement reason appears once with its Auto tag. |
| Y5 | CLOSED | Field absent across data JSON, including 22 archetypes and 68 occupations. Structured-list tests pass. |
| Y6 | PARTLY CLOSED | Runtime behavior correct. The test does not independently enforce 40. |
| Y7 | CLOSED | Checklist sequence corrected and both accepted limits documented. |

## 3. Finding

**Minor — Production-derived test expectations.** `tests/test_pulp_talents_t5.py:77–82,114–115,244–249,387–395`.

I changed `LABEL_MAX` to 41 in memory and made `talent_display()` return `WRONG` for Night Vision and Master of Disguise. The loader accepted a 41-character label, and the improvement field visibly named `WRONG`.

**The entire new test file still passed — 11 tests, 267 subtests.** Changing the limit to 39 also passed its boundary test. Separately, forcing every tag to Manual left the Y1 agreement walk green.

Use authored 40/41 boundary cases, expected display names from authored data, and independently specified tag expectations. The consequence decisions themselves are independently authored.

## 4. Execution and limits

- Frozen export `199880e`, supplied Python 3.12, bytecode and dotenv loading disabled, shared in-memory SQLite.
- Actual `/check`, talent and Luck callbacks, `/rolls`, `/keeper panel` and History button.
- Seven targeted test files — **158 passed, 1 deselected, 5,121 subtests passed**.
- T5 independently — **11 passed, 267 subtests passed**, before and after the combined mutations.
- Did not run the full suite, directory-dependent migration test, live Discord delivery or a book comparison.
- **Denials:** PowerShell constrained language rejected setting console output encoding. Removed that operation and continued successfully. No other denials.
- No files changed, bot started or Discord connection made.
