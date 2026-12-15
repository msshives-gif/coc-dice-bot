# Lane C1: creating and showing a Pulp hero in Discord

Repository: `<repo>` (a Discord dice bot for Call of Cthulhu 7e; Python, discord.py 2.x). Read `docs/PULP.md` (the rules checklist with book pages), `docs/audit/plan.md`, `docs/audit/mechanics-baseline.md`, and the finished lane reports in `docs/audit/reports/`: they list the service functions you call (`cocbot/pulp/service.py`, `cocbot/pulp/rules.py`, `cocbot/pulp/data.py`, and the changed signatures in `cocbot/characters/service.py`, `cocbot/occupations/`, `cocbot/campaigns/`). Read the functions themselves before using them; the reports are claims.

Your job: the creation flow and the sheet for Pulp heroes.

## Files you own

`apps/discord_bot/views.py`, `apps/discord_bot/creation_views.py`, `apps/discord_bot/characters_cog.py`, `apps/discord_bot/pulp_creation_views.py` (new), `cocbot/ui/sheet_text.py`, `cocbot/ui/sheet_embed.py`, `cocbot/ui/creation_text.py`, `cocbot/ui/skill_picker.py`, `cocbot/i18n.py` (new keys only; another builder is appending keys to the same file at the same time, so add yours in one clearly marked block and re-read before each edit), and new tests `tests/test_pulp_discord_creation.py`. Lane C2 owns `apps/discord_bot/main.py`, `roll_views.py`, `campaign_cog.py`, `keeper_views.py`, `pulp_cog.py` and `cocbot/ui/roll_text.py`.

## Items

1. `/character create` gains an optional `ruleset` choice (Pulp Cthulhu, Call of Cthulhu 7e); omitted, it uses `default_ruleset()`. The created message says which rules the investigator uses. A draft's ruleset can be switched from the editor (service `set_ruleset`), with a confirmation that says what changes (hit points, Luck formula, archetype and talents).

2. Editor for a Pulp hero: buttons for Archetype, Talents and (inside a small "Pulp options" screen) the low-pulp hit point switch (docs/PULP.md 1.19). Standard 7e investigators see the editor exactly as today.
   - Archetype: a select of the 22, each option showing its core characteristic choice; picking one shows its skills, talent rule, suggested occupations and any special note, and asks for the core characteristic when there are two.
   - Roll characteristics: uses the Pulp dice and the core characteristic (1.3, 1.5). With no archetype yet, it explains that the archetype decides which characteristic gets the better roll and offers to choose one first or roll anyway. The characteristic entry forms show the Pulp formulas, and a hint gives the quick-fire array (1.18).
   - Talents: four selects, one per table (ten options each, with the own-words summary as the description), showing how many are chosen out of how many allowed, the archetype's required and recommended talents, and a "Roll randomly" button (1.8). Problems the service reports are shown, not hidden.

3. Creation steps (`/character creation`): for a Pulp hero the flow gains archetype, talents and the archetype-points step, in the book's order (1.1), resumable like the existing steps. The occupation search passes the hero's ruleset so Pulp occupations come first. The allocation screens show three budgets for a Pulp hero (occupation, archetype, personal interest) with remaining points for each, and the archetype screen only offers the archetype's skills. The review lists every blocking problem and warning the service returns, including missing archetype, talent count, and points on a psychic skill or Lore without its talent (1.17).

4. Sheet: a Pulp hero's sheet shows "Pulp hero", the archetype and core characteristic, hit points with the rule in use (double, or low-pulp), talents with their one-line summaries (insane talents marked), and Luck. Check the 2000-character and embed-field limits with a hero holding four talents and many skills.

5. `/character skill` and the skill pickers offer the Pulp-only skills only to Pulp heroes.

6. Tests in the style of `tests/test_discord_layer.py` and `tests/test_creation_ux.py` (mocked interactions): a full Pulp creation from create to finished sheet through the views; each new screen's limits; ownership checks on every new view and modal; a standard 7e creation still shows none of the Pulp controls; both languages render for every new string.


The Discord layer here is presentation only: no rule is decided in `apps/`. If a rule or a number is missing from the services, stop and report it instead of computing it in a view. Follow the existing patterns exactly: `OwnedView`/`OwnedModal` ownership checks, `reply_error`, ephemeral panels, the `Msg` catalogue in `cocbot/i18n.py` for every user-facing string with English and Chinese (read how the catalogue and `tests/test_m2_ux.py` treat the two languages and follow that rule), Discord limits (25 options per select, 5 rows per view, 5 inputs per modal, 100-character option descriptions, 2000-character messages). Existing behaviour for standard 7e investigators must not change: existing tests pass unmodified. If one would have to change, stop and report it. One exception: an existing assertion that pins a whole-catalogue total or list (number of skills, occupations, migrations, commands) may be updated when your lane legitimately extends that catalogue; change only the number or list and list each such edit in your report with file:line, before and after.

Players are not rules experts. Every screen says what to do next in plain words, names the book's term the first time with a short gloss, and shows numbers with their arithmetic (for example "Luck 55 - 20 = 35; HP 9 + 4 = 13").
7. Carried over from lane B1's report: the characteristic entry labels at `apps/discord_bot/views.py:199` read `ROLL_FORMULAS` (the 7e dice); use `generation.formulas(inv.ruleset, inv.core_characteristic)` so a Pulp hero sees the Pulp dice.

8. Carried over from lane B2's report (`docs/audit/reports/lane-b2.md`, findings F3 and F4): choosing the archetype after rolling characteristics does not re-roll the core characteristic, so the flow puts the archetype first and, when an archetype or core is chosen on a hero whose characteristics are already filled, says so and offers to re-roll just the core characteristic. Every catalogue call in `apps/` (occupation search, autocomplete, find) passes the hero's ruleset, otherwise a Pulp hero sees no Pulp occupations.
9. Keep your own context small: grep for what you need in `creation_views.py` (62 KB) and `views.py` before reading whole files, and put new screens in `pulp_creation_views.py` rather than growing the existing files.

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

Write the full report to `docs/audit/reports/lane-c1-creation-ui.md`. Then send main a summary of at most 40 lines: what is done, what is not, test counts, assumptions that need a decision, denials. The dispatcher reads the file for the rest.


1. Build statement: what you are building, the authored source of truth for each expected value, the population your change covers and any member it does not.
2. Baseline: `docs/audit/mechanics-baseline.md` at 28dc1fe. List the trace ids (T1..T6) you relied on. Treat its entries as claims to challenge, not facts.
3. Baseline gaps: mechanics you needed that it lacked or got wrong, traced file:line.
4. Usage evidence: none exists (the fork has never been deployed). Say if any decision of yours would have needed it.
5. Regime coverage: behaviour for `coc7e` and for `pulp`; inside a campaign and outside one.
6. Verification: each test (file::name), what it pins, where its expected value comes from, and the pytest result with counts. Then an UNCOVERED list of claims no test of yours reaches.
7. Changes: file:line for each.
8. Assumptions, denials, long-running jobs.
