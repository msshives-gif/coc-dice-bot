# Lane B2: Pulp creation rules and Pulp actions

Repository: `<repo>` (a Discord dice bot for Call of Cthulhu 7e; Python). Read `docs/PULP.md` (the rules checklist with book pages), `docs/audit/plan.md`, `docs/audit/mechanics-baseline.md`, and the two finished lane reports in `docs/audit/reports/` (lane A: data files and loader; lane B1: engine and storage). The book text, to check a rule, is at `<book-text>/pulp-cthulhu-full-text-pypdf.txt` (outside the repository; pages separated by `=====PDFPAGE n=====`, printed page = n minus 1).

Your job: the service layer for creating a Pulp hero and for the Pulp actions at the table. No Discord code: lane C builds the commands on your functions, so every function you add must be callable with plain values and return plain results (dataclasses), with user-facing errors raised as the existing `CharacterError` subclasses carrying `Msg` codes. Standard 7e behaviour must not change: existing tests pass unmodified. If one would have to change, stop and report it.

## Files you own

`cocbot/pulp/rules.py` (new, pure), `cocbot/pulp/service.py` (new), `cocbot/occupations/rules.py`, `cocbot/occupations/service.py`, `cocbot/occupations/catalogue.py`, `cocbot/db/bootstrap.py`, `cocbot/characters/service.py` (`finalize` only), `cocbot/campaigns/service.py` (new methods only), `cocbot/i18n.py` (new keys only), `data/sql/101_pulp_events.sql` (new), and new tests `tests/test_pulp_creation.py`, `tests/test_pulp_actions.py`. Do not edit `data/pulp/`, `cocbot/pulp/data.py` or anything under `apps/`; if the data or loader needs a change, report it.

## Items

0. Carried over from lane B1 (its report, A3): the three `all_skill_keys` callers inside `CreationService` (cocbot/occupations/service.py, near lines 217, 263 and 315) pass the investigator's ruleset, so a Pulp hero's occupation slots and pickers offer the Pulp-only skills and a standard 7e investigator's never do. Note from the same report: a Pulp hero in a standard 7e campaign keeps Pulp hit points and bases while the campaign's rule profile decides roll rules; your actions in item 7 follow the rule stated there.

1. Catalogue. The Pulp occupations (`data/pulp/occupations.json`, `era` "pulp") are synced at start-up together with the existing built-in file, in one pass, so that neither file retires the other's entries; a missing or disabled file retires nothing. `COC_OCCUPATIONS_PATH=none` keeps disabling the existing file only; add `COC_PULP_OCCUPATIONS_PATH` with the same semantics for the Pulp file. `search`, `count_visible` and `find` gain an optional `ruleset`: for a Pulp hero the Pulp-era entries come first and every other entry stays available (the book allows any occupation, docs/PULP.md 1.11); for coc7e the Pulp-era entries are not offered. Called without `ruleset` they behave exactly as today for the existing 113 entries (existing tests count them).

2. Archetype (docs/PULP.md 1.2, 1.3, 1.9, 1.10). `PulpService.set_archetype(actor_id, investigator_id, archetype_key, core=None)`: draft Pulp heroes only; `core` must be one of the archetype's options and may be omitted only when there is exactly one; changing archetype drops archetype points on skills the new archetype does not list and reports which. `clear_archetype`.

3. Talents (1.8, 1.9, 1.17, 1.20, 2.19, 3.3). `set_creation_talents(actor_id, investigator_id, talent_keys, allowed=2)` for a draft: exactly the given set of 'pulp' talents with source 'creation'; rejects more than `allowed`, unknown keys and duplicates; reports (does not reject) fewer than `allowed` and a missing required talent, as problems that block `finalize`. `add_talent(actor_id, investigator_id, talent_key, kind, source)` and `remove_talent` for awards and insane talents on any non-archived hero. A talent with a `starting_skill` effect (Mythos Knowledge: Cthulhu Mythos 10) takes effect on the sheet while the hero has it and is undone when it is removed during creation; Maximum Sanity follows as it already does. `random_talents(n, rng)` rolls 1D4 for the table and 1D10 for the entry, re-rolling duplicates.

4. Third skill-point budget (1.13, 1.15). Archetype points: the archetype's `bonus_points`, spendable only on the archetype's skills (group tokens expanded), tracked separately from occupation and interest points in `investigator_skill_points.archetype_points`, shown separately in `CreationCheck`, unspent points confirmed like the other two budgets. A skill's value is base + occupation + interest + archetype points. For Pulp heroes there is no 99 creation cap: the limit is the technical 0-200 range (`SKILL_MAX` in cocbot/characters/service.py); state this as a technical limit, not a rule. Cthulhu Mythos still takes no creation points. Choose the mechanism that keeps the existing two-budget functions and their tests unchanged, and describe it in your build statement; the existing pair-based signatures are used by the Discord layer.
   `finalize` for a Pulp hero with an occupation additionally requires an archetype (with a core characteristic) and passes the talent problems from item 3. A Pulp hero finished without an occupation keeps today's basic-sheet behaviour.
   Psychic skills and Lore: spending points on one without the talent that unlocks it is a warning, not an error (1.17).

5. `cocbot/pulp/rules.py`, pure functions taking an `rng` where dice are rolled, each citing its docs/PULP.md item:
   - `luck_recovery(luck, rng, lucky=False)` (2.9; the Lucky talent adds 1D10; result capped at 99) returning the d100 roll, whether it beat Luck, each die, the gain and the new value.
   - `halve_sanity_loss(loss) -> (luck_cost, new_loss)` (2.5: cost is twice the loss; the book only shows even losses, so an odd loss halves rounding down in the player's favour: state this as an assumption). `resilient(loss, points)` (1 Luck per point of loss removed).
   - `stay_conscious_cost(round_number)` (2.6: 1, 2, 4, 8...).
   - `wound_outcome(max_hp, current_hp, damage)` (2.16) returning one of dead, dying, unconscious, con_roll, hurt, plus the new hit points.
   - `healing(kind, rng, extreme=False, quick_healer=False, medicine_success=False)` for first_aid, medicine, natural (2.15).
   - constants for the fixed costs (2.2-2.4) and `avoid_death` eligibility (2.3).
   - `roll_table(table_key, rng)` over the tables in `data/pulp/tables.json`.
   - `check_modifiers(talent_keys, subject_kind, subject_key) -> (bonus_dice, applied, reminders)`: unconditional talent bonus dice for a /check subject (at most one bonus die from talents in total), the talents that gave them, and the reminder talents for that subject.

6. Migration 101 (the fork numbers its migrations from 100): `pulp_events`, append-only (triggers forbid update and delete, like `roll_events`): event id, user, investigator, campaign (nullable), kind, luck before and after, hp before and after (nullable), detail JSON, `request_id` UNIQUE (nullable), timestamp.

7. `PulpService` actions. Each resolves the hero in context exactly as /check does (`CampaignService.context`): a campaign participant acts on the campaign's Luck and hit points; otherwise on the personal sheet. Each is one transaction, writes a `pulp_events` row, is idempotent on `request_id`, and in a campaign also writes an audited `campaign_events` row through a new `CampaignService` method (follow `spend_luck_in_tx`). Each needs the Pulp ruleset in force (the campaign's rule profile in a campaign, the hero's ruleset outside) and returns a result dataclass with every number the UI will show.
   - `scratch` (2.2): 20 Luck, +1D6 hit points, not above maximum.
   - `avoid_death` (2.3): needs 30 or more Luck, spends all of it, +1D6+1 hit points; refused when the campaign rule `pulp_avoid_death` is off.
   - `ignore_fumble` (2.4): the campaign's `pulp_fumble_cost` (10 or 25; refused at 0); 10 outside campaigns.
   - `halve_sanity` (2.5): spends twice the stated loss and returns the reduced loss; with `use_resilient=n` and the Resilient talent spends n more for n; refused when `pulp_halve_san` is off (Resilient alone still works). It does not change Sanity: the Keeper applies the loss.
   - `stay_conscious(round_number)` (2.6).
   - `talent_spend(talent_key)`: the talent's fixed `luck_cost`; the hero must have the talent.
   - `recover_luck` (2.9): outside a campaign, the owner rolls for their own hero. In a campaign only a Keeper or assistant may run it, for every active participant at once (`recover_luck_campaign(actor_id, campaign_id, rng)`), so a player cannot re-roll it.
   Not enough Luck is an error that changes nothing.

8. Tests with expected values authored from the book's worked examples listed at the end of `docs/audit/plan.md` and from the formulas in docs/PULP.md, each beside a control (a coc7e hero, a campaign with the rule off, a replayed `request_id`, insufficient Luck). Dice are fed with `tests/helpers.py::SeqRandom`.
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

Write the full report to `docs/audit/reports/<your lane name>.md`. Then send main a summary of at most 40 lines: what is done, what is not, test counts, assumptions that need a decision, denials. The dispatcher reads the file for the rest.


1. Build statement: what you are building, the authored source of truth for each expected value, the population your change covers and any member it does not.
2. Baseline: `docs/audit/mechanics-baseline.md` at 28dc1fe. List the trace ids (T1..T6) you relied on. Treat its entries as claims to challenge, not facts.
3. Baseline gaps: mechanics you needed that it lacked or got wrong, traced file:line.
4. Usage evidence: none exists (the fork has never been deployed). Say if any decision of yours would have needed it.
5. Regime coverage: behaviour for `coc7e` and for `pulp`; inside a campaign and outside one.
6. Verification: each test (file::name), what it pins, where its expected value comes from, and the pytest result with counts. Then an UNCOVERED list of claims no test of yours reaches.
7. Changes: file:line for each.
8. Assumptions, denials, long-running jobs.
