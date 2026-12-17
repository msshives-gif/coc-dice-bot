# Lane G closing review — screens

**Verdict: partly closed.** No blocker. One major, three minor findings and two notes. All six requested earlier reproductions now pass their exact sequences. Four complete creation journeys finished successfully.

## 1. Closure

| Item | Verdict | Evidence |
|---|---|---|
| G1 | **CLOSED** | All 82 authored census rows pass. Reserved variants refused, dotless `ıstanbul` preserved and rolled correctly. |
| G2 | **PARTLY CLOSED** | Ordinary two-panel refunds and Finish work. A ruleset change bypasses the Finish confirmation. |
| G3 | **PARTLY CLOSED** | Direct Edit again works after `abc`, `0`, `999` and removal. Add skill → Back loses the carried definition. |
| G4 | **PARTLY CLOSED** | Save disabled on both naming screens. Back still permits a partial save. |
| G5 | **PARTLY CLOSED** | All requested successful receipts, sheets and check titles correct. Retry navigation and one refusal lose display identity. |
| G6 | **CLOSED** | All four legacy families accept 40 → 30, refuse 35 and allow clearing through the sheet form. |
| G7 | **PARTLY CLOSED** | Migration comment and four accepted-limit checklist entries present. Documentation overstates Back and confirmation behavior. |

## 2. Findings

### Major — stale Finish completes an unchecked sheet

`cocbot/characters/service.py:649–672`, `apps/discord_bot/creation_views.py:1711–1722`

1. Create a Pulp Adventurer / Archaeologist, complete choices and spend 40 Credit Rating.
2. Panel A opens **Confirm: finish and lose 520 points**.
3. Panel B switches to standard 7e, clearing the occupation, and enters characteristics again.
4. Confirm in A.

The investigator becomes `ready`, `creation_validated=False`. The receipt claims occupation checks passed. Both `/character creation` and `/character occupation` subsequently refuse because the investigator is no longer a draft.

Reproduced in English and Chinese, including against the reconstructed pre-G code. The expectation check is inside `if inv.occupation_id`, so it is skipped entirely.

### Minor — Edit again breaks after visiting the picker

`apps/discord_bot/creation_views.py:1351–1355,1486–1491,1524–1526`

Name Survival (Raft) with zero points. Press **Add skill → Back → Edit again → 12**.

The button becomes `Edit Survival  Raft again`, the modal title becomes `survival__raft = 10`, and submission returns `Unknown skill 'survival__raft'`. No points saved. Reproduced under both rulesets and all three language modes.

The builder's disclosed cross-panel variant also reproduces. Open Lore (Dream)'s overview edit form, remove its last allocation elsewhere, then submit the original form.

### Minor — Back retains half the multi-family selection

`apps/discord_bot/creation_views.py:577–580,824–835,851–854`

Doctor → unrestricted two-skill group → Knowledge → tick Language and Lore → name Arabic → Back.

The picker displays `Selected (1/2): Language (Arabic)` and enables Save. Pressing it persists `(6,0) = language_foreign__arabic` alone. The new test at `tests/test_lane_g.py:368–372` checks immediately after Back, before this offered save.

### Minor — English refusal uses the input language

`cocbot/characters/service.py:587–592`, `apps/discord_bot/views.py:110–115`

On an English occupation draft holding Language (french), submit `/character skill` with `外语 (french)` and 45. The English refusal ends `外语 (french) was not changed.` The sheet correctly says `Language (french)`.

### Notes

- **Transaction boundary.** `cocbot/occupations/service.py:530–535,553–564` and `cocbot/characters/service.py:652–670`. Injecting a second connection's 10 → 33 change at the first connection's SQLite `BEGIN` allowed removal of 33 while reporting 10 → 0. Finish similarly accepted a changed budget. Both expectation reads precede the transaction. I established no ordinary single-process Discord interleaving.
- **Documentation.** `docs/PULP.md:80–81,89–90,118–123` overstates Back, confirmations and legacy family rolls. After lowering a legacy family to 30, `/check` rolls against 30. `docs/MANUAL_TESTING.md:239–247` still expects capitalized French after typing `french`.

## 3. Execution and receipts

Python 3.12.15, discord.py 2.7.1, bytecode disabled, dotenv loading disabled, shared-memory SQLite. All commands bounded within 245 seconds.

```text
pytest -s -q -p no:cacheprovider --tb=short --disable-warnings
  tests/test_lane_g.py tests/test_lane_f.py
  tests/test_specializations.py tests/test_creation_flow_ui.py
  tests/test_pulp_discord_creation.py

103 passed, 50 warnings, 699 subtests passed in 8.09s
```

Independent `python -B` interaction drivers recorded **1,168 responses, 1,092 titles, 294 receipts, 64 successful checks and 40 naming refusals** across four principal journeys. All 472 expected-state checks passed.

| Reproduction | Observed result |
|---|---|
| F-M1 | Own/Foreign variants refused. Dotless-i specialization rolls at 6. |
| F-M2 | Stale 10-point removal preserves 33 and requests confirmation again. |
| F-m1 | Direct retry saves 12 after every refused or zero entry. |
| F-m2 | Both naming screens disable Save. Completing both saves Arabic and UFO. |
| F-m3 | Archetype removal names Aircraft 30 and 法语 20. Allocate names Raft. Viewer-language sheets and check titles correct. |
| Opus m2 | Dream and 梦境 retain their names on all 24 removal receipts across three paths. |

Both English and Chinese journeys finished with `法语1` holding 27 occupation and 3 interest points. Stale Finish refreshed **373 → 363** for standard and **453 → 443** for Pulp. All tested spellings of Ancient-Gréek reached 63.

**Discord limits:** No violations across measured screens, including supplementary probes.

| Measurement | Maximum / limit |
|---|---:|
| Button | 73 / 80 |
| Select label / value | 61 / 100, 35 / 100 |
| Options | 25 / 25 |
| Rows / width | 5 / 5 |
| Modal title / input label | 35 / 45, 40 / 45 |
| Embed description / field / total | 1,075 / 4,096, 572 / 1,024, 1,812 / 6,000 |

**No-family control:** Reversed the supplied diff in memory and verified all nine production Python files against their Git blob prefixes. Accountant's 22 responses per language matched before and after, excluding generated component IDs. Accounting 25, Credit Rating 40, Listen 28 in every run.

## 4. Coverage and denials

No full-suite run, live Discord rendering, filesystem locking or talent audit. Migration testing used virtual staging of the 19 frozen migrations through 103.

**Denials: none.** No files changed, no bot started, no network connection and no background jobs left running.
