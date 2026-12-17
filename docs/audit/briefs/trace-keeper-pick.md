# Trace: mechanics baseline for "the Keeper picks a talent's effect before the roll". Read-only.

You are tracing, not designing and not reviewing. Produce a map of how the existing code works so a
builder can be briefed against facts. Work ONLY in the frozen copy `<scratch>/tk-src` (export of commit
e2236ea of a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset; Python 3.12,
discord.py, SQLite; not a git repository). Do not read the real repository or any other folder
under <home>

## What will be built on this map (context only; do not design it)

Three Pulp talents (Scary, Shadow, Handy) give "one level easier OR a bonus die, as the Keeper
decides" and cost no Luck. Today the player may name either effect before the roll with
`/check ... declare:`, or press one fixed button on the roll message afterwards. The owner decided:
- the button after the roll goes away for these three;
- in a campaign's channel the flow becomes: the player names the talent in `declare:` -> the bot
  posts a request -> a Keeper or assistant of that campaign presses the effect -> the player presses
  "roll with it", "roll without the talent" or "cancel" -> the roll happens;
- a campaign rule (in `/keeper rules`) can hand the pick to the players instead (the player names
  the effect in `declare:`, as today); outside a campaign the player always names it.

## What to trace, each as numbered entries with file:line

A. `/check` from the command to the posted result: the command and every option (order, types,
   autocomplete functions and what each lists, especially `declare`), how the target skill,
   difficulty, bonus/penalty dice and the campaign are resolved, where the dice are rolled, where
   the roll row and any talent row are written (tables, columns, the request id / idempotency
   pattern), what is posted and by which response method (first response, followup, public or
   ephemeral), and what happens in each roll-visibility mode of a campaign (who sees what, where
   the Keeper's copy goes). Also any other command that makes a skill roll with the same machinery.
B. The talent parts data: where the parts of Scary, Shadow and Handy are defined (file, the exact
   keys and values: `on`, `apply`, `declare`, `how`, `label`, mode), how a "Keeper's choice" part
   differs in data from a part with one effect, and every other part in the data with the same
   shape (list them all with talent names).
C. Declaring: `RollTalentService.check` (or whatever `/check` calls) from the `declare` value to the
   applied effect: how the value is parsed (talent, part, effect), every refusal and its message
   code, how the effect changes the roll (difficulty level or dice), what is recorded, how the
   result message and the Keeper's history line show it.
D. After the roll: how the roll message's buttons are built (`after_roll_choices` and the view
   class), which parts get a button, how the fixed effect of a Keeper's-choice part is chosen, what
   pressing does (the new linked roll row, `replaces_roll_id`), who may press, timeouts, and every
   test that pins the button for these three talents (file, test name, what it asserts).
E. Views that wait for a second person or a later click: any existing view where one user starts
   something and another user (Keeper, assistant) must press (join requests, Keeper panel, luck or
   prompt views), with how the presser's role is checked, how the message is edited afterwards,
   the view timeout and what happens on timeout, and what survives a bot restart (persistent views:
   are any registered with `add_view` / custom ids?). The base view classes (`OwnedView` and
   others) and what they refuse.
F. Roles: how "a Keeper or assistant of this channel's campaign" is established from an interaction
   (service functions, the checks, messages for a refusal), and how a channel's campaign is found.
G. Campaign rules: how the newest rule (`skill_cap`) was added end to end, as the pattern a new rule
   must follow: dataclass field and default, validation, `to_json` and the pinned upstream string,
   the `/keeper rules` option (position, choices), the rules summary texts, and every test that
   had to change (names). Which readers see rules for a roll (the roll's own snapshot of the rules).
H. Conventions: strings (`cocbot/i18n.py` blocks, the catalogue scans and limits tests), the tests
   that hold authored lists a new view, button, modal or writer must join (`tests/test_lane_r.py`
   and any list in the talent tests), docs that tests read (`docs/PULP.md` "Talents in play" table:
   which test compares it and how), and `docs/MANUAL_TESTING.md` sections about talents.

## Format (binding)

- Numbered entries per section (A1, A2, ...), each ending with a status: `[v file:line]` when you
  read the code there, or `[c]` when it is inferred and needs verifying.
- A who-reads-what table for: the `declare` value, a part's `apply` data, the roll's rules snapshot,
  the Keeper/assistant role.
- A final UNKNOWNS section listing what you did not trace.
- No narrative, no design ideas, no recommendations, no rulebook text (names, numbers and your own
  words only).

## Delivery

Your FINAL MESSAGE is the baseline itself, complete, starting with the line
`MECHANICS BASELINE TK (frozen export of e2236ea)`. Do not write it to a file. After the UNKNOWNS
section add: the five facts a builder is most likely to get wrong, and every denial.

## Working rules

- Read-only: change nothing. Do not start the bot, do not connect to Discord, do not read, print or
  list any `.env` file.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less). You
  should not need to run tests; if you run any, run single files with
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider <file>`
  from the frozen copy, with PYTHONDONTWRITEBYTECODE=1.
- Do not check or estimate the time to pace yourself. The scope above is the bound: each section
  traced whole, or listed under UNKNOWNS with the reason.
