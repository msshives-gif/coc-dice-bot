LANE T5 REPORT (builder; worktree <talent-worktree>, branch lane-t2 at 2899f8c, nothing committed)

1. BASELINE
- Tree clean at 2899f8c before editing. I relied on reports/audit-al-talents2-closing-record.md (F1, N1, N2, "also seen"), reports/audit-am2-gpt.md (M1, m1, m2, n1-n4), and the book text for p. 25 (Beady Eye) and p. 19 (Hunter).
- Scratch copy of the base: <scratch>/t5/base (made with git archive HEAD). Fail-before runs were done there. Logs: .../scratchpad/t5/base_run2.log, full2.log.

2. BASELINE GAPS TRACED
- cocbot/pulp/roll_talents.py:121-137 keeper_record judged with consequence(natural=True). It listed only the roll's own rows, so:
  - after Luck, the line still gave the instruction;
  - a replaced roll still gave it;
  - the replacement never carried a consequence declared on the earlier roll. Base also MISSES the instruction when an applied effect leaves the roll failing (shown by the accuracy row below).
- cocbot/ui/pulp_text.py:360: undeclared parts used failed=not roll.met, which ignored versus (GPT n2).
- pulp_text.py:333 and :354: declared, applied and consequence lines used talent_display, not part_name (GPT m1).
- cocbot/ui/roll_text.py:96-110: the reason was rendered in "both" and then nested in a "both" line, so it repeated four times; no tag (GPT m2). This also affected plain rolls ("earned / 获得" repeated).
- cocbot/pulp/data.py:64,186 and data/pulp/{archetypes,occupations}.json: skills_as_printed.
- data.py:356-362: the loader had no label length limit and allowed versus beside apply.

3. ITEMS (all DONE)
Y1. Class: a line that tells someone to act is judged on an earlier state of the roll.
  Invariant: the Keeper's record gives a consequence exactly when the player's message for the chain's current roll does. A replaced roll says it was replaced and by which roll, gives no instruction, and keeps its history.
  Mechanism:
  - consequence() is the one decision. Its natural= parameter is removed, so it always reads the roll as it stands.
  - keeper_record (computed when the history is drawn, from campaigns/service._event) returns {roll, replaced_by, rows}.
  - A replaced roll: due=False on every row, and replaced_by is set.
  - Otherwise, every part declared on the chain is judged by consequence() on this roll.
  - pulp_text.roll_event_detail renders the new ev_rt_replaced_by segment (tagged 🤖). A part declared on an earlier roll shows only its consequence line.
  Files: roll_talents.py, pulp_text.py, i18n.py (new T5 block), docs/PULP.md (the Keeper-record paragraph rewritten).
  Tests in tests/test_pulp_talents_t5.py:
  - CensusTests.test_y1_walk_covers_every_declared_part_with_a_consequence (16 parts, authored WALK);
  - KeeperAgreementTests.test_y1_keeper_line_and_player_message_agree: 16 parts x {none, met control, Luck turning it, applied effect turning it, Luck leaving it failed (versus)} x en/zh/both, through /check, the Luck and talent buttons and render_history (HistoryView.lines; each line asserted to be on the screen). Counts asserted: none 48, met 48, luck_turn 45, applied 18, luck_fail 3. Due is authored per scenario;
  - test_y1_gpt_m1_language_after_luck;
  - test_y1_gpt_table_rows: accuracy with four applies then 55->50 (and at 55 the chain's current roll carries the consequence while the replaced rolls do not), intimidating with Scary Hard->Regular, vision with Hard 32->25 by Luck.
Y2. Class: failure emphasis decided without the part's own number.
  Invariant: a versus part is judged against its number, declared or not.
  Mechanism: roll_talent_lines passes consequence(h.part, roll) as failed. manual_part_lines gets judged=(number, difficulty). When it is due, it uses the new pp_part_failed_versus wording ("Judged against 75 ... does not meet ..."), because "This roll failed" would be false when the skill succeeded.
  Test: test_y2_undeclared_versus_part_is_judged_against_its_number (9 rows: 75 and 76 at Regular, 37/38 Hard, 15/16 Extreme, skill 1 and 90).
Y3. Class: a labelled part named without its label.
  Mechanism: roll_talent_lines uses part_name for every recorded row (declared, applied, consequence lines).
  Renderers checked:
  - roll_talent_lines: fixed;
  - roll_talent_field and roll_event_detail: already part_name;
  - buttons and autocomplete: already;
  - _auto_die_lines: auto rows only; no labelled part is auto;
  - improvement line: talent key only; no labelled part has no_improvement.
  Tests: RowNameTests.test_y3_every_row_renderer_names_the_part (4 labelled parts x declared/applied x 3 langs x 3 renderers = 72, plus an unlabelled control); MessageTests.test_y3_gpt_m1_beady_eye_applied_lines_name_the_part (GPT's dice: 85->75->25, both applied lines named, 3 langs).
Y4. Mechanism:
  - roll_text.detail_fields renders the reason per language as an {en, zh} dict inside "Improvement check: {status}", so bilingual mode says each thing once for every branch.
  - The talent branch uses data_lang (the English talent name once) and a 🤖 tag. I edited rt_improvement_talent in place: "no: {tag} · {talent} was used on this roll".
  Test: test_y4_improvement_line_says_each_thing_once_and_tags_the_talent (Master of Disguise, 23; plus a plain control).
Y5. Removed skills_as_printed from data/pulp/archetypes.json (22) and occupations.json (68), from Archetype in data.py and from the loader.
  - The JSON was rewritten by a script with indent=1 and ensure_ascii=False. Round-trip was byte-identical before the edit; the git diff is deletions only, 926 lines.
  - test_pulp_data: the two assertions now check the structured lists. Occupation slots must be non-empty, count >= 1, and options present unless kind "any". Hunter's skills tuple is authored from p. 19.
  - New class pin NoTextAsPrinted.test_no_field_holds_the_book_as_printed walks every JSON in data/ for a key containing "printed" or "verbatim".
  Census of data/: nothing else holds a list or sentence as printed. The issues notes quote at most a single name ('Navigation', 'Operate Heavy Machine', 'Private Detective') and the formula notes Opus already cleared. suggested_occupations are names.
  READER REPORTED, not edited: docs/audit/tools/compare_transcriptions.py:81,114 reads skills_as_printed (lane A's transcription comparison tool). It will KeyError on the new data at :81. It is an audit record, so it is left to you.
Y6.
  - The Beady Eye summary now reads: "An aimed shot at a small target (Build -2), or a shot into a melee, takes no penalty die for it." (p. 25).
  - The loader refuses a label over LABEL_MAX = 40 and a versus on a part with apply.
  Tests: CensusTests.test_y6_beady_eye_summary_keeps_the_aimed_condition; LoaderTests.test_y6_label_length_is_bounded (41 and 200 refused, 40 accepted); test_y6_versus_is_refused_beside_an_effect_the_bot_applies (Insane language versus 60 control accepted).
Y7.
  - docs/MANUAL_TESTING.md talent checklist:
    - step 1 adds Insane stealth;
    - step 5 declares the removed power_lifter (a talent_not_held refusal), then switches the language back;
    - step 6 uses a Hard Stealth roll and Shadow (Power Lifter is gone by then);
    - step 7 checks the Keeper's record for a failure left standing, a Luck-turned roll and a replaced roll.
  - docs/PULP.md section 7 gains two lines: (a) a Keeper's or outsider's own hero in a campaign channel is sent to use the /pulp commands elsewhere (Resilient's points, talent_luck, wound); (b) roll_talents is append-only against update and delete by triggers, INSERT OR REPLACE would still replace, and no code does (the scan test).
  No test reads these docs beyond the suite's existing doc tests, which pass.

4. FAIL-BEFORE / PASS-AFTER (new tests copied into the base scratch copy)
- Base: "117 failed, 29 passed, 1 warning, 390 subtests passed".
  - Y1 walk: luck_turn 45/45 and applied 18/18 fail. The none, met and luck_fail controls pass on base.
  - gpt_m1_language: 3/3 fail. gpt_table: 9/9 fail, including base missing the instruction on the chain's current roll at 55.
  - Y2: 7 of 9 rows fail (the 2 rows not due at skill 90 pass).
  - Y3: the message renderer fails 24/24 (rolls and keeper pass, controls); beady repro 3/3 fail.
  - Y4: talent en/zh/both fail and plain "both" fails (plain en/zh pass).
  - Y5 NoTextAsPrinted fails. Y6: 3/3 fail.
- After, in the work tree: "33 passed, 1 warning, 506 subtests passed" (t5 + test_pulp_data). The final t5 file run gave "11 passed, 267 subtests passed".

5. EXISTING TESTS CHANGED
- tests/test_pulp_talents_t3.py:246: the SimpleNamespace roll stub gained effective=1, difficulty="regular". roll_talent_lines now asks consequence() (Y2's one decision) about every manual part, so the stub needs the roll's number. The assertions are unchanged.
- tests/test_pulp_roll_talents.py:331: the expected improvement text is now "no: 🤖 Auto · Master of Disguise was used on this roll", the tag Y4 asks for.
- tests/test_pulp_data.py:103 and :139: the skills_as_printed assertions were replaced as Y5 asks.

6. FINAL FULL SUITE (work tree, timeout 270000): EXIT=0, "890 passed, 103 warnings, 8874 subtests passed in 173.51s" (878 + 12 new).

7. UNCOVERED
- Real Discord delivery.
- Chinese wording of the two new strings, beyond render checks.
- talent_check_lines/check_talent_lines still take a caller's failed flag. No app code calls them (grep: only tests), so Y2's decision does not reach them.
- "Luck leaving it failed" is reachable only for a versus part: Luck options never stop below the required level (rolls/rules.upgrade_targets). The walk has it for Insane language only.
- The "applied effect" scenario exists only for the 6 subjects with a free after-roll part (STR, POW, firearms, Intimidate, Spot Hidden, Stealth).
- Opus's side remark that the separate "spent Luck" history event names no roll is not addressed (not in the brief).

8. CHOICES WHERE THE BRIEF WAS SILENT
- The replaced-roll segment is tagged 🤖 Auto, worded "replaced by roll #N, which stands in its place; nothing on this roll is for the Keeper to apply". It is shown for any replaced roll, even one with no talent rows of its own.
- On the replacement's record, a part declared on an earlier roll shows only its consequence line when due (no repeated "declared" line). When not due it is not named there; the player's message still names it.
- Y2 wording: a new pp_part_failed_versus string (in the T5 block) instead of "This roll failed", which would be false when the skill succeeded.
- Y3: limited to recorded rows. The held-but-unused manual lines (manual_part_lines, shared with the sheet and the talent lists) still use the talent name, and they are told apart by their own text.
- Y4: the 🤖 Auto tag (the bot withholds the check), placed before the talent name inside the reason.
- LABEL_MAX = 40 lives in data.py.

9. DENIALS AND LONG JOBS
- No denials.
- No job over 4:30. The full suite ran twice, about 186 s and 174 s, each under an explicit 270000 ms timeout. The second run was needed because I added a test-only check after the first.
- One scratch-script name clash (enum.py shadowed the stdlib); it was renamed and the scratch file removed.
