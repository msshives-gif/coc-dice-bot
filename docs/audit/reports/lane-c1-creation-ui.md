# Lane C1 report: creating and showing a Pulp hero in Discord

Builder: lane C1 (synchronous run). Brief: "Lane C1: creating and showing a Pulp hero in Discord". Nothing committed.
Base: 28dc1fe plus the checkpoint commits e76a44e and 0f0aeaf, plus whatever the other lanes have in the working tree.

**Status:** items 1-9 done. One assumption (A1) touches the "standard 7e editor exactly as today" line and needs a decision. One environment finding (E1) changes how the suite must be run.

**Tests:** tests/test_pulp_discord_creation.py has 17 tests and 242 subtests; all pass. The 11-file regression run (command in section 6), with COC_DEFAULT_RULESET=coc7e exported, gives **224 passed, 2056 subtests, 0 failed**. No existing test was edited.

## 1. Build statement

**What I built.** The Discord creation flow and sheet for Pulp heroes:
- the ruleset option on /character create;
- the ruleset switch, with its confirmation;
- the Archetype, Talents and Pulp-options screens;
- the Pulp dice and the quick-fire hint on the characteristic forms;
- step order and resume for Pulp heroes;
- three budgets, and the archetype-point screen;
- the Pulp problems in Review;
- the Pulp parts of the sheet;
- Pulp-only skills offered to Pulp heroes only;
- the hero's ruleset passed to every occupation-catalogue call in apps/.

Presentation only. Every rule and number comes from these:
- cocbot.pulp: data, rules.talent_problems and DEFAULT_TALENTS, PulpService.set_archetype, set_creation_talents and random_talents;
- cocbot.occupations.service: check_for, archetype_skill_keys, allocate_archetype, preview data and next_step;
- InvestigatorService: create, set_ruleset, set_low_pulp_hp, roll_characteristics and set_characteristics;
- generation: formulas, CORE_FORMULA, QUICK_FIRE_* and roll_characteristic;
- the model's derived().

**Where each expected value comes from:**
- **Rule numbers:** docs/PULP.md items (cited per test):
  - 1.3 core (1D6+13)x5, 70-95;
  - 1.5 Luck (2D6+6)x5;
  - 1.7 HP (CON+SIZ)/5, and 1.19 /10, so (55+65) gives 24 and 12;
  - 1.8 four tables of ten, two talents, D4 then D10;
  - 1.9 Cold Blooded must take Hardened;
  - 1.11 Pulp occupations;
  - 1.13 100 archetype points, archetype skills only;
  - 1.16 and 1.17 Lore and the psychic skills;
  - 1.18 quick-fire 90 and 80, 70, 60, 60, 50, 50, 40.
- **Data:** data/pulp/archetypes.json (Adventurer: DEX or APP, 27 skills once the groups are expanded), talents.json ((1,1) Keen Vision, (2,2) Resilient) and occupations.json (Pulp Archaeologist: EDU x4, Credit 10-40).
- **Discord limits:** the API's published limits.
- **Language rule:** the rule test_m2_ux.py applies (both texts present, same placeholders, renders in en/zh/both).

**Population covered:**
- every creation step view, for a Pulp hero and for a 7e investigator;
- every catalogue call in apps/ (search, count_visible, autocomplete, find);
- every skill picker that builds its own list (the interest picker; slot options already come filtered from the service);
- the editor, both modals that create or enter characteristics, and the sheet.

**Not covered:**
- Free-text skill entry: the editor's Skill modal and /character skill still go through set_skill. That is B2 finding F1, a service-side fix. Only the autocomplete is filtered (F-B).

## 2. Baseline

docs/audit/mechanics-baseline.md at 28dc1fe. Traces relied on:
- **T2.3:** the label line moved to views.py:199; fixed (item 7).
- **T3:** investigator fields.
- **T4:** the creation flow: next_step, check_for, finalize, catalogue.
- **T7:** the skill catalogue and the picker groups.

## 3. Baseline gaps

- **G1. render_step:** at creation_views.py:100-102 (before my edit) it forced every step without an occupation to "occupation". The baseline lists creation_views.py as unread. Pulp steps are now dispatched before that point.
- **G2. Interest picker:** the picker (creation_views.py:792 before) built its list from 'r.names', which is every skill_defs key, unfiltered. Since B1 it has offered Lore and the psychic skills to 7e investigators. B1's report says "a coc7e list never shows the psychic group"; that is true for the slot options, not for this picker. Fixed: it is now filtered by 'all_skill_keys(conn, inv.ruleset)'.
- **G3. Step navigation:** the creation step views use row 4 for five buttons (four steps and Sheet); a sixth does not fit. Not in the baseline. Handled by A2.
- **G4. Tests and .env:** cocbot/config.py:23 loads the repository's .env at import time. Tests therefore depend on it. See E1.

## 4. Usage evidence

None exists. A1 and A2, the editor layout and the navigation, are decisions usage data would have informed.

## 5. Regime coverage

**coc7e, outside a campaign:**
- The draft editor is unchanged except for one row-3 button, "Rules: Call of Cthulhu 7e" (A1).
- Finished investigators: unchanged.
- Steps, nav, budgets, tables, Review and the sheet: byte-identical. This is checked by test_standard_7e_creation_shows_no_pulp_controls and the upstream tests.
- /character create without the option uses default_ruleset().

**pulp, outside a campaign:**
- Every new screen.
- Finished hero: only "Pulp options" (low-pulp switch) in row 3.

**Inside a campaign:**
- Only finished heroes can be in one.
- The 7e editor is unchanged.
- A Pulp hero's "Pulp options" button is disabled in the campaign channel, because campaign HP is the Keeper's (A6).
- The sheet in a campaign channel renders the campaign view through the same build_sheet_text. Untested (UNCOVERED).

## 6. Verification

Commands, from the repo root:
- `.venv/Scripts/python -m pytest tests/test_pulp_discord_creation.py -q`: **17 passed, 242 subtests**.
- `COC_DEFAULT_RULESET=coc7e .venv/Scripts/python -m pytest tests/test_pulp_discord_creation.py tests/test_discord_layer.py tests/test_creation_ux.py tests/test_m2_ux.py tests/test_sheet_text.py tests/test_creation_text.py tests/test_service.py tests/test_pulp_creation.py tests/test_keeper_discord.py tests/test_roll_discord.py tests/test_occupations.py -q`: **224 passed, 2056 subtests**.
- The same run without the export: **24 failed**, all environmental (E1). Before my edits the comparable 7-file baseline was 142 passed with the export, and also passed without it, because no view then branched on the ruleset.

**Fail-before (mutation of my change, reverted at once):**

| Mutation | Pin that failed |
|---|---|
| interest-picker filter removed | test_pulp_only_skills_offered_to_pulp_heroes_only |
| ruleset dropped from the occupation search | test_full_pulp_creation_through_the_views |
| 7e label used for Pulp forms | test_characteristic_forms_show_the_pulp_dice_and_quick_fire_hint |
| HP rule line removed from the sheet | test_full_pulp_creation_through_the_views |

**Pins (tests/test_pulp_discord_creation.py):**

| Test | Pins | Expected value from |
|---|---|---|
| test_create_with_ruleset_says_which_rules | option pulp and coc7e; omitted gives default_ruleset() (both env values); "Rules: **...**" in the message | brief item 1 |
| test_full_pulp_creation_through_the_views | the whole run below | PULP.md 1.1-1.3, 1.5, 1.7, 1.8, 1.11, 1.13; data files |
| test_standard_7e_creation_shows_no_pulp_controls | rules button only; standard roll text; 5 nav buttons and no select; no [Pulp] occupations; no Archetype budget, button or column; archetype and talents steps refused; no Pulp hero field; 7e footer | brief "existing behaviour" |
| test_ruleset_switch_confirmation_says_what_changes | "HP max 12 → 24"; Luck dice (2D6+6)x5 vs 3D6x5; archetype and talents named; Cancel changes nothing; confirm switches; back from Pulp options shows "24 → 12" and "kept but ignored" | PULP.md 1.5, 1.7; B2 A4 |
| test_low_pulp_switch_shows_the_rule_and_its_arithmetic | "(CON 55 + SIZ 65) ÷ 5 = 24" → "÷ 10 = 12"; stored flag; labels; disabled in a campaign | PULP.md 1.7, 1.19 |
| test_characteristic_forms_show_the_pulp_dice_and_quick_fire_hint | core, other and Luck labels; quick-fire placeholders; ≤45 and ≤100 in three languages; 7e label "Luck (RAW roll: 3D6×5)" unchanged | PULP.md 1.3, 1.5, 1.18 |
| test_archetype_after_rolling_offers_to_reroll_just_the_core | resume opens Archetype; prompt "DEX (50)"; die 4 gives 85; the other characteristics unchanged | PULP.md 1.3; B2 F3 |
| test_talent_screen_tables_required_talent_and_random_roll | four tables of 10; Hardened required, shown; the service's "At most 2" shown and nothing saved; random asks first; D4/D10 (1,1) Keen Vision, (2,2) Resilient | PULP.md 1.8, 1.9; talents.json |
| test_review_lists_every_pulp_problem | missing archetype, "0 of 2", Lore without its talent, finish disabled, "Archetype: —", zh text | PULP.md 1.2, 1.8, 1.17 |
| test_pulp_only_skills_offered_to_pulp_heroes_only | autocomplete: lore and telekinesis for Pulp only; interest picker likewise | PULP.md 1.16, 1.17 |
| test_resume_follows_the_book_order | archetype, then the characteristics message, then talents, then occupation | PULP.md 1.1 |
| test_every_new_view_and_modal_refuses_other_users | 5 views and 2 modals refuse another user (ephemeral); a forged view gets the service's not-found | brief item 6 |
| test_every_new_screen_within_limits_in_every_language | 22 previews and every new or Pulp-affected screen, in en/zh/both: rows, options, labels, fields, embed; Chinese present in zh; the modal; 27 archetype skills over 6 pages | Discord limits; archetypes.json |
| test_sheet_with_four_talents_an_insane_talent_and_many_skills_fits | 4 talents, an insane talent and 70 skills within the limits in three languages; each talent once; insane marked | PULP.md 1.20, 3.3 |
| test_catalogue_calls_pass_the_hero_ruleset | autocomplete shows [Pulp] only for a Pulp hero; /character occupation finds a Pulp occupation | PULP.md 1.11; B2 F4 |
| CatalogueKeyTests::test_every_new_key_renders_in_both_languages | 115 pc_ keys: both texts, same placeholders, render en/zh/both | test_m2_ux rule |
| CatalogueKeyTests::test_every_key_used_by_the_new_code_exists | every pc_ code referenced (including dynamic table and group keys) exists | - |

**The full-flow test, step by step:**
1. Create a Pulp hero: Pulp controls are shown.
2. Roll before choosing an archetype: the bot explains instead of rolling.
3. The archetype select has 22 options with core descriptions.
4. The Adventurer preview shows its fields and two core buttons, and saves nothing.
5. Taking the archetype saves it.
6. Roll: DEX 70-95, Luck 40-90, with the dice text.
7. Talents: 0 of 2, then 2 of 2.
8. Occupation: [Pulp] options listed first.
9. Choices, then Allocation with three budgets (formula EDU x4).
10. Archetype points: the first page is climb, diving, drive_auto, first_aid and axe. Climb gets 60 (20 + 60 = 80); 0 left.
11. Credit Rating through /character allocate, which shows the Archetype line.
12. Review: the Pulp hero field, then a two-click finish.
13. Sheet: Pulp hero line, archetype, talents with summaries, the HP rule and its arithmetic, Luck, footer.
14. Finished editor: only Pulp options remain.

**UNCOVERED:**
- A Pulp hero's sheet in a campaign channel (the campaign view).
- The disabled Pulp-options button in the EditorView itself for a finished hero in a campaign; only render_options(in_campaign=True) is tested.
- Callbacks are tested through the methods they call, not by firing the Select callback:
  - the nav select's Sheet option;
  - the talent selects' callbacks (save_table is called directly).
- The set_archetype "dropped points" message.
- zh/both text of the created message, and the editor's row-3 labels. Only the catalogue rendering test covers them.
- set_skill accepting Pulp-only skills for 7e (F1; outside this lane).

## 7. Changes

- **apps/discord_bot/pulp_creation_views.py (new, 712 lines):**
  - the Archetype and Talents steps;
  - the archetype-point screen and modal;
  - Pulp step navigation (apply_pulp_nav);
  - pulp_next_step;
  - the Pulp options panel;
  - the ruleset switch;
  - characteristic_input;
  - rolled_text;
  - hero_summary_field.
- **apps/discord_bot/views.py:**
  - :70 sheet in the player's language;
  - :166-168 and :183 BioModal ruleset;
  - :188-196 created message with its rules line;
  - :202-213 characteristic labels from generation.formulas / characteristic_input (item 7);
  - :305-329 _ruleset_buttons (row 3);
  - :346-371 roll button: no-archetype explanation and the Pulp dice text;
  - :423-443 four row-3 buttons;
  - :21-22 generation import (ROLL_FORMULAS import kept).
- **apps/discord_bot/creation_views.py:**
  - :34-36 import all_skill_keys;
  - :97-125 render_step Pulp dispatch and nav;
  - :137-149 StepView.nav_items;
  - :301 and :305 ruleset on count_visible and search;
  - :606-610 screen "archetype";
  - :619-625 and :651 three budgets, Arc column, pulp flag;
  - :670 AllocationStepView pulp parameter;
  - :692-697 and :742 Archetype points button;
  - :827-828 interest picker filtered (G2);
  - :833 and :920 budget lines;
  - :1087-1104 Review: three budgets, rows with archetype points, hero field, three-budget unspent;
  - :1109 _archetype_name.
- **apps/discord_bot/characters_cog.py:**
  - :71-87 _ruleset_for and the filtered skill autocomplete;
  - :101-108 create with the ruleset choice;
  - :240-242 occupation autocomplete with ruleset;
  - :278 find with ruleset;
  - :296 and :317 allocate shows three budgets.
- **cocbot/ui/creation_text.py:**
  - :22-23 STEP_CODES archetype and talents;
  - :43-44 [Pulp] tag;
  - :116 budget_line(pulp, archetype_name);
  - :138 rows_table(pulp);
  - :185 archetype_result_text.
- **cocbot/ui/sheet_text.py:**
  - :48 hp_rule_text;
  - :60 _talent_lines;
  - :79 _pulp_parts;
  - :94 _lines_within;
  - :110 lang parameter;
  - :124, :134, :152, :162 Pulp description, HP rule, talents field, footer;
  - :166 _pulp_hp_line.
- **cocbot/ui/sheet_embed.py:18-20:** lang passed through.
- **cocbot/i18n.py:645-834:** one block, "Pulp creation UI (lane C1)", 115 pc_ keys; ends at "end of lane C1 block".
- **tests/test_pulp_discord_creation.py (new).**
- **Catalogue-total assertions edited:** none.
- **Existing tests edited:** none.

## 8. Assumptions, findings, denials, long-running jobs

**Assumptions:**
- **A1 (needs a decision).** Item 1 asks for a ruleset switch "from the editor"; item 2 says 7e investigators "see the editor exactly as today". These conflict for a 7e draft.
  - What I did: a 7e **draft** gets one extra row-3 button, "Rules: Call of Cthulhu 7e", which opens the switch confirmation.
  - Finished 7e investigators see no change.
  - A Pulp draft switches back from Pulp options.
  - The 7e created message also gains a "Rules: ..." line (item 1).
- **A2.** Pulp step navigation:
  - In Pulp heroes' steps, one "Go to another step…" select in row 4 replaces the five nav buttons (seven targets do not fit five buttons).
  - The Talents step's four table selects fill rows 0-3, so its row 4 holds Roll randomly, Archetype, Next: occupation and Sheet.
  - Archetype points are a screen inside Skill points (fifth row-0 button), not a sixth step.
- **A3.** "Re-roll just the core" (item 8) is composed in the view from `generation.roll_characteristic(core, rng, ruleset, core=True)` and `InvestigatorService.set_characteristics`. No service method exists. The dice are the engine's and HP clamping is the service's, but the choice to re-roll one key lives in apps/. A `reroll_core` service method would be the clean home; I did not add it (file outside my grant).
- **A4.** Archetype and talent names, summaries, special notes and suggested occupations exist only in English (data/pulp). zh and both show them in English; "both" shows talent lines once, in English, to avoid duplicates. Chinese terms are mine and need checking, as in B1 A6: 低俗 (Pulp), 原型 (archetype), 天赋 (talent), 核心属性 (core characteristic), 低强度生命值 (low-pulp HP).
- **A5.** The talent number at creation:
  - It is the archetype's count (2) through talent_problems' default.
  - The campaign rule pulp_talents (1.20) is not applied: drafts cannot be in campaigns.
  - finalize gets talents_allowed=None.
- **A6.** Pulp options are open on finished Pulp heroes, since B1 A4 allows low_pulp_hp there. They are disabled in the hero's campaign channel.
- **A7.** HP display:
  - The ÷5 / ÷10 text is a rule gloss in the catalogue.
  - The number shown is always the model's derived().hp_max.
  - The ruleset-switch preview uses `dataclasses.replace(inv, ruleset=target).derived()` (the model's own formula).
- **A8.** Skill and occupation autocomplete with no resolvable investigator falls back to default_ruleset().
- **A9.** "Roll randomly" replaces all creation talents, after a confirmation when some are chosen. It does not force Hardened; the missing-required problem is shown afterwards.
- **A10.** Each talent table select allows up to the allowed number. The cross-table total is the service's check, and its error is shown.

**Findings:**
- **E1 (environment; dispatcher action).**
  - What I observed: `COC_DEFAULT_RULESET` is unset in the shell and equals `pulp` after `import cocbot.config`. config.py:23 calls `load_dotenv(repo_root()/".env")`.
  - So the repository's .env (not read by me) sets the default ruleset to Pulp.
  - Effect: without `COC_DEFAULT_RULESET=coc7e` exported, 24 upstream tests in my 11-file run fail. Every investigator they create is a Pulp hero (doubled HP, Pulp flow). The failures:
    - test_discord_layer: 5;
    - test_m2_ux: 2;
    - test_sheet_text: 1;
    - test_creation_text: 1;
    - test_service: 9 (HP tests, unrelated to this lane);
    - test_keeper_discord: 6.
  - With the export, all pass.
  - The suite needs a pinned default: export the variable when running it, or a conftest/setUp that sets it. This is a decision for the dispatcher; I did not edit shared test files.
  - My own test file pins coc7e in setUp and switches to pulp where a test needs it.
- **F-B.** B2 F1 is still open. The editor's free-text Skill modal and /character skill reach set_skill, which accepts Pulp-only skills for 7e investigators. I only filtered what is offered (item 5).
- **F-C.** repo_skill_defs.search_skills has no ruleset parameter. The cog asks it for 50 results, filters them, and keeps 25.

**Denials:** one, about how a script was written, not access. My REPL script was refused because it contained a \u escape; I rewrote it without one. No .env file was read or printed.

**Long-running jobs:** none. The longest call was the 11-file pytest run, about 45 seconds.

**Scratch:** nothing kept outside the repo. The mutation checks were made in place on my own files and reverted immediately; the reverted state was checked with grep and a re-run.
