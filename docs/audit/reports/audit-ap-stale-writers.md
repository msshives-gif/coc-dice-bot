AUDIT R-A: WRITERS AND TRANSACTIONS (lane R, rv5-src fb39810 against rv5-base 9f1126c)

Verdict: no blocker and no major. Before reading the census or the builder's lists, I rebuilt the list of writers from the source myself (every INSERT, UPDATE, DELETE and REPLACE in cocbot/, apps/ and scripts/, plus the repo_investigators calls). It matches WRITERS, HELPERS and EXEMPT in tests/test_lane_r.py and census A and D exactly. I ran every writer path with a fault injected at each write after touch: all held. One minor finding is in the guard test, one minor is in the R6 confirmation, and there are notes.

== 1. FINDINGS (most serious first) ==

MINOR-1. The guard is a text match and can be dodged. Most of the forms I planted were missed.
- Class: a static check whose expected set is found by pattern matching. It misses writes that are spelled differently, and it trusts the authored HELPERS list without checking it.
- Invariant broken: "every function that writes an investigator-owned table is listed, and a new one makes the guard fail" (brief, Checks).
- Where: tests/test_lane_r.py, around line 405 (_WRITE_SQL), scan_service_layer (it walks only cocbot/), and callee_names (it skips every `.update` call except `repo.update`).
- Evidence: script audit-ra/plant.py. It copies cocbot/ into a temporary folder, appends each case to occupations/service.py, and diffs scan_service_layer before and after.
  - CAUGHT: executemany with literal SQL.
  - MISSED (10 cases):
    - an f-string table name: `f"DELETE FROM {t}"`. switch_ruleset already uses this form at characters/service.py:561. Only its other literal statements get it caught.
    - SQL concatenated from pieces: `'UPDATE ' + 'investigators ...'`
    - SQL held in a module-level constant
    - bare `REPLACE INTO investigator_skills`. The brief names REPLACE.
    - `UPDATE OR IGNORE investigators`
    - a quoted table name: `UPDATE "investigators"`
    - `repo_investigators` imported under another alias, then `r2.update(...)`
    - `from ...repo_investigators import update as upd`
    - a module-level lambda
    - a writer under apps/ (the scan root is cocbot/ only)
- A second gap: nothing checks HELPERS. A new public writer added to HELPERS passes the guard and WriterTests without ever calling touch, and so does a helper called from a screen.
- Today no writer escapes: dynamically, every writer path touches first (section 3). This is a weakness of the test, not a live escape.
- Player or Keeper sees: nothing today. A future writer in one of these forms would ship unguarded.
- Suggested repair (dispatcher's call): find writes with sqlite3's authorizer or a trace callback during the WriterTests and ScreenTests runs, rather than matching source text. Also check that every HELPERS entry is called only from a WRITERS function.

MINOR-2. The R6 confirmation adds a new homebrew occupation every time it asks.
- Class: a refusal path that commits a side row.
- Invariant broken: a refused or cancelled save leaves no new data behind. The docs accept one leftover homebrew per cancel (PULP.md section 7, "a cancelled homebrew stays"), but not a copy on every attempt.
- Where: cocbot/occupations/service.py, around lines 352-358. The ask path calls catalogue.create_homebrew with commit before raising.
- Steps (script audit-ra/extra.py):
  1. Take a draft with antiquarian and 10 points on appraise.
  2. Call create_homebrew("Glassblower", ...) three times, each answered with Cancel.
  3. Result: three rows named "Glassblower" in occupations (keys homebrew_..._glassblower, _2, _3). The investigator's revision is unchanged.
- Player sees: a duplicate "Glassblower" in their occupation list each time they reopen the form and cancel.
- Otherwise R6 works:
  - coc7e and Pulp both ask; points and picks are kept; the revision is unchanged.
  - Confirming via set_occupation(id, force=True, expect_rev) saves with rev +1.
  - A stale form creates no occupation row.

NOTE-3. `select` and `clear_selection` follow different rules.
- clear_selection touches the investigator it clears (characters/service.py:823-842). select, which overwrites another investigator's active row in the same scope, does not touch the displaced investigator (:808-818).
- Run: select A, then select B in the same guild; A's rev delta is 0.
- No screen writes based on the "active" display, so nothing is lost. The rule just isn't the same for both.

NOTE-4. touch compares a bare number. Nothing ties it to the investigator the screen was drawn for.
- PulpService._apply (pulp/service.py:549-550) compares expect_rev against the hero it resolves at call time. If a future screen sends expect_rev to a Pulp action after the active hero changed, it would pass whenever the two heroes' revisions happen to be equal.
- Latent: no screen sends expect_rev to Pulp actions today (the builder's UNCOVERED list says the same). DX1's expect also checks the hero id.
- clear_selection likewise compares against whoever is selected now. Only the command calls it, with no revision.

NOTE-5. Saves that change nothing through _write still raise the revision.
- Run: the Bio form submitted unchanged gives +1; select of the already-active hero twice gives +2.
- In one panel this never refuses the player's next step: every save callback I traced redraws through refresh_panel, render_step/_drawn, render_options or parent.show, which read the new revision. No callback calls two writers (I checked every callback in apps/ for more than one expect_rev call; there are none). Other open panels go stale once, which is by design.
- The other no-op paths roll back and do not bump: same occupation, empty batch, same ruleset, finalize when already ready (all delta 0). archive or restore of an already-archived or not-archived hero returns before touch and writes nothing.

NOTE-6. A sheet panel drawn before a campaign join keeps its in_campaign=False buttons.
- Joining (census D10) does not touch, as R2 requires. A sheet panel drawn before the join, in that channel, keeps the HP/MP/SAN button enabled.
- It writes only the personal values. Archive and delete are re-checked by the service.

NOTE-7. Already in the before copy, not changed by this lane.
- PulpService._run, recover_luck_campaign and RollService.spend_luck begin with `if conn.in_transaction: conn.commit()`, which would commit another caller's half-done work. With one connection per interaction this cannot be reached.
- The migration runner commits the .sql script (its own COMMIT) before it records the version in schema_migrations. A crash between the two leaves `rev` added but unrecorded, and the next start fails with "duplicate column". This applies to every .sql migration, not just 106.

== 2. ITEMS R1-R7 ==
- R1: done. Checked by running migration 106 on a 104 database with investigators (below).
- R2: done. Every writer touches once, as its first write, in one transaction, and rolls back fully (section 3).
- R3:
  - What I checked: callers pass self.rev, parent.rev or view.rev, and forms take the revision of the fresh read made when they open. No `except Exception` swallows StaleScreen. No callback writes twice. The redraw after a save carries the new revision.
  - Not checked: I did not drive all 35 screens myself; that rests on ScreenTests, which pass.
- R4: done. touch comes before expect_unspent in finalize, before expect in set_slot_picks and allocate_batch, and before keep_core's and arrange's own checks.
- R5: outside my lens. Its pins pass inside test_lane_r (23 passed); I did not verify it independently.
- R6: done, with MINOR-2.
- R7: present. docs/PULP.md has "Out-of-date screens" (line 130) and the new section 7 lines (488-499); MANUAL_TESTING.md has the two-panel steps. I did not review the wording.

== 3. WHAT I RAN ==
- Write inventory: grep over cocbot, apps and scripts, plus the call sites of every repo and helper function. Every helper is called only inside a writer that has touched. apps/ has no direct SQL writes. scripts/import_master_from_excel.py writes only skills_master and professions.
- Fault harness (audit-ra/fault.py). A proxy connection logs every write, commit and rollback, and can raise at write number k.
  - Paths: the 41 builder DRIVERS plus 8 extra paths: reconcile convert, occupation change with force over progress, homebrew with force over progress, a ruleset switch that drops the occupation, a points batch, set_archetype with archetype points, add Mythos Knowledge talent, set Cthulhu Mythos that lowers SAN. A ninth extra (a slot-pick replacement) failed at its fixture: my call was refused by validation, so it gave no fault-run data.
  - Result for all 49 paths: the first write is `UPDATE investigators SET rev = rev + 1`; there is exactly one touch; nothing commits or rolls back before the last write; rev ends at +1.
  - Each path was re-run with a fault at every write after the touch. Every case raised, left no transaction open, and left the iterdump byte-identical. That is 0 failures across all positions, including the sync step inside _write(sync=True), which the builder lists as UNCOVERED.
- Wrong revision on the 9 extra paths (audit-ra/wrongrev.py): all raised StaleScreen, iterdump unchanged, no open transaction. The builder's WriterTests cover the 41.
- Before/after comparison (audit-ra/diffrun.py and cmp.py):
  - The same 56 operations, with no revision, were run on the before copy (signatures shimmed) and on the new copy. I compared every table except the *_at columns and rev.
  - Result: 55 SAME, plus the unfinished-finalize case, whose multi-line error text broke the line filter; it also printed SAME.
  - Also included: refusals (no-force occupation change, over-budget batch, a homebrew with a bad name, finalize unfinished), seeded rolls, and the luck and Pulp actions.
  - Conclusion: no changed outcome against the before copy. The only intended differences are the R6 ask, and that writers which used to commit twice now keep nothing on a mid-way failure; I did not inject faults on the before copy to show that side.
- Migration (audit-ra/mig.py): the before copy built a 104 database with 2 investigators (one with an occupation).
  - First run with the new code: applied ['106_investigator_rev.sql']; versions [..., 104, 106]; model rev 0; update_bio(expect_rev=0) then rev 1; integrity ok; foreign_key_check [].
  - Second run: applied []. The stale expect_rev=0 now raises StaleScreen, as it should.
  - Nothing can move rev backwards: rev is written only by touch (+1); it is not in repo._UPDATABLE or insert; investigators uses AUTOINCREMENT, so ids are not reused.
- Builder tests:
  - tests/test_lane_r.py: "23 passed, 1 warning, 202 subtests passed in 19.09s"
  - tests/test_discord_layer.py: "18 passed, 3 warnings in 9.35s"
  - I did not run the full suite.
- Play and Keeper writes (item 4):

  | Write | Raises rev? | Correct? |
  |---|---|---|
  | D1 spend_luck, personal | yes | yes (Luck shows on the sheet and in prefilled forms) |
  | D1 spend_luck, campaign | no | yes |
  | D2 roll_check | no | yes (a log only) |
  | D3-D5 Pulp actions, personal | yes | yes |
  | D3-D5 Pulp actions, campaign | no | yes |
  | Pulp heal in a campaign | no | yes (recorded only) |
  | D6 recover_luck_campaign | no | yes |
  | D7-D9 Keeper adjust, conditions, revert | no | yes (campaign values; the Keeper's own expected check; no player screen writes them) |
  | D10/D11 join/leave | no | yes, per R2 (NOTE-6) |
  | D12 set_rules | no | yes |
  | D13 add/remove talent | yes | yes |
  | select / clear_selection | yes | asymmetric (NOTE-3) |
  | archive trigger clearing active | inside archive's touch | yes |

- Read-only check: after my runs, `find -newer` shows no new files in rv5-src or rv5-base.

== 4. NOT COVERED, AND DENIALS ==
- Two processes or connections interleaving. Single-threaded behaviour I confirmed: services are synchronous on one thread, with one connection per interaction, so the reads made before touch cannot interleave. The dashboard does not write.
- I did not drive Discord screens myself beyond running the builder's files.
- R5 wording and the R7 docs were not reviewed in depth.
- I did not run fault injection on the before copy to measure its partial-save behaviour; I read it from the code.
- Denials: none. No .env read. The bot was not started.
- Scratch scripts are in <scratch>/audit-ra/ (plant.py, fault.py, wrongrev.py, extra.py, diffrun.py, cmp.py, mig.py, out_base.json, out_src.json, m104.db).
