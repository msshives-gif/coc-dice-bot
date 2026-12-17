AUDIT R3-A: closing confirmation of lane R3 (frozen copy rv9-src = 515b222; diff rv9-lane-r3.diff)

1. THE GATE: PASSED

G1 add_talent and the parameter order: PASSED.
- My script (scratchpad/audit-r3a/test_audit_r3.py, AuditService). A finished Pulp hero joins "Masks" on channel 5001, then I call add_talent(ALICE, i, "Mythos Knowledge", "pulp", "award", 5001) with the channel as the sixth positional argument.
- Result: campaign_name "Masks", SAN 45 -> 45, mythos_knowledge stored, rev 4 -> 5. This is the cffbd65 behaviour the Minor 3 reproduction requires.
- A seventh positional argument now raises TypeError, so a revision can't be misread positionally.
- The only real caller (pulp_cog.py:308) passes the channel by keyword. Every test caller uses positions 1-5 or a keyword.
- Source check: my own AST scan of all 1154 functions in cocbot/ and apps/, looking for any parameter whose name looks like a revision and that comes before another positional parameter.
  - Only one real hit: InvestigatorService.writing (characters/service.py:314), with (expect_rev, include_archived). This is the builder's stated exception. All 24 of its callers pass include_archived by keyword or not at all, so no caller is shifted.
  - The other hits were "expect" parameters (outcome expectations, not revisions). Each is followed only by expect_rev, which comes last.

G2 the guard: PASSED. Plants were made in scratch copies audit-r3a/c1-c4; each ran the whole of test_lane_r.py.
- c1: I removed the DRIVERS entry for a WRITERS entry, PulpService.ignore_fumble.
  - RecorderCoverageTests failed: "[('cocbot.pulp.service', 'PulpService.ignore_fumble')] != [] : listed, but on the stack of no recorded write".
  - test_every_listed_writer_has_a_driver and 3 writer subtests also failed. Totals: 5 failed, 79 passed.
- c2: I removed test_z4_mythos_knowledge_at_creation_over_a_hand_entered_base_value, the driver for the HELPERS entry PulpService._clear_base_values.
  - RecorderCoverageTests failed: "[('cocbot.pulp.service', 'PulpService._clear_base_values')] != []". Totals: 1 failed, 79 passed.
- c3: I added PulpService.planted_plain, an UPDATE investigators with literal SQL that nothing calls.
  - The static GuardTests check caught it: "writes an investigator's rows but is not in the lists". Totals: 1 failed, 80 passed.
- c4: I added PulpService.planted_hidden, the same UPDATE with its SQL built by ' '.join([...]) so the static scan can't see it, and nothing calls it.
  - Result: 81 passed, 0 failed. Nothing catches it. This is exactly the first stated limit (a writer no recorded test runs is not seen).
- Control on the unmodified copy: 81 passed, 490 subtests. The coverage test ran rather than skipped (-rs listed no skips).
- Both limits are written down: in the test_lane_r.py module docstring (lines 13-17), and in docs/PULP.md section 7 as the guard bullet in "Other limits" (around line 622).
- Authored expectations: yes. The coverage check compares the hand-written WRITERS and HELPERS lists against frames actually seen on the stack. The Z3 pin expects "Masks" from its own fixture and KEYWORD_ONLY by rule. The Z2 pins expect the literal STALE_EN text and the authored FORMS_PINNED / FORMS_NOT_JUDGED lists. The Z1 probe expects "never Unknown skill", and on a save exactly 12 (set) or before+12.
  - One soft spot: the Z5 options test takes its expected text from render("pc_options_campaign"). That is the string catalogue, not the code under test (note level).

G3 writers and transactions: PASSED. My scripts are audit-r3a/test_audit_r3.py and test_audit_r3b.py, run against the frozen copy.
- add_talent, tested both without a channel and with a campaign channel:
  - Wrong revision (keyword): StaleScreen; every table's rows are identical; total_changes unchanged; no transaction left open.
  - Right revision: rev goes up by exactly 1 (5 -> 6), the talent is stored, and no transaction is left open.
- Each of the 12 form callbacks was driven through the as_discord dispatch with VALID input: occupation points, interest points, edit one skill, interest screen edit, interest picker, interest naming (points 12), archetype points, homebrew, Bio, Characteristics, Skill and Resources.
  - Changed elsewhere: the STALE text, the whole-database dump unchanged, rev unchanged.
  - Current: saved, and rev went up by exactly one in all 12 (for example 3->4, 4->5, 2->3).
- Z5 resources_button (editor drawn, then the hero joins): STALE, dump unchanged, redrawn editor's resources button disabled.
- The read-only comparison:
  - check_current, current / stale / None: only SELECTs are traced, total_changes is unchanged, in_transaction is False.
  - StepView.compare_first and OwnedModal.compare_first through the bot's own connect, in the stale run: only "PRAGMA foreign_keys" and "SELECT rev ..." statements. The dump is unchanged.
  - Afterwards, a second connection's BEGIN IMMEDIATE with timeout 0 succeeds, so no lock and no open transaction is left.
- Independent replays (test_audit_r3b.py):
  - GPT Minor 1 sequence 1 (Raft 0 points, bio edited elsewhere, Add skill, Back, Edit Survival (Raft) again, 12): STALE, dump unchanged. The redraw has last=None and no Edit again button; no edit offered on it answers "Unknown skill"; stored points stay {}.
  - Sequence 2 (Raft 10, the old Edit form, B removes Raft, A submits): the same result.
  - GPT Minor 2 (occupation form, B gives Appraise 15, A submits "abc"): STALE, not the number error. Dump unchanged; the redrawn view carries rev 4 = stored.
  - One-panel regression check (test_audit_r3c.py): Lore (Dream) 10 -> 0 offers "Edit Lore (Dream) again" and it saves 7; the same after Add skill -> Back. The documented one-panel behaviour is kept.

G4 the whole suite, in two halves of 22 files each (alternating), on the frozen copy:
- Half 1: 458 passed, 6142 subtests passed in 139.08s, exit 0.
- Half 2 (includes test_lane_r): 513 passed, 3234 subtests passed in 172.84s, exit 0.
- Total: 971 passed, 9376 subtests, 0 failed. This matches reports/lane-r3-stale-fix2 (955 + 16 new).

2. ITEMS
- Z1 CLOSED: both GPT sequences replayed independently. The rule is in _interest_screen (creation_views.py around 1551-1555); the button and form title show the display name.
- Z2 CLOSED: compare_first is the first statement of every pinned form's on_submit. The Minor 2 replay and all 12 valid-input pairs behave as required.
- Z3 CLOSED: G1.
- Z4 CLOSED: G2. Both limits are stated, and the coverage check fails on a removed WRITERS or HELPERS driver.
- Z5 CLOSED: the resources sequence was replayed. _in_campaign and render_options(in_campaign=None) read campaign membership from storage.
- Z6 CLOSED: PULP.md now carries the same-scope displacement, the compare-first-in-writers-and-forms wording, the play/Keeper exception and the membership-read sentence; MANUAL_TESTING.md has items 11-13.

3. FINDINGS
None above a note.
- NOTE-1: The coverage check skips, rather than fails, whenever any recorded test of the module did not run (test_lane_r.py:2173-2174). A Recorded test that is skipped by decorator never reaches setUp, so it is never added to _RAN. In an environment without discord.py, ScreenTests (skipUnless HAVE_DISCORD) would make the check skip silently every time. In this venv it runs; the builder lists partial runs as uncovered.
- NOTE-2: The PULP.md section 7 sentence states the second limit as "not that it was for the investigator written". The module docstring also adds "(nor that it changed a row)", which is GPT Note 1's planted zero-row revision UPDATE. The public doc omits that half. Wording only.

4. WHAT I RAN / NOT COVERED / DENIALS
- Ran: the scripts and plants above; the files are in <scratch>/audit-r3a/ (test_audit_r3.py, test_audit_r3b.py, test_audit_r3c.py, plant.py, copies c1-c4). Afterwards, find -newer shows no file written in rv9-src.
- Not covered:
  - The Keeper's forms and the two search forms (named as not judged).
  - Interleaving across processes.
  - The resources_button branch where the hero is in the campaign and the editor is current (not reachable, because the button is disabled).
  - I did not compare against cffbd65 myself; the brief forbids reading the real repo. G1's check is against GPT's published reproduction and the source rule.
- Denials: none. No .env was read and the bot was not started.
- The two suite halves were moved to the background by the REPL harness while running. Each ran under its own 268 s timeout (139 s and 173 s); I polled their logs until each exited 0.
