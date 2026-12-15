# Lane FIX1 report: service-side fix round 1 (FX1-FX14)

Builder: lane FIX1. Base: 0f0aeaf plus the other lanes' uncommitted work in the same tree. Nothing committed.
Review thread: docs/audit/reports/fix-round-1.md (audit-r1-rules.md, audit-r2-code.md, audit-r3-gpt.md, lane-b2.md F1).

**Status:** FX1-FX14 done, service side. FX15, FX16 and the Discord screens are not mine and untouched.
**Tests:** 324 passed, 1621 subtests, 0 failed over the 12 named files (the 11 in the brief plus the new
tests/test_pulp_fixes.py). Baseline before my edits: 291 passed, 1586 subtests. The new file: 33 tests.

## 1. Build statement (repair statement, written before editing)

Each item is a class. Population = every writer and reader of the state. One planted member per item is not
one of the reviewers' listed inputs. Expected values come from the book (via docs/PULP.md), the review
thread's repair text, and for FX14 upstream code at 28dc1fe.

| Item | Class | Population | Mechanism-level repair | Catching check (planted member) |
|---|---|---|---|---|
| FX1 | Core characteristic value not produced by the core roll | Writers: roll_characteristics, set_characteristics, set_archetype, clear_archetype, the new reroll_core. Readers: check_for/_pulp_checks, finalize, next_step | set_archetype reports core_unrolled + core_reroll + previous_core. A pure rules.core_problem(core, chars) gives the state as data: CoreProblem(characteristic, value, reason). check_for puts it on CreationCheck.core_problem and adds error core_below_range when the value is below 70, so a validated finish is blocked. InvestigatorService.reroll_core rolls only the core on (1D6+13)x5, plus the old core on standard dice when it moved | CoreProvenanceTests. Planted: APP 50 typed by hand, then Adventurer with core APP (not dice-rolled STR 15) |
| FX2 | A ruleset switch that keeps state depending on the old ruleset | set_ruleset (only switch writer); state: characteristics, Luck, hp/mp/san_current, archetype/core, talents + starting-skill rows, archetype points, low_pulp_hp, creation_talents, occupation + picks + points, picks/points/hand values on skills the new ruleset lacks | New switch_ruleset in one transaction clears all of it and returns RulesetSwitch(investigator, cleared codes). set_ruleset keeps its signature and returns .investigator. Same ruleset: no-op | RulesetSwitchTests. Planted: a standard occupation kept across the switch with points on Lore |
| FX3 | Campaign ruleset and participant ruleset differ without the campaign allowing it | Writers that make the pair: join, approve (both activate), set_rules (ruleset and allow_other_ruleset). Readers: rules_note, join_warnings | New rule allow_other_ruleset (bool, default false, same validation and JSON treatment as the fork fields). _ruleset_gate is called in join and approve. set_rules refuses a change to ruleset or allow_other_ruleset that leaves an active participant of another ruleset while the rule is off. rules_note says "other rulesets allowed" | RulesetGateTests. Planted: a request made while matching, approved after the campaign switched; and turning the rule off with a mixed table |
| FX4 | A skill writer that replaces a hand-entered value without reconcile | investigator_skills writers: set_skill, allocate_batch, allocate_archetype, sync_allocated_skills (talent starts), reconcile, _apply_start | (a) sync_allocated_skills never overwrites a 'manual' row (upsert WHERE source <> 'manual'). (b) set_skill on a draft writes source='manual'. (c) preview_archetype_batch refuses reconcile_first; allocate_archetype drops base-equal manual rows like allocate_batch. (d) set_creation_talents and add_talent refuse a newly added starting-skill talent over an unreconciled value on a draft. (e) reconcile convert subtracts archetype points. Finished heroes already keep the higher value (pinned) | ManualGateTests. Planted: the award path on a draft, and a value typed after the talent then re-synced |
| FX5 | Pulp-only skill reachable for a standard 7e investigator | set_skill, allocate, allocate_batch, preview_batch, reconcile | skill_offered(conn, ruleset, key) beside all_skill_keys, called in set_skill, preview_batch (covers allocate and allocate_batch) and reconcile convert. Error skill_not_in_ruleset | PulpSkillTests. Planted: the zh alias 念力 through set_skill |
| FX6 | Campaign moved to Pulp with Luck spending off | set_rules (create already handles it) | In set_rules: moving to pulp from another ruleset sets luck_spending true unless the same call gives luck_spending | LuckSpendingTests. Planted: a later edit on an already-Pulp campaign leaves the Keeper's "off" alone |
| FX7 | Table action applied when its trigger is absent / sequence not offered | scratch, stay_conscious | Scratch refused at maximum HP (pulp_scratch_full), checked before the Luck check. PulpActionResult.next_round_cost = cost of round n+1 | TriggerTests. Planted: Scratch at the campaign's maximum |
| FX8 | Optional HP rule switchable outside its regime | set_low_pulp_hp | Pulp only (low_pulp_pulp_only), drafts only (not_draft) | LowPulpTests. Planted: a 7e draft |
| FX9 | Talents-at-creation number not a property of the hero | New column investigators.creation_talents. Readers: set_creation_talents, check_for (finalize, next_step), talent_problems, join_warnings | Column (0-4, default 2) + model + repo, set_talents_allowed (Pulp drafts). set_creation_talents allowed=None means the hero's setting. check_for talents_allowed=None means the hero's setting. talent_problems applies required talents only when n >= 1. join_warnings compares the hero's creation-talent count with the campaign's pulp_talents | TalentsAllowedTests. Planted: one allowed with the wrong talent for Cold Blooded |
| FX10 | Psychic Power treated as unlocking several psychic skills | check_for/_pulp_checks | Warning warn_psychic_many when points sit on more psychic skills than Psychic Power talents x 1. Note warn_psychic_route when the hero holds the talent or has psychic points and is not Mystic and not occultist/pulp_occultist/pulp_yogi (p. 86) | PsychicTests. Planted: exactly two psychic skills (the boundary) |
| FX11 | Pulp hero age outside 15-90 | create, update_bio, set_ruleset/switch_ruleset to Pulp | _clean_bio takes the ruleset. switch_ruleset to Pulp refuses an out-of-range age (pulp_age_range) | AgeTests. Planted: a 7e age-12 draft switched to Pulp |
| FX12 | Unknown ruleset stored | Every INSERT/UPDATE of investigators.ruleset | Triggers trg_investigators_ruleset_insert / _update in 100_pulp.sql | RulesetTriggerTests. Planted: raw INSERT with 'Pulp' (wrong case) |
| FX13 | Campaign recovery request not recorded at campaign level; runs on inactive campaigns | recover_luck_campaign, the replay read, pulp_events | One campaign-level pulp_events row per run (kind recover_luck_campaign, no investigator, NULL Luck, detail = participant event ids + skipped ids, request_id = the bare id). The replay reads it first. Refused when the campaign is not active (pulp_campaign_inactive) | RecoveryTests. Planted: partial skip, replay returns both lists; the same id reused by a personal action is refused |
| FX14 | Stored profile carries fork keys at defaults (unreadable by upstream) | CampaignRules.to_json; writers: create, set_rules, roll rows | to_json drops every non-upstream field whose value is the default | ProfileJsonTests; expected strings typed from upstream to_json. Planted: a non-RAW 7e profile has only upstream keys |

Members not covered: the Discord layer, which must reflect the new fields and codes (see the last section).
FX1 provenance is judged by value only, see assumption A1.

## 2. Baseline

docs/audit/mechanics-baseline.md at 28dc1fe. Traces relied on: T2 (generation, roll_characteristics), T3 (investigators
storage, _UPDATABLE, skills source), T4 (creation flow, sync_allocated_skills, check_for, finalize), T6 (CampaignRules,
set_rules, rules_note). Checked: T2.2 roll_characteristics is the only rolling service caller (still true; reroll_core
adds a second). T6.1 validate rejects unknown keys (true, which is why FX14 matters).

## 3. Baseline gaps

- **G1. T3.3 omits the source column default and that repo.set_skill keeps an existing row's source.**
  data/sql/010_occupations.sql:58 defaults source to 'manual', and repo_investigators.py:163 (before) updated the value only.
  So a hand-entered value on a draft over a talent's 'allocation' row stayed 'allocation' and the next sync overwrote it.
  Fixed (FX4 b).
- **G2. Not in T4.** sync_allocated_skills (occupations/service.py:~190) runs from PulpService._finish even without an
  occupation, so talent starting-skill rows exist on drafts with no occupation. Relevant to FX2 and FX4.
- **G3. Not in T6.** The test environment resolves default_ruleset() to pulp (COC_DEFAULT_RULESET is set in this environment;
  I did not read any .env). So CampaignService.create makes Pulp campaigns in tests. My pins set the ruleset explicitly.
- **G4. Not in the baseline.** campaigns.status has 'archived' (013_campaigns.sql:10), but no service method sets it.
  FX13's pin sets it with SQL.

## 4. Usage evidence

None exists (never deployed). No decision of mine needed it. FX9's comparison (count of creation talents rather than the
setting) and FX1's value-only judgement would have benefited from knowing how players enter characteristics, but none is
needed for correctness.

## 5. Regime coverage

- **coc7e, outside a campaign:** set_skill and creation writers refuse the six Pulp-only skills. Removal stays allowed. Age 1-150 unchanged.
  set_low_pulp_hp, set_talents_allowed and reroll_core refused. Switching to Pulp clears the Pulp-dependent state the other way and checks the age.
  Profile JSON at defaults is byte-identical to upstream.
- **pulp, outside a campaign:** core check, reroll_core, per-hero talents, psychic warnings, age 15-90, Scratch-at-max refusal, next_round_cost.
  The basic sheet (no occupation) still finishes without checks (FX15 is the Discord layer's message).
- **Inside a campaign:** join/approve gate and the set_rules gate, both with allow_other_ruleset. join_warnings. FX6 Luck spending.
  Scratch refused at the campaign maximum. Recovery recorded once and refused on archived campaigns.
  With the rule on, behaviour is unchanged: the sheet follows the hero, rolls and Luck follow the profile.
  A Pulp hero in a 7e campaign still gets pulp_rules_off for Pulp spends.

## 6. Verification

Command, from the repo root:
`.venv/Scripts/python -m pytest tests/test_pulp_fixes.py tests/test_pulp_engine.py tests/test_pulp_storage.py tests/test_pulp_creation.py tests/test_pulp_actions.py tests/test_service.py tests/test_occupations.py tests/test_campaigns.py tests/test_rolls.py tests/test_migrations.py tests/test_migration_015.py tests/test_m2_ux.py -q`
Result: **324 passed, 1621 subtests passed, 0 failed** (test_m2_ux's catalogue parity test covers my 16 new i18n keys).

**Fail-before.** The new file was run against the unmodified code: 34 failed, 1 passed. The pass was
ManualGateTests::test_finished_hero_keeps_the_higher_value, a characterization pin: that behaviour was already correct.

**Mutation evidence.** Each mutation was applied in a scratch copy (scratchpad fix1mut) and only tests/test_pulp_fixes.py was run. Every one was caught:
FX1 check off (1 failed), FX1 flag off (2), FX2 talents kept (1), FX2 Pulp-skill rows kept (1), FX3 approve gate off (1),
FX3 gate only on a ruleset change (1), FX4 sync guard off (1), FX4 archetype gate off (1), FX4 convert ignores archetype points (1),
FX5 set_skill off (1), FX5 reconcile off (1), FX6 off (1), FX7 > instead of >= (1), FX7 wrong next cost (1), FX8 draft gate off (1),
FX9 required-talent rule reverted (1), FX9 per-hero default ignored (1), FX10 threshold +1 (1, after the pin was tightened to the
two-skill boundary; the first version missed it), FX11 switch age check off (1), FX12 update trigger off (1), FX13 inactive check off (1),
FX13 skipped not replayed (2), FX14 to_json reverted (2).

**FX14 against upstream code.** I loaded `git show 28dc1fe:cocbot/campaigns/rules.py` as a module in the scratchpad and ran it.
Its from_json accepts the current to_json of RAW, standalone and a non-default 7e profile, and re-serializes them byte-identically.
It also accepts the profile the current CampaignService stores for a 7e campaign. A Pulp profile is still refused, which is expected.

**tests/test_pulp_fixes.py**

| Test | Pins | Expected value from |
|---|---|---|
| CoreProvenanceTests::test_core_set_over_hand_entered_values_is_flagged_and_blocks_finishing | flag, CoreProblem(APP, 50, below_core_range), error, finalize refused, reroll (4+13)x5 = 85 and nothing else moves | PULP.md 1.3, p. 15/23 |
| ::test_core_moves_rerolls_the_old_core_on_standard_dice | core_reroll (DEX, APP); dice order: DEX (2+13)x5 = 75, APP 3D6 3+3+3 = 45; LUCK refused as previous_core | 1.3; FX1 text |
| ::test_same_core_changes_nothing_and_core_rolled_first_is_clean | archetype first then roll gives a core of 70; same-core change offers nothing; quick-fire 90 legal; 65 flagged; None not flagged | 1.3, 1.18 |
| ::test_reroll_core_needs_a_pulp_draft_with_a_core | refusals | FX1 |
| RulesetSwitchTests::test_pulp_to_7e_clears_everything_that_depends_on_the_ruleset | the exact cleared set; all fields reset; Mythos Knowledge row gone; no points or picks | FX2 text |
| ::test_standard_occupation_stays_but_pulp_only_skills_go | Accountant kept, Lore points gone, listen kept | FX2 + FX5 |
| ::test_same_ruleset_is_a_no_op_and_set_ruleset_keeps_its_contract | no-op; set_ruleset returns the Investigator | brief (callable as today) |
| RulesetGateTests (4 tests) | join refusal code, allowed join + mixed note + rules_note; approve recheck; ruleset change and rule-off refusals; unrelated edit allowed; bool validation; old JSON defaults false | FX3 text |
| ManualGateTests (4 tests) | reconcile_first on archetype allocation; talent start refused over a manual value (award and creation paths); a later hand value survives re-sync; finished: 15 kept, 5 becomes 10; convert gives 30 pair points + 20 archetype points = the value | FX4 text; talents.json Mythos Knowledge 10 |
| PulpSkillTests::test_every_write_path_refuses_a_pulp_only_skill | set_skill (zh alias), allocate, allocate_batch, preview_batch, reconcile; helper truth table; Pulp control | B2 F1; PULP.md 1.16 |
| LuckSpendingTests | true on a move to pulp; explicit false kept; later edit keeps false | p. 60, PULP.md 2.1 |
| TriggerTests (2 tests) | personal and campaign Scratch at maximum refused, no rows; next costs 2, 4, 8 | p. 61 |
| LowPulpTests | finished and 7e refused; Pulp draft allowed | FX8 |
| TalentsAllowedTests (4 tests) | default 2; 3 allowed, 4 refused; the setting drives check_for; range 0-4; Pulp draft only; Cold Blooded with 0 allowed has no errors; join warning n = 3 and the join still succeeds | PULP.md 1.8, 1.9, 1.20 |
| PsychicTests (2 tests) | 1 skill no warning; 2 gives n = 2, allowed = 1; 3 gives n = 3; route note for Beefcake Author; route truth table; Mystic no note | pp. 25, 86 |
| AgeTests | 14 and 91 refused, 15 and 90 accepted; update_bio; 7e control; switch refused and the ruleset unchanged | p. 23 |
| RulesetTriggerTests | INSERT 'Pulp' and UPDATE 'dnd' raise IntegrityError; other updates fine | FX12 |
| RecoveryTests (3 tests) | all skipped: replay returns ((), skipped, replayed) even after Luck is set; partial: same event ids and skipped; reused id refused; archived refused, no rows | FX13 |
| ProfileJsonTests (2 tests) | exact upstream strings for RAW and standalone; only upstream keys for a non-RAW 7e profile; non-default fork keys kept and round-trip | upstream to_json at 28dc1fe |

**Edits to existing tests (intended behaviour changes, each listed):**
- tests/test_pulp_storage.py:69 adds `creation_talents: 2` to the new-columns dict (FX9 column).
- tests/test_pulp_engine.py:201-209: the switch now clears characteristics and current HP (FX2), so the test asserts that and re-enters CON/SIZ before finalizing.
- tests/test_pulp_creation.py:373 and :387 set STR 80 after choosing Beefcake. FULL has STR 60, which FX1 now rejects as a core.
- tests/test_pulp_actions.py:296: switching a campaign with a Pulp participant to 7e now needs allow_other_ruleset=True in the same change (FX3).
- tests/test_pulp_actions.py:319: 3 pulp_events rows, the two participants plus the campaign-level row (FX13).
No non-Pulp test was modified.

**UNCOVERED:**
- A core value ≥ 70 that came from the standard dice (e.g. 3D6x5 = 75) is not flagged by the check. Only set_archetype's result flags it at that moment (A1).
- reroll_core's clamp of a stored HP above a lowered maximum (the shared _clamp_resources_for is used but not pinned here).
- switch_ruleset clearing the `occupation` text only when it equals the catalogue name (user-edited text kept): not pinned.
- switch_ruleset with a homebrew occupation (kept: catalogue.find finds the owner's homebrew under either ruleset). Not pinned.
- join_warnings on a 7e hero (empty) and on Keeper approval screens (the Discord layer calls it).
- The pulp_events CHECK tying NULL Luck to the campaign kind: not pinned by a direct bad INSERT.
- set_talents_allowed with a string number ("3") is accepted; not pinned.

## 7. Changes (line numbers in the working tree)

- cocbot/characters/service.py:35-36 constants. :73-90 DEFAULT_CREATION_TALENTS, RulesetSwitch, _check_pulp_age. :228/:237-242/:262 age by ruleset.
  :306 reroll_core. :336 set_ruleset (now delegates). :341 switch_ruleset. :417 set_talents_allowed. :437 set_low_pulp_hp gates.
  :450 set_skill (skill_offered; source='manual' on drafts). :511 finalize docstring.
- cocbot/characters/models.py:48 creation_talents.
- cocbot/db/repo_investigators.py:19 _UPDATABLE; :54 mapping; :163 set_skill optional `source`.
- cocbot/occupations/rules.py:16 import; :171-172 CreationCheck.core_problem.
- cocbot/occupations/service.py:108 skill_offered. :194/:220 sync guard. :451-453 preview_batch gate. :537-578 check_for/_pulp_checks
  (core problem, per-hero talents, psychic). :614-617 archetype gate. :640 manual row drop. :703-715 reconcile (skill gate, archetype points). :756 __all__.
- cocbot/campaigns/rules.py:25-28 fields and upstream list. :47 allow_other_ruleset. :61-66 to_json. :101 validation.
- cocbot/campaigns/service.py:354 and :400 gate calls. :406 _ruleset_gate. :413 join_warnings. :695-712 set_rules (FX6, FX3 gate).
- cocbot/campaigns/checks.py:59-60 rules_note.
- cocbot/pulp/rules.py:11 import. :233-245 talent_problems. :252-290 CORE_MIN/MAX, CoreProblem, core_problem, psychic constants, psychic_route_ok. :345 __all__.
- cocbot/pulp/service.py:28-29 imports. :38 CAMPAIGN_RECOVERY_KIND. :49-54 ArchetypeResult fields. :95 next_round_cost.
  :190-204 set_archetype flag. :219-249 set_creation_talents (per-hero default, start gate). :278-280 add_talent gate.
  :308-334 _start_gate, _clear_base_values. :458-463 scratch. :536 stay_conscious. :572-630 recover_luck_campaign.
- data/sql/100_pulp.sql:18-38 creation_talents column and ruleset triggers. :113-132 pulp_events campaign kind, nullable Luck and the tying CHECK.
- cocbot/i18n.py:1059-1099, block "BEGIN/END lane FIX1": 16 keys, en/zh with matching placeholders.
- tests/test_pulp_fixes.py (new). Existing test edits as listed in section 6.

## 8. Assumptions, denials, long-running jobs

**Assumptions needing a decision:**
- **A1 (FX1).** Provenance is not stored. A new column would be a mechanism the brief does not name.
  The check flags only values a core roll cannot give (< 70, reason "below_core_range"). The "set over filled characteristics" state is reported
  on ArchetypeResult when it happens. reroll_core may be repeated on a draft; that is no more than roll_characteristics already allows.
- **A2 (FX2).** I extended the cleared set with creation_talents (reset to 2, code "talents_allowed") and with picks, points and hand values on
  skills the new ruleset does not have (code "ruleset_skills"). Both are ruleset-dependent state of the same class. The bio `occupation` text is
  cleared with the occupation only when it still equals the catalogue name. A switch also resets creation_step to "characteristics".
- **A3 (FX11).** switch_ruleset to Pulp refuses an out-of-range age rather than clearing it.
- **A4 (FX3).** The set_rules gate fires only when ruleset or allow_other_ruleset changes, so a legacy mixed table can still edit other rules.
  Only active participants count; requests are rechecked at approval.
- **A5 (FX9).** An explicit `allowed`/`talents_allowed` argument still overrides the hero's setting (keeps existing calls working).
  The join warning compares the number of creation talents the hero holds (not the setting) with pulp_talents, and only for Pulp heroes.
- **A6 (FX10).** Data-free implementation: rules.PSYCHIC_TALENT, one skill per talent, route keys mystic / occultist, pulp_occultist, pulp_yogi.
  I did not add an effect field to talents.json, because tests/test_pulp_data.py:90 pins the allowed effect keys as a literal set and that file is not mine.
  The route note fires when the talent is held or psychic points exist. It is a check warning only, not on TalentsResult.
- **A7 (FX13).** The campaign-level row is written on every run (request_id NULL when none is given) as an audit record.
  The per-participant keys stay "<id>#<investigator>". Legacy prefix-only replays (no campaign row) are no longer recognised; no such database exists.
- **A8 (FX7).** The full-HP check comes before the Luck check, so a hero at full HP with too little Luck gets pulp_scratch_full.

**Changed behaviour (calls that used to succeed and now fail, intended):** set_low_pulp_hp on a finished or 7e hero.
set_ruleset now clears state, and so does a switch to Pulp with an age outside 15-90. join/approve across rulesets. set_rules to another ruleset with mixed
participants. Scratch at maximum HP. set_skill/allocate/reconcile of Pulp-only skills on 7e. A validated Pulp finish with a core below 70.
set_creation_talents/add_talent of Mythos Knowledge over an unreconciled Cthulhu Mythos value on a draft. allocate_archetype over an unreconciled value.
create/update_bio of a Pulp hero aged outside 15-90. recover_luck_campaign on an archived campaign.

**Denials:** none. No .env was read.
**Long-running jobs:** none; the longest call was the mutation loop (23 runs of the 33-test file, about 2 s each, in one script).
**Scratch:** <scratch> (fix1mut copy, fail_before.txt, upstream_rules.py, fx14.py).
These are disposable; the results are recorded above.
**Other files modified in the tree, not by me:** apps/*, cocbot/ui/*, data/pulp/occupations.json, tests/test_pulp_data.py, tests/__init__.py, docs/MANUAL_TESTING.md.

## For the Discord layer

- **FX1.** `PulpService.set_archetype(...)` result has new fields `core_unrolled: bool`, `core_reroll: Tuple[str,...]` and `previous_core: Optional[str]`.
  When core_unrolled (or core_reroll is non-empty), offer the re-roll with `InvestigatorService.reroll_core(actor, id, rng=None, previous_core=result.previous_core)`.
  `CreationCheck.core_problem` is a `cocbot.pulp.rules.CoreProblem(characteristic, value, reason="below_core_range")` or None, with error code `core_below_range`.
  `cocbot.pulp.rules.core_problem(core, characteristics)` works without an occupation. Refusals: `archetype_required`, `core_previous_invalid`, `pulp_only`, `not_draft`.
- **FX2.** `InvestigatorService.switch_ruleset(actor, id, ruleset) -> RulesetSwitch(investigator, cleared)`. The cleared codes are:
  characteristics, luck, current_values, archetype, low_pulp_hp, talents_allowed, talents, archetype_points, occupation, ruleset_skills.
  `set_ruleset` is unchanged in signature but now clears all of this, so the confirm text "What changes" must say so. It also raises `pulp_age_range`.
- **FX3.** New rule field `allow_other_ruleset` (for /keeper rules and the campaign info, e.g. pp_rules_*). Join and approve raise `join_ruleset_mismatch`.
  set_rules raises `rules_ruleset_mixed` (InvalidState). `CampaignService.join_warnings(campaign_id, inv)` returns notes `join_ruleset_mixed` and `join_talents_differ`:
  show them on join and on the Keeper's approval screen. rules_note adds "other rulesets allowed".
- **FX4.** New refusals `reconcile_first` from allocate_archetype/preview_archetype_batch and from set_creation_talents/add_talent (Mythos Knowledge), plus `below_base_arch` from reconcile.
- **FX5.** `skill_not_in_ruleset` (ValidationError) from set_skill, allocate, allocate_batch, preview_batch and reconcile. Helper `occupations.service.skill_offered(conn, ruleset, key)`.
- **FX6.** Switching a campaign to Pulp turns Luck spending on unless the same call sets it. The rules screen should show the new value.
- **FX7.** `pulp_scratch_full` refusal. `PulpActionResult.next_round_cost` on stay_conscious: offer "next round (n+1) for X Luck".
- **FX8.** set_low_pulp_hp raises `low_pulp_pulp_only` or `not_draft`; hide the toggle on finished heroes.
- **FX9.** `Investigator.creation_talents` and `InvestigatorService.set_talents_allowed(actor, id, n)` (0-4, Pulp drafts; `talents_allowed_range`).
  Stop passing `allowed=self.n` to set_creation_talents (apps/discord_bot/pulp_creation_views.py:387): None uses the hero's setting. finalize already passes none.
  The join warning is `join_talents_differ` (above).
- **FX10.** Check warnings `warn_psychic_many` (n, allowed) and `warn_psychic_route`.
- **FX11.** `pulp_age_range` from create, update_bio and the switch.
- **FX13.** `pulp_campaign_inactive` from recover_luck_campaign. A replay now returns the original `skipped` too.
