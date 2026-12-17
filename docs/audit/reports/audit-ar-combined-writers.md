CLOSING REVIEW RI-A (writers, transactions, the merge). Frozen copies: rv8-src (0afc292) vs rv8-base (cffbd65). Verdict: no blocker, no major. Two minors, both in the test guard (X6). Nothing escapes the revision at runtime today, and the merge lost nothing from either side.

== 1. ITEMS ==
X1 CLOSED (outside my lens; not driven independently). Its pins in test_lane_r pass, 65/65.
X2 CLOSED for every writer a screen reaches. An AST check of each WRITERS entry shows the first statement of every characters and occupations writer is writing(...). allocate, the five Pulp creation writers and join start with check_current. switch_ruleset, select and clear_selection compute the scope first and then call writing or touch. Exceptions, which no screen reaches: see NOTE-3.
X3 CLOSED. render_delete is ConfirmDeleteView.redraw (views.py:666,685) and its pin passes.
X4 CLOSED. In characters_cog.py:195 'value' is Optional[Range[0,200]] = None. Its pins pass.
X5 CLOSED. I ran three asks, each answered with Cancel: 0 homebrew rows, rev delta 0, dump identical. create_homebrew(force=True) over progress, with a fault injected at each of its 11 writes after the touch: every one raised, no transaction was left open and the dump was byte-identical, including the occupations row.
X6 PARTLY CLOSED. The recorder catches what the Recorded tests reach, but not what they don't: MINOR-1 and MINOR-2.
X7 CLOSED. select with a displaced hero writes two touches (selected, then displaced). join, approve, leave and remove_player each touch once as their first owned write. clear_selection with nothing selected writes nothing (rev 0, not in a transaction).
X8 CLOSED for my lens. The section 7 homebrew leftover line is gone, the "Out-of-date screens" text matches the code, and no lane-R2 docs line was lost in the merge apart from the two RI rewrites.
I1 CLOSED. Every '-' line in rv8-vs-talents.diff for pulp/service.py (30), rolls/service.py (4), campaigns/service.py (8) and roll_talents.py (6) is a signature, the expect_rev pass-through, or "except sqlite3.Error" becoming "except Exception". No talent logic was dropped. i18n: all 927 talent-copy keys are present with identical values (checked with ast), 6 are new, there are no duplicates. Every '+' line of rv8-lane-r2.diff is still in rv8-src except the intended RI edits (two docs sentences, and {"join"} becoming {"join","check"}). A behaviour probe on both copies gave identical output (below).
I2 CLOSED. Personal declared Luck: one touch, as the first write in check's transaction, 5/5 faults roll back. Campaign declared Luck: no touch and no write to an owned table, 6/6 faults roll back. The rev count in the probe matches exactly: the apply, the free roll and the campaign declaration add 0.
I3 CLOSED. The I3 pin passes. In the probe, apply leaves rev unchanged.
I4 CLOSED. The whole tests/ folder, run in four parallel groups: 86+83+357+429 = 955 passed, 2276+2817+3067+1175 = 9335 subtests passed, exit 0 in all four. This matches reports/lane-ri-integration's 955 / 9335.
I5 CLOSED. The sentence is at PULP.md:137, and nothing is duplicated in section 7 or MANUAL_TESTING.

== 2. FINDINGS ==
MINOR-1. The guard has blind spots: a writer that no Recorded test reaches is caught by nothing, and two HELPERS entries are never judged.
- Class: a guard whose coverage is decided by which tests happen to run.
- Invariant broken (X6): "every function that writes an investigator-owned table is in the lists; every HELPERS entry is checked to be reached only through a listed writer."
- Evidence 1 (source scan): I appended the ten forms from Opus MINOR-1 as uncalled functions in a scratch copy (cocbot/occupations/service.py; apps/discord_bot/views.py for the tenth). scan_service_layer found 0 of 10. Control: plain literal SQL and repo.update in the same place were both found. So a new writer in any of the ten forms that no recorded test reaches fails no test.
- Evidence 2 (recorder coverage): I logged every recorded write (8839) during a full run of test_lane_r in scratch copy c_cov, with the instrumentation only in check_writes. Never on any recorded write's stack:
  - HELPERS: PulpService._clear_base_values and PulpService._apply_start (pulp/service.py around 461-479; the Mythos Knowledge paths);
  - EXEMPT: recover_luck_campaign, import_legacy_characters, CampaignService.invite.
- Not live: I drove add_talent of mythos_knowledge (by key and by the name "Mythos Knowledge") and set_creation_talents over a manual base value. Each touches first, and 6, 6 and 9 faults all roll back.
- Repro: scratch script plant.py (standalone mode); scratch copy c_cov plus cov_an.py.
MINOR-2. The recorder checks that a touch came earlier in the transaction, but not that it was for the investigator being written.
- Class: the guard keys its state on the wrong thing (the connection's transaction, not the investigator).
- Invariant: each write to an investigator's rows follows that investigator's revision update.
- Repro (scratch p_p14_other_investigator): in update_bio, after writing(), add conn.execute("UPDATE investigators SET notes='y' WHERE investigator_id <> ?", (inv.id,)). Result: test_lane_r 65 passed, 0 failed.
- Not live: the only real writer that writes two investigators is select, and it touches both.

NOTES
- NOTE-1. Plants run through the whole test_lane_r file in 15 scratch copies:
  - Caught: f-string, concatenated SQL, module constant, REPLACE, OR IGNORE, quoted table and module lambda, each called inside update_bio (9 failed each, "in none of the lists"). Also an apps/ writer in BioModal.apply (2 failed, "before the revision update"), a write before writing() in update_bio (10 failed), and ResourcesModal calling the helper _set_resources directly (5 failed, "helper update reached without a listed writer"). A second touch was caught by WriterTests' +1 check (3 failed).
  - Not caught: repo under an alias and the from-import 'update as upd', both called inside a listed writer after its touch. That is safe by the invariant, but the unlisted intermediate function goes unnoticed. reports/lane-r2-stale-fix calls these caught only because the planted functions ran with no writer on the stack. Also not caught: a write through a connection that cocbot.db.connection does not open (p_p13). scripts/import_master_from_excel.py is the only raw sqlite3.connect, and it writes no owned table.
- NOTE-2. EXEMPT is inherited down the stack (test_lane_r.py, problems(), the "any(f in exempt for f in chain)" clause). An owned write under invite→approve or under create is excused from the before-the-revision rule. approve's own WriterTests driver still covers approve.
- NOTE-3. "Compare first" is not literally first in writers no screen reaches:
  - halve_sanity, stay_conscious and heal validate their arguments before _run compares;
  - RollTalentService.check resolves the declaration before _pay compares (roll_talents.py:328-338 vs 382);
  - approve, remove_player and leave check the Keeper's role or membership first;
  - spend_luck answers a replay first.
  None of these is sent a revision (play and the Keeper send none). reports/lane-r2-stale-fix's "compared first at service level" overstates it.
- NOTE-4. Opus NOTE-7 is unchanged and is now in the talent path too: "if conn.in_transaction: conn.commit()" in RollTalentService._begin (roll_talents.py:280), PulpService._run and recover_luck_campaign, and RollService.spend_luck.
- NOTE-5. The earlier reviews' data findings now: MINOR-1 is replaced by the runtime recorder, with MINOR-1 and MINOR-2 above remaining. MINOR-2 is closed (X5). NOTE-3 is closed (select displaced: touch at positions 0 and 1). NOTE-6 is closed (join, approve, leave and remove touch). NOTE-5 still holds (no-op bio save +1, select the same hero +1, the same slot picks again +1) and is documented in section 7.

== 3. WHAT I RAN (scratch <scratch>/audit-ri-a/) ==
- Talent test files (roll_talents, talent_parts, t3, t4, t5) on both copies: base "104 passed, 4644 subtests", src "104 passed, 4644 subtests".
- test_lane_r on src: "65 passed, 449 subtests".
- fault.py: every DRIVERS writer plus 10 extra paths, under an SQLite authorizer with cached_statements=0. Extra paths: select displacing, homebrew force, occupation force, ruleset switch over progress, declared campaign Luck, add_talent in a campaign, talent_spend in a campaign, Mythos value lowering SAN, clearing a skill, delete with a specialization.
  - Dry runs: every path that writes owned rows has its touch as write #0, exactly one touch per investigator, and 1 BEGIN / 1 COMMIT / 0 ROLLBACK.
  - Faults: a DENY at each write position after the touch, 383 runs, 0 bad (each raised, left no transaction open, and left the dump identical). fault2.py added 3 Mythos paths, 21 more runs, 0 bad.
- wrongrev.py on the extras: all refuse with StaleScreen and an unchanged dump, except the two campaign-Luck paths, which take no revision by design.
- noop.py: 12 no-op and refusal cases, all leaving no open transaction. Results quoted in NOTE-5 and X5.
- probe.py on both copies: personal declare, replay, add and remove by name, a Shadow apply, campaign declare, add by name in a campaign, Keeper history en/zh, keeper_record for every roll, and a normalized dump of every table without rev and *_at columns. Identical except schema_migrations (106) and rev (src rev = 11, as expected).
- delp.py: deleting an archived hero with a declared roll behaves the same on both copies.
- mig.py: a 104 database with 2 investigators, 1 skill and 2 rolls.
  - First run applied 105 and 106 in order; the second run applied [].
  - Pre-existing tables are unchanged apart from new schema_migrations rows; the only schema change is investigators gaining rev and the roll_talents objects.
  - revs are 0; integrity ok; foreign_key_check is empty.
  - update_bio(expect_rev=0) then gives rev 1, and a repeat raises StaleScreen 0->1.
  - Every data/sql file below 105 is byte-identical between the copies (diff -rq).
- i18n_chk.py, first.py (first statement of each writer), two.py (no apps callback with two expect_rev writes), plant.py (15 plant copies plus the standalone scan), cov_build.py and cov_an.py.
- After all runs, find -newer shows no file written in rv8-src or rv8-base.

== 4. NOT COVERED, AND DENIALS ==
- I did not drive the Discord screens myself for X1, X3 or X4; their status rests on the pins passing.
- Interleaving across processes or connections.
- Lane R's first round has no diff in the papers, so only round 2's additions were checked for survival.
- I did not read reports/audit-as2-gpt.md, which is in the scratchpad, so as not to anchor on it.
- The full suite was not run as one command; it ran as four parallel groups, each under 270 s.
- Denials: none. No .env was read, the bot was not started, and nothing outside the scratchpad was written.
