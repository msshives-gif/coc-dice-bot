# Closing review — screens

**Verdict: PARTLY CLOSED.** The original major finding is fixed, including both navigation sequences and their retries. I found no blocker, no major player-facing regression, and no case where an obsolete form successfully wrote its old values over another panel’s changes.

I found three minor issues and three notes. The most important remaining screen defect is a broken **Edit again** button after a stale specialization is discarded.

Reviewed `0afc292` against the frozen talent-only export `cffbd65`.

**All 955 distinct repository tests passed across partitioned runs, with 9,335 subtests.** I used in-memory database and filesystem fixtures, as explained below.

## 1. Closure assessment

| Item | Verdict | Evidence |
|---|---|---|
| X1 — Origin revision and discarded drafts | **PARTLY CLOSED** | Both original major reproductions pass, including retries. Naming queues, refunds, rearrangement, archetype points, previews, Review and occupation confirmations preserve the database. An obsolete interest-screen `last` selection survives the redraw. |
| X2 — Compare before validation | **PARTLY CLOSED** | All six published reproductions and the authored 21-case matrix pass. Invalid point-entry and specialization forms can still return validation errors before the stale warning. |
| X3 — Complete deletion confirmation | **CLOSED** | Ada → Grace reproduction passes. The refreshed embed identifies Grace and repeats the permanent-deletion warning. All 37 writing entry points returned embeds on stale refusal under both acknowledgement states. |
| X4 — Skill clearing and localized refusals | **CLOSED** | Serialized command and actual discord.py argument transformation accept omission. Zero retains the skill, omission removes it. English and Chinese number refusals pass. |
| X5 — Cancelled homebrew | **CLOSED** | Three cancellations leave zero catalogue rows. Confirmation creates one. Stale form and confirmation preserve the complete dump. Independent homebrew journey finished successfully. |
| X6 — Runtime writer guard | **PARTLY CLOSED** | Independently caught all ten previously missed SQL forms. A planted revision UPDATE affecting zero rows still satisfies the recorder. |
| X7 — Displacement and campaign membership | **CLOSED** | Same-scope displacement, join, approval, leave and removal are covered by passing tests. A pre-join resources form is refused and redrawn Keeper-managed. Two scope/navigation qualifications below. |
| X8 — Documentation | **PARTLY CLOSED** | Origin, bare revision numbers, no-op saves, homebrew and both manual reproductions are documented. The absolute promises about validation order and discarding old state exceed observed behaviour. |
| I1 — Preserve both sides of merge | **PARTLY CLOSED** | Both migration sequences and the Discord talent workflows pass. The service’s previous positional `channel_id` argument has changed meaning. |
| I2 — Talent writes and revision coverage | **CLOSED** | Personal paid declaration increments revision once. Campaign declaration, free application and automatic effects leave the personal revision unchanged. Talent awards/removals and roll spending are covered. |
| I3 — Play versus sheet screens | **CLOSED** | Actual `/check` followed by submitting the old characteristics form preserves Luck 40, warns, and reopens with 40. Free application leaves the editor current. |
| I4 — Combined suites | **CLOSED** | 955 distinct passing tests and 9,335 passing subtests across the runs below. No production code or test assertions changed. |
| I5 — Integrated documentation | **CLOSED** | The paid-declaration sentence is present in `docs/PULP.md:134-139`. The manual checklist includes the corresponding form test and both navigation sequences. No duplicate merged sections found. |

## 2. Findings

### Minor 1 — A stale interest redraw leaves a broken Edit again button

**Class:** Incomplete discard of carried specialization state.

**Locations:** `apps/discord_bot/creation_views.py:100-113,240-249,1543-1548,1582-1586,1609-1610`

**Reproduction**

1. Create an Antiquarian and give Survival (Raft) zero interest points through its naming form.
2. Leave the resulting interest screen open in A.
3. In B, edit the biography.
4. In A, press **Add skill**, then **Back**, then **Edit Survival (Raft) again**.
5. Enter 12.
6. After the stale refusal, press the offered Edit again button and enter 12 again.

Observed through discord.py’s component and modal dispatch:

```text
First submission: stale warning
Database dump unchanged: True
Redrawn last: survival__raft
Redrawn selected: None
Button: Edit Survival  Raft again
Modal title: survival__raft = 10
Retry: ⚠️ Unknown skill 'survival__raft'.
Stored points: {}
```

A second reproduction starts with Raft holding 10 points. B removes its last allocation, then A submits its old Edit form. The same broken retry appears.

The redraw drops `named_specs` but preserves `last`. The resulting button refers to a specialization that no longer exists.

**Control:** Without an intervening change, the zero-point Add skill → Back → Edit again sequence successfully saves 12. A removed ordinary skill, Listen, also remains editable because its definition still exists.

**Recommendation:** Discard or revalidate `last` on stale redraw. A carried specialization without a current definition should leave no Edit again button.

### Minor 2 — Invalid form input can precede the stale warning

**Class:** Callback validation bypasses revision comparison.

**Locations:** `apps/discord_bot/creation_views.py:830-840,1342-1356,1644-1663` and `apps/discord_bot/pulp_creation_views.py:567-581`

**Reproduction**

1. Open an Antiquarian’s occupation points form in A.
2. In B, allocate 15 occupation points to Appraise.
3. In the original form in A, enter `abc` for Appraise and submit.

Observed:

```text
Nothing was saved:
❌ Appraise: “abc” is not a whole number.

Stale warnings: 0
Returned revision: 4
Stored revision: 4
Database dump unchanged: True
```

I reproduced the same precedence in seven paths.

| Obsolete form | Response received |
|---|---|
| Occupation points | Appraise number error |
| Edit one skill | Appraise number error |
| Interest screen Edit | Listen number error |
| Interest picker | Listen number error |
| Interest naming | Survival (Raft) number error |
| Archetype points | Climb number error |
| Specialization naming with whitespace | Type a name for the specialization |

The interest-naming case returned a screen still carrying revision 4 while storage was already at 5.

No obsolete values were saved. This is a narrower gap than the original Minor 1, but it directly contradicts the unconditional wording in `docs/PULP.md:144-148`.

**Recommendation:** Compare the parent revision before returning form-level validation failures, or narrow the documented guarantee to valid submissions reaching a writer.

### Minor 3 — The talent merge changes an existing positional service argument

**Class:** Service interface compatibility regression.

**Locations:** `cocbot/pulp/service.py:368-378`, comparison copy `cocbot/pulp/service.py:360-361`, and `tests/test_lane_r.py:302-303`.

The comparison copy’s sixth application argument to `add_talent` was `channel_id`. The merged version inserts `expect_rev` before it.

**Reproduction**

Use the Pulp Discord fixture, join the Masks campaign, and call:

```python
svc.add_talent(
    ALICE, ada_id, "Mythos Knowledge", "pulp", "award", TABLE
)
```

| Export | Observed result |
|---|---|
| `cffbd65` | Award succeeds. Campaign `Masks`, SAN 45 → 45, talent stored. |
| `0afc292` | `StaleScreen` comparing channel ID `700000000000000001` against revision 5. No talent stored. |

The keyword control, `channel_id=TABLE`, succeeds identically in both copies.

I compared positional parameter sequences across both exports’ `apps/` and `cocbot/` Python functions. This was the only existing positional sequence that changed.

The actual Discord caller at `apps/discord_bot/pulp_cog.py:308-310` uses the keyword, so I found no player-facing failure here. That limits the severity.

**Recommendation:** Preserve the old argument position and pass `expect_rev` by keyword in the new driver.

### Note 1 — The runtime guard recognizes an attempted revision UPDATE

**Class:** Instrumentation verifies statement preparation without establishing that a revision moved.

**Location:** `tests/test_lane_r.py:383-397,413-430`.

I compiled a planted function under the listed `InvestigatorService.update_bio` identity and ran it through `RuntimeGuardTests.run_recorded`.

```python
conn.execute(
    "UPDATE investigators SET rev=rev+1 WHERE investigator_id=-1"
)
conn.execute("UPDATE investigators SET notes='changed'")
```

Observed:

```text
Before revision: 1
After: (1, 'changed')
Recorder problems: []
```

`UPDATE investigators SET rev=rev WHERE 0` produced the same result.

SQLite’s authorizer sees an UPDATE targeting `rev`. It does not establish that the intended investigator’s revision actually changed.

The ordinary writer tests provide a separate increment check and all passed. I found no production writer exploiting this gap.

### Note 2 — A pre-join editor can still open a personal resources form inside the campaign

**Class:** Permission-dependent navigation uses old button availability and freshly read values.

**Location:** `apps/discord_bot/views.py:365-369,498-499,547-554`.

**Reproduction**

1. Open a ready investigator’s editor in the future campaign channel. Personal Luck is 50.
2. Join that campaign with the investigator.
3. Press **HP·MP·SAN** on the original editor.
4. Enter Luck 33 and submit.

```text
Original editor revision: 3
Revision after join: 4
New modal revision: 4
Personal Luck after submission: 33
Campaign Luck after submission: 50
Stale warnings: 0
Refreshed resources button disabled: True
```

Opening Archive confirmation from the obsolete editor also produced a newly drawn editor carrying `in_campaign=False` with the resources button enabled.

The form reads fresh personal values, so this does not overwrite an obsolete prefilled value. Campaign resources remain untouched. Still, navigation from that editor offers a control the current campaign sheet disables.

**Control:** Opening the resources form *before* joining and submitting it afterwards correctly produces the stale warning, preserves the dump and redraws the Keeper-managed editor.

### Note 3 — Effective active status can change without displacement in the same storage scope

**Class:** Global-default fallback versus server-specific selection.

**Location:** `cocbot/characters/service.py:271-290,859-870`.

1. Make A globally active and clear the server-specific selection.
2. Open A’s editor in the server.
3. Select B specifically for that server.
4. Press Make active on A’s old editor.

Observed:

```text
Effective active before: A
A revision before: 4
Effective active after server override: B
A revision after: 4
Old A editor presses Make active: succeeds without warning
```

The original same-guild displacement reproduction is fixed. This case changes which selection wins while retaining A’s global selection row. It does not escape a write to A’s stored rows.

I would describe the displacement guarantee as applying to replacement in the same selection scope.

## 3. One-panel journeys

I drove registered slash-command callbacks, actual Discord components and modal submissions with simulated interactions, using the frozen code and separate SQLite databases.

| Journey | Responses through Finish | Through finished-sheet forms | Result | False warnings |
|---|---:|---:|---|---:|
| Standard 7e Antiquarian | 75 | 88 | Ready, creation validated | 0 |
| Pulp Adventurer / Archaeologist | 88 | 101 | Ready, creation validated | 0 |
| Ruleset-switch and Glassblower homebrew | 53 | 55 including archive | Ready, then archived | 0 |

The two principal journeys exercised forward and backward navigation, occupation searches, skill categories, occupation choices, specialization names, allocation pages, point-entry modes, individual skill edits, interest management, removal and re-entry, Review and Finish.

The Pulp journey included Low Pulp HP toggles, talent allowance, Adventurer with DEX, Power Lifter, Master of Disguise and Pilot (Zeppelin) archetype points.

Supplementary runs covered Rearrange reset and save, both ruleset switches, switching cancellation, Keep and Re-roll, random talents, Artist’s formula selection, homebrew cancellation and confirmation, two-family naming, listed specialization selection, both reconciliation actions, basic Finish in both rulesets, zero-unspent Finish, archive, restore and permanent deletion.

### Every warning in the main finished-character journeys

After each separate command or play action, I pressed **Make active** on the editor that had been open beforehand. Each expected refusal was checked against the complete database dump, then retried.

| Intervening action | Standard | Pulp |
|---|---:|---:|
| `/character skill` set 30 | 1 | 1 |
| Set the value to zero | 1 | 1 |
| Omit the value to clear | 1 | 1 |
| Paid Master of Disguise declaration | — | 1 |
| Ordinary roll or free Power Lifter application | 0 | 0 |
| Spend 19 Luck | 1 | 1 |
| Scratch | — | 1 |
| Recover Luck | — | 1 |
| Heal | — | 1 |
| Award Keen Vision | — | 1 |
| Remove Keen Vision | — | 1 |
| Join campaign | 1 | 1 |
| **Total expected warnings** | **5** | **11** |

All 16 warnings were justified. All 16 refused attempts left the database unchanged. All 16 retries succeeded.

The English warning was:

> ⚠️ This screen was out of date: the investigator was changed from another panel or command after it was drawn. Nothing was saved. This is the screen as it is now; check it and try again.

The Chinese warning was:

> ⚠️ 此界面已过期：绘制后，调查员已在其他面板或指令中被修改。未保存任何内容。以下为当前的界面；请核对后重试。

Both explain the refusal and the refreshed screen. Neither identifies the specific intervening operation. The changed Luck and campaign controls were visible on the refreshed sheet. I consider that adequate for ordinary play.

## 4. Earlier reproductions and two-panel results

### GPT Major 1 A — Accountant

Both orderings passed through actual component dispatch.

| Sequence | Stale attempt | Retry |
|---|---|---|
| B saves Medicine, then A navigates to Physical and ticks Climb | Refused. Medicine remains saved and becomes the entire draft. | Medicine and Climb saved. |
| A navigates to Physical, then B saves Medicine, then A ticks Climb | Same refusal and clean redraw. | Medicine and Climb saved. |

The first sequence retained revision 4 during navigation while storage had revision 5. The refusal returned revision 5. The retry saved at revision 6.

### GPT Major 1 B — Rearrange

Both orderings also passed.

| Characteristic | Original | B saves | A refused | A retries |
|---|---:|---:|---:|---:|
| STR | 65 | 40 | 40 | 40 |
| APP | 40 | 65 | 65 | 65 |
| CON | 70 | 70 | 70 | 75 |
| DEX | 75 | 75 | 75 | 70 |

B’s swap survives both the stale submission and the eventual successful retry.

### GPT Minor 1 — Six published cases

| Original screen | Change elsewhere | Current result |
|---|---|---|
| Talents, allowance two | Lower allowance to zero | Stale warning and current redraw |
| Pulp options | Switch to standard | Stale warning and current sheet |
| Artist formula | Change to Accountant | Stale warning and current allocation screen |
| Review reconciliation | Discard Appraise | Stale warning and current Review |
| Resources, HP 12 | Lower maximum HP to 6 | Stale warning and refreshed sheet |
| Confirm archive | Archive elsewhere | Stale warning and archived sheet |

All six preserved their full dumps. The authored 21-case matrix passed in full. The earlier report does not enumerate its remaining fifteen cases, so exact identity with that unpublished matrix cannot be established.

### GPT Minors 2–4

- **Deletion:** The refreshed embed is titled **Grace** and says “Permanently delete **Grace** and all their skills? This cannot be undone.” The next confirmation deletes Grace.
- **Skill clearing:** Discord command serialization reports integer type 4, `required=False`, minimum 0 and maximum 200. The library transforms omission into `None`. Zero remains stored, while omission removes the specialization and produces a localized receipt.
- **Number refusals:** The original English viewer / Chinese input / 201 and Chinese viewer / English input / `abc` cases pass, together with the additional range, whole-number and Mythos cases.

### Additional navigation and retry checks

| State carried by A | Result after B changes the investigator |
|---|---|
| Two-family Doctor naming queue | Refused, Arabic discarded, B’s History retained, fresh naming succeeds |
| Pending occupation refund | Refused, French retained, retry shows current 33-point refund |
| Interest removal | Refused, 33 retained, confirmation dropped, fresh removal succeeds |
| Interest specialization naming | Refused, B’s Listen points retained, fresh naming succeeds |
| Zero-point carried specialization | Refused, broken Edit again button remains — Minor 1 |
| Archetype specialization and Back | Refused, Zeppelin discarded, fresh naming and allocation succeed |
| Archetype preview | Refused, B’s archetype retained, fresh selection succeeds |
| Review’s unspent confirmation | Refused, current budget shown, fresh confirmation succeeds |
| Occupation and homebrew confirmations | Refused, pending values dropped, fresh confirmation succeeds |
| Talent step navigation | Current choices reread, subsequent selection retains B’s talent |
| Roll, archive and ruleset confirmations | Refused, current redraw and retry succeed |

The independent navigation matrix contained 14 principal cases, of which 13 required a stale refusal. The remaining case was fresh talent navigation. All 14 passed. The carried-specialization defect was reproduced separately.

I also reran all 37 authored writing entry points under both interaction acknowledgement conditions.

```text
Unanswered interactions: 37/37 passed
Already answered interactions: 37/37 passed
Unchanged complete dumps: 74/74
Current revision and complete embed: 74/74
```

## 5. Talent integration comparison

I ran the same seeded scenario against both frozen exports in English and Chinese, both personally and in a campaign.

1. Declare Master of Disguise on Disguise 50, rolling 73 and 23.
2. Pay 10 Luck.
3. Roll STR 60 and obtain 99.
4. Apply Power Lifter, producing a linked replacement roll of 79.
5. Spend 19 Luck on the replacement to reach 60.
6. Read the three roll details, recent `/rolls`, talent rows and Keeper history.

| Personal state | Luck | Revision in `0afc292` |
|---|---:|---:|
| Before declaration | 50 | 7 |
| After declaration | 40 | 8 |
| After free application | 40 | 8 |
| After Luck spend | 21 | 9 |

In the campaign case, the personal sheet remained at Luck 50 and revision 11 throughout the declaration, application and spend.

The replacement linked roll 3 to roll 2 personally and roll 6 to roll 5 in the campaign. Both Keeper histories contained the declaration and application.

After normalizing timestamps, the serialized message and history comparisons matched across exports.

| Language | Matching SHA-256 prefix |
|---|---|
| English | `a1785eb6e731b43c` |
| Chinese | `5aa6daaf4ac6738e` |

The Discord talent behaviour is preserved. The positional Python service regression is described separately in Minor 3.

## 6. Discord limits

I measured the drivers’ rendered controls and embeds, plus an additional English, Chinese and bilingual sweep covering 441 embeds, 441 views and 1,524 modals.

| Measurement | Largest observed | Limit |
|---|---:|---:|
| Button label | 57 | 80 |
| Select label | 61 | 100 |
| Select value | 24 | 100 |
| Options | 25 | 25 |
| Rows | 5 | 5 |
| Row width | 5 | 5 |
| Modal title | 37 | 45 |
| Input label | 44 | 45 |
| Embed description | 2,575 | 4,096 |
| Embed field | 638 | 1,024 |
| Embed total | 3,345 | 6,000 |

**No measured violation.** This is bounded rendering coverage. I did not reproduce the already documented extreme bilingual Review case.

## 7. Execution receipts

Python 3.12.15, discord.py 2.7.1. Python ran with bytecode generation and dotenv loading disabled.

I ran inline Python drivers from the supplied interpreter with the frozen export as the working directory. The pytest invocations used:

```text
python -B -
pytest.main(["-s", "-q", "-p", "no:cacheprovider",
             "--disable-warnings", ...])
```

The first partition covered `test_lane_r`, `test_lane_f`, `test_lane_g`, `test_discord_layer`, `test_creation_flow_ui`, `test_arrangement`, `test_specializations`, the three Pulp Discord files and all five talent files.

```text
384 passed, 4 deselected, 52 warnings, 6125 subtests passed in 43.59s
```

The remaining 29 test files, excluding concurrent Luck spends:

```text
566 passed, 1 deselected, 52 warnings, 3210 subtests passed in 25.58s
```

Six targeted migration tests, including the three migration cases excluded from the first partition:

```text
6 passed, 146 deselected, 1 warning in 0.83s
```

The planted-source guard test and concurrent Luck spends:

```text
2 passed, 105 deselected, 1 warning in 1.19s
```

Three migration tests overlap the second partition. Removing that overlap gives **955 distinct passing tests and 9,335 passing subtests**, matching the integration report’s expected census.

The SQLite fixtures used shared in-memory databases with distinct identifiers. I used SQLite’s in-memory `memdb` VFS for the concurrent-spend test. Migration directory copies, temporary catalogue files and the planted-source fixture were represented in memory.

An initial concurrency-adapter run failed because the adapter omitted `sqlite3.Row` on the fixture connection. Correcting that adapter produced the passing result above.

Additional independent checks included:

- All ten original planted SQL spellings, caught by the runtime recorder.
- Two zero-row revision-update plants, missed by the recorder.
- Positional parameter comparison across both exports.
- Real Discord argument transformation for skill clearing.
- Full-database dump comparisons and interaction-dispatch drivers.
- Direct comparison of the supplied diffs, merged functions and documentation.

## 8. Uncovered work and denials

- No live Discord interaction, bot startup or external connection.
- No disk-backed, unmodified single-process full-suite invocation. All repository test identities ran through the partitioned in-memory harness.
- No exhaustive catalogue permutation or independent fault injection at every SQL statement.
- No interleaved bot processes. The repository’s concurrent Luck-spend test did run.
- The earlier reviewer’s unpublished fifteen state-change cases could not be reconstructed exactly.
- Earlier Opus NOTE-7’s pre-existing transaction-ownership and migration-crash concerns were outside this screen review.
- **One command-form restriction:** PowerShell Constrained Language Mode refused construction of a UTF-8 encoding object. I removed that expression and continued using the Python interpreter’s encoding setting. No access or escalation request was denied.
- No files changed in either frozen export or the project. No `.env` file was accessed.

**Recommendation:** Close the original lost-update major and the published validation reproductions. Keep the screen work partly open for the carried-specialization redraw and validation-order gaps. Preserve the old positional `add_talent` interface before declaring the integration fully closed.
