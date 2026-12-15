# Lane C2: Pulp at the table in Discord

Repository: `<repo>` (a Discord dice bot for Call of Cthulhu 7e; Python, discord.py 2.x). Read `docs/PULP.md` (the rules checklist with book pages), `docs/audit/plan.md`, `docs/audit/mechanics-baseline.md`, and the finished lane reports in `docs/audit/reports/`: they list the service functions you call (`cocbot/pulp/service.py`, `cocbot/pulp/rules.py`, `cocbot/pulp/data.py`, and the changed signatures in `cocbot/characters/service.py`, `cocbot/occupations/`, `cocbot/campaigns/`). Read the functions themselves before using them; the reports are claims.

Your job: rolling and table actions for Pulp heroes, and the Keeper's Pulp settings.

## Files you own

`apps/discord_bot/main.py`, `apps/discord_bot/roll_views.py`, `apps/discord_bot/campaign_cog.py`, `apps/discord_bot/keeper_views.py`, `apps/discord_bot/pulp_cog.py` (new), `apps/discord_bot/pulp_views.py` (new), `cocbot/ui/roll_text.py`, `cocbot/ui/pulp_text.py` (new, Discord-free text builders), `cocbot/ui/keeper_text.py`, `cocbot/i18n.py` (new keys only; another builder is appending keys to the same file at the same time, so add yours in one clearly marked block and re-read before each edit), `docs/MANUAL_TESTING.md` (a new Pulp section), and new tests `tests/test_pulp_discord_play.py`. Lane C1 owns `views.py`, `creation_views.py`, `characters_cog.py` and the sheet and creation text modules.

## Items

1. `/check` for a hero with talents (docs/PULP.md talents, 1.8): the service's `check_modifiers` decides. An unconditional talent bonus die is added to the roll automatically and the result says so by name ("Keen Vision: +1 bonus die"); reminder talents for that subject are listed under the result with their summaries. A new optional `talents` argument (default on) lets a player roll without them. The stored roll records the dice actually rolled, as today.

2. Luck on a roll under Pulp (2.1, 2.7, 2.8, 2.10, 2.20): the existing Spend Luck flow, with the Pulp wording: when the roll's rule profile is Pulp the confirmation says that spending Luck forfeits the experience check for this roll, and `/rolls roll:N` shows the check as not earned after a spend. A per-roll cap shows in the prompt. Nothing changes for standard 7e rolls.

3. A `/pulp` command group (new cog), each command acting on the caller's active hero in this channel's context, ephemeral unless stated:
   - `/pulp scratch` (2.2), `/pulp cheat_death` (2.3), `/pulp shrug_fumble` (2.4), `/pulp sanity loss:<n> resilient:<n>` (2.5), `/pulp conscious round:<n>` (2.6), `/pulp talent_luck talent:<autocomplete of the hero's Luck-costing talents>`. Each shows a confirmation first with the full arithmetic and what it buys, then posts the outcome publicly in the channel (these are table events), using the interaction id as the service `request_id`. `cheat_death` spells out that it spends every Luck point.
   - `/pulp recover` (2.9): outside a campaign, rolls Luck recovery for the caller's hero and shows the d100, the comparison and the dice. In a campaign channel it explains that the Keeper runs recovery for the table.
   - `/pulp wound damage:<n>` (2.16): read-only; says what that damage means for this hero (dead, dying, unconscious, CON roll to stay conscious, or just hurt) and reminds that the Keeper applies hit point changes in a campaign.
   - `/pulp heal kind:<first aid | medicine | natural>` with the options the service takes (2.15): rolls and shows the hit points regained; applies it to the personal sheet outside a campaign, and in a campaign shows the number for the Keeper to apply.
   - `/pulp table table:<bout of madness (real time) | bout of madness (summary) | insane talent | failed casting | random talents>` (3.1-3.3, 4.3, 1.8): rolls and shows the entry in our own-words summary, public.
   - `/pulp talents`: lists the hero's talents; `/pulp talent_add talent:<autocomplete> kind:<pulp | insane>` and `/pulp talent_remove` for awards and insane talents after creation (2.19, 3.3).
   - `/pulp reference topic:<...>`: short own-words reminders of the items docs/PULP.md marks "ref" (Luck spends and limits, healing, dying, combat tweaks, psychic skill costs, casting, dual wielding, mooks, cash and assets). Text lives in `cocbot/ui/pulp_text.py`; no rulebook sentences.
   Commands that need the Pulp ruleset say so plainly when the hero or campaign is standard 7e.

4. Keeper: `/keeper rules` shows and sets the new rule profile fields (ruleset, Luck cap, talents allowed, Avoiding Certain Death, Sanity halving, fumble cost) with choices, primary Keeper only as today; `/campaign info` names the ruleset. `/keeper luck_recovery` runs recovery for every active participant and posts one table of results. The Keeper Console's investigator detail shows a Pulp hero's archetype and talents.

5. Register the new cog in `setup_hook`. Check the total number of top-level commands and the size of every command's options against Discord's limits (25 options per command, 25 choices per option).

6. Tests in the style of `tests/test_roll_discord.py` and `tests/test_keeper_discord.py` (mocked interactions): each command's happy path with fed dice and the book's worked examples from `docs/audit/plan.md`; confirmation then replay of the same interaction id changes nothing twice; a standard 7e hero is refused politely; campaign rule switches off each optional spend; a player cannot run campaign recovery; both languages render for every new string.


The Discord layer here is presentation only: no rule is decided in `apps/`. If a rule or a number is missing from the services, stop and report it instead of computing it in a view. Follow the existing patterns exactly: `OwnedView`/`OwnedModal` ownership checks, `reply_error`, ephemeral panels, the `Msg` catalogue in `cocbot/i18n.py` for every user-facing string with English and Chinese (read how the catalogue and `tests/test_m2_ux.py` treat the two languages and follow that rule), Discord limits (25 options per select, 5 rows per view, 5 inputs per modal, 100-character option descriptions, 2000-character messages). Existing behaviour for standard 7e investigators must not change: existing tests pass unmodified. If one would have to change, stop and report it. One exception: an existing assertion that pins a whole-catalogue total or list (number of skills, occupations, migrations, commands) may be updated when your lane legitimately extends that catalogue; change only the number or list and list each such edit in your report with file:line, before and after.

Players are not rules experts. Every screen says what to do next in plain words, names the book's term the first time with a short gloss, and shows numbers with their arithmetic (for example "Luck 55 - 20 = 35; HP 9 + 4 = 13").
7. Carried over from lane B1's report: the improvement wording in `cocbot/ui/roll_text.py` (near line 90, "required level was reached with Luck") is wrong for a Pulp roll whose natural success Luck only upgraded; under Pulp the reason is simply that Luck was spent on the roll (docs/PULP.md 2.8). Also: an unknown value in `COC_DEFAULT_RULESET` makes `default_ruleset()` raise; at start-up (`main.py`) check it once and exit with a plain message naming the two valid values.

8. Keep your own context small: grep before reading whole files, and put new code in `pulp_cog.py`, `pulp_views.py` and `cocbot/ui/pulp_text.py` rather than growing the existing files.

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

Write the full report to `docs/audit/reports/lane-c2-play-ui.md`. Then send main a summary of at most 40 lines: what is done, what is not, test counts, assumptions that need a decision, denials. The dispatcher reads the file for the rest.


1. Build statement: what you are building, the authored source of truth for each expected value, the population your change covers and any member it does not.
2. Baseline: `docs/audit/mechanics-baseline.md` at 28dc1fe. List the trace ids (T1..T6) you relied on. Treat its entries as claims to challenge, not facts.
3. Baseline gaps: mechanics you needed that it lacked or got wrong, traced file:line.
4. Usage evidence: none exists (the fork has never been deployed). Say if any decision of yours would have needed it.
5. Regime coverage: behaviour for `coc7e` and for `pulp`; inside a campaign and outside one.
6. Verification: each test (file::name), what it pins, where its expected value comes from, and the pytest result with counts. Then an UNCOVERED list of claims no test of yours reaches.
7. Changes: file:line for each.
8. Assumptions, denials, long-running jobs.
