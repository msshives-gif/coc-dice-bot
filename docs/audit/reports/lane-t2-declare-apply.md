LANE T2 REPORT (talent marking, stage 2). Worktree <talent-worktree> (branch lane-t2 at 4dd6adc). Nothing is committed.

1. BASELINE
- docs/audit/mechanics-baseline-rolls.md. I relied on A1 (new option last), A3/A4 (how dice net and when the cap applies), A13/B2/B5 (INSERT columns; the row is immutable), B7 (roll_events: luck_spent only), B11/I3-I5 (request_id idempotency; the talent_spend writer _talent_spend_terms + _apply), C3/C4 (where extra lines go), C7/C8 (30-minute views, not persistent), D11/D12 (_is_latest; any later roll ends Luck), F1/F2/F5 (improvement is computed on read), G3 (record_roll only for a private participant roll), J1/J3/J4 (test conventions). Each one was re-read at 4dd6adc before I edited.
- reports/lane-t1-talent-tags.md: the parts data, check_parts, talent_check_lines, the tags, why T6 stopped. main.py /check as stage 1 left it (old lines 125-158) was re-traced.

2. BASELINE GAPS I TRACED
- cocbot/pulp/service.py:463-474 (_resolve) refuses a Keeper or outsider in a campaign channel, but cocbot/campaigns/checks.py:87-88 gives that same person their personal hero (Luck scope none). Result: a declared part that costs Luck is refused there through the writer's own message (pulp_campaign_channel); free parts can still be declared. Recorded in PULP.md section 7.
- tests/test_discord_layer.py:129: the fake interactions have no `id`, so main.py reads it with getattr(interaction, "id", None).
- tests/test_pulp_discord_integration.py:680-698 is a guard against apps/ calling private names. roll_views therefore uses the public RollService.luck_status, not _status.
- cocbot/characters/check_target.py:50 and :116: Idea and INT gave the same CheckTarget. This is the T6 cause, fixed by U7.
- cocbot/rolls/service.py:156: the positional _roll mapping. The new Roll fields are filled afterwards with dataclasses.replace.

3. ITEMS (all done)
U1 DONE. Class: talent effects existed only in view memory. Invariant: every talent part that acts on a roll has one append-only row, and upstream's rolls and roll_events are untouched. Mechanism: data/sql/105_roll_talents.sql (new). It holds:
- table roll_talents: row_id, roll_id, talent_key, part_id, how (auto/declared/applied), effect (bonus_die/easier/drop_penalty/NULL), luck_cost >= 0, replaces_roll_id, actor_user_id, request_id UNIQUE, created_at;
- CHECKs: applied if and only if replaces is set; non-auto rows need an effect; replaces < roll_id;
- a partial UNIQUE index on replaces_roll_id (a roll can be replaced once);
- no-update and no-delete triggers.
105 is added to the migration lists in tests/test_pulp_storage.py, test_occupations.py, test_playthrough_fixes.py and test_specializations.py. Tests: tests/test_pulp_roll_talents.py StorageTests (schema of rolls/roll_events identical before and after 105, from a database migrated to 104; the column list; applied once; update and delete refused; 9 planted bad rows refused).

U2 DONE. Class: talent lines lived in memory and were lost on re-render. Invariant: the roll message, its Luck re-render and /rolls read automatic, declared and applied lines from roll_talents; manual lines are worked out when the message is built. Mechanism:
- cocbot/pulp/roll_talents.py RollTalentService.check writes the auto rows in the roll's transaction (effect bonus_die, or NULL when not added: talents off or at the limit);
- RollTalentService.display gives the chain's rows, the unused manual parts and the buttons;
- pulp_text.roll_talent_lines renders them;
- roll_views.roll_embed builds its lines from the table (extra_lines is still accepted and appended after);
- talent_check_lines is kept as a wrapper over the same pieces.
Tests: test_u2_* (rows written; a fresh roll_embed with nothing in memory shows the line; off/capped rows; /rolls Talents field).

U3 DONE. Mechanism:
- main.py /check gains `declare` as the last option, plus an autocomplete (declare_choices: held manual parts with apply for the resolved subject, one entry per effect; every such part when the subject does not resolve).
- RollTalentService.resolve_declare/check run in one BEGIN IMMEDIATE: replay by request_id, then refusals, then the Luck paid through PulpService._talent_spend_terms + _apply ("talent_spend" pulp_events row, request_id = interaction id), then RollService.roll_check(commit=False) (new flag), then the rows.
- Effects come from the pure functions pulp rules.effect_possible/with_effect.
- Refusals, each with its own message: talent_not_held, rt_part_not_here, rt_impossible, pulp_luck_short, rt_not_pulp, plus rt_choose for a Keeper's-choice part entered without its effect.
- no_improvement: improvement_check_earned(..., talent_withholds=, replaced=), fed by Roll.no_improvement_talent and Roll.replaced_by, which are loaded from the rows (talent_facts).
- When a declared part with on_fail misses its required difficulty, a manual "For the Keeper to apply" line is shown; nothing is shown on success.
Tests: test_u3_* (Master of Disguise pays 10 and the pulp_events row carries the interaction id; replay writes nothing; 6 refusals write nothing; not Pulp; the insane fail/success lines; declared plus automatic within the limit; drop_penalty/easier; autocomplete), ImprovementRuleTests.

U4 DONE. Mechanism:
- RollService.insert_replacement (new) copies the old row with new dice or difficulty; level comes from success_level; a private participant roll gets the campaign_events 'roll' record.
- mechanics/dice.bp_candidates_from (extracted, so a fresh roll uses the same function).
- pulp rules.applied_tens: append on net >= 0, drop the last die on negative; easier keeps the dice.
- RollTalentService.refusal is the one decision point for buttons and presses. Order: not Pulp/no hero, replaced, not latest, older than 30 min, Luck spent, not held, part not usable or not free, used in the chain, effect impossible. The owner check is RollService.get, which gives NotFound.
- RollTalentService.apply is idempotent by request_id.
Tests:
- DiceArithmeticTests: an authored 15-case table (net -2..+2 against each effect); limits; an exhaustive enumeration showing that rolling then applying a bonus die (n -2..+2) or a dropped penalty die (n -2,-1) gives the same distribution as rolling with n+1, plus a control.
- test_u4_* (new roll with the old one unchanged; message edited; buttons rebuilt; each condition refused with nothing written; idempotent press that replays the same message; only the roller; the Keeper record; Luck on the new roll; replaced skill roll gets no improvement).

U5 DONE. Mechanism:
- roll_views.roll_view builds one LuckButtonView with an optional Luck button (luck_button None when not eligible) and apply_buttons (label from pulp_text.apply_button_label, at most 80 characters; at most 25 components in total).
- Parts beyond the room get pp_part_no_room ("declare it with /check declare: next time").
- After an apply, edit_message shows the new roll and a rebuilt view; the Luck cancel path also uses roll_view.
- Wording (manual_detail on_check/button): a part with a button says "press its button below if it applies"; a declare part says "Declare it before the roll with `/check declare:`" and "the bot takes it when you declare it"; a part with neither keeps its how. Other surfaces keep stage 1's wording.
Tests: test_u5_* (one view with Luck and apply; the wording of each kind; overflow; every label in every language within 80/100; no "press" after Luck).

U6 DONE. detail_embed adds a "Talents" field (pulp_text.roll_talent_field: each row of the chain with roll number, how, talent, effect, Luck paid, plus "Replaces roll #N" / "Replaced by roll #M"). recent_line tags "replaced by #M" / "replaces #N". detail_fields' improvement line gains the reasons "replaced by roll #M" and "<talent> was used on this roll". Tests in test_u4_* and test_u3_mod.

U7 DONE. Mechanism:
- CheckTarget.alias, set by named_roll_for: idea/灵感 give "idea", know/知识 give "know".
- Part.except_aliases (data key "except"); the validator checks that it is a list, that each entry is in NAMED_ROLLS, and that the entry's characteristic is one of the part's subjects.
- check_parts/check_modifiers take alias.
- Sharp Witted's die is now auto on check:INT with except ["idea"]. Photographic Memory is unchanged.
Tests: NamedRollTests, test_u7_sharp_witted_on_int_not_on_idea.

U8 DONE.
- docs/PULP.md "Talents in play": a new subsection on declaring and applying (the owner's decision; the book gives no timing, pp. 26 and 77, recorded as our reading); the automatic die stays at most one, with declared/applied effects in addition within five, as our reading; what is recorded; the Sharp Witted bullet; the 26 table statuses regenerated from the data.
- Section 7: buttons stop after 30 minutes or a restart; an applied effect cannot be undone; Luck spent first blocks applying; a new roll gets its own window; alias not stored; Keeper/outsider Luck declare; manual lines use current talents.
- docs/ROLLS.md: improvement table rows and a roll_talents paragraph.
- docs/MANUAL_TESTING.md: step 3 wording and a new "declare before the roll, apply after it" checklist.

Files: new cocbot/pulp/roll_talents.py, data/sql/105_roll_talents.sql, tests/test_pulp_roll_talents.py. Changed apps/discord_bot/main.py, apps/discord_bot/roll_views.py, cocbot/characters/check_target.py, cocbot/i18n.py (one block "BEGIN lane T2"; no stage 1 string edited, because the U5 wording uses new keys selected on /check), cocbot/mechanics/dice.py, cocbot/pulp/data.py, cocbot/pulp/rules.py, cocbot/rolls/rules.py, cocbot/rolls/service.py, cocbot/ui/pulp_text.py, cocbot/ui/roll_text.py, data/pulp/talents.json, the three docs, and 5 test files (section 5).

4. FAIL-BEFORE / PASS-AFTER (scratch <scratch>/lane_t2/)
- Old code (git archive 4dd6adc in .../base) with the new test file: "45 failed, 2 passed". The 2 passed are parent tests whose subtests all failed: no roll_talents table, no effect_possible, /check takes 6 positional args.
- Planted in a copy (.../planted), each run against its pinned test, then restored. Every planted run failed; every restored run passed:

| Item | Planted violation | Planted result |
|---|---|---|
| U1 | update trigger removed | 1 failed |
| U1 | replaced-once index removed | 1 failed |
| U1 | 105 adds an index on rolls | 1 failed |
| U2 | message ignores rows | 1 failed |
| U2 | auto rows not written | 1 failed |
| U3 | Luck not paid | 1 failed |
| U3 | improvement ignores rows | 1 failed |
| U3 | effect check skipped | 2 failed |
| U3 | not-Pulp check removed | 1 failed |
| U3 | Keeper line also on success | 1 failed |
| U3 | auto die counted before the declared one | 1 failed |
| U3 | declare not idempotent | 1 failed |
| U4 | drop first tens die | 4 failed |
| U4 | negative bonus appends a die | 4 failed |
| U4 | Luck-spent condition removed | 1 failed |
| U4 | chain-use condition removed | 1 failed |
| U4 | window condition removed | 1 failed |
| U4 | no Keeper record | 1 failed |
| U4 | press not idempotent | 1 failed (first attempt passed, see below) |
| U4 | replaced roll keeps its check | 1 failed |
| U5 | buttons ignore the room | 1 failed |
| U5 | old manual wording | 1 failed |
| U5 | Luck button dropped beside apply buttons | 1 failed |
| U6 | no Talents field | 1 failed |
| U6 | no replaced mark in the list | 1 failed |
| U7 | alias ignored | 1 failed |
| U7 | CheckTarget loses alias | 1 failed |
| U7 | validator accepts any except | 1 failed |

"press not idempotent" first PASSED: the "already replaced" guard hid it. I strengthened the test to require the replay to answer with the same message as the first press; the planted run then failed (1 failed) and the restored run passed.

5. EXISTING TESTS CHANGED
- Migration lists (4 files): 105 added (U1).
- tests/test_pulp_data.py:193: Sharp Witted was a manual reminder; it is now an automatic die on INT with except ["idea"]. U7 changes this by design.

6. FULL SUITE: 821 passed, 103 warnings, 5587 subtests passed in 156.08s (one run, timeout 270000 ms; baseline was 792 / 5373).

7. UNCOVERED (no test reaches these)
- Real Discord: edit_message on an ephemeral message after an apply, mention rendering of <@id> in an embed, a press after the 30-minute view stop or a restart.
- Two concurrent presses on the same roll: only the DB guards apply (BEGIN IMMEDIATE, the replaced-once unique index).
- Bilingual and Chinese rendering of the new /check lines: covered only by the label-length test and the i18n placeholder test.
- Docs prose and the PULP.md table are not tied to the data by a test (as in stage 1).
- Declare by a Keeper/outsider in a campaign channel (pulp_campaign_channel) is not driven.

8. CHOICES WHERE THE BRIEF WAS SILENT
- A declared effect acts on the typed count first and the automatic die second. So a waived penalty die lets the automatic die stand, and at the limit it is the automatic die that is not added (documented as our reading).
- An auto row with effect NULL records an automatic die not added. Off and capped are told apart by the roll's net count: at 5 the line is "capped" (also true when talents were off).
- Declare values are "talent:part:effect"; "talent" or "talent:part" are accepted when unambiguous, otherwise rt_choose.
- Apply refusal order checks "replaced" before "latest", so its own message is reachable.
- The new roll gets a fresh created_at, so its own 30-minute window (documented).
- An applied row is written on the new roll only. Display, improvement and "used once" read the whole chain.
- Who applied is shown as <@actor_user_id>.
- Undeclared declare parts keep stage 1's failure emphasis (the table may still apply them by hand); only declared rolls get the Keeper wording.
- The Keeper record for a replacement uses the same summary format, with subject_label.
- Unused stage 1 wrappers check_talents/check_talent_lines are kept and now pass the alias.

9. DENIALS AND LONG JOBS
- Denials: none.
- Long jobs: none detached. The full suite ran in the foreground three times (152 s, then 156 s final), each under the 270000 ms timeout. No .env read, nothing committed, the bot not started.
