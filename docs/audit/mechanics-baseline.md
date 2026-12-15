# Mechanics baseline: where the rules live in the code

Pinned to 28dc1fe. A map of the flows the Pulp ruleset touches. Entries are claims to challenge.
Status: [v] = read at that file:line at the pin; [c] = claimed from an outline, verify.

## Traces

T1 Derived stats
1. `Investigator.derived()` cocbot/characters/models.py:60 calls `compute_derived(characteristics, age, cthulhu_mythos)` [v]
2. `compute_derived` cocbot/mechanics/derived.py:121; HP = (CON+SIZ)//10 at :139; MOV via `movement_rate(..., age)` at :144, age reduction inside :81-101 [v]
3. Other callers of derived values: models.py:74,78,88 (hp/mp/san), characters/service.py:300 (set_resources limits), :445 (`_clamp_resources_for` calls compute_derived directly, without the model), campaigns/service.py:153 (`resource_max`), ui/sheet_text.py:53, apps/discord_bot/views.py:225 [v]

T2 Characteristic generation
1. `ROLL_FORMULAS` generation.py:19; `roll_characteristic` :44 (Luck uses 3D6x5); `roll_all` :59 [v]
2. Only service caller: `InvestigatorService.roll_characteristics` characters/service.py:251-267 (draft only; sets creation_step "occupation") [v]
3. UI reads `ROLL_FORMULAS` for field labels: apps/discord_bot/views.py:199; roll button :306-317 [v]
4. Limits: CHARACTERISTIC_MAX 99, LUCK_MAX 99 (generation.py:34-37) [v]

T3 Investigator storage
1. Table `investigators` data/sql/006: column `ruleset TEXT NOT NULL DEFAULT 'coc7e'`; no code reads or writes it (grep "ruleset" over cocbot, apps, scripts, tests: no hits) [v]
2. Row mapping `_row_to_investigator` cocbot/db/repo_investigators.py:23; writable columns `_UPDATABLE` :15; insert :94; update :107 [c]
3. Skills: `investigator_skills` (value, source manual|allocation); `skill_defs` 85 rows in 6 categories (combat, craft, general, science, shooting, special); specializations are flat skills (acting, photography, biology...) [v]
4. `/character skill` accepts 0-200 (characters/service.py:33 SKILL_MAX) [v]

T4 Occupation creation
1. `InvestigatorService.create` characters/service.py:185 (creation_step "characteristics") [v]
2. `CreationService` cocbot/occupations/service.py:129; STEPS :46; POINTS_MAX 99 :47 [v]
3. Points per skill are a pair (occupation, interest): table `investigator_skill_points` (data/sql/010), `load_points` service.py:83 [v]
4. `sync_allocated_skills` service.py:100: value = base + occupation + interest (:109) [v]
5. Bases: `skill_bases` service.py:60 reads skill_defs.base or the derived formula [v]
6. Validation: `check_creation` cocbot/occupations/rules.py (99 cap SKILL_CREATION_MAX :21, used :233, :273, :385), `evaluate_batch`, `allocation_error` [v]
7. `finalize` characters/service.py:322-339 calls `CreationService.check_for` (service.py:402) when an occupation is set [v]
8. Catalogue: `bootstrap` cocbot/db/bootstrap.py calls `sync_builtin(conn, path)`, which upserts by key and retires built-in keys missing from the file (cocbot/occupations/catalogue.py); `era` is free text [v]

T5 /check and Luck
1. `check` apps/discord_bot/main.py:113 -> `plan_check` cocbot/campaigns/checks.py -> `resolve_check_target` cocbot/characters/check_target.py (skill base from skill_defs.base) [v]
2. `RollService.roll_check` cocbot/rolls/service.py:166: dice at :172 from bonus_penalty, rule profile JSON stored :191 [v]
3. `Roll.improvement_eligible` service.py:101 -> `improvement_check_earned` cocbot/rolls/rules.py (natural result only; Luck spent is ignored) [v]
4. Luck: `_spending_allowed_now` service.py:248, `luck_eligibility` and `luck_options` in rules.py, `_spend` service.py:286; campaign Luck via `CampaignService.spend_luck_in_tx` campaigns/service.py:714 [v for the first three, c for the last]
5. Standalone profile: `STANDALONE_PROFILE = CampaignRules(luck_spending=True)` cocbot/campaigns/rules.py; campaign default has luck_spending False [v]

T6 Campaign rules and values
1. `CampaignRules` cocbot/campaigns/rules.py: critical_max, fumble, roll_visibility, luck_spending; `validate` rejects unknown keys; `from_json` requires schema 1 [v]
2. `set_rules` campaigns/service.py:662; `rules_note` campaigns/checks.py; `/keeper rules` apps/discord_bot/campaign_cog.py:292 [c]
3. Campaign current values: `campaign_view` service.py:143; `resource_max` :152; Keeper-only `adjust` :514; append-only `campaign_events` [c]

T7 Skill catalogue size (added after dispatch)
1. tests/test_migrations.py:22 and :48 assert 85 rows in `skill_defs`; tests/test_m2_ux.py:209-210 assert the picker offers 85 skills [v]
2. Decision: migration 100_pulp (renumbered from 016: the fork numbers its migrations from 100) adds `skill_defs.ruleset` (NULL = all); the six Pulp skills are flagged 'pulp' and hidden from coc7e pickers; the two migration assertions become 91

## Who reads what

| Field | Reader | Could be derived |
|---|---|---|
| investigators.ruleset | nobody at the pin | no |
| skill_defs.base | skill_bases, resolve_check_target | per-ruleset override needed for Computer Use |
| CampaignRules.luck_spending | Roll.facts, _spending_allowed_now, rules_note | default depends on ruleset |
| investigator_skill_points | load_points, sync_allocated_skills, check_creation | no |

## Unknowns (not traced)

- apps/discord_bot/creation_views.py (62 KB), views.py, keeper_views.py, roll_views.py: only outlined.
- cocbot/i18n.py catalogue: tests/test_m2_ux.py:310 iterates CATALOG as (en, zh) pairs; the exact parity rule is unread.
- cocbot/ui/skill_picker.py category filter: behaviour with a new skill category is unread.
- How `CampaignService.create` writes the first rules version.
- apps/dashboard: unread, believed unused.
- Usage evidence: none exists. The fork has never been deployed; there are no logs or databases.
