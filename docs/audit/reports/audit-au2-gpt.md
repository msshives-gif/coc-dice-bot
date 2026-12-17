# Lane R3 — FAILED

**All player-facing reproductions passed.** One new test derives its expected skill from the form under test, which fails the explicit test-independence gate.

## 1. Gate evidence

| Reproduction | Result |
|---|---|
| Minor 1 — Raft at zero, biography changed, Add skill → Back → Edit again | PASS. Stale refusal, unchanged dump, revision 4, no broken retry. |
| Minor 1 — Raft at 10, B removes it, A submits 12 | PASS. Stale refusal, unchanged dump, revision 5, no broken retry. |
| Refused, zero and removing saves, Add skill → Back, definition removed elsewhere | PASS. Across seven sequences, 30 edit probes saved and four correctly refused. No unknown skills or exposed keys. |
| Minor 2 — seven invalid forms and sheet forms | PASS. All 16 paths tested in both states. Stale submissions redrew at the stored revision. Current submissions gave their specific validation errors. All 32 dumps unchanged. |
| Note 2 — resources and archive after joining | PASS under both rulesets. Resources opened no form. Archive showed Keeper-managed controls. Personal and campaign Luck remained 50. |
| Standard 7e Antiquarian | PASS. Validated Finish and five finished-sheet form saves, 64 responses, zero stale warnings. |
| Pulp Adventurer / Archaeologist | PASS. Validated Finish and five finished-sheet form saves, 73 responses, zero stale warnings. |

Repeated both journeys with every offered interest edit probed. All 26 additional edit probes saved.

## 2. Z1–Z6

| Item | Verdict | Evidence |
|---|---|---|
| Z1 | **Not closed** | Production behavior passed. The new regression test has a circular expectation. |
| Z2 | Closed | All 32 invalid-input cases passed. |
| Z3 | Closed | Positional channel award succeeded in Masks. Revision is keyword-only. |
| Z4 | Closed | Pytest observed all 46 writers and 31 helpers. Exemptions and both accepted limits are documented. |
| Z5 | Closed | Both campaign reproductions and Pulp options passed. |
| Z6 | Closed | Revised guarantees, selection scope, recorder limits and manual reproductions are present. |

## 3. Findings

**Minor 1 — The edit probe accepts a save to the wrong skill.**  
`tests/test_lane_r.py:1907–1920`

`probe_edits` obtains `key` from `modal.key` and then checks that same key’s stored points.

I redirected **Edit Survival (Raft) again** to a Listen form in memory. All six new Z1 tests passed. The individual Add skill → Back test produced this result before restoring its database:

```text
Button: Edit Survival (Raft) again
Form: Listen = 20
Stored: {'listen': (0, 12)}
Test: OK
```

The expected target should come from the authored scenario independently of the returned form. This is a confirmed test defect. The unmodified application saved the correct skill.

**Note 1 — Recorder coverage skips under unittest.**  
`tests/test_lane_r.py:2162–2175`

The full unittest run placed the coverage test 25th of 81 and skipped it because 50 recorded tests had yet to run. The prescribed pytest run exercised the coverage assertion successfully.

## 4. Execution and limits

- Frozen export `515b222`, supplied diff and four permitted papers.
- Complete `test_lane_r.py` under pytest, **81 passed, 490 subtests passed**.
- Complete unittest run, 81 run with one skip as described above.
- Independent simulated interactions, SQLite dump comparisons and in-memory fault injection.
- Used in-memory SQLite databases and an in-memory fixture for the existing planted-source test.
- Did not run the full repository suite, access the historical comparison repository, exercise live Discord or test concurrent bot processes.
- No files changed. No bot startup, external connection or secret access.

**Denials: none.**
