LANE T4 REPORT (talent fix round W1-W13). Worktree <talent-worktree>, branch lane-t2 at e7dcc9d plus uncommitted edits. Nothing committed.

1. BASELINE
- Read in full: reports/audit-aj-talents2-record.md (M1, m1, m2, n1-n4), reports/audit-ak2-gpt.md (M1, m1-m7, n1-n4), reports/lane-t2-declare-apply.md, reports/lane-t3-talent-fix.md, briefs/lane-t2-declare-apply.md.
- Book: pulp-cthulhu-full-text-pymupdf.txt, used only by the scratch n-gram sweep (W11). No book text written anywhere.
- Re-traced at e7dcc9d before editing: roll_talents.py (all), pulp_text roll/manual/who/field functions, roll_views.py, main.py /check and declare autocomplete, pulp_cog talent commands, PulpService _talent_spend_terms/_resolve/add/remove_talent, RollService roll_check/insert_replacement, CampaignService._event/context, keeper_text.event_line, campaigns/checks _scope/plan_check.
- Baseline tests: talent files 71 passed / 3483 subtests; full suite at the base was 856 passed / 7686 subtests (brief).

2. BASELINE GAPS TRACED
- cocbot/pulp/roll_talents.py:383 (display): _choices gives one button per effect; refusal (:317) accepted any effect in part.apply. This is Opus M1.
- cocbot/ui/pulp_text.py:292: who-applies was decided by roll.campaign_id. A Keeper's or outsider's own hero in a campaign channel has a campaign_id but luck_scope 'none' (rolls/service.py:191-196). This is GPT m2.
- apps/discord_bot/main.py:257: the declare autocomplete with no subject skipped the ruleset check. Its plan for a numeric target would also have given STANDALONE_PROFILE, so the rules come from standalone_profile(inv.ruleset) outside a campaign.
- main.py:157: reply_error had no Ctx, so the refusal was in English.
- rolls/service.py:248: the replacement's Keeper record used subject_label ("Stealth (trained)"); a fresh roll records target.label ("Stealth"). The fresh form is pinned by tests/test_hidden_and_english.py ("#id STR 60"), so the replacement now copies the label from the replaced roll's own record.
- Talent names are English only (no Chinese talent names exist), so "display name in either language" means the English name in every language mode.

3. ITEMS (all DONE)
W1. Class: an effect choice the book gives the Keeper is made by the roller after seeing the dice.
- Invariant: after the roll, at most one button per part. Its effect is fixed by facts the dice do not change: easier above Regular, else the bonus die, else none.
- Source of truth: p. 26 (Keeper's choice), the reading recorded as ours.
- Population: authored census, 3 parts: scary.intimidate, shadow.stealth, handy.repair.
- Mechanism: rules.after_roll_effect. roll_talents.after_roll_choices feeds display. refusal, the one decision point, refuses any other effect with the new rt_apply_other_effect. On a /check message the part keeps its text plus one sentence naming only the offered effect (pp_part_press_one), or pp_part_choice_declare when no button is offered. The declare option still offers both effects.
- Tests (tests/test_pulp_talents_t4.py):
  - AfterRollChoiceTests: census; authored table (9 rows); exhaustive enumeration over skills 1/25/40/50/60/80/99 x 3 difficulties x net -2..2 (105 cases), best press-or-not equals always-press; control: the old informed pick gives 18/25 against 3/5 at 60 Hard.
  - CommandTests.test_w1_*: 27 rolls through /check. At most one button, the expected label, the line names only the offer, and a forced press of the other effect is refused with nothing written.
W2. Class: a declared part that changes no dice lost what the table needs; a hand-judged number was ignored.
- Invariant: a declared no-effect part shows its own text and how under the manual tag. With versus, the consequence follows the roll's number against versus at the required difficulty, and the line names the number.
- Mechanism:
  - Part.versus (data key "versus"). The loader requires a whole number 1-100 on a manual declare part. Insane language carries 75.
  - roll_talents.consequence(part, roll, natural=) is the one decision, used by the message and the Keeper record.
  - New strings pp_rt_failed_versus and pp_rt_met_versus.
  - Insane language's how is reworded.
- Tests:
  - test_w2_insane_language_consequence_follows_75: GPT's four rows plus two at Hard (40 against Hard 37 due; 37 not due); roll 4 still SUCCESS against the skill.
  - test_w2_constitution_and_sense_of_direction_keep_their_part_line.
  - test_w2_versus_is_data_validated_by_the_loader: census and 5 planted bad values.
W3. Class: two parts of one talent cannot be told apart where the player chooses.
- Mechanism:
  - Part.label. The loader requires it when a talent has 2 or more manual parts with apply or declare.
  - pulp_text.part_name, used in button labels, autocomplete names and /rolls rows.
  - Data labels (our words): night_vision spot "spotting in the dark", shoot "shooting in the dark"; beady_eye small "small target", melee "into a melee".
- Tests:
  - test_w3_labels_are_required...: census, plus planted missing and blank labels.
  - test_w3_every_choice_is_told_apart_and_fits: every part, every language; buttons 80 or less and autocomplete 100 or less, uncut and distinct.
  - test_w3_beady_eye_buttons_name_the_part.
W4. Class: the Keeper is named where the Keeper has no sheet.
- Mechanism: pulp_text.keeper_applies(roll=, context=), one decision:
  - for a roll: luck_scope == 'campaign';
  - for a Pulp action: its resolved campaign context or campaign name, which only a participant's action has.
- Used by roll_talent_lines, confirm_text, outcome_text, wound_text, pulp_cog table and talents.
- Test: test_w4_who_applies_follows_participation (participant, the Keeper's own hero, an outsider's hero, personal; luck_scope asserted).
W5. Mechanism:
- rolls.service.luck_scope(plan, investigator=) is extracted from roll_check and is now the one decision.
- declare_choices(..., can_pay=) leaves out parts with luck.
- The main.py autocomplete offers nothing unless the rules in force are Pulp, and passes can_pay = luck_scope != 'none'.
- manual_detail(can_pay=) drops the declare and Luck hints of a Luck part; roll_talent_lines passes roll.luck_scope != 'none'.
- Not enough Luck and a bonus die at the limit are still offered (docs say so).
- Tests:
  - test_w5_offers_follow_the_rules_in_force: personal control; Luck 5 still offered; standard campaign gives an empty list with no subject, with STR and with an unresolved subject, and no hint on the roll.
  - test_w5_no_luck_part_offered_without_a_luck_scope: the Keeper's own hero in a Pulp campaign channel; a free part stays; control outside the channel.
W6. Mechanism:
- main.py /check passes Ctx(db_path, user, guild, lang, channel) to reply_error. views.py is unchanged.
- roll_talents.echo cuts a typed value to ECHO_MAX=60 characters in rt_part_not_here and talent_not_held.
- Test: test_w6_*: 5 refusal kinds x zh/both, Chinese present, no English in zh, nothing written; a 2100-character value gives a reply under 300 characters.
W7. Class: every command that takes a talent as typed text.
- Mechanism: rules.talent_key_for(text, keys) matches the key or the name, ignoring case and punctuation. Used in PulpService._talent_spend_terms (/pulp talent_luck and its preview), add_talent, remove_talent and resolve_declare.
- Test: test_w7_*: all 19 insane talents x key/name/UPPER x 3 languages (171), Tough Guy by name, Hardened not-held control, declare/remove/add by name.
W8. Mechanism: roll_views apply edit and public_message.edit now set content=None. All six edits set content, embed and view.
- Tests:
  - SourceTests.test_w8_every_edit_of_the_roll_message_sets_its_content: AST census of roll_views.
  - test_w8_apply_after_a_cancelled_luck_prompt_clears_the_text: GPT m6 sequence.
W9. Mechanism: rt_row gains {tag}, edited in place. roll_talent_field renders each row with data_lang and both-language dict params, using pulp_text.row_mode (auto if the row has an effect, else manual) and part_name.
- Test: test_w9_rolls_detail_rows_are_tagged_and_said_once, a walk over every part and every row kind x 3 languages (171).
W10. Mechanism:
- Event.roll_detail is filled by CampaignService._event for kind 'roll' from roll_talents.keeper_record (JSON of declared/applied rows, with due computed on the roll as made).
- keeper_text.event_line appends pulp_text.roll_event_detail; each segment is tagged.
- New strings: ev_rt_declared, ev_rt_keeper, ev_rt_against, ev_rt_applied.
- RollService._keeper_label gives the replacement the replaced roll's record label.
- Tests:
  - TextTests.test_w10_keeper_record_detail_is_tagged_in_every_language: walk over every declarable/appliable part x due x 3 languages.
  - CommandTests.test_w10_keeper_record_names_declared_parts_and_replacements: private campaign rolls; consequence on a fail and not on a success; replacement "#N Stealth 60 (regular)" names Shadow and "replaces roll #old"; zh and both tagged.
W11. Done; see section 7 for test coverage.
- Scratch sweep: <scratch>/lane_t4/ngram.py. It compares every string value in data/pulp/*.json, ids/keys/lists skipped, against the whole book (word tokens).
- Before: 10 strings with runs of 7 words or more:
  - fast_load summary (10);
  - Insane language summary (9);
  - handy summary (8);
  - beady_eye and night_vision summaries (7);
  - Insane power summary (7);
  - bout_summary Phobia (7);
  - bout_real_time Phobia and Mania (7);
  - occupations.json Art/Craft slot note (7).
- All 10 reworded with the same meaning.
- After: longest shared run is 6 words, in 17 strings, e.g.:
  - talents/37 part "a dog a cat a parrot";
  - weird_science "build and repair weird science devices";
  - beady_eye summary "at a small target build 2";
  - psychic_power skill list;
  - Insane language part "or one archaic or mythos language";
  - Insane speed "at least 1d3 rounds of movement";
  - Insane recall "an edu know or skill roll" / "and suffer a bout of madness";
  - Insanely hard to hit "bonus die on all dodge rolls";
  - failed_casting "from the sky for 1d6 rounds";
  - bout_summary 5 "1d10 hours or more the hero";
  - occupations source note "call of cthulhu and pulp cthulhu" (the book title);
  - occupation 59 "art craft typing or short hand".
- No test pinned the old phrases.
W12. Mechanism: RollTalentService.check re-runs resolve_declare inside BEGIN IMMEDIATE on the talents re-read from the database. A mismatch gives pulp_changed; a talent no longer held gives talent_not_held; both roll back.
- Tests:
  - test_w12_declaration_is_checked_again_inside_the_transaction: GPT n3, the plan made, the talent removed through another connection, refused, nothing written; held control.
  - SourceTests.test_w12_no_code_writes_roll_talents_with_a_replacing_insert: scans cocbot/, apps/, data/sql/ with positive and negative controls.
W13.
- docs/PULP.md "Talents in play":
  - who-applies via one decision;
  - the declared no-effect part line and versus;
  - refusal language and echo;
  - lookup by name in every talent command;
  - what the declare list leaves out, and that not enough Luck and the limit are still offered;
  - the in-transaction re-check;
  - the Keeper's-choice reading (one button, our reading, p. 26);
  - labels;
  - tagged /rolls rows;
  - the Keeper history detail.
- docs/PULP.md section 7:
  - a replacement opens its own thirty-minute window;
  - an apply follows the roll's stored rules even after a campaign rules change;
  - the Keeper/outsider declare limit, now not offered;
  - Luck paid away from a roll does not withhold the improvement check (Iron Liver and Master of Disguise, generalized);
  - Insane language judged against 75 for its consequence, while the roll, its record and its improvement check follow the skill. This replaces the old line.
- docs/MANUAL_TESTING.md: the Scary step now expects one button; new checklist "Talents: one button per part, the Keeper's record, names" (8 steps).

Files changed (all under <talent-worktree>):
- apps/discord_bot/main.py, pulp_cog.py, roll_views.py
- cocbot/campaigns/service.py, i18n.py (block "BEGIN lane T4"; rt_row edited in place for W9), pulp/data.py, pulp/roll_talents.py, pulp/rules.py, pulp/service.py, rolls/service.py, ui/keeper_text.py, ui/pulp_text.py
- data/pulp/talents.json, tables.json, occupations.json (one note)
- docs/PULP.md, docs/MANUAL_TESTING.md
- tests/test_pulp_roll_talents.py, tests/test_pulp_talents_t3.py
- new tests/test_pulp_talents_t4.py (22 tests)
No migration touched; views.py, specializations.py, creation_views.py, characters_cog.py, characters/service.py and cocbot/occupations/ untouched.

4. FAIL-BEFORE / PASS-AFTER (scratch <scratch>/lane_t4/)
Old code: git archive e7dcc9d in .../base, with the new test file copied in. Result: "367 failed, 8 passed, 235 subtests passed".
- Parent tests counted as passed whose subtests failed:
  - w1 commands: 27 subfailed;
  - w2 language: 6;
  - w2 con/direction: 4;
  - w4: 2;
  - w9: 171;
  - w8 AST: 2 (the old apply edit had no content).
- Failed outright: one_effect table (9 sub), enumeration, w2 versus, w3 x3, w5 x2, w6 (10 sub), w7 (114 sub), w8 command, w10 x2, w12 recheck.
- Passing on base by nature:
  - the two-effect census (data unchanged by design);
  - the replacing-insert scan (no such code existed; shown by plant below).

Planted in a copy of the new tree (.../planted), each against its pinned test, then restored:

| Planted violation | Result |
|---|---|
| W1 refusal accepts the other effect | 9 failed |
| W1 display and refusal both as stage 2 | 9 failed |
| W1 rule: bonus die before easier | 12 failed |
| W1 display alone back to every effect | passed (refusal, the one decision point, still filters the buttons: by design) |
| W2 consequence ignores versus | 3 failed |
| W2 no part line on a declared no-effect part | 10 failed |
| W3 button without label | 7 failed |
| W3 validator accepts a missing label | 1 failed |
| W4 who follows campaign_id | 2 failed |
| W5 Luck parts offered without scope | 2 failed |
| W5 no rules check with no subject | 1 failed |
| W5 hint kept without scope | 1 failed |
| W6 reply_error without the language | 10 failed |
| W6 echo not cut | 1 failed |
| W7 service looks the typed text up as a key only | 115 failed |
| W7 resolver compares raw text | 115 failed |
| W8 apply edit without content | 2 failed |
| W9 rows untagged, rendered per language | 171 failed |
| W10 no talent detail in the record | 1 failed |
| W10 replacement label from the roll row | 1 failed |
| W12 no re-check in the transaction | 1 failed |
| W12 INSERT OR REPLACE in _insert | 1 failed |

("N failed" counts include subtests.) A first W7 plant (compare against the key after normalising) passed: names normalise to keys, so it was not a violation; it was replaced by the two above.

5. EXISTING TESTS CHANGED
- tests/test_pulp_roll_talents.py test_u4_negative...: Handy at Hard expected two buttons and now expects one ("easier"). W1 removes the second button by the brief's design.
- tests/test_pulp_talents_t3.py:
  - The stage-two walk's and V7's SimpleNamespace rolls gain luck_scope (W4 moves who-applies from campaign_id to the Luck scope; same campaign True/False cases).
  - They also gain effective/natural/difficulty/rules, which the W2 versus judgement reads. Met rows use 10 and failed rows 99, so met and not-met keep their meaning against 75.
  - Module constant PULP_RULES added for that.

6. FULL SUITE: 878 passed, 103 warnings, 8602 subtests passed in 172.58s (final run, timeout 270000 ms; base 856 / 7686).

7. UNCOVERED
- W11 has no test: book text cannot enter the repository; the 6-word maximum comes from the scratch script only.
- Real Discord: edit_message clearing content on an ephemeral message; a public message edited with content=None; autocomplete as the client shows it.
- The enumeration covers net -2..2 and 7 skill values, not every skill 1-99.
- Docs prose is not tied to behaviour beyond the existing V12 table test. The table's status column for Scary/Shadow/Handy still says "A button applies it after the roll (or /check declare: before it)", which stays true.
- keeper_applies(context=) for Pulp actions is the same truthiness as before (those paths only resolve for participants); only the roll path changed behaviour.
- A Luck-adjusted number judged against versus uses success_level, not luck_adjusted_level. This matters only for an 01 critical, which the luck spend cannot produce.

8. CHOICES WHERE THE BRIEF WAS SILENT
- W1:
  - The part's own text (which describes both effects, as the book does) stays on the line, because stage 1's walk requires every part's text on its surface. The added instruction is one sentence naming only the offered effect.
  - A forced press of the other effect is refused with its own message, rt_apply_other_effect.
- W2:
  - The versus line also shows when the consequence is not due ("meets ..., so no consequence"), so the number used is always stated.
  - It uses the roll's current number (after Luck). The Keeper record uses the number as rolled.
- W3: label validation is required-when-choosable plus non-empty; there is no length rule in the loader, and the rendered-length test covers it.
- W4: the decision lives in pulp_text.keeper_applies with keyword arguments roll= / context=.
- W5:
  - luck_scope extracted to rolls.service as the one decision for the roll row and the offers.
  - The no-subject autocomplete reads the channel's scope through plan_check(..., "1"), a numeric target that names no skill, with the rules from standalone_profile(inv.ruleset) outside a campaign.
- W6: the echo limit is 60 characters.
- W7: talent names have no Chinese form, so the English name is matched in every language mode.
- W10:
  - Talent detail is read at history time from roll_talents (append-only) rather than written into campaign_events text, so it renders in the viewer's language and carries tags.
  - The replacement's label is copied from the replaced roll's record and falls back to subject_label.
  - Auto dice are not added to the record.
- W11:
  - data/pulp/occupations.json (one Art/Craft note) reworded under "every string in data/pulp/*.json".
  - Old summaries quoted in docs/audit/reports/*.md left as historical review papers.
- i18n: new strings in the block "BEGIN lane T4"; rt_row and pp_part_choice_declare are the only in-place stage edits (rt_row: W9 tag).

9. DENIALS AND LONG JOBS
- Denials: none. Several REPL scripts failed on my side, because JavaScript template literals broke on Python backticks. Rewritten; nothing skipped.
- Long jobs: none detached. The full suite ran twice in the foreground (185.6 s, then 172.6 s final), each with a 270000 ms timeout. The plant runs were separate commands of about 1-4 s each.
- No .env read, bot not started, nothing committed or pushed.
