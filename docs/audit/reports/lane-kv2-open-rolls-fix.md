REPORT LANE KV2

Worktree <repo> (branch lane-r, base a95cab0). Nothing committed. Full suite from the worktree: 1132 passed, 11125 subtests passed, 103 warnings, 127.40 s (budget 150 s), exit 0.

1. ITEMS
Z1 DONE. cocbot/pulp/roll_talents.py _after_commit: "except Exception as e: raise RollStored(...) from e" (no class list; BaseException that is not Exception passes). RollStored docstring updated; the now-unused CharacterError import removed (line 25, back to what it was before lane Kv).
 Callers of RollTalentService.check/apply and what each does with RollStored (grep of RollTalentService( in apps/ and cocbot/: only these):
 - apps/discord_bot/main.py check (via run_check): now catches RollStored -> private kv_roll_stored answer (Z2). Its CheckTargetError/CharacterError handlers do not catch it (RollStored is a plain Exception).
 - apps/discord_bot/roll_views.py KeeperPickView._roll_body (via run_check): RollStored is neither CheckTargetError nor CharacterError, so stated stays False -> the outer "except Exception" closes the request and sends tk_failed (the /rolls warning). Not a refusal.
 - apps/discord_bot/roll_views.py LuckButtonView._apply (apply): now catches RollStored -> private kv_roll_stored answer (Z2). Its NotFound/CharacterError handlers do not catch it.
 - main.py autocomplete's (CheckTargetError, CharacterError) handlers wrap plan_check only (no commit).
 Pins: tests/test_lane_tk.py KeeperPickTests._fault_cases +6 cases ("target error after commit", "locked after commit", "runtime after commit" x Roll with it / Roll without), each: 1 roll, closed and finished, told tk_failed, every later press refused as closed. NotFound-after-commit pins and the 2 before-commit controls kept unchanged. _raising generalized: one planted read of RollService._get after the commit, the class picked by where (_AFTER_COMMIT_READ tuple).
Z2 DONE. main.py check: "except RollStored:" log.exception + send_message("⚠️ " + kv_roll_stored, ephemeral=True). roll_views.py LuckButtonView._apply: "except RollStored:" log.exception + _reply(...) (ephemeral); the roll message is not edited. Pins: tests/test_lane_kv.py StoredRollAnswerTests.test_check_answers_a_stored_roll and .test_the_after_roll_talent_button_answers_a_stored_replacement: RuntimeError planted at the first out-of-transaction _get (asserted to hit the new roll's id), in en, zh, both: the exact answer as the only response, ephemeral, no follow-ups; rolls stored (check: one per run; button: the replacement, and its roll_talents row (new id, power_lifter, applied, bonus_die, replaces old id)).
Z3 DONE (tests/test_lane_kv.py):
 - TableTests.test_heal_by_a_participant_is_posted_for_every_kind_and_option: 3 kinds x extreme x medicine, in TABLE and SIDE (posted) and LOUNGE (caller-only), under both stored rules; 72 cells, count authored.
 - RulesDisplayTests.test_another_rule_changed_keeps_a_stored_private_and_reads_public: via the /keeper rules command (critical_max 2) after a hand-stored private rule: new version = +1, critical_max 2, '"roll_visibility": "private"' in the new rules_json, plan_check private False, rules_summary "rolls public".
 - WordsTests.test_the_hidden_options_say_what_they_do: exact text added (see 3).
 - TableTests.test_the_luck_button_on_a_participants_check: /check STR in TABLE and SIDE under stored public and private: result posted; prompt send_message ephemeral; the spend edits the prompt (embed None, view None), no follow-up, the public message edited once with the new embed; stored public, luck_spent 5; no roll history line.
 - Second linked channel: WHO gains "participant in a second linked channel" (ALICE, SIDE); setUp links SIDE to Masks; the whole participant row of the table (every action, both rules) runs there too.
Z4 DONE. docs/ROADMAP.md (rule marked retired in this fork; the DM open item replaced by a sentence on rolls open to the Keeper + private channels). docs/ROLLS.md section 1 heading "The starting point (before rolls were stored)" + one framing line; section 6 states the one case a new private line is still written. docs/PULP.md Talents in play (failure before the roll closes with nothing rolled; /rolls shows whether a roll was made); section 7 talent_add/remove/table entry split (table: nothing stored, reaches no one - checked: pulp_cog.table stores nothing; talent_add/remove call the service, which commits and writes each active campaign's history, before _send). docs/CAMPAIGNS.md first sentence and step 3; README.md Keeper bullet (one clause, pointer kept). docs/MANUAL_TESTING.md Luck line, K step "/check 50 hidden:True" (K has no investigator), heal step needs a Pulp campaign.
 Same class fixed beyond the listed lines (sentences promising "every roll"): docs/PULP.md lines ~296, ~668, ~674; README.md ~145; docs/ROLLS.md section 6. 
Z5 DONE. docs/PULP.md section 7, after the private-rolls entry: five entries (private rule carried forward; ordinary /check or "Roll without" redelivered stores two; participant heal writes no history line; declare list offers the Keeper's choice with hidden typed, then refused; public post refused -> private result, history keeps the change).

2. FINDINGS
Review A: M0 left (owner deciding). MINOR 1 -> Z4 (MANUAL_TESTING Luck line) + Z3 Luck-button test. MINOR 2 -> Z4. MINOR 3 -> Z4 (ROLLS.md s6). NOTE 4 -> Z4. NOTE 5 left (owner deciding). NOTE 6 no change (reviewer judged right). NOTE 7 -> Z5 + Z3 rule test. NOTE 8 -> Z5. NOTE 9 left (helper limit, no test needs it; not in brief). NOTE 10 left (older display issues, not in brief). NOTE 11 -> Z5. Lens 1 gaps: Luck button cell and second linked channel -> Z3; second participant not added (not in brief). NOT COVERED (V8 user-facing) -> Z2.
Review B: MAJOR 1 left (owner deciding). MAJOR 2 -> Z1 (census +6). MAJOR 3 -> Z5 limit only (documented, not fixed, per brief). MINOR 1 -> Z2. MINOR 2 -> Z3 (all three now fail, see 4). MINOR 3 -> Z4. NOTE 1 -> Z5. NOTE 2 (map) left: the papers are not mine to edit. Lens 5 table limitations (render-derived expectations) left.

3. DECISIONS (brief left open)
- New string, tk_failed did not fit (it says "may have been recorded" and "This request is closed"): key kv_roll_stored
  en: "The roll was made and stored, but showing it failed: look at `/rolls` to see it."
  zh: "这次检定已掷出并记录，但显示时出现故障：请用 `/rolls` 查看。"  (shown with "⚠️ " before it)
- Both new handlers log.exception (before, discord.py's error path logged the escaped exception; kept the diagnostic).
- /check hidden description changed (the old one did not name the channels): "Only you see the result (a campaign's players cannot use it in the campaign's channels)" (87 chars). Old: "...(not for a campaign's players: their rolls there are open to the Keeper)".
- Second channel as a full WHO row (all actions), not only /check.
- Heal test runs under both stored rules and three channels.
- Fixed the extra "every roll" doc sentences listed under Z4 (same class).

4. PLANTED MISTAKES (scratch copies under <scratch>/kv2-pins/<name>; run: tests/test_lane_kv.py + tests/test_lane_tk.py)
- z1_narrow (except CharacterError restored): 4 failed - census subtests "target error after commit" x 2 buttons, and both Z2 tests. (The OperationalError/RuntimeError census cases pass under the narrow catch: the view's generic handler closes them anyway; they pin the view's behaviour for every class.)
- z2_main (handler removed from /check): 1 failed (test_check_answers_a_stored_roll).
- z2_apply (handler removed from _apply): 1 failed (the button test).
- z3_heal (extreme campaign heal ephemeral, review B's survivor): 24 failed subtests (every extreme=True cell in TABLE and SIDE, both rules).
- z3_rule (private rewritten to public on any change): 1 failed (the new rules test).
- z3_desc (description "can use it too"): 1 failed (hidden options test).

5. EXISTING TESTS CHANGED; COUNTS
- tests/test_lane_tk.py FAULT_CASES 44 -> 50: "28 + 5 + 7 + 4 = 44; lane Kv2, Z1: 3 more classes x 2 buttons = 6 (44 + 6 = 50)" (comment in file). _raising generalized for the new where values; the NotFound path unchanged in behaviour.
- tests/test_lane_kv.py TableTests: WHO +1 row, setUp links SIDE, walked 154 -> 176 ("8 who x 11 = 88 cells per rule, 176 in all"). test_the_hidden_options_say_what_they_do: exact-text assertion added (old assertions kept). New: STORED constants, StoredRollAnswerTests, _store_private helper.
- Suite: 1132 passed, 11125 subtests, 127.40 s. test_lane_kv.py 2.35 s -> 3.77 s (11 -> 16 tests, 172 -> 276 subtests). test_lane_tk.py 37.47 s -> 36.79 s (51 tests, 1243 -> 1249 subtests).

6. UPSTREAM FILES TOUCHED
- apps/discord_bot/main.py +7/-1: two local imports (render, RollStored), the 4-line RollStored handler, the hidden description line. Local imports to avoid touching the module import block.
- apps/discord_bot/roll_views.py +5/-1: import RollStored beside RollTalentService, 4-line handler.
- cocbot/i18n.py +3: the new string in the lane Kv block.
- README.md +3/-2, docs/ROADMAP.md +4/-2, docs/ROLLS.md +4/-2, docs/CAMPAIGNS.md +2/-2, docs/MANUAL_TESTING.md +3/-3: the sentences the brief named, each rewritten in place.

7. UNCOVERED / DENIALS / LONG JOBS
UNCOVERED:
- Every Z4/Z5 doc sentence (checked by reading the code only).
- Post-commit exception paths OUTSIDE _after_commit, found, not widened (stop rule): main.py check after run_check returns (roll_embed, roll_view, send_message raising) and LuckButtonView._apply after apply returns (roll_embed, roll_view, edit_message raising): the roll is stored and the caller gets no answer. (KeeperPickView's are covered by its generic handler.)
- Z2 tests plant one class (RuntimeError) and the /check one runs outside a campaign (LOUNGE) only.
- The two log.exception lines; real Discord display.
- The catalogue string kv_rules_private_retired still says "the Keeper sees every roll in the campaign's channels" (overpromise, same class as Z4); left because lane Kv pins its exact text (invariant 1).
DENIALS: none.
LONG JOBS: none; longest single command was the full suite at 127 s.
