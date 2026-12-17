# Audit X — Rearrange rolls

**Verdict: No blocker found. One potentially major interpretation issue, two minor findings, and two notes.** The cumulative rule is mathematically sound for the interpretation the builder chose. The owner's wording leaves room for a stricter interpretation that the implementation demonstrably violates.

Reviewed the working tree against `05856cb48f36c4f51bca4b8d8dcfdba87e7bc719`, including all four new implementation and test files.

## Findings

### 1. Major if the owner means individual slots — a higher-pool roll can directly replace a lower roll

**Evidence:** `cocbot/mechanics/arrangement.py:71–79`, `apps/discord_bot/arrange_views.py:96–115`, `cocbot/i18n.py:1229–1231`, `docs/PULP.md:67–79`.

I reproduced this through the actual Discord callbacks and saved it successfully.

| Characteristic | Rolled | First trade | Second trade |
|---|---:|---:|---:|
| DEX (3D6) | 80 | 45 | 45 |
| CON (3D6) | 50 | 50 | **55** |
| INT (2D6+6) | 45 | 80 | 80 |
| SIZ (2D6+6) | 55 | 55 | **50** |

The other rolls were STR 35, APP 30, POW 90 and EDU 65.

1. Trade DEX and INT. Save is enabled.
2. Trade SIZ and CON. Save remains enabled.
3. Save succeeds.

The second trade puts an untouched stronger-pool 55 directly into a weaker-pool slot holding its original 50.

The cumulative comparison permits this because the 3D6 group collectively surrendered 80 and 50 for 55 and 45.

There is a corresponding Pulp example. With core DEX 75, APP 85 and INT 45, the bot accepts DEX 85, APP 45 and INT 75. The core roll replaces a lower INT roll.

**Assessment:** These are genuine counterexamples to the literal individual-slot reading. Both comply with the documented cumulative calculation. I would resolve this distinction with the owner before treating the rule as settled.

If the cumulative reading is retained, the introductory text should explicitly explain that the comparison is collective. The current wording suggests that the second trade above is prohibited.

### 2. Minor — an old screen can silently overwrite a newer saved arrangement

**Evidence:** `apps/discord_bot/arrange_views.py:123–134,152–155`, `cocbot/characters/service.py:367–386`.

Reproduced with two independently opened screens for the same draft.

1. Screen A prepares STR 35 ↔ CON 50.
2. Screen B prepares and saves APP 30 ↔ DEX 80.
3. Screen A saves.

Screen A successfully saves its STR/CON exchange **and reverses Screen B's APP/DEX exchange**, without warning.

The service rechecks ownership, draft status, rolled numbers and legality. It never checks whether the arrangement displayed when the player started editing is still current.

The final sheet remains legal, and the player can recover the arrangement. This is a lost-edit problem.

A separate stale-screen case also silently discards a pending trade when a fresh full roll has changed the numbers. Save correctly refuses the obsolete numbers.

### 3. Minor — moving the core back restores rearranging despite the warning

**Evidence:** `cocbot/pulp/service.py:254–265`, `cocbot/mechanics/arrangement.py:119–131`, `cocbot/i18n.py:1260–1265`, `docs/PULP.md:207–209`.

Reproduced with an Adventurer.

1. Roll with DEX as core.
2. Change the core to APP. Rearranging disappears.
3. Change the core back to DEX without rerolling.

Rearranging becomes available again, while `core_pending` remains true.

Changing the core retains the stored record. Returning to the original core satisfies `live_rolls` again.

The documentation and refusal message say that changing the core ends rearranging until another roll. The actual behavior is recoverable by restoring the original core. Similarly, restoring the original multiset of typed numbers restores rearranging, as the documentation partly acknowledges.

The implemented behavior is defensible. The explanation should describe it accurately.

### 4. Note — migration 101 inherits a restart-recovery gap

**Evidence:** `data/sql/101_characteristic_rolls.sql:8–12`, `cocbot/db/migrate.py:99–110`, `apps/discord_bot/main.py:45–49`.

The SQL script commits the new column before the migration runner records version 101.

I simulated an interruption between those operations. The subsequent migration attempt failed with:

```text
OperationalError: duplicate column name: char_rolls
```

That would prevent normal bot startup until repaired.

This is an inherited migration-runner characteristic, with a narrow interruption window. The ordinary upgrade and subsequent restart both passed.

### 5. Note — duplicate characteristic keys survive normalization

**Evidence:** `cocbot/characters/service.py:373–380`.

The service accepts a nine-key mapping containing `"str": 99` followed by `"STR": 35` and the remaining legitimate seven rolls.

Uppercasing the keys silently overwrites the first entry before checking the key set.

The stored values remain legitimate, so this does not bypass the dice restriction. The Discord screen cannot generate this input. It is a small discrepancy in the service's input-validation contract.

## What checked out

### Rule correctness

I independently enumerated **814,380 distinct arrangements** across 30 starting configurations, covering standard 7e, Pulp without a core, every possible Pulp core, tied numbers, distinct numbers and a maximum core roll of 95.

My independent comparison used graph reachability. Starting from the original rolls, it explored every arrangement reachable through unrestricted same-rank exchanges and cross-rank exchanges in which the weaker slot gives up at least as high a number as it receives.

| Check | Result |
|---|---:|
| Arrangements examined | 814,380 |
| Accepted | 88,530 |
| Refused | 725,850 |
| Disagreements with independent reachability | **0** |
| Incorrect Pulp core refusal diagnoses | **0** |
| Accepted SIZ, INT or EDU below 40 | **0** |

I found no harmless arrangement refused under that model and no way around its cumulative restriction.

The distinction in finding 1 remains important. Multiple different exchange sequences can produce the same final numbers. The implementation accepts a final arrangement whenever there is a permissible way to reach it, regardless of which exchanges the player actually performed.

**The Pulp core explanation is correct.** The seven non-core characteristics hold the complete multiset minus the number assigned to the core. Their sorted comparison fails precisely when the core receives less than its original roll. Ties do not invalidate that reasoning.

The reverse Pulp example illustrates the interpretation choice. DEX 75, APP 85, INT 45 becoming DEX 45, APP 75, INT 85 is refused, even though the core's 75 went into a slot originally holding 85. That refusal follows the cumulative interpretation.

### Discord

I rendered 900 arrangement screens and exercised the installed discord.py 2.7.1 interaction dispatch using mocked Discord responses and an in-memory database.

| Component | Largest observed | Limit |
|---|---:|---:|
| Rows | 4 | 5 |
| Buttons per row | 4 | 5 |
| Select options | 8 | 25 |
| Button label | 73 | 80 |
| Option description | 43 | 100 |
| Placeholder | 53 | 150 |
| Embed description | 1,537 | 4,096 |
| Message content | 601 | 2,000 |

- The select occupies its own row and specifies exactly two selections.
- Every exercised interaction received exactly one initial response.
- English, Chinese and bilingual rendering worked across all twenty `arr_*` entries. I found no Chinese leakage into English arrangement screens.
- Save, reset, back, owner rejection and both refusal types behaved correctly.
- Finished, archived, deleted, manually changed, rerolled and ruleset-switched investigators rejected obsolete saves without database writes.
- Both full-roll paths provide the new hint.

### Storage and integration

I independently upgraded an in-memory version-100 database containing four populated investigators, including standard and Pulp sheets, archived and finished records, and trained skills.

- Only migration 101 ran.
- All existing values across 24 application tables were preserved.
- Every existing investigator received `char_rolls = NULL`.
- SQLite integrity and foreign-key checks passed.
- A second ordinary migration run applied nothing.
- Fresh rolls populated the expected records under both rulesets.
- Luck remained separate.
- I found no apparent copied rulebook prose in the change.

## Verification limits and denials

- **26 targeted tests and 33 subtests passed** from the new rule, service, Pulp service and fresh-schema tests.
- The full pytest invocation was blocked before collection because the read-only sandbox provided no writable temporary directory. I did not escalate or bypass that restriction. The full 670-test result remains independently unverified.
- Git reported permission denied reading the machine-wide `~/.config/git/ignore`. Repository status and diff remained available.
- Discord network delivery, live database migration, actual client rendering and agreement against the owner's physical rulebooks were not tested.
- The permutation search exhaustively covered each selected starting configuration, not every possible combination of eight dice results.

No repository files were changed. I did not start the bot or access its environment file.

**Bottom line:** The implementation reliably enforces the cumulative rule. The most consequential remaining question is whether the owner intended the collective comparison or would expect the direct SIZ 55 ↔ CON 50 exchange in finding 1 to be forbidden.
