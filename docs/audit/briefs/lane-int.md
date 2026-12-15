# Lane INT: integration pass

Repository: `<repo>`, base: the latest commit on main (`git log -1`). Read, in this order: `docs/audit/reports/fix-round-1.md` (the review thread), the section "For the Discord layer" at the end of `docs/audit/reports/lane-fix1.md`, section 8 of `docs/audit/reports/lane-c2-play-ui.md` (assumptions A1-A13 and findings), the summary of `docs/audit/reports/lane-c1-creation-ui.md` (assumptions A1-A4), and `docs/PULP.md`. Read the functions themselves before calling them; reports are claims.

State measured by the dispatcher at the base commit: full suite 500 passed, 1 failed (`tests/test_pulp_discord_creation.py::PulpDiscordTests::test_ruleset_switch_confirmation_says_what_changes`, written before the fix round changed what a ruleset switch clears).

Your job: connect the fix round to the Discord layer and close the loose ends the two Discord lanes reported. You are the only builder in the tree.

## Files you own

Everything under `apps/discord_bot/`, `cocbot/ui/`, `cocbot/pulp/service.py` and `cocbot/pulp/rules.py` (for items 9-11 only), `cocbot/i18n.py` (new keys in one marked block; fix existing Pulp keys where the behaviour changed), `docs/PULP.md`, `docs/MANUAL_TESTING.md`, and the Pulp test files (`tests/test_pulp_*.py`). Non-Pulp tests pass unmodified, with the standing exception for assertions that pin a whole-catalogue total or list (list each such edit).

## Items

1. FX1 on screen: wherever an archetype or core is set (creation step and editor), use the result's `core_unrolled` / `core_reroll` / `previous_core` and offer the core-only re-roll through `InvestigatorService.reroll_core`; remove the view-level re-roll composed from `generation.roll_characteristic` (C1 assumption A3). The review screen shows `CreationCheck.core_problem` in plain words with the value and the 70-95 range.
2. FX2 on screen: the ruleset switch uses `switch_ruleset`; the confirmation lists exactly what will be cleared before the player confirms, and the result lists what was cleared (from the returned codes). Fix the red test by updating its expectation to the new behaviour, and say so in the report.
3. FX3 on screen: `/keeper rules` shows and sets `allow_other_ruleset`; `/campaign info` says when other rulesets are allowed; join and the Keeper's approval show `join_warnings`; the `join_ruleset_mismatch` and `rules_ruleset_mixed` refusals read clearly and say what to do next.
4. FX6: after a Keeper switches a campaign to Pulp, the rules screen shows Luck spending as on and says why; remove C2's hint that covered the old behaviour.
5. FX7: the stay-conscious result offers a button for the next round at `next_round_cost` (same confirmation and request-id pattern); the Scratch confirmation refuses at full hit points using the service's answer.
6. FX8 and FX9: the Pulp options screen holds the low-pulp hit point switch and the talents-allowed setting (0 to 4), both for drafts only and hidden or disabled on finished heroes with a one-line reason; the talents step stops passing `allowed=` and uses the hero's setting; "Roll randomly" rolls as many as the hero's setting leaves open and never rolls a talent already held (C2 assumption A9 applies the same rule to `/pulp table` random talents: it rolls the hero's allowed number when a hero is active, 2 otherwise).
7. FX10, FX4, FX5, FX11 on screen: the new warnings and refusals (`warn_psychic_many`, `warn_psychic_route`, `reconcile_first`, `below_base_arch`, `skill_not_in_ruleset`, `pulp_age_range`) are shown where they arise; check each has catalogue text in both languages that a player can act on.
8. FX15: finishing a Pulp hero as a basic sheet (no occupation) says what was not checked (archetype, talents, skill points) and how to run the full creation steps instead.
9. C2 assumption A1: add preview methods to `PulpService` that return the same plan the action would execute (cost, what it buys, the refusal if any) without changing anything, and make the confirmation text use them; delete the duplicated cost and refusal logic from `cocbot/ui/pulp_text.py`. The action still decides again on Confirm.
10. C2 assumption A3: add `PulpService.heal(...)` (first aid, medicine, natural; applies to the personal sheet outside a campaign, returns the number for the Keeper inside one; request id; pulp_events row) and make `/pulp heal` use it; no healing arithmetic stays in `apps/`.
11. C2 assumption A7: `apps/` calls no private name. Give `PulpService` a public method for "which hero acts here" and use the bot's existing public dice entry point (add a small public accessor beside the private one if none exists).
12. C2 assumption A5: read-only commands (`/pulp wound`, `/pulp talents`) used by a Keeper or non-member in a campaign channel get wording that fits a read-only command.
13. FX16: correct `docs/PULP.md` rows 1.14, 1.18, 1.20, 2.15, 2.20, add the mixing rule (FX3) and the "Luck only for your own hero" line (book p. 60), and make every status in the table match what the bot now does (auto, assist, ref, none). Replace references to `docs/audit/...` in committed files (code comments, SQL headers, tests) with `docs/PULP.md`: that folder is not part of the repository.
14. `docs/MANUAL_TESTING.md`: the Pulp section walks through one full session in order (create a Pulp hero with archetype and talents, finish, create a Pulp campaign, join, /check with a talent die, each /pulp spend, Keeper Luck recovery), with the expected result after each step.
15. Tests: each item gets a test in the Pulp Discord test files in the existing mocked-interaction style; both languages render for every new or changed string; the full Discord limits test still passes. Run all `tests/test_pulp_*.py` plus `tests/test_discord_layer.py`, `tests/test_creation_ux.py`, `tests/test_roll_discord.py`, `tests/test_keeper_discord.py`, `tests/test_m2_ux.py`, `tests/test_campaigns.py`. Not the whole suite.
## Rules for this lane

- You never commit, push or deploy. Leave your changes in the working tree. Touch only the files named for your lane.
- The build skill asks for a statement before editing. This is a synchronous run, so write that statement at the top of your report and proceed without waiting. A policy question this brief does not settle is stated as an explicit assumption in the report, never chosen silently.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If what is denied is the access itself (secrets, network, files outside your area, anything destructive or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure which: treat it as access. List every denial in your report.
- No single tool call or wait may run longer than 4 minutes 30 seconds: pass an explicit timeout of 270000 ms or less. A job that needs longer is started in the background with a log and polled in calls of 4:30 or less. Report every such job: what it was, how long it ran, and why it could not be split.
- There is no time limit on the lane as a whole. Do not check or estimate the clock to pace yourself. The work is bounded by the item list: each item is done whole or left untouched. Stop and report if an item needs a mechanism this brief does not name, if a fix needs a second condition at the same decision point, or if you are about to add a check, helper or tool nobody asked for.
- Never read, print or edit any `.env` file.
- Python: `.venv/Scripts/python -m pytest tests/<file> -q` from the repo root (Windows, Git Bash). Run your own test files and the existing test files your change touches. Do not run the whole suite; the dispatcher does.
- No rulebook text goes into the repository: names, numbers and summaries in your own words only. The repository is public.

## Report (every field; an empty field is stated as empty)

Write the full report to `docs/audit/reports/lane-int.md`. Then send main a summary of at most 40 lines: what is done, what is not, test counts, assumptions that need a decision, denials. The dispatcher reads the file for the rest.


1. Build statement: what you are building, the authored source of truth for each expected value, the population your change covers and any member it does not.
2. Baseline: `docs/audit/mechanics-baseline.md` at 28dc1fe. List the trace ids (T1..T6) you relied on. Treat its entries as claims to challenge, not facts.
3. Baseline gaps: mechanics you needed that it lacked or got wrong, traced file:line.
4. Usage evidence: none exists (the fork has never been deployed). Say if any decision of yours would have needed it.
5. Regime coverage: behaviour for `coc7e` and for `pulp`; inside a campaign and outside one.
6. Verification: each test (file::name), what it pins, where its expected value comes from, and the pytest result with counts. Then an UNCOVERED list of claims no test of yours reaches.
7. Changes: file:line for each.
8. Assumptions, denials, long-running jobs.
