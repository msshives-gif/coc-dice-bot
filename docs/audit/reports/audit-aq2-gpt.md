# Lane R review — screens

**Verdict: partly closed.** One major finding, four minor findings, no blocker. The original unchecked-Finish defect is fixed. Both ordinary creation journeys completed without false stale-screen refusals and matched the before copy.

The remaining major concerns how a screen preserves an old selection while acquiring a newer revision during navigation.

Reviewed `fb39810` against `9f1126c`, using the supplied frozen exports.

## 1. Findings

### Major 1 — Navigation gives stale selections a current revision

**Class** — A screen carries values inherited from an earlier revision into a newly drawn screen, which can then save them over another panel's changes.

**Invariant** — The revision accompanying a save must cover the values being saved. Refreshing a screen must not turn an obsolete, previously saved value into a new unsaved edit.

`apps/discord_bot/creation_views.py:134–138,215–222,545,619–650,682–688`  
`apps/discord_bot/arrange_views.py:79–81,112–128,141–156`

**Reproduction A — occupation choices**

1. Create a standard Accountant. In the two-skill group, select History and press **Save choices**. Leave panel A open. History is saved and Save is disabled.
2. In panel B, replace History with Medicine and save.
3. In A, choose the Physical category.
4. Tick Climb.

Observed through discord.py's actual component dispatch:

```text
A initial revision 4    saved=('history',)  draft=('history',)
B saves revision 5      picks=medicine
A navigates revision 5  saved=('medicine',) draft=('history',)
A saves revision 6      picks=history,climb
Stale warnings = 0
```

The player sees Medicine in the occupation summary but History as an unsaved selection. Ticking Climb automatically saves History and Climb. **Medicine disappears**, although the player in A never selected History again.

There is a related failure on the explicit stale redraw. If A navigates *before* B changes the picks, A's first Climb selection correctly receives the warning. The refreshed screen still carries History as its draft. Retrying Climb drops Medicine.

**Reproduction B — Rearrange**

1. Open Rearrange in A and B on the same rolled sheet.
2. B swaps STR and APP and saves.
3. A swaps CON and DEX, then presses Save.

| Characteristic | Originally | After B | After A |
|---|---:|---:|---:|
| STR | 65 | 40 | 65 |
| APP | 40 | 65 | 40 |
| CON | 70 | 70 | 75 |
| DEX | 75 | 75 | 70 |

A's swap acquires revision 3 from B while retaining A's old arrangement. Save proceeds at revision 3. The receipt reports all four changes. No stale warning appears.

Both sequences also reproduce on the before copy. They are existing lost-update paths that this change leaves open.

**Control:** Preparing A's swap before B saves and then pressing Save directly in A works correctly. The stale attempt changes nothing, and the redrawn arrangement preserves B's swap.

**Recommended repair:** Keep track of the revision from which the editable selection originated. If that revision changes during navigation, rebuild inherited selections from current storage. In particular, distinguish an actual unsaved player edit from an unchanged copy of previously saved values.

### Minor 1 — State-dependent validation bypasses the stale response

**Invariant** — When another panel has changed the investigator, a writing interaction should explain that change and replace the obsolete screen.

`cocbot/characters/service.py:352–353,485–487,684–702,766–770`  
`cocbot/occupations/service.py:800–812,827–846`  
`cocbot/pulp/service.py:307–328`  
`apps/discord_bot/pulp_creation_views.py:699–725`

Several writers validate the investigator's new state before reaching `touch`. Other callbacks perform their own checks first.

Reproduced examples:

| Panel A left open | Change in B | What A receives |
|---|---|---|
| Talents, two allowed | Lower allowance to zero | “At most 0 talents may be chosen.” |
| Pulp options | Switch to standard | “Only Pulp heroes have archetypes and talents.” |
| Artist formula selection | Change to Accountant | “Accountant lets you choose from —.” |
| Review reconciliation | Discard the manual Appraise value | “Appraise has no hand-entered value.” |
| Resources form, HP 12 | Lower maximum HP to 6 | “HP must be between 0 and 6 (got 12).” |
| Confirm archive | Archive elsewhere | A success receipt saying Ada was archived |

The original controls remain available in cases where they no longer apply. A player can repeatedly receive an error from the same obsolete panel.

In a separate 21-case state-change matrix, all 21 preserved the database. Eight delivered the expected stale response and redraw. Thirteen did not, including one choice selection that became a draft without saving.

I rank this minor because the tested first attempts preserved the data.

### Minor 2 — A refreshed permanent-deletion confirmation loses the investigator's identity

**Invariant** — A destructive confirmation must identify what the next press will permanently delete.

`apps/discord_bot/characters_cog.py:237–251`  
`apps/discord_bot/views.py:128–148,650–665`

1. Archive Ada and open `/character delete Ada`.
2. Elsewhere restore Ada, rename her Grace and archive her again.
3. Press the original deletion confirmation.

The first press correctly saves nothing. However, the refreshed message contains only the generic stale warning and **Delete permanently / Cancel**. There is no embed, no investigator name and no original deletion warning.

The next press deletes Grace. I verified the row was removed.

The revision is current, but the player has lost the identifying information needed to confirm responsibly.

### Minor 3 — The blank `/character skill` removal is unreachable from Discord

**Invariant** — The R5d removal receipt must be obtainable through the player-facing command.

`apps/discord_bot/characters_cog.py:193–211`  
`tests/test_lane_r.py:976–986`

The command still declares `value` as a required integer.

I inspected the serialized Discord command and invoked the library's argument transformation:

```text
value: type=4, required=True, min_value=0, max_value=200
Omitted value: CommandSignatureMismatch
```

Setting `Language (French)` to zero retains the specialization with value zero. Calling the Python callback directly with `None`, as the new test does, removes it and produces:

```text
📚 **Ada**: Language (French) = **None**
```

The stored spelling is now recovered correctly. A real player cannot reach this receipt using a blank slash-command value. The sheet's Skill form does support clearing it.

The required argument predates this change.

### Minor 4 — Skill-form number errors still use the input language

**Invariant** — R5c requires a refusal to name the skill in the viewer's language.

`cocbot/characters/service.py:183–198,630–645`

With Language (French) stored:

- English viewer, entering `外语 (French)` and `201` receives “外语 (French) must be between 0 and 200 (got 201).”
- Chinese viewer, entering `Language (French)` and `abc` receives “Language (French) must be a whole number (got 'abc').”

`parse_int` receives `sd.display_name` before the new localized specialization name is constructed.

The occupation-creation refusal tested by the builder works in both languages. This is a separate refusal path.

## 2. R1–R7 assessment

| Item | Verdict | Evidence |
|---|---|---|
| R1 Storage | **Done** | Migration 106 preserved an existing investigator and added `INTEGER NOT NULL DEFAULT 0`. Model and repository read the revision. |
| R2 Writers | **Partly** | All 41 successful writer traces had one revision update as their first write and one commit. Wrong revisions can encounter state-dependent refusals before `touch`. |
| R3 Screens | **Partly** | All listed writers pass the ordinary stale test. Major 1 and minors 1–2 prevent closure. |
| R4 Existing expectations | **Done** | Existing choice, removal and unspent-point checks remain. The revision comparison precedes those checks in their writing paths. |
| R5 Small screen items | **Partly** | Edit again and Back passed. The tested creation refusal is localized. Number-validation refusals and the actual slash-command removal remain open. |
| R6 Homebrew | **Done** | Confirm, cancel, picks-only, points-only, combined progress and stale submissions behaved correctly. |
| R7 Documentation | **Partly** | Requested sections and spelling corrections are present. `docs/PULP.md:122–141,488–490` overstates the universal stale response and redraw. |

## 3. Screen census

The builder's `SCREENS` dictionary actually contains **36 entries**, covering the census's 35 rows B2–B36. B3 is split into two characteristics forms.

| Screen family | Entries |
|---|---:|
| Sheet forms | 5 |
| Editor actions and permanent deletion | 5 |
| Rearrange | 1 |
| Occupation and homebrew | 3 |
| Choices and choice specialization | 4 |
| Interest naming | 1 |
| Allocation, interest editing and removal | 5 |
| Review | 2 |
| Archetype | 4 |
| Talent selection and random talents | 2 |
| Archetype points | 1 |
| Pulp options | 2 |
| Ruleset switch | 1 |
| **Total** | **36** |

I found no additional independent investigator-writing callback missing from this grouping.

The table does omit distinct routes through shared callbacks. I exercised nine additional variants, including selecting a listed specialization, interest forms from different parent screens, Convert, homebrew with progress, single-click Roll and the occupation points form. I also separately exercised zero-unspent Finish and the homebrew confirmation.

The census's important omission is **sequences that carry editable state through an intervening navigation or redraw**. Testing each writing callback once does not detect Major 1.

## 4. Execution and receipts

Python 3.12.15, discord.py 2.7.1. Bytecode and dotenv loading disabled. SQLite databases and drivers were held in memory.

### Focused suite

Executed through `python -B` with an in-memory fixture adapter, using the equivalent pytest arguments:

```text
pytest -s -q -p no:cacheprovider --disable-warnings
  tests/test_lane_r.py
  tests/test_lane_g.py
  tests/test_lane_f.py
  tests/test_discord_layer.py
  tests/test_creation_flow_ui.py
  tests/test_arrangement.py
  tests/test_pulp_discord_creation.py
  tests/test_pulp_discord_integration.py
  tests/test_specializations.py
```

Three filesystem-dependent tests were deselected.

```text
206 passed, 3 deselected, 52 warnings, 996 subtests passed in 20.65s
```

An earlier adapter reused a database-path identifier, leaking the remembered point-entry mode between tests. Giving each database a distinct identifier resolved that harness failure.

### One-panel journeys and before-copy comparison

The drivers used the real commands, buttons, selects, forms and service writes with simulated Discord interactions. Dice were fixed for comparison.

| Journey | Responses through Finish | Result | Unexpected stale warnings |
|---|---:|---|---:|
| Standard Antiquarian | 79 | Ready, validated | 0 |
| Pulp Adventurer / Archaeologist | 92 | Ready, validated | 0 |

The before and after copies matched on both normalized database contents and interaction output. Generated component IDs, timestamps and the new revision column were excluded.

| Journey | Database SHA-256 prefix | Screen output SHA-256 prefix |
|---|---|---|
| Standard | `7c4b332c0b2d5e2f` | `aa71a1b16a2eb10c` |
| Pulp | `dd8d6a846c0b657f` | `5812c61995d17abd` |

Both finished with Appraise 25, Credit Rating 40, History 25, Listen 28, Survival (Raft) 17 and Luck 70. Pulp additionally had Pilot (Zeppelin) 31.

Supplementary one-panel runs covered both ruleset switches, cancellation, core Keep and Re-roll, basic Finish in both rulesets, archive, restore, deletion, occupation refunds, homebrew, multi-family naming and zero-unspent Finish. None produced a stale warning.

**Finished-character play:** Both journeys continued through sheet forms, `/character skill`, `/check` and a five-point Luck spend. The Pulp journey also exercised Scratch, recovery, healing, talent addition and removal.

The principal extended runs produced exactly three stale warnings:

- Standard editor reopened before spending Luck, then Make active.
- Pulp editor reopened before spending Luck, then Make active.
- Pulp editor left open across the Pulp actions, then Make active.

All three were justified by intervening writes, understandable from the warning, and accepted the retry. No screen returned after an ordinary save carried an incorrect revision in these runs.

### Two-panel checks

I used `python -B` interaction drivers with full SQLite dumps before and after stale attempts. The final matrix used discord.py's `View._scheduled_task` and `Modal._scheduled_task`.

```text
Unanswered: N 45 dumps same 45 refreshed 45 retried 45
Answered:   N 45 dumps same 45 refreshed 45 retried 45
Responses 288
Stale edit_message 45
Stale edit_original_response 45
Incorrect returned revisions 0
```

The eight successful redraws in the additional state-dependent matrix were also followed through to a successful current-screen write.

| Requested reproduction | Result |
|---|---|
| Finish after ruleset switch | Fixed. Exact 520-point Pulp case reproduced unchecked Finish on the before copy. Current copy stayed draft, dump unchanged, occupation screen reopened. |
| Prefilled characteristics after Luck | Fixed. Old form showed 50, spend left 45, stale submit preserved 45, freshly opened form showed 45. |
| Interest removal | Fixed. Old 10-point confirmation preserved 33 and displayed 33 on redraw. |
| Save choices | Direct stale save refused. Navigation and retry defect remains in Major 1. |
| Rearrange | Direct stale Save refused. Intervening-swap defect remains in Major 1. |
| Homebrew | Stale form and stale confirmation both left the full dump unchanged. |

### Small items and homebrew

- **Edit again:** Zero-point Survival (Raft), Add skill, Back, Edit again, 12 saved correctly.
- **Back:** Doctor's Language and Lore selection, name Arabic, Back from Lore. Empty draft, disabled Save, no partial picks. Completing the sequence subsequently saved Arabic and Dream.
- **Homebrew:** A draft with four picks and History carrying 10 occupation and four interest points retained everything through the prompt and Cancel. Confirm removed the picks and occupation points, preserving the four interest points. Revision advanced from 21 to 22 only on confirmation.
- **Points alone:** With no picks and Credit Rating 40, the prompt appeared and preserved the points until confirmation.

### Storage and Discord limits

An independent SQLite trace of the successful driver for every writer produced:

```text
41 writers
41 with exactly one touch
41 with touch as first write
41 with exactly one commit
```

The upgrade probe applied 106 over the before-copy schema with an existing investigator. All existing columns remained equal and the new value was zero.

No requested Discord size limit was exceeded in the measured journeys or matrices. A supplementary English, Chinese and bilingual rendering sweep covered 186 views and embeds plus 141 modals.

| Measurement | Largest observed | Limit |
|---|---:|---:|
| Button label | 57 | 80 |
| Select label | 61 | 100 |
| Select value | 24 | 100 |
| Select options | 25 | 25 |
| Rows / row width | 5 / 5 | 5 / 5 |
| Modal title | 45 | 45 |
| Input label | 41 | 45 |
| Embed description | 2,673 | 4,096 |
| Embed field | 638 | 1,024 |
| Embed total | 3,443 | 6,000 |

## 5. Uncovered and denials

- **One denial:** The escalated disk-backed test command was rejected with `approval request failed`. I used the authorized in-memory alternative. No further escalation was attempted.
- The three deselected tests were the filesystem-copy migration tests for 101 and 104, and the planted-source writer-guard test. The existing-source guard passed. Migration 106 was independently exercised in memory.
- No live Discord connection, simultaneous process interleaving, exhaustive catalogue permutation or full repository suite. Interaction acknowledgement was simulated.
- The before-copy output comparison covered the two principal creation journeys. Deliberately changed wording and confirmation flows were assessed separately.
- No files changed. No bot was started. No `.env` file was accessed.

**Recommendation:** Keep R3 open. Add regression tests that change the investigator between two non-writing interactions, followed by a save, and assert the final stored values. The current direct stale-save tests are necessary, but they miss the inherited-state defect demonstrated above.
