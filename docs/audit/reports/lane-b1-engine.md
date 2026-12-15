# Lane B1 report: Pulp rules engine and storage (B1-finish)

Builder: B1-finish, completing the stopped B1 lane. Briefs: docs/audit/briefs/lane-b1-engine.md and docs/audit/briefs/lane-b1-finish.md. Nothing is committed. Base: 28dc1fe.

**Status:** items 1 to 6 of the finish brief are done. Item 2 was first held back because it broke tests/test_m2_ux.py. The dispatcher then chose option (b), and items 2 and 3 were completed on that basis (A1).

**Test run:** the 11-file run gives 280 passed, 1307 subtests passed, exit 0.

## 1. Build statement

What was built:
- The stopped B1 lane, finished.
- The migration renumbered to data/sql/100_pulp.sql.
- The six Pulp skills, flagged `skill_defs.ruleset = 'pulp'`.
- `all_skill_keys(conn, ruleset=None)`, filtered by ruleset.
- Skill picker groups for the new skills.
- A check of the original brief's items 1-10 against the code.
- One defect fix: the `luck_over_cap` message had a `{cap}` placeholder, but its callers show it with no parameters. Spending Luck past the cap crashed with KeyError 'cap'.

Where each expected value comes from:
- **Pulp rule numbers:** the Pulp Cthulhu book, by printed page, via docs/PULP.md:
  - 1.16: Lore 01; Clairvoyance, Divination, Medium, Psychometry and Telekinesis 00; Computer Use 00.
  - 1.3-1.20 and 2.7-2.20: HP, MOV, core characteristic, Luck dice, quick-fire array, Luck after spending, cap 10/25, and the p. 60 example.
- **"The other 85 skills are unchanged":** a database built from migrations 001-015 only. This is the pre-Pulp catalogue, independent of 100_pulp.
- **"Reason codes are shown with no parameters":** the callers at cocbot/ui/roll_text.py:98, apps/discord_bot/roll_views.py:106 and cocbot/rolls/service.py:303.
- **Migration order:** the finish brief ("100 and up") and `discover()`, which sorts by number.
- **Picker limits:** test_groups_cover_all_skills_within_limits, unchanged.
- **Chinese skill names:** my own translations (A6).

Population covered:
- every caller in trace T1;
- every reader of the campaign rule profile;
- every reason code `luck_eligibility` can return;
- every skill in `skill_defs` (picker coverage).

Members not covered:
- The three `all_skill_keys` callers inside CreationService (A3).
- The Discord layer.

## 2. Baseline

docs/audit/mechanics-baseline.md at 28dc1fe. Traces relied on: T1, T2, T3, T5, T6, T7.

What I verified:
- T1: every derived-stat reader goes through `Investigator.derived()` (models.py:71) or `_clamp_resources_for` (characters/service.py:482).
- T2: `roll_all` has a single caller.
- T5.3 and T5.4 hold.
- T7.1 holds, but is incomplete (G1).

## 3. Baseline gaps

- **G1:** T7.2 claims hiding Pulp skills from coc7e pickers keeps the counts at 85. That does not hold for tests/test_m2_ux.py. `SkillPickerTests` (line 195) reads raw `SELECT key FROM skill_defs`, and `skill_picker.GROUPS` had no group for the new skills. Resolved by the dispatcher's decision (b): new groups added, and lines 209-210 changed from 85 to 91.
- **G2:** The baseline did not record that Luck reason codes are shown with no parameters. That is the source of the `{cap}` crash.
- **G3:** apps/discord_bot/views.py:180 calls `svc.create(owner, name, **bio)` with no ruleset, so Discord-created investigators get `default_ruleset()`. That is correct per item 6. Choosing a ruleset in the UI belongs to a later lane.

## 4. Usage evidence

None exists; the fork has never been deployed. No decision of mine needed it.

## 5. Regime coverage

- **coc7e, outside a campaign:**
  - Profile: STANDALONE_PROFILE.
  - HP (CON+SIZ)/10; MOV reduced for age; Computer Use base 5.
  - Improvement check kept after spending Luck; no Luck cap.
  - Skill lists have 85 skills; no psychic group in the picker.
  - All of this is unchanged from 28dc1fe.
- **pulp, outside a campaign:**
  - Profile: `standalone_profile("pulp")`.
  - HP /5, or /10 with low_pulp_hp; MOV not reduced for age; Computer Use base 0.
  - No improvement check on a roll that spent any Luck.
  - `all_skill_keys(conn, "pulp")` returns 91 skills; the picker shows a Psychic / 超能力 group.
- **Inside a campaign:**
  - The rule profile decides improvement checks and the Luck cap.
  - The investigator's own ruleset decides HP, MOV, skill bases and characteristic rolls.
  - A new campaign's first profile takes `default_ruleset()`, with Luck spending on under Pulp.
  - Mixed case: a Pulp hero in a coc7e campaign gets coc7e roll rules but Pulp HP and bases. The original brief specifies this; I flag it for the later lanes.
- **Name lookup:** `resolve_skill` finds the Pulp skills under either ruleset.

## 6. Verification

Command (from the repo root):

```
.venv/Scripts/python -m pytest tests/test_pulp_engine.py tests/test_pulp_storage.py tests/test_pulp_data.py tests/test_migrations.py tests/test_migration_015.py tests/test_occupations.py tests/test_m2_ux.py tests/test_mechanics.py tests/test_service.py tests/test_rolls.py tests/test_campaigns.py -q
```

Result: **280 passed, 1307 subtests passed, exit 0.**
- tests/test_migration_015.py passes unmodified. It failed before because `"016_pulp.sql".startswith("01")` at line 91.
- test_m2_ux::test_groups_cover_all_skills_within_limits and line 195 are unmodified and pass. That test checks every group, psychic included, against Discord's limit of 25 options.
- tests/test_pulp_data.py passes. Lane A's check no longer reports the B1 skills as unknown, because `lore` now exists.

New tests in this round:

| Test (file::name) | What it pins | Expected value from | Fail-before |
|---|---|---|---|
| tests/test_pulp_storage.py::PulpSkillTests::test_p35_six_pulp_skills_added_and_the_85_others_unchanged | Exactly the six new keys; their category and base; flag 'pulp'; no other flag set; the 85 old keys keep category, base and derived formula | PULP.md 1.16, and a 001-015 database | Implied: G1 measured 85 rows before the migration |
| tests/test_pulp_storage.py::PulpSkillTests::test_names_in_both_languages_and_lookup_for_everyone | en and zh names for each of the six; `resolve_skill` finds Telekinesis, lore, 念动力, 千里眼 | The finish brief, item 2 | Not separately confirmed |
| tests/test_pulp_storage.py::PulpSkillTests::test_skill_lists_coc7e_85_pulp_91 | coc7e/None list = 85 = the 001-015 catalogue; pulp list = 91; the difference is the six | The finish brief, item 3, and the 001-015 database | Not separately confirmed |
| tests/test_pulp_storage.py::PulpSkillTests::test_picker_groups_pulp_skills | Lore in knowledge; five skills in psychic with labels Psychic / 超能力; psychic group absent from a coc7e picker, 5 skills in a Pulp picker | The dispatcher's decision | Confirmed against the old skill_picker.py: 'other' != 'knowledge' |
| tests/test_pulp_storage.py::RunnerTests::test_fork_migration_100_runs_after_015 | 100_pulp listed, 016 gone, 015 ordered before 100 | The finish brief, item 1 | Not separately confirmed |
| tests/test_pulp_engine.py::LuckRuleTests::test_every_luck_reason_renders_without_parameters | Every reason code shows in en/zh/both and builds as `Msg(code)` with no parameters | The callers in G2 | Confirmed: KeyError 'cap' |
| tests/test_pulp_engine.py::RollServiceTests::test_p70_campaign_luck_cap_reaches_the_roll (extended) | Spending past the cap is refused with InvalidState, not a crash | The callers in G2 | Confirmed |
| tests/test_pulp_storage.py::UpgradeFrom015Tests::test_upgrade_keeps_rows_and_adds_defaults | A database at 015 applies exactly 100_pulp.sql and keeps every row | The rows the test inserts | Not separately confirmed |

Tests from the previous builder, read and checked. The expected values are as their names cite.
- tests/test_pulp_engine.py:
  - p35 Computer Use 00: in the module, in `skill_bases`, and in /check (en and zh);
  - p23 HP 22/11/11;
  - p23 MOV at age 70: 8 under Pulp, 4 under coc7e;
  - p15 core characteristic 70-95;
  - p23 Pulp Luck 40-90;
  - `roll_all` order, with a coc7e control;
  - `formulas`; p41 quick-fire array;
  - `create` takes the ruleset from the argument or the environment;
  - `roll_characteristics` uses the core characteristic;
  - `set_ruleset` is draft-only and clamps HP;
  - low_pulp_hp clamps HP;
  - p60 worked example, as a pure test and end to end;
  - p62 improvement check, with a coc7e control;
  - p70 Luck caps;
  - the standalone profile follows the investigator;
  - campaigns created under each default ruleset;
  - `rules_note`.
- tests/test_pulp_storage.py:
  - constraints; repository round trip; talents (order, duplicate, cascade);
  - old JSON loads with defaults; JSON round trip; validation;
  - the Keeper can set Pulp rules.

UNCOVERED:
- Creation-flow skill choices for Pulp heroes (A3).
- `Settings.DEFAULT_RULESET`, which is display only.
- A coc7e investigator with a stale `core_characteristic` (the code ignores it through `is_pulp`; no test).
- Investigators created through the Discord view (G3).
- The mixed campaign/investigator regime (section 5).

## 7. Changes

Changed in this round:

| File | Change |
|---|---|
| data/sql/100_pulp.sql | New. The former 016 content, plus `skill_defs.ruleset` (:35), category `psychic` (:38), the six skills (:40-45), their bases, en/zh names and aliases (to :86). COMMIT at :87. |
| data/sql/016_pulp.sql | Removed. |
| cocbot/occupations/service.py:28, :76-80 | `all_skill_keys(conn, ruleset=None)` returns skills with no flag or the given ruleset's flag. |
| cocbot/ui/skill_picker.py:25 | Lore added to the knowledge group. |
| cocbot/ui/skill_picker.py:37 | New group ("psychic", "Psychic", "超能力", five skills). Labels are inline like the other groups; no catalogue keys exist for groups. |
| cocbot/i18n.py:392-393 | `luck_over_cap` no longer has a placeholder. |
| tests/test_migrations.py:22, :48 | 85 changed to 91 (allowed). |
| tests/test_m2_ux.py:209, :210 | 85 changed to 91 (allowed by the dispatcher's decision). |
| tests/test_occupations.py:344 | "100_pulp.sql" appended (allowed). |
| tests/test_pulp_storage.py | :1 docstring; :64 migration name; :84-165 `_db_at`, `_skill_rows`, PulpSkillTests; :167-174 RunnerTests. |
| tests/test_pulp_engine.py | New reason-code test after LuckRuleTests::test_p70_luck_cap_hides_options_above_it; spend-refusal lines in test_p70_campaign_luck_cap_reaches_the_roll. |
| docs/audit/plan.md:25 | 016 changed to 100_pulp. |
| docs/audit/mechanics-baseline.md:49 | 016 changed to 100_pulp. |

### As-built check of the original items 1-10

1. **Done.** cocbot/rulesets.py; config.py:54.
2. **Done.** data/sql/100_pulp.sql:
   - investigator columns: archetype_key, core_characteristic, low_pulp_hp;
   - the talents table;
   - archetype_points;
   - the skills.

   An upgrade test from a 015 database exists.
3. **Done.**
   - models.py:44-48 (fields), :67 `is_pulp`, :73 `derived()`.
   - repo_investigators.py:19 (writable columns), :50-54 (row mapping).
   - repo_investigators.py:66 `load_talents`, :79 `add_talent`, :89 `remove_talent`.
4. **Done.**
   - derived.py:148-154.
   - Every T1 caller passes the ruleset: through `derived()`, or through `_clamp_resources_for` (characters/service.py:480-483), including the ruleset or low_pulp_hp change being made.
5. **Done.**
   - generation.py:48-110.
   - The coc7e rng call order is unchanged: same key loop, same dice per key, no core.
6. **Done.** characters/service.py:
   - :194 `create`;
   - :262-280 `roll_characteristics`;
   - :282 `set_ruleset` (draft only; clamps stored HP);
   - :296 `set_low_pulp_hp`.
7. **Done.** occupations/service.py:70; check_target.py:132-135.
8. **Done.**
   - rules.py:38-43 fields; :63-96 `validate` (unknown keys still rejected); :103-109 `standalone_profile` and `STANDALONE_PROFILE`; :112 `from_json` loads old JSON with defaults.
   - checks.py:71 `plan_check`; :50 and :58 `rules_note`.
   - campaigns/service.py:237 first rule profile.
9. **Done.** The `{cap}` defect was fixed this round.
   - rolls/rules.py:83-99 improvement check; :102-116 Luck cap; :150-151 `luck_over_cap`.
   - `luck_cap` carried in RollFacts.
   - rolls/service.py:104-111 `improvement_eligible` and `facts()`.
   - `luck_over_cap` catalogue entry in both languages: i18n.py:392-393.
10. **Done.** See section 6.

### Picker and parser findings

- cocbot/ui/skill_picker.py:
  - Before this round, the six skills would have fallen into "Other / 其他". They now have groups.
  - Every group stays at 25 skills or fewer: knowledge has 12, psychic 5.
  - A coc7e list never shows the psychic group, because `picker_page` counts only the skills it is offered.
- cocbot/occupations/zh_parser.py:22-30 `CATEGORY_OPTIONS` is a set of hand-written tuples. It does not read `skill_categories`, so nothing breaks or is mislabelled there.
- cocbot/i18n.py:677 `skill_names` and cocbot/occupations/catalogue.py:116 read every skill key without a filter. That is harmless: they cover names and the validation of catalogue references.

## 8. Assumptions, denials, long-running jobs

Assumptions:
- **A1 (dispatcher decision):** option (b) on G1. In the dispatcher's words: "A Pulp hero's skill picker has to group these skills anyway, so the existing coverage test should keep covering every skill in the table." Under that decision I was allowed to edit cocbot/ui/skill_picker.py (the psychic group, and lore into knowledge) and tests/test_m2_ux.py:209-210 (85 to 91). Line 195 and test_groups_cover_all_skills_within_limits stay unmodified.
- **A2:** Docs: docs/audit/plan.md and mechanics-baseline.md T7 are updated. The files under docs/audit/briefs/ are left as records of what was asked.
- **A3:** The CreationService callers of `all_skill_keys` (occupations/service.py:217, :263, :315) still pass no ruleset. A Pulp hero's occupation slot options therefore exclude psychic skills and Lore. Passing `inv.ruleset` is not named by either brief. It belongs to lane B2 or a follow-up.
- **A4:** `set_low_pulp_hp` is allowed on finished heroes; the brief does not restrict it.
- **A5:** The previous builder edited .env.example, which is outside the lane's file list. I did not read or touch it.
- **A6:** The Chinese names are my translations: 学识, 千里眼, 占卜, 灵媒, 触物感知, 念动力 (alias 念力). The group label is 超能力. They need checking against the Chinese Pulp edition if one is used.
- **A7:** `skill_defs.ruleset` has a CHECK constraint: NULL, 'coc7e' or 'pulp'.

Denials: one, and it was about how a command was written, not about access. `tar` read `C:/` as a remote host; I reran it with `/c/` paths and `--force-local`. There were no access denials. No .env file was read.

Long-running jobs: none. The longest call was a pytest run of about 13 seconds.
