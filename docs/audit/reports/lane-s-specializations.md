## Lane S build report: skill specializations, and Lore for standard 7e
  
  All twelve design items (D1 to D12) are built and the full suite passes: **740 passed, 103 warnings, 3759 subtests passed in 125.65s**. That is HEAD's 717 plus 23 new tests. Nothing was committed or pushed and the bot was not started. Everything is uncommitted in `<repo>`. There were no denials and no long-running jobs.
  
  ### 1. baseline
  `docs/audit/mechanics-baseline-skill-keys.md`. I relied on A1–A7, B1–B4, C1–C3, D1–D2, E1, F1 and G1.
  
  ### 2. baseline gaps
  None of these forced a design change, so none was a stop condition.
  - **Fixed skills blocking picks.** `Occupation.fixed_skills` (catalogue.py:122) is the "taken" set in `validate_pick` (rules.py, was :136) and in `pick_options` (service.py, was :416). Left as it was, a fixed Language would block a second language in a choice slot. I added `rules.fixed_taken`, which leaves out family skills.
  - **Creation text.** `creation_text.slot_text` and `choices_text` (creation_text.py:52-97) showed every fixed slot as already done. They now treat a fixed family slot as a choice.
  - **Ruleset-switch strings.** `pc_ruleset_to_pulp` and `pc_ruleset_to_coc7e` (i18n.py ~693/703) said Lore is Pulp-only. I reworded both in English and Chinese; this is outside the new i18n block.
  - **Private-name meta-test.** `test_pulp_discord_integration.py:676` forbids calling another class's private method from `apps/`. I renamed `ChoicesStepView._refunds` to `refunds_for`, and `ChoiceSpecView` reuses `refunds_for` and `save_group`.
  - **G1 was incomplete.** Lore was also pinned as Pulp-only in `test_pulp_creation`, `test_pulp_fixes`, `test_pulp_discord_integration`, `test_pulp_fix2_discord` and `test_pulp_discord_creation`. Separately, several tests assumed Language(Foreign) is a fixed occupation skill: `test_skills_panel`, the author helper in `test_pulp_creation`, and the full-creation flow and archetype pages in `test_pulp_discord_creation`.
  - **`resolve_skill` (A5)** returns the name in the language typed, so `/check 外语 (French)` is labelled in Chinese. That is existing behaviour, not a gap.
  
  ### 3. Design items
  
  - **D1, done.**
    - `cocbot/specializations.py` (new) creates the specialization row by copying the parent's fields, with names and aliases. The Chinese name is "外语 (French)" with ASCII brackets.
    - `data/sql/104_specializations.sql` (new) adds `parent_key` and `spec_label`, an index on `parent_key`, and clears Lore's ruleset flag.
    - `skill_offered` now checks a specialization against its parent's ruleset.
    - Pinned by `NamingTests.*` and `MigrationTests`.
  - **D2, done.** `FAMILIES` holds the four families and their suggestion lists. Section 7 of docs/PULP.md lists Art/Craft, Science, Own Language and the talent choices as not yet named.
  - **D3, done.**
    - It has `clean_label`, `slug` (accents are stripped first, so "Français" becomes `francais`), `ensure` (INSERT OR IGNORE, then reselect, then commit), `parent_of`, `children`, `is_family` and the cap of 200.
    - **Helpers beyond the brief's list, please judge:**
      - In `specializations.py`: `family_of` (the parent from the key alone, so the rules stay pure), `held`, `name_options`, `key_for`, `suggestions`, `family_name`, `short_name`.
      - In `rules.py`: `named_slot`, `is_choice`, `choice_count`, `fixed_taken`, `name_first`.
      - In `skills_panel.py`: `fit_name`.
    - Each one serves D4, D6, D7 or D11; none is a new mechanism.
    - Pinned by `LabelTests`, `NamingTests`, including a simulated race and the cap.
  - **D4, done.**
    - `all_skill_keys` leaves out rows with a parent.
    - `held()` adds the hero's own specializations to the panel (`_skills_blocks`), the Interest picker, `archetype_skill_keys` and the `/check` autocomplete.
    - The picker puts a specialization in its family's group.
    - Pinned by `ListTests` and `ScreenTests` (held, interest picker).
  - **D5, done.**
    - `evaluate_batch`, `evaluate_archetype_batch` and `allocation_error` (used by reconcile) refuse an increase on a family's own skill. The refusal is `spec_points_name` with the suggestions, or `spec_points_name_free` for Language.
    - Lowering is allowed.
    - Pinned by `test_the_generic_never_gains_points_through_any_call`.
  - **D6, done.**
    - In `rules.py`, `pick_positions` and `occupation_skills` treat a fixed family slot as one pick.
    - `validate_pick` accepts a specialization of a listed family and refuses the bare family skill (`spec_pick_name`).
    - `load_picks` ignores old picks of a bare family skill.
    - `preview_slot_picks` and `pick_options` are adjusted to match.
    - Pinned by `PointsTests` (fixed slot, renaming refunds, old pick, two languages).
  - **D7, done** (in `creation_views.py`).
    - The shared screen is `SpecNameView` with `SpecNameModal`, in three variants: `ChoiceSpecView`, `InterestSpecView` (two-field form) and `ArchetypeSpecView`.
    - It is wired into `_choices_step` (a `naming` state), `picker_selected_many`, `_allocation_step` (`naming`, `named`, `focus`), the Interest picker, and `archetype_points_screen` / `ArchetypePointsView` (`adds`, `named`).
    - Pinned by the five `ScreenTests` flow tests.
  - **D8, done.** `archetype_skill_keys(conn, inv, named)`. `preview_archetype_batch` passes the batch's keys as `named`. Pinned by `PulpTests` and `ScreenTests` (archetype).
  - **D9, done.** `check_modifiers` in `pulp/rules.py` and `unlock_warnings` in `service.py` match a specialization through its family. Pinned by `PulpTests` (linguist, lore).
  - **D10, done.**
    - Migration 104 clears the flag. `check_for` adds `warn_lore_uncommon` for a standard 7e hero with points on Lore or a Lore specialization.
    - Docs updated: items 1.16 and 1.17, "Skills under each ruleset", section 7.
    - Tests changed: listed under section 5.
  - **D11, done.** `skills_panel.fit_name` gives "Lang (Mandarin)" or "Surv (Arctic)", then truncates. Pinned by `DisplayTests` and the held test.
  - **D12, done.** Resolution by name and alias works. `main.py check_autocomplete` adds held specializations that have no value yet, at their base. Pinned by `ListTests` (check) and the held test.
  
  ### 4. regime coverage
  - **Standard 7e investigator:** gets all four families, Lore included, with the Review note.
  - **Pulp hero:** additionally gets the archetype screen, Linguist and the Lore talent.
  - **Finished investigator:** creation is frozen. `/check` uses the stored value, and `/character skill` takes a specialization by its full name once someone has named it (UNCOVERED by tests).
  - **Investigator in a campaign:** `/check` reads the campaign view's skills. The autocomplete's held lookup uses `inv.id` from the campaign view (UNCOVERED).
  
  ### 5. verification
  - **Result line:** 740 passed, 3759 subtests, as above.
  - **Fail-before:** all 23 new tests fail on a `git archive HEAD` scratch copy, but only because `cocbot.specializations` does not exist there. That proves little, so I also ran stronger checks.
  - **Planted violations:** I made 17 scratch copies of the new tree, each with one mechanism switched off. Every one is caught by named tests:
    - D5: all three paths
    - D4: `all_skill_keys` and the interest picker
    - D6: three cases
    - D8, D9 (two cases), D10, D11, D12
    - D3: slug case and newline
    - D1: `skill_offered`
  - **Existing tests changed** (legitimate):
    - Migration lists: `test_occupations`, `test_playthrough_fixes`, `test_pulp_storage`.
    - Lore no longer Pulp-only: `test_pulp_storage` (flag; count 85 → 86, test renamed `test_skill_lists_coc7e_86_pulp_91`), `test_pulp_fix2`, `test_pulp_fix2_discord`, `test_pulp_fixes`, `test_pulp_discord_integration`, `test_pulp_discord_creation` (switch text, autocomplete). These now use psychic skills as the Pulp-only examples.
    - Language must be named: `test_skills_panel` (Latin named; held key added to show-all; families take no points), `test_pulp_creation` (author helper names Latin; Lore pick and unlock use a Lore specialization), `test_pulp_discord_creation` (full flow names Latin; archetype pages are now 24 rows on 5 pages with 3 Add buttons; review uses "Lore (Dream)").
  
  ### 6. UNCOVERED
  - `set_skill` on a specialization by full name.
  - The campaign-context autocomplete.
  - A truly concurrent `ensure` (only simulated) and the cap under a race.
  - Bilingual specialization names.
  - The dashboard, import scripts and Keeper views (not traced).
  - **Choices I made where the brief was silent:**
    - Ticking two family skills at once in one group names the first and drops the other tick.
    - The naming form's 24-character limit is enforced by Discord; the service gives the refusal message to other callers.
    - The archetype screen has one Add button per family: "Add a specialization…" when the archetype lists one family, "Add <family>…" when it lists several (up to three).
    - Select values are the labels.
  
  ### 7. Denials and long jobs
  None. Two full-suite runs of about 125 s each, run in the foreground.
  
  ### Files
  New:
  - `<repo>/cocbot/specializations.py`
  - `<repo>/data/sql/104_specializations.sql`
  - `<repo>/tests/test_specializations.py`
  
  Scratch receipts, to move into the project if you want to keep them:
  - `<scratch>/mutate.py` (the planted-violation script)
  - `<scratch>/rep.py`
  
  Line endings in each working file were kept as they were; git normalises them.
