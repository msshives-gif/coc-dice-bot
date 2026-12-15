# Lane B2 report: Pulp creation rules and Pulp actions

Builder: lane B2. Brief: the dispatcher's "Lane B2: Pulp creation rules and Pulp actions". Nothing is committed. Base: 28dc1fe plus lanes A and B1 in the working tree.

**Status:** items 0-8 are done. The stops S1 and S2 were settled by dispatcher decisions D1-D3, and the follow-up decisions D4-D7 are applied (section 8). The one exception is F1 (D5): it is stopped and reported, because no single place exists that every path passes through.

**Test run:** the 21-file run gives 418 passed, 1875 subtests passed, 0 failed. My two files: 47 passed, 10 subtests.

## 1. Build statement

What I built:
- the service layer for creating a Pulp hero: archetype, talents, a third skill-point budget, the Pulp occupation catalogue, and the finalize rules;
- the Pulp actions at the table: `cocbot/pulp/service.py`, the pure `cocbot/pulp/rules.py`, and the `pulp_events` table, appended to `data/sql/100_pulp.sql` (D1).

No Discord code. Every entry point takes plain values and returns a dataclass. Errors are `CharacterError` subclasses carrying `Msg` codes.

**Third-budget mechanism (item 4).**
- Archetype points live only in `investigator_skill_points.archetype_points`. `load_points` still returns (occupation, interest) pairs, and `load_archetype_points` reads the third budget.
- The pure two-budget functions (`check_creation`, `evaluate_batch`, `allocation_error`) keep their signatures and behaviour. They gained optional keyword arguments `skill_max` (default 99) and `archetype_points` (default none). Only the service passes these, and only for Pulp heroes.
- New pure function `evaluate_archetype_batch` validates archetype-point edits with the same final-state semantics as `evaluate_batch`.
- `CreationCheck` gained `archetype_budget`, `archetype_spent`, `archetype_remaining` and `archetype_unspent`. `unspent` stays the (occupation, interest) pair the Discord layer destructures.
- Unspent points in any budget of a Pulp hero raise `UnspentPulpPoints`, a subclass of `UnspentPoints`, so existing `except UnspentPoints` handlers still catch it.
- Three statements that used to delete a skill-points row when the pair reached 0 now also require `archetype_points = 0`.

**Where each expected value comes from:**
- **Rule numbers:** docs/PULP.md items, with the book page checked in the book text. I verified pp. 61, 62 and 66-67 directly: Scratch, Certain Death, fumble, halving, unconsciousness, recovery, wounds, natural healing and Medicine.
- **Worked examples:** the list at the end of docs/audit/plan.md:
  - loss 8 costs 16 and becomes 4;
  - loss 20 costs 40 and becomes 10, and Resilient then removes 5 more for 5 Luck;
  - staying conscious for three rounds costs 1+2+4;
  - Luck 4 with a recovery roll of 36 gains 2D10+10;
  - 22/8 taking 18 is dying, and taking 22 is dead;
  - 34/17 taking 19 is dying.
- **Archetype and talent lists, Luck costs, table entries:** data/pulp/*.json (lane A, checked against the book there).
- **Catalogue counts:** 113 is the existing standard file (existing tests); 68 comes from docs/PULP.md section 6.
- **The 0-200 limit:** `SKILL_MAX` in cocbot/characters/service.py. It is a technical limit and is worded as one (`pulp_over_limit`).

**Population covered:**
- every creation path that offers or validates skills for occupation slots: `set_pick`, `preview_slot_picks`, `set_slot_picks`, `pick_options`;
- every allocation path: `allocate`, `preview_batch`, `allocate_batch`, `reconcile`, `check_for`, `next_step`, `finalize`;
- every statement that deletes a skill-points row: `set_occupation`, `_drop_occupation_points`, `allocate_batch`;
- every catalogue reader in cocbot: `set_occupation` passes the hero's ruleset to `find`;
- all seven actions, in a campaign and outside one.

**Members not covered:**
- apps/ callers of `catalogue.search`, `count_visible` and `find` (creation_views.py:280, :283; characters_cog.py:222, :258). They pass no ruleset, so a Pulp hero sees no Pulp occupations in Discord until lane C passes `inv.ruleset`.
- F1 and F2 below.

## 2. Baseline

docs/audit/mechanics-baseline.md at 28dc1fe. Traces relied on: T1 (derived values, SAN maximum), T3 (talents table, `_UPDATABLE`), T4 (the whole occupation-creation flow), T5 (`spend_luck_in_tx` and the roll_events idempotency pattern), T6 (rule profile fields, `campaign_events`, `context`).

What I checked:
- T4.3: `load_points` is now at service.py:91 before my edits.
- T4.6: the 99 cap is used at rules.py:233, :273 and :385 (as claimed).
- T4.7: `finalize` calls `check_for`.
- T5.4: `spend_luck_in_tx` is at campaigns/service.py:719.

## 3. Baseline gaps

- **G1. T4.8 is incomplete for two files:** `sync_builtin` retires every built-in row missing from its one file. Lane A recorded this gap; fixed by key scopes (item 1).
- **G2. Not in T4:** `allocate_batch` (occupations/service.py:385 before my edit), `set_occupation` (:186) and `_drop_occupation_points` (:311) delete a skill-points row when its pair is 0. A third budget in the same row would be silently lost. Fixed, and pinned by test_pair_edits_keep_archetype_points.
- **G3. Not in T6:** cocbot/ui/keeper_text.py:83 renders `ev_<kind>` with only {old}, {new}, {ref} and {kind}, with no {field}. So the Pulp campaign events log Luck as `pulp_<action>` and hit points as `pulp_hp`, each with its own catalogue text.
- **G4. Not in the baseline:** `tests/test_occupations.py` counts the raw `occupations` table (:54, :501), so loading a second file changes upstream totals (resolved by D2/D3).
- **G5. Not in T3:** a ruleset switch through `set_ruleset` leaves archetype rows, talents and archetype points in place. I made archetype points and talent starting values count only while the hero is Pulp (A4).

## 4. Usage evidence

None exists; the fork has never been deployed. No decision of mine needed it.

## 5. Regime coverage

**Standard 7e:**
- Creation paths are byte-for-byte the old calls. Every Pulp branch is behind `inv.is_pulp`, and the new keyword arguments default to the old values.
- The catalogue without a ruleset (or with "coc7e") hides Pulp-era entries, so the order and the counts of the 113 are unchanged.
- Pulp creation services raise `InvalidState(pulp_only)`.
- Pulp actions raise `InvalidState(pulp_rules_off)` and write nothing.

**Pulp, outside a campaign:**
- Actions use the personal sheet under `standalone_profile(inv.ruleset)`: fumble cost 10, Avoiding Certain Death on, halving on.
- The owner may run `recover_luck`.

**Pulp, inside a campaign (a participant in a linked channel):**
- Actions use the campaign's Luck and HP and the campaign rule profile.
- Each action writes one `pulp_events` row plus non-revertible `campaign_events` rows.
- `recover_luck` is Forbidden; `recover_luck_campaign` is for Keepers and assistants only.

**Mixed cases:**
- A Pulp hero in a coc7e campaign is refused (`pulp_rules_off`), following B1's rule that the profile decides roll rules.
- A Keeper or non-member in a campaign channel is refused (`pulp_campaign_channel`, D4). They must act from a channel outside the campaign.

## 6. Verification

Command, from the repo root (21 files):

```
.venv/Scripts/python -m pytest tests/test_pulp_creation.py tests/test_pulp_actions.py tests/test_occupations.py tests/test_service.py tests/test_campaigns.py tests/test_rolls.py tests/test_pulp_engine.py tests/test_pulp_storage.py tests/test_pulp_data.py tests/test_m2_ux.py tests/test_creation_ux.py tests/test_migrations.py tests/test_creation_text.py tests/test_sheet_text.py tests/test_migration_015.py tests/test_mechanics.py tests/test_check_target.py tests/test_discord_layer.py tests/test_keeper_discord.py tests/test_roll_discord.py tests/test_occupation_parser.py -q
```

Result: **418 passed, 1875 subtests passed, 0 failed.** Also run after D1 as asked: tests/test_pulp_storage.py, test_migrations.py, test_migration_015.py and test_occupations.py all pass.

My files alone: **47 passed, 10 subtests** (tests/test_pulp_creation.py 22, tests/test_pulp_actions.py 25).

**Fail-before evidence.** I applied each mutation in a scratch copy, then ran the pins:

| Mutation | Tests that failed |
|---|---|
| M1: ruleset removed from the three `all_skill_keys` calls | SkillListTests (1) |
| M2: the old pair-delete restored | test_pair_edits_keep_archetype_points (1) |
| M3: retirement without a scope | CatalogueTests (5) |
| M4: 99 cap kept for Pulp | test_value_is_base_plus_three_budgets_and_no_99_cap (1) |
| M5: halving cost = loss | 2 tests |
| M6: campaign write skipped | 3 tests |

**tests/test_pulp_creation.py**

| Test | Pins | Expected value from |
|---|---|---|
| CatalogueTests::test_pulp_variable_rule | fresh databases: both unset 113+68; Pulp "none" 113+0; Pulp explicit path 113+68; COC_OCCUPATIONS_PATH=none 0+0 with a "not loaded" log line; that plus Pulp "bundled" 0+68; a missing standard path 0+0 | dispatcher rule D2 |
| CatalogueTests::test_neither_file_retires_the_other | each file retires only its own scope; `sync_all` returns (scope, count, 0) | 113 / 68; G1 |
| ::test_disabled_or_missing_pulp_file_retires_nothing | COC_PULP_OCCUPATIONS_PATH=none or a missing path: logged, 68 stay active | brief item 1 |
| ::test_search_count_find_by_ruleset | without a ruleset or with coc7e: 113 and no Pulp era; pulp: 181 with Pulp first; Gun Moll 10-80; find by id hidden from coc7e; a standard entry still found under pulp | PULP.md 1.11, p. 30 |
| ::test_set_occupation_follows_the_ruleset | Pulp hero takes Gun Moll; coc7e hero gets NotFound for it (control: accountant) | PULP.md 1.11 |
| SkillListTests::test_slot_options_follow_the_hero_ruleset | Pulp "any" slot offers the six Pulp skills; coc7e never does (pick and set_slot_picks refused) | PULP.md 1.16; B1 A3 |
| ArchetypeTests::test_core_characteristic_rules | single core inferred, double core required, wrong/unknown refused, coc7e and finished refused | archetypes.json pp. 15-16 |
| ::test_changing_archetype_drops_points_it_does_not_list | Beefcake to Dreamer drops climb 30 and keeps listen 20 (value 40); clear drops the rest | archetypes.json pp. 16-17 |
| TalentTests::test_creation_talent_set | too many, unknown and duplicate refused; too few and missing Hardened reported; allowed=3 | PULP.md 1.8, 1.9, 1.20 |
| ::test_mythos_knowledge_during_creation | Mythos 10 while held; SAN maximum 89 and stored SAN lowered to it; undone on removal, with and without an occupation; no mythos error in the check | talents.json, p. 26; PULP.md 1.6 |
| ::test_award_and_insane_talents | award on a finished hero raises Mythos to 10 and removal keeps it; insane key; bad kind/source combinations refused; coc7e refused | PULP.md 2.19, 3.3 |
| ::test_random_talents | dice order D4 then D10; duplicate re-rolled; (1,1) Keen Vision, (2,2) Resilient | pp. 24-25 |
| ArchetypePointTests::test_budget_list_and_separate_tracking | 100 points; value base+60; pair unchanged; over-budget, off-list and Mythos refused atomically | PULP.md 1.13 |
| ::test_group_tokens_expand | @combat covers Sword | archetypes.json p. 15 |
| ::test_value_is_base_plus_three_budgets_and_no_99_cap | 20+50+30+60 = 160 allowed; 201 gives `pulp_over_limit`; coc7e control gives `batch_over_max` | PULP.md 1.15; SKILL_MAX |
| ::test_pair_edits_keep_archetype_points | clearing the pair keeps 40 archetype points | G2 |
| ::test_no_age_warning_for_pulp | Pulp check has no `warn_age`; coc7e control keeps it | PULP.md 1.4; D6 |
| ::test_unlock_needs_talent_is_a_warning | Lore and Telekinesis without their talents: 2 warnings, no error; gone once the talents are held | PULP.md 1.17 |
| FinalizeTests::test_pulp_hero_needs_archetype_and_talents | errors [archetype_required, talents_too_few]; UnspentPulpPoints (0, 0, 10); `unspent` still a pair; finished climb 150 | PULP.md 1.2, 1.8, 1.13, 1.15 |
| ::test_talent_number_in_force | 1 talent fails under the default and passes with talents_allowed=1 | PULP.md 1.20 |
| ::test_without_occupation_keeps_the_basic_sheet | finishing without an occupation needs no archetype | brief item 4 |
| ::test_standard_7e_finalize_unchanged | control: plain UnspentPoints; no archetype fields or errors | brief |

**tests/test_pulp_actions.py**

| Test | Pins | Expected value from |
|---|---|---|
| RuleTests::test_p61_halving_sanity_loss | (16, 4), (40, 10), resilient (5, 5), odd 7 gives (14, 3) | p. 61; plan.md; A1 |
| ::test_p61_staying_conscious | 1, 2, 4, 8; three rounds cost 7 | p. 61 |
| ::test_p62_luck_recovery | 36 over Luck 4 gives 2D10+10 (3+7) = 20, new 24; an equal roll gives 1D10+5; Lucky +1D10; capped at 99 | p. 62; p. 26 |
| ::test_p66_wounds | 22/8/18 dying; 22/8/22 dead; 34/17/19 dying; controls for unconscious, con_roll, hurt and odd halves | p. 66 |
| ::test_healing | 1D4; Extreme 4; natural 2, Quick Healer 3, Medicine 3, both 4 | pp. 37-38, 66-67; A2 |
| ::test_fixed_costs | 20, 30 and 10; eligibility at 29 and at 30 | pp. 61, 67 |
| ::test_roll_table | 20 is Insane skill augmentation; real-time 6 is Flee in panic; an unknown table is refused | tables.json pp. 75, 77 |
| ::test_check_modifiers | Keen Vision applied with Night Vision as a reminder; Endurance on CON; Power Lifter a reminder; nothing for numeric targets or insane keys | talents.json; plan.md |
| PersonalActionTests::test_scratch | 50 to 30 Luck, HP 10 to 14 (die 4); replay returns the same event with no new row; capped at 24; short Luck changes nothing | p. 61 |
| ::test_standard_7e_hero_is_refused | four actions refused with `pulp_rules_off`; no row | brief |
| ::test_no_hero | NotFound | brief |
| ::test_avoid_death | 29 refused; 30 to 0 Luck, HP 0 to 4 (die 3 + 1) | p. 61 |
| ::test_ignore_fumble_outside_campaigns_costs_10 | 50 to 40 | p. 61 |
| ::test_halve_sanity | 8 to 4 for 16; SAN untouched; Resilient needs the talent; 20 with Resilient 5 costs 45, leaves 5; 44 Luck changes nothing; range | p. 61 |
| ::test_stay_conscious | 49, 47, 43 | p. 61 |
| ::test_talent_spend | Tough Guy 10; Resilient has no fixed cost; a talent not held is refused | talents.json p. 24 |
| ::test_recover_luck | Luck 4, roll 36, dice 3 and 7: gain 20, Luck 24 | p. 62 |
| ::test_request_id_reused_for_another_action | another kind or another user refused | brief |
| ::test_events_are_append_only | UPDATE and DELETE abort; deleting the investigator sets the reference to NULL | brief item 6 |
| CampaignActionTests::test_scratch_uses_campaign_values_and_is_audited | campaign 50 to 30, HP 10 to 15; personal sheet unchanged; two non-revertible events with ref_id; outside the channel the personal sheet is used | brief item 7 |
| ::test_campaign_rules_decide | fumble 25; fumble 0, Certain Death off and halving off refused | PULP.md 2.20 |
| ::test_resilient_alone_when_halving_is_off | not halved, cost 5, loss 15 | brief item 7 |
| ::test_non_participants_cannot_change_personal_sheets_from_a_campaign_channel | a non-member and the Keeper in a campaign channel get `pulp_campaign_channel` (also `recover_luck`); personal Luck unchanged; no rows; the same action outside the campaign works | D4 |
| ::test_standard_campaign_refuses_a_pulp_hero | coc7e profile refused | B1 regime rule |
| ::test_recovery_is_the_keepers | player refused (both entry points); Keeper rolls in join order: 4 to 24 and 50 to 65 with Lucky 6; replay changes nothing (2 rows) | p. 62 |

UNCOVERED:
- `check_modifiers` gives at most one bonus die when two talents grant one to the same subject. No pair of talents in the data does that, and I did not build a fake talent.
- `recover_luck_campaign` skipping a participant with no Luck value. Joining needs a finished hero, so this needs a hand-made row.
- `luck_changed` races in `pulp_change_in_tx` and in the personal UPDATE. BEGIN IMMEDIATE serializes them, and no test forces one.
- `reconcile` for Pulp heroes, with archetype points counted.
- `allocate` accepting more than 99 points in one budget for a Pulp hero.
- `next_step` counting unspent archetype points.
- `UnspentPulpPoints` text in Chinese, beyond catalogue parity (tests/test_m2_ux.py checks every key).
- `set_archetype` changing `core` after characteristics were rolled (F3).
- `sync_builtin` with no scope on a mixed file (`_infer_scope`).

## 7. Changes

| File | Change |
|---|---|
| cocbot/pulp/rules.py | New, pure. Constants :17-28; `luck_recovery` :53; `halve_sanity_loss` :70; `resilient` :82; `stay_conscious_cost` :95; `avoid_death_eligible` :105; `wound_outcome` :121; `healing` :158; `random_talents` :193; `insane_talent_key` and `insane_talents` :214-224; `talent_problems` :228; `roll_table` :261; `check_modifiers` :275. |
| cocbot/pulp/service.py | New. Result dataclasses :41-108; `PulpService`: archetype :159-201, talents :203-299, actions :301-553; `random_talents` :555.  `_resolve` refuses non-participants in campaign channels (D4). |
| data/sql/100_pulp.sql | Appended before COMMIT (D1): `pulp_events`, its indexes, and the two append-only triggers. Update is allowed only when a reference becomes NULL through ON DELETE SET NULL. No migration 101 exists. |
| cocbot/occupations/rules.py | `SkillRow.archetype_points` :151; `CreationCheck` archetype fields :169-180; `check_creation` keyword arguments :211-212 and their use; `allocation_error` :282-283; `evaluate_batch` :361-362; `_over_code` :432; `ArchetypeChange`, `ArchetypeBatchResult`, `evaluate_archetype_batch` :441-508. |
| cocbot/occupations/service.py | Imports; `UnspentPulpPoints` :56; `ArchetypeRejected` :78; `load_archetype_points` :124; `talent_starting_values` :134; `archetype_skill_keys` :148; `unlock_warnings` :157; `sync_allocated_skills` :182. Item 0 at :306, :352, :404; ruleset passed to `find` :261; deletes keep archetype points :273, :398, :481; `allocate` limit :417; `preview_batch` :441-444; `check_for` and `_pulp_checks` :504-555; `next_step` :562; `preview_archetype_batch` and `allocate_archetype` :573-620; `reconcile` :687-692; `__all__`.  `check_for` Pulp branch drops `warn_age` (D6). |
| cocbot/occupations/catalogue.py | Paths, env names and scopes :23-34; `configured_pulp_catalogue_path` and `_configured` :46-58; `_scope_sql`, `_infer_scope`, `sync_builtin(scope=None)`, `sync_all`, `_upsert_file` :148-235; `offered` :241; `ruleset` on `search` :247, `count_visible` :272 and `find` :287. |
| cocbot/occupations/catalogue.py (D2) | `PULP_BUNDLED`; `configured_pulp_catalogue_path` implements the dispatcher rule and documents it in its docstring. |
| cocbot/db/bootstrap.py | Both files synced in one `sync_all` pass; a disabled or missing file is logged and left out; the Pulp file left out because COC_OCCUPATIONS_PATH is set is logged as "not loaded". |
| tests/test_occupations.py (D3, catalogue totals) | :54-55 before `== 113`, after `== 181` with the comment "113 standard + 68 Pulp"; :502 before `assertEqual(n, 113)`, after `assertEqual(n, 181)` with the same comment. No other existing test edited. |
| cocbot/characters/service.py | `finalize` only (:356-378): `talents_allowed` keyword, `check_for(inv, talents_allowed)`, `UnspentPulpPoints` for Pulp heroes. |
| cocbot/campaigns/service.py | New methods `active_participants` :738, `require_keeper` :744, `pulp_change_in_tx` :748. |
| cocbot/i18n.py | New keys only, block at :580-641 (en/zh, matching placeholders).  Later added `pulp_campaign_channel` (D4). |
| tests/test_pulp_creation.py, tests/test_pulp_actions.py | New. |

## 8. Assumptions, stops, findings, denials, long-running jobs

**Dispatcher decisions (resolving the stops S1 and S2 raised while building):**
- **D1 (S2).** `pulp_events` and its triggers go into data/sql/100_pulp.sql, appended before COMMIT; no migration 101. The dispatcher's reason: no database with migration 100 exists outside test fixtures (never deployed; the checkpoint commit is local only). The migration-list assertions (tests/test_occupations.py:341-344, tests/test_pulp_storage.py:64) stay unmodified.
- **D2 (S1).** Occupation files: COC_OCCUPATIONS_PATH unset or empty syncs both bundled files (181 rows). Any other value means the operator has taken over the catalogue, so the bundled Pulp file loads only if COC_PULP_OCCUPATIONS_PATH is set explicitly (a path, or "bundled"). COC_PULP_OCCUPATIONS_PATH=none always disables it. This replaces the brief's "same semantics" sentence. tests/test_occupations.py :496, :505 and :514 and `_bootstrap_with` pass unmodified.
- **D3.** Standing rule: an assertion pinning a whole-catalogue total or list may be updated when this lane legitimately extends the catalogue, keeping the test's intent. Used for tests/test_occupations.py:54 and :501 (113 to 181); listed in section 7.

- **D4.** A7 is rejected: a Keeper or non-member must not change a personal sheet from a campaign channel. Applied in `PulpService._resolve` with the new message `pulp_campaign_channel`.
- **D5.** F1 is to be fixed at one place every path passes through, or the paths listed and the item stopped. Stopped; see F1.
- **D6.** F2: Pulp heroes do not get `warn_age`. Applied.
- **D7.** A1, A2, A3, A6 and A8 are accepted as stated. F3 and F4 go to lane C.

**Assumptions (each stated in code where it applies; A7 removed per D4):**
- **A1.** An odd Sanity loss halves rounding down (7 costs 14 and leaves 3). The brief named this.
- **A2.** Natural healing with Quick Healer plus a Medicine success is 4: the book says the Medicine roll raises the day's healing by one. First Aid at 4 on an Extreme success is optional in the book, so the caller passes `extreme`.
- **A3.** Insane talents have no keys in tables.json. Their key is the entry name in snake case (`insane_strength`, ..., `insane_skill_augmentation`) via `rules.insane_talent_key`.
- **A4.** Archetype points and talent starting values count only while the hero's ruleset is Pulp. Rows left behind by a switch to coc7e are kept and ignored.
- **A5.** `add_talent` sources: pulp talents from 'award', or 'creation' while a draft; insane talents from 'insanity'. Other combinations are refused.
- **A6.** On finalize, the talent number is `talents_allowed` when given, else the archetype's count (2). Fewer is an error. More is only a warning, per PULP.md 1.20; `set_creation_talents` still refuses more than its own `allowed`.
- **A8.** Archetype allocation requires an occupation, like the other two budgets (the allocation step).
- **A9.** `allocate()` accepts up to 200 points per budget for Pulp heroes, so the no-99-cap rule also holds for single-skill input.
- **A10.** Scratch at full HP is allowed (Luck spent, 0 healed). The book ties the spend to damage taken; the UI can warn.
- **A11.** `random_talents` in rules.py takes an optional `exclude`, not asked for, so talents a hero already holds can be skipped. `service.random_talents(n, rng)` has the brief's signature.
- **A12.** One `request_id` for `recover_luck_campaign` is stored per row as `<id>#<investigator_id>`. A replay returns every row.
- **A13.** Pulp campaign events are not Keeper-revertible, like `luck_spend`. To undo one, the Keeper adjusts the value with `adjust`.

**Findings for later lanes (not fixed: each needs a check nobody asked for, or files outside this lane):**
- **F1: STOPPED (D5).** A standard 7e investigator can still get points or a trained value on a Pulp-only skill. No single place exists that every path passes through, so per the dispatcher's instruction I list the paths and stop. The entry points, for a coc7e investigator:
  1. `InvestigatorService.set_skill` (cocbot/characters/service.py:303, writing through `repo.set_skill` at repo_investigators.py:162). A trained value; outside my file grant ("finalize only").
  2. `CreationService.allocate` and `allocate_batch`, both through `preview_batch` (cocbot/occupations/service.py, writing at :485). Occupation and interest points.
  3. `CreationService.reconcile` (cocbot/occupations/service.py, writing at :701). It converts a hand-entered value into points; such a value on a Pulp skill can come only from path 1.

  Not reachable for coc7e: `allocate_archetype` (:610, Pulp heroes only), `sync_allocated_skills` (:206, mirrors stored points; talent starting values are Pulp-only), `PulpService._apply_start` (Pulp heroes only). Slot picks are already filtered (item 0).

  The only layer all of these share is the database write itself. Putting a trigger there would be a mechanism the brief does not name, and it would raise a database error, not a `Msg`. My suggestion: one helper, `skill_offered(conn, inv, key)` beside `all_skill_keys`, called in `preview_batch`, `reconcile` and `set_skill`. That is three call sites and needs a grant for `set_skill` in characters/service.py.
- **F2: DONE (D6).** Pulp heroes no longer get `warn_age`: it is filtered in `check_for`'s Pulp branch.
- **F3.** `roll_characteristics` uses `core_characteristic` at roll time. Choosing or changing the archetype afterwards does not re-roll. Lane C's creation order should put the archetype first (PULP.md 1.1).
- **F4.** apps/ catalogue callers pass no ruleset (section 1).

**Denials:** none. No command or file access was denied, and no .env file was read.

**Long-running jobs:** none. The longest call was the 21-file pytest run, about 40 seconds.

**Scratch:** mutation copies in the session scratchpad (b2mut). Disposable; nothing of value is kept there.
