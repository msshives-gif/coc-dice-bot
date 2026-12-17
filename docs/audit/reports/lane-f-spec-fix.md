LANE F FIX ROUND — REPORT (work area <repo>, uncommitted, base 4c78718)

Bottom line: all 12 items are done. Every new test failed against the old code or against a planted revert of its fix, and passes now. The one full-suite run had 1 failure, caused by my own new test file's docstring. I fixed it and re-ran only the affected files, so the full suite still needs your re-run. Nothing is committed.

1. BASELINE
docs/audit/mechanics-baseline-skill-keys.md (A1-A6, B1-B4, C1-C3, D1-D2, E1, F1, G1), plus Opus report section 3 as extra baseline. Both reviews were read in full.

2. BASELINE GAPS I TRACED
- Writers of skill keys the baseline missed:
  - PulpService.set_archetype / _drop_archetype_points (cocbot/pulp/service.py ~224-265)
  - InvestigatorService.set_skill (cocbot/characters/service.py ~551)
  - switch_ruleset (characters/service.py ~495-509)
  - delete (~676)
- Tables that hold a skill key, i.e. "uses" of a definition: investigator_occupation_picks, investigator_skill_points and investigator_skills (FK to skill_defs.key ON UPDATE CASCADE, no ON DELETE rule). rolls.subject_key is plain text with no FK; investigator_talents holds no skill key.
- get_conn (cocbot/db/connection.py) never commits, so the old ensure's own commit was the only reason an unused definition survived.
- The occupation step already uses a view-state key named `pending` (int; creation_views.py ~333), so the spec state key is named `named_specs`.
- R names (skill_names) only hold saved keys, so screens need names for specializations not saved yet.
- i18n _render_one called fallback_name (title-case) on any non-key string. This is the root of the "Lore (Ufo)" bug.

3. ITEMS (all done)

F1 — archetype points on a specialization survive set_archetype
- Class: one writer decided what an archetype allows without using the specialization-aware definition.
- Invariant: archetype_skill_keys is the only definition, used by every archetype-point writer.
- Mechanism: set_archetype now keeps archetype_skill_keys(conn, dataclasses.replace(inv, archetype_key=new)). Children of an offered family are offered with no extra DB check, so specializations named but not saved count too.
- Files: cocbot/pulp/service.py, cocbot/occupations/service.py (archetype_skill_keys).
- Pin: ArchetypeTests.test_set_archetype_keeps_points_the_new_archetype_allows. It covers the same archetype and core, a core change, and another archetype listing pilot (read from the archetypes data). An archetype without pilot drops the points, reports them in `dropped`, and removes the definition.

F2 — a definition exists only while something uses it
- Class: a definition was written before, and without, its use; it was never removed; the cap and menu counted dead rows.
- Invariants: (a) to (d) as in the brief.
- Mechanism (cocbot/specializations.py):
  - prepare() validates and writes nothing. ensure() writes without committing. ensure_all() takes (key, family, label) items.
  - drop_unused() is the single removal function, built on one _USED definition: picks ∪ points ∪ skills, for any investigator.
  - Naming screens carry `named_specs` tuples of (key, family, label) through view state.
  - set_slot_picks / allocate_batch / allocate_archetype take `pending=` and call ensure_all inside their transaction; when it has entries, nothing else is written yet and they roll back on any refusal.
  - drop_unused is called in CreationService._commit_and_reload (covers every creation writer), PulpService._finish, switch_ruleset, set_skill and delete.
  - name_options lists suggestions first, then names in use (the hero's own first), at most 25.
  - The 200 limit counts definitions in use.
- Pins (tests/test_lane_f.py):
  - LifetimeTests ×4: every way a last use goes; a refused or no-op save keeps nothing; menu order; the limit ignores 200 leftover rows.
  - Screen tests: interest form "Raft"/"abc" says "Nothing was saved" and leaves no row; Back from the archetype naming screen leaves no row; leaving a multi-family naming part-way writes nothing; French→German through the screen leaves no French row.
  - NamingTests.test_a_family_holds_at_most_200, rewritten as described in section 5.

F3 — a family's own skill never holds a trained value; new specializations can be recorded on a finished investigator
- Mechanism:
  - set_skill refuses a value above base on a family with rules.name_first, the same message allocate gives.
  - set_skill takes "<family> (<label>)" in either language, with or without the space, via specs.parse_name, and ensures it in the same transaction (rolled back on any error).
  - /character skill and /character allocate autocomplete add held(inv), with the limit applied after filtering.
  - Review adds a warn_family_points note for points or a value on a family, both rulesets (CreationService._family_warnings).
  - Keeper writers: none touch skills (confirmed in the GPT report).
- Files: cocbot/characters/service.py, apps/discord_bot/characters_cog.py, cocbot/occupations/service.py.
- Pins: FamilyWriterTests ×5 (set_skill both rulesets, draft and finished, all four families; naming in EN/ZH/no-space; a refused set_skill keeps no row; allocate and allocate_archetype; the Review note in both rulesets). Screen test: the sheet's SkillModal, the /character skill callback and its autocomplete, 7e and Pulp.

F4 — one identity rule, bounded keys, clean labels
- Mechanism:
  - normal_form: NFKC → casefold → NFKD; drop Mn, Me, Cc and Cf; runs of P*/Z* become one space; NFC.
  - Key: readable slug when the normal form is ASCII letters, digits and single spaces and fits in 64 characters; otherwise `<parent>___<sha256[:16]>`. A readable slug never starts with "_", so the two forms cannot collide. Every key is at most 64.
  - clean_label refuses: Cc/Cf (new code spec_label_invisible), no letter or digit (spec_label_no_letter), over 24 characters after every transformation. The first letter is upper-cased only when that keeps the length.
  - prepare refuses any en/zh name or no-space alias already belonging to another skill (spec_label_taken), checked against aliases and names, case-insensitively.
  - resolve_skill falls back to specs.lookup (parse family + label → key_for).
  - check_target guesses the title language from the family part (this also serves F10).
- Files: cocbot/specializations.py, cocbot/db/repo_skill_defs.py, cocbot/characters/check_target.py, cocbot/i18n.py.
- Pins: IdentityTests ×6:
  - same: French/FRENCH/Ｆｒｅｎｃｈ; Français/FRANÇAIS/francais; ancient-greek variants; Ελληνικά with and without accents; Straße/STRASSE; Sámi/Sami
  - different: 中文1/日语1; Old 汉语/Old 日语; 中文/日语
  - refused: one per class
  - "Ⅷ"*24 is accepted with a key ≤ 64; ß+23 letters is stored unchanged
  - resolvers accept 8 spellings
- Screen test test_every_select_and_autocomplete_value_within_100: all select values across 4 screens × 3 languages, plus /check autocomplete.

F5 — a refund confirmation applies only what it showed
- Mechanism:
  - Views carry `refunds` as displayed.
  - save_group passes expect=(saved picks, shown refunds); auto-saves pass [].
  - set_slot_picks recomputes inside its transaction. On mismatch it raises ChoicesChanged(Msg group_stale) and saves nothing; the UI re-shows the screen with current numbers.
- Pins: RefundTests.test_stale_confirmation_saves_nothing (service), and the screen test with the review's two-panel sequence (French 10 → Latin pending; Italian saved with 33; panel A gets "Nothing was saved" with a 33 refund shown; second Save applies).

F6 — every family ticked in one multi-select is named
- Mechanism: picker_selected_many queues every ticked family; ChoiceSpecView carries `queue` and opens the next naming screen; the group saves after the last one (auto-save rule applies).
- Pins: screen tests for Doctor's "any two" group (Knowledge category, Language+Lore → Arabic, Dream → both saved) and for leaving part-way (nothing written).

F7 — stale catalogue issue strings
- Removed 11 "approximation: … kept as generic …" issue strings across 10 occupations: criminal_smuggler, diver, doctor, forensic_doctor, mountaineer, pharmacist, pilot, aerobatic_pilot_classic, seafarers_warship_seafarers (2), seafarers_civilian_ship_seafarers. 15 occupations still carry approximation notes (24 before).
- Kept, with reasons:
  - The 7 Art/Craft issue strings (architect, engineer, entertainer, farmer, musician, secretary, technician): Art/Craft is not a family yet.
  - 11 slot `note` fields in data/occupations/occupations.json and 4 in data/pulp/occupations.json that say "kept as generic": they are slot notes, not issue strings, and never shown (baseline B4).
- Pin: CatalogueTests.

F8 — Keeper's detail screen shows creation notes
- Mechanism: render_detail builds creation_notes_field (Keeper's language, already clipped to the field limits); detail_screen takes an optional notes field.
- Files: apps/discord_bot/keeper_views.py, cocbot/ui/keeper_text.py.
- Pin: screen test with a real campaign, EN and ZH, embed limits.

F9 — others' specializations never take autocomplete places
- Mechanism: search_skills(only=...) drops unusable rows before the limit. Both autocompletes pass the ruleset keys plus held(inv).
- Pin: screen test with 150 language specializations held by another player: /character skill and /check for "lang" still offer Own/Foreign and the hero's own, and none of the others.

F10 — a display name is never re-cased or re-localized
- Class fix in the renderer: a skill param that is not key-shaped ([a-z0-9_]+) passes through unchanged. Sites found passing display names as keys: creation_text.py:214, 227 (_n); creation_views.py group_refund, interest_row, interest_selected, interest_remove_confirm, btn_edit_previous, manual_line, reconcile_*; pulp_creation_views pc_ap_row; characters_cog alloc_reply.
- /check title: the language follows the family part.
- Pins: RenderTests; screen test_ufo_keeps_its_spelling; IdentityTests.test_check_title_takes_the_language_from_the_family_part.

F11 — Finish unchecked confirms under both rulesets
- Change in views.py with a new 7e text basic_finish_warning; same "Confirm unchecked" label.
- Pin: screen test for both rulesets, plus the changed FX15 control (section 5).

F12 — docs
- docs/PULP.md "Specializations" rewritten in our own words: when a definition exists and goes, the identity rule, refused names, the family-value rule, refund re-check, archetype keep, lists.
- Section 7 limits: 200 limit checked without a cross-connection lock; interest-management selector shows 25 (Other skill reaches the rest); a bare domain is accepted; wide-character table alignment; spelling and hash keys. The stale "19 standard occupations" count is reworded without a number.
- docs/MANUAL_TESTING.md: steps 11-19.

New i18n strings are in one block "BEGIN/END lane F" in cocbot/i18n.py (EN+ZH).

4. FAIL-BEFORE / PASS-AFTER
- Old code against the new tests: base copy at scratchpad/lane-f, with tests/test_lane_f.py added.
  - Result: "68 failed, 7 passed, 1 warning, 8 subtests passed". Every test fails before.
  - F7 (catalogue), F8 (no notes field), F11 (7e finishes at once), F3, F4 and F10 fail on behaviour. F1, F2, F5 and F6 also fail because their new APIs (pending=, ChoicesChanged) do not exist in the old code, so I also planted each of them in the current code.
- Planted violations: copy of the new code at scratchpad/lane-f-planted, one plant at a time; every plant failed, and every restore passed.

| Item | Planted violation | Planted run | Restored run |
|---|---|---|---|
| F1 | keep=expand_skills | 4 failed | 1 passed |
| F2b | drop_unused removed from _commit_and_reload | 2 failed | 2 passed |
| F2a | named() calls ensure and commits | 3 failed | 3 passed |
| F2d | cap counts all rows | 1 failed | 1 passed |
| F2c | suggestions placed last | 1 failed | 1 passed |
| F3 | is_family guard off | 17 failed | 6 passed |
| F4a | marks kept | 6 failed | 6 passed |
| F4b | no key length bound | 11 failed | 2 passed |
| F4c | collision check off | 3 failed | 1 passed |
| F5 | expect check off | 2 failed | 2 passed |
| F6 | queue=() | 1 failed | 1 passed |
| F9 | only ignored | 1 failed | 1 passed |
| F10a | renderer title-cases | 2 failed | 2 passed |
| F10b | guess from whole text | 1 failed | 1 passed |
| F8 | notes field dropped | 2 failed | 1 passed |
| F11 | Pulp-only confirm | 1 failed | 1 passed |

5. EXISTING TESTS CHANGED (all follow from the new rules)
- tests/test_specializations.py:
  - test_a_family_holds_at_most_200: each of the 200 now has a use; added that freeing one use frees a place (F2d).
  - test_a_non_latin_label_works_and_keeps_its_key: the hash key format is now `___` plus 16 hex (F4b).
  - test_two_languages_each_from_the_right_budget, test_a_fixed_family_slot_must_be_named_and_renaming_refunds, test_lore_specialization_warns_…: a name is now made right before its use, because a definition with no use is swept by the next save (F2b).
  - test_every_new_screen_within_limits_in_every_language: the 30 "Craft n" rows and the "普通话" row are given uses by Bob's hero (F2).
- tests/test_pulp_discord_creation.py test_sheet_with_four_talents…: skips family keys when setting 70 skills, because they are now refused (F3).
- tests/test_pulp_discord_integration.py test_fx15…: the 7e control now expects a confirm before finishing (F11).

6. FULL SUITE
- The one full run, at the end: "1 failed, 770 passed, 103 warnings, 3868 subtests passed in 151.35s (0:02:31)".
- The failure was test_no_file_refers_to_docs_pulp, set off by my own new test docstring, which named the local brief path. I fixed it to point at docs/audit/.
- After the fix I re-ran only the affected files (tests/test_lane_f.py, test_pulp_discord_integration.py, test_specializations.py): "79 passed, 21 warnings, 182 subtests passed in 21.90s".
- So there is no passing full-suite result after that fix yet; please re-run the full suite.

7. UNCOVERED
- drop_unused in switch_ruleset and in clear_archetype has no dedicated test (the code path is shared with the tested set_archetype).
- prepare at naming time and ensure at save time can disagree if someone else fills the 200th place in between: the save is then refused with spec_too_many. That is reasoned, not tested.
- Same F5 class, not fixed: the interest screen's "Confirm remove" shows a point count but removes whatever is current (set to 0). Fixing it needs an expect mechanism on allocate_batch, which the brief does not name, so I stopped there. The occupation-change confirmation shows no numbers (it clears everything), so it is not in the class.
- Discord's own rendering of hashed, wide or RTL text was not checked.

8. CHOICES WHERE THE BRIEF WAS SILENT
- Combining marks removed are categories Mn and Me only. Mc (spacing vowel signs in Indic scripts) is kept so distinct words do not merge.
- The first letter is still upper-cased when that keeps the length, reading (d) as allowing it.
- Naming screens always carry (key, family, label), even for an existing name, so a definition swept in between is re-made at save.
- The rejected-save rollback happens only when `pending` was given, so callers with other uncommitted work are not affected.
- /check title language comes from the typed family part; the /check body was not touched.
- The 7e confirm uses a new message and the existing "Confirm unchecked" label.

9. DENIALS AND LONG JOBS
- Denials: none.
- Long jobs: none over 4:30. The longest single command was the full suite at 2m31s, foreground.
- Scratch folders (disposable): <scratch>/lane-f (base copy), …/lane-f-planted (planted copy).
