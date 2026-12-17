# Mechanics baseline: skill keys (for specialization support)

Pinned to commit e43450b. Traced read-only by a Claude Opus agent on 2026-12-17; condensed by the
dispatcher. Every entry is a claim to challenge. `[v]` = the tracer read the code there;
`[c]` = inferred, verify.

## Trace

- A1 [v] Skill definitions live in `skill_defs` (key UNIQUE, category_key, base, is_derived,
  derived_formula; `ruleset` added by 100_pulp.sql:66), names in `skill_def_i18n`, aliases in
  `skill_def_aliases` (data/sql/001_core_schema.sql:6-40). 85 seeded rows + 6 Pulp rows = 91.
- A2 [v] Definition rows are written only by migrations; every reader re-queries per request. The only
  per-process cache is the Pulp JSON (cocbot/pulp/data.py:89-131), not skill definitions.
- A3 [v] `all_skill_keys(conn, ruleset)` = rows with ruleset NULL or equal (cocbot/occupations/service.py:102-106).
  `skill_offered` same rule for one key (:109-114), called by preview_batch (:453), reconcile (:712),
  set_skill (characters/service.py:554-558), resolve_check_target (characters/check_target.py:121).
- A4 [v] `skill_bases` reads every row per call, evaluates derived formulas (dodge DEX/2, language_own
  EDU), applies `base_override` (Pulp computer_use 0) (occupations/service.py:87-99; rulesets.py:22,44-48).
- A5 [v] `resolve_skill`: aliases (exact, then case-insensitive), then i18n names, then key with
  spaces/hyphens as underscores; no ruleset filter (cocbot/db/repo_skill_defs.py:47-111).
  `search_skills`: LIKE over key/en/zh, callers filter by all_skill_keys (repo_skill_defs.py:131-163;
  apps/discord_bot/main.py:206-207; characters_cog.py:87-88).
- A6 [v] Names: `skill_names`, `skill_names_by_lang`, `localized_names` query per call and cover
  every skill_defs row (cocbot/i18n.py, near the end); `skill_display_names` (repo_skill_defs.py:114-128).
- A7 [v] The picker's categories are a hard-coded `GROUPS` table (cocbot/ui/skill_picker.py:18-45); a key
  not listed falls into "other" (:48-49). `build_search_index` builds terms per call (:68-81).
- B1 [v] Occupation slots: `SlotDef(kind fixed|choose|any, count, options, source_zh, note)`
  (cocbot/occupations/catalogue.py:83-89). `slot_options`: any = all_skill_keys minus NOT_SELECTABLE
  (credit_rating, cthulhu_mythos); choose = its list (rules.py:100-103). `pick_positions` (:106-108);
  `occupation_skills` = fixed, then picks, then credit_rating (:111-123); `validate_pick` (:126-139).
- B2 [v] Picks: `investigator_occupation_picks(slot_index, pick_index, skill_key)`, UNIQUE
  (investigator_id, skill_key) (data/sql/010_occupations.sql:38-45); written by set_pick,
  set_slot_picks, read by preview_slot_picks, pick_options (occupations/service.py:309-417).
- B3 [v] "Is an occupation skill" is always `occupation_skills`: check_creation (rules.py:223,231,246),
  evaluate_batch (:379,408), allocation_error (:292), reconcile (service.py:735), allocation_pages
  (cocbot/ui/creation_text.py:164-169).
- B4 [v] Generic skills in catalogues: `language_foreign` fixed in 28 standard and 17 Pulp occupations,
  `language_own` 13 and 8, `survival` 7 and 5, `pilot` 5 and 2; none lists one of them twice as fixed
  (dispatcher's count over data/occupations/occupations.json and data/pulp/occupations.json). Choose
  slots that include a generic exist (criminal_smuggler: [drive_auto, pilot]). Slot `note` and
  `source_zh` are never shown; only `issues` is.
- C1 [v] `investigator_skills` PK (investigator_id, skill_key, specialization); specialization is ''
  everywhere: every writer writes '' and `load_skills` reads '' only (repo_investigators.py:61-66,
  165-196). `investigator_skill_points` PK (investigator_id, skill_key) with occupation, interest and
  archetype points (010:48-54; 100_pulp.sql:62).
- C2 [v] `sync_allocated_skills` (occupations/service.py:191-231): drafts only; value = base + all points;
  talent starting values raise the base and keep the row (:143-154); never overwrites a 'manual' row; its
  DELETE removes every 'allocation' row whose key is not kept.
- C3 [v] `allocate` / `allocate_batch` / `allocate_archetype` key everything by skill_key
  (service.py:420-511, 631-665). `check_creation` rows = occupation skills + keys with points
  (rules.py:226-231).
- D1 [v] Pulp group tokens: `GROUP_TOKENS` maps @combat, @shooting, @craft, @science, @psychic to
  category_key; `expand_skills` re-reads skill_defs per call (pulp/data.py:20-26,158-176).
  `archetype_skill_keys` = expand_skills(archetype.skills) ∩ all_skill_keys (occupations/service.py:157-163).
  Archetypes name `language_foreign`, `pilot`, `survival` as plain keys for "(any)".
- D2 [v] Talents naming skills (data/pulp/talents.json): bonus_die lists (linguist: language_foreign,
  language_own); reminder lists (fast_load: the 7 firearms keys); effects.unlocks (lore: ["lore"];
  psychic_power: ["@psychic"]); effects.starting_skill (mythos_knowledge). `check_modifiers` matches
  `target.key` exactly (pulp/rules.py:322-346). `unlock_warnings` (occupations/service.py:166-179).
- E1 [v] /check: `plan_check` -> `resolve_check_target` (check_target.py:80-159): resolve_skill, then
  skill_offered, value = inv.skills[key] or base. Autocomplete lists the investigator's trained skills
  by key, then `search_skills` ∩ all_skill_keys (main.py:173-208). The `rolls` table stores
  subject_key (no FK) and subject_label (data/sql/014_rolls.sql:16-18).
- F1 [v] The sheet lists `inv.skills` by display name (cocbot/ui/sheet_text.py:139-148). The creation
  panel (cocbot/ui/skills_panel.py) lists check rows and, in full mode, every offered key. The Interest
  picker takes keys from the names map ∩ offered, minus Mythos (creation_views.py, _interest_picker_step).
  The archetype-points screen lists `archetype_skill_keys` (pulp_creation_views.py, archetype_points_screen).
- G1 [v] Tests pinning totals: COUNT(skill_defs)=91 (tests/test_migrations.py:22,48); GROUPS cover every
  skill_defs key, picker totals 91 and science 13 (tests/test_m2_ux.py:200-214); 85 before migration 100
  and exactly 6 flagged 'pulp' (tests/test_pulp_storage.py:122-136); all_skill_keys 85 coc7e / 91 pulp,
  lore in "knowledge" (:151-170); 91 keys each resolvable by /check (tests/test_pulp_fix2.py:189-195);
  @combat = 8 keys, lore effects (tests/test_pulp_data.py:186,243-246).

## Books (names and pages only)

Keeper Rulebook p. 56 marks as split by specialization: Art and Craft, Fighting, Firearms, Language
(Other), Lore (uncommon), Pilot, Science, Survival. Open lists with examples: Lore pp. 68-69 (Dream,
Necronomicon, UFO, Vampire, Werewolf, Yaddithian); Pilot pp. 71-72 (Aircraft, Boat, Dirigible; the 1920s
aircraft classes Balloon, Dirigible, Civil Prop); Survival p. 77 (Desert, Sea, Arctic); Language (Other)
pp. 66-67 (no example list; the language is named); Art and Craft pp. 58-59; Science pp. 73-75 (13 named).
Fixed tables: Fighting p. 64, Firearms pp. 64-65. Pulp Cthulhu p. 36 marks the same eight; p. 25 Lore
talent examples (Dream, Vampire, Werewolf), Fast Load (one Firearms specialization chosen).

## Usage census

Live database, 2026-12-17 (one test draft Pulp hero, one campaign, no rolls): no rows on pilot,
language_foreign, language_own, survival or lore in investigator_skills, investigator_skill_points or
investigator_occupation_picks; no row with a non-empty specialization. Command: a read-only sqlite query
over the server's database. Regime: before any player has built a hero.

## UNKNOWNS

evaluate_batch and evaluate_archetype_batch were not read in full; the dashboard app, the import
scripts and message strings naming skills were not traced; `investigator_skills.improvement_mark` is
never read or written.
