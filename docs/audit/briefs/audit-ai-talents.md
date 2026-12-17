# Audit T: are the Pulp talents wired for play, and does the player see what is automatic and what is manual?

You are auditing a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset. Work ONLY in
this frozen copy of the code: `<scratch>/talent-audit-src` (an export of commit ea36f54; not a git repository; another
agent is editing the real repository, so do not read that). Python with the bot's dependencies:
`<repo>/.venv/Scripts/python.exe` (run it with the frozen copy as the
working directory so imports resolve there).

## What the owner asked

"Can an agent check that all the talents are really wired into the bot to work mechanically during
play, clearly showing an automatic tag during play, or if they should not be, that the talent text is
available to the player during play with a manual tag? It is possible that there will be a manual and
automatic part, which should be flagged separately."

So for every talent, part by part: either the bot applies it during play and tells the player it did
(an "automatic" indication), or the bot leaves it to the table and puts the talent's text in front of
the player at the moment it matters, marked as something to apply by hand (a "manual" indication).

## Sources

- The 40 pulp talents: `data/pulp/talents.json` (fields: key, name, table, roll, page, summary,
  bonus_die, reminder, luck_cost, effects, issues). Insane talents, if the data has them
  (`data/pulp/tables.json`, `cocbot/pulp/`): include them.
- The code that uses them: `cocbot/pulp/rules.py`, `cocbot/pulp/service.py`, `cocbot/pulp/data.py`,
  `cocbot/ui/pulp_text.py`, `apps/discord_bot/pulp_cog.py`, `apps/discord_bot/pulp_views.py`,
  `apps/discord_bot/main.py` (/check and its `talents` option), `cocbot/campaigns/checks.py`,
  `cocbot/characters/check_target.py`, `cocbot/ui/sheet_text.py`, `cocbot/occupations/service.py`.
  `docs/PULP.md` is the bot's own checklist of rules with a status per rule (auto / assist / ref /
  none) and known limits in section 7.
- The book (the authority for what each talent does): Pulp Cthulhu, text extracted from the owner's
  copy at `<book-text>` (pages
  separated by `=====PDFPAGE n=====`; printed page = n minus 1). The talent tables are on printed
  pp. 23-26; insane talents are in the Sanity chapter. Do not copy rulebook text into your report beyond
  a few words to identify a rule; cite printed pages.

## Method

1. For each talent, from the book: split its effect into parts (a bonus die on certain rolls, a Luck
   cost, a number changed, a rule waived, a once-per-session benefit, a creation-time effect, ...).
2. For each part, from the code AND by running it: drive the real commands and screens with simulated
   interactions against an in-memory or temporary database (see `tests/test_pulp_discord_play.py`,
   `tests/test_roll_discord.py`, `tests/test_pulp_actions.py` for how), give a hero the talent, do the
   thing the talent affects (`/check` with and without the `talents` option, `/pulp` commands, Luck
   spends, healing, sanity, combat helpers, the sheet, `/pulp reference`), and record exactly what the
   player is shown.
3. Classify each part:
   - AUTO-TOLD: the bot applies it and the output says so.
   - AUTO-SILENT: the bot applies it but nothing tells the player it was applied.
   - MANUAL-SHOWN: not applied; the relevant text is shown to the player at that moment and reads as
     something to do by hand.
   - MANUAL-UNMARKED: not applied; text is shown but does not say whether the bot applied it.
   - MANUAL-ELSEWHERE: not applied; the text can be found (sheet, `/pulp reference`, talents screen)
     but is not shown when the affected action happens.
   - MISSING: not applied and no text reachable in play.
   - WRONG: the bot does something the book does not say (give the difference).
   - CREATION-ONLY: the part acts at creation and has nothing to do in play (say how it was applied).
4. Note where an automatic part needs the player to opt in (for example a `talents` option on /check)
   and whether a player would know to do so.

## Report

1. One table row per talent part: talent, table and roll, book page, the part in your own words, class,
   what the player is shown (quote the bot's output briefly), file:line of the mechanism.
2. A summary count per class.
3. Findings ranked blocker / major / minor / note: every WRONG, MISSING, AUTO-SILENT, MANUAL-UNMARKED
   and MANUAL-ELSEWHERE, with steps to reproduce.
4. Whether the bot has any consistent "automatic" / "manual" marking today, quoting the strings it
   uses, and where the marking is absent or inconsistent.
5. What you did not cover, and every denial.

## Working rules

- Read-only: change no file in the frozen copy or anywhere in `<home>`. Scripts and
  databases go in your own temp directory or in memory. Do not start the bot (`run-bot.cmd`, entry
  points under `apps/`), do not connect to Discord, do not read, print or list any `.env` file.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Do
  not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
