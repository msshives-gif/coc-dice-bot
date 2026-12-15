# Lane B1: Pulp rules engine and storage

Repository: `<repo>` (a Discord dice bot for Call of Cthulhu 7e; Python). Read `docs/PULP.md` (the rules checklist with book pages), `docs/audit/plan.md` and `docs/audit/mechanics-baseline.md` first. The book text, if you need to check a rule, is at `<book-text>/pulp-cthulhu-full-text-pypdf.txt` (outside the repository; pages are separated by `=====PDFPAGE n=====`, printed page = n minus 1).

Your job: make the ruleset a real property of an investigator and of a campaign rule profile, and implement the Pulp rules that live in the pure engine and the storage layer. Standard 7e behaviour must not change: every existing test must still pass unmodified. If an existing test would have to change, stop and report it instead.

Later lanes (archetype and talent services, the Discord layer) build on the names below, so keep these signatures exactly. Add what is listed; do not build the later lanes' work.

## Files you own

`data/sql/016_pulp.sql`, `cocbot/rulesets.py` (new), `cocbot/config.py`, `cocbot/mechanics/derived.py`, `cocbot/mechanics/generation.py`, `cocbot/characters/models.py`, `cocbot/characters/service.py`, `cocbot/characters/check_target.py`, `cocbot/db/repo_investigators.py`, `cocbot/occupations/service.py` (only `skill_bases`), `cocbot/campaigns/rules.py`, `cocbot/campaigns/checks.py`, `cocbot/campaigns/service.py` (only the first rule profile of a new campaign), `cocbot/rolls/rules.py`, `cocbot/rolls/service.py`, `cocbot/i18n.py` (new message keys only), and new test files `tests/test_pulp_engine.py`, `tests/test_pulp_storage.py`. Lane A owns `data/pulp/`, `cocbot/pulp/` and `tests/test_pulp_data.py`: do not touch them.

## Items

1. `cocbot/rulesets.py`: `COC7E = "coc7e"`, `PULP = "pulp"`, `RULESETS`, `normalize(value) -> str` (accepts None, any case, and "coc7"; raises ValueError otherwise), `default_ruleset() -> str` (reads the environment variable `COC_DEFAULT_RULESET` at call time, default coc7e, so tests can patch it), `base_override(ruleset, skill_key) -> Optional[int]` (Pulp: Computer Use base 0; docs/PULP.md 1.16). Add `DEFAULT_RULESET` to `Settings` in config.py for display only.

2. Migration `data/sql/016_pulp.sql`, additive, in the style of 010 and 014 (the runner is `cocbot/db/migrate.py`):
   - `investigators`: `archetype_key TEXT`, `core_characteristic TEXT` (one of the eight characteristic keys or NULL), `low_pulp_hp INTEGER NOT NULL DEFAULT 0` (0/1). The `ruleset` column already exists with default 'coc7e'.
   - `investigator_talents (investigator_id REFERENCES investigators ON DELETE CASCADE, talent_key TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('pulp','insane')), source TEXT NOT NULL DEFAULT 'creation' CHECK (source IN ('creation','award','insanity')), note TEXT, added_at, PRIMARY KEY (investigator_id, talent_key))`.
   - `investigator_skill_points`: `archetype_points INTEGER NOT NULL DEFAULT 0 CHECK (archetype_points BETWEEN 0 AND 999)`. Add the column only; lane B2 implements the budget.
   - Skills: category `psychic` with `clairvoyance`, `divination`, `medium`, `psychometry`, `telekinesis` (base 0), and `lore` (category special, base 1), with English and Chinese names and aliases in the same tables and style as migrations 002-005.
   Test that a database created at migration 015 with data in it upgrades in place and keeps its rows.

3. Model and repository: `Investigator` gains `ruleset: str = "coc7e"`, `archetype_key: Optional[str] = None`, `core_characteristic: Optional[str] = None`, `low_pulp_hp: bool = False`, `talents: Tuple[str, ...] = ()` (talent keys of both kinds, in insertion order), and a property `is_pulp`. `derived()` passes the ruleset and `low_pulp_hp`. The repository reads and writes the new columns and loads talents; add `repo.add_talent(conn, investigator_id, talent_key, kind, source="creation", note=None)`, `repo.remove_talent(conn, investigator_id, talent_key)`, `repo.load_talents(conn, investigator_id) -> list of (talent_key, kind, source, note)`.

4. Derived stats: `compute_derived(stats, age=None, cthulhu_mythos=0, ruleset="coc7e", low_pulp_hp=False)`. Pulp: HP = (CON+SIZ)//5, or //10 when `low_pulp_hp`; MOV is not reduced for age (docs/PULP.md 1.4, 1.7, 1.19). Every caller in trace T1 must pass the investigator's ruleset, including `_clamp_resources_for`.

5. Generation: `roll_characteristic(key, rng=None, *, ruleset="coc7e", core=False)` (a core characteristic is (1D6+13)x5; Pulp Luck is (2D6+6)x5), `roll_all(rng=None, *, ruleset="coc7e", core=None)`, `formulas(ruleset="coc7e", core=None) -> Dict[str, str]` (keep `ROLL_FORMULAS` as the coc7e value), `QUICK_FIRE_CORE = 90` and `QUICK_FIRE_OTHERS = (80, 70, 60, 60, 50, 50, 40)` (docs/PULP.md 1.3, 1.5, 1.18). The call order of `rng` for coc7e must not change (existing tests feed queued values).

6. `InvestigatorService`: `create(actor_id, name, ruleset=None, **bio)` stores `normalize(ruleset or default_ruleset())`; `set_ruleset(actor_id, investigator_id, ruleset)` allowed only for a draft, clamping stored current HP like a characteristic edit; `set_low_pulp_hp(actor_id, investigator_id, enabled)`; `roll_characteristics` uses the investigator's ruleset and `core_characteristic`. Pulp age range and the absence of age modifiers need no code beyond MOV.

7. Bases: `skill_bases` (cocbot/occupations/service.py) and `resolve_check_target` apply `base_override` for a Pulp investigator, so a Pulp hero's untrained Computer Use is 0 everywhere it is shown or rolled.

8. Campaign rule profile (`cocbot/campaigns/rules.py`): new fields with these defaults, validated, unknown keys still rejected, old stored JSON without them still loading: `ruleset: str = "coc7e"`; `luck_cap: int = 0` (0 = no cap, or 10 or 25; docs/PULP.md 2.20); `pulp_talents: int = 2` (0 to 4; 1.20); `pulp_avoid_death: bool = True`; `pulp_halve_san: bool = True`; `pulp_fumble_cost: int = 10` (0 = not allowed, 10 or 25). Add `standalone_profile(ruleset) -> CampaignRules` (Luck spending on; ruleset set) and keep `STANDALONE_PROFILE` as the coc7e value. `plan_check` uses the rolling investigator's ruleset for the standalone profile. A new campaign's first rule profile takes `default_ruleset()`, and when that is Pulp, `luck_spending` starts True (Luck spending is a core rule in Pulp, an optional one in 7e). `rules_note` names the Pulp ruleset and a Luck cap when set.

9. Roll rules: `improvement_check_earned(subject_kind, attempt, natural_level, difficulty, luck_spent=0, ruleset="coc7e")`: under Pulp a roll with any Luck spent earns no check (docs/PULP.md 2.8); coc7e keeps today's behaviour. `Roll.improvement_eligible` passes both. `luck_options` and `luck_eligibility` honour the profile's `luck_cap` (an option costing more than the cap is not offered; if the cap leaves nothing, the reason is a new code `luck_over_cap`). Carry the cap in `RollFacts`. The existing restrictions (docs/PULP.md 2.7, 2.10) already match the book: leave them.

10. Tests, with expected values authored from the book (cite the page in the test name or docstring), including: the worked example on p. 60 (Dodge 35, natural 63: the Extreme option costs 56 and gives an effective roll of 07, an Extreme success); HP for a Pulp hero with CON 60 SIZ 50 is 22, and 11 with `low_pulp_hp`, and 11 for coc7e; MOV for age 70 unchanged under Pulp and reduced under coc7e; core characteristic range 70-95 in steps of 5 over the six die faces; Pulp Luck range 40-90; Computer Use base 0 for Pulp and 5 for coc7e through both `skill_bases` and `/check` target resolution; a Pulp roll upgraded with Luck is not improvement-eligible while the same coc7e roll is; cap 10 hides a 17-point option; old rule JSON loads with defaults; campaign created under each default ruleset. Each new rule gets a control (the coc7e case) beside it.

## Rules for this lane

- You never commit, push or deploy. Leave your changes in the working tree. Another builder is editing other files in the same tree at the same time: touch only the files named for your lane, use tight edit anchors, and re-read a file before each edit.
- The build skill asks for a statement before editing. This is a synchronous run, so write that statement at the top of your report and proceed without waiting. A policy question this brief does not settle is stated as an explicit assumption in the report, never chosen silently.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If what is denied is the access itself (secrets, network, files outside your area, anything destructive or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure which: treat it as access. List every denial in your report.
- No single tool call or wait may run longer than 4 minutes 30 seconds: pass an explicit timeout of 270000 ms or less. A job that needs longer is started in the background with a log and polled in calls of 4:30 or less. Report every such job: what it was, how long it ran, and why it could not be split.
- There is no time limit on the lane as a whole. Do not check or estimate the clock to pace yourself. The work is bounded by the item list: each item is done whole or left untouched. Stop and report if an item needs a mechanism this brief does not name, if a fix needs a second condition at the same decision point, or if you are about to add a check, helper or tool nobody asked for.
- Never read, print or edit any `.env` file.
- Python: `.venv/Scripts/python -m pytest tests/<file> -q` from the repo root (Windows, Git Bash). Run your own test files and the existing test files your change touches. Do not run the whole suite; the dispatcher does.
- No rulebook text goes into the repository: names, numbers and summaries in your own words only. The repository is public.

## Report (every field; an empty field is stated as empty)

1. Build statement: what you are building, the authored source of truth for each expected value, the population your change covers and any member it does not.
2. Baseline: `docs/audit/mechanics-baseline.md` at 28dc1fe. List the trace ids (T1..T6) you relied on. Treat its entries as claims to challenge, not facts.
3. Baseline gaps: mechanics you needed that it lacked or got wrong, traced file:line.
4. Usage evidence: none exists (the fork has never been deployed). Say if any decision of yours would have needed it.
5. Regime coverage: behaviour for `coc7e` and for `pulp`; inside a campaign and outside one.
6. Verification: each test (file::name), what it pins, where its expected value comes from, and the pytest result with counts. Then an UNCOVERED list of claims no test of yours reaches.
7. Changes: file:line for each.
8. Assumptions, denials, long-running jobs.
