# Review B of lane Tk: what the player and the Keeper see (two people, through the screens)

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py,
SQLite, pytest running unittest-style tests). One round of work, "lane Tk", was just built by
another agent and has NOT been reviewed. Work ONLY in `<scratch>/rv13`:
- `src/`: a frozen copy of the code after the work (commit 5c21b9b; not a git repository);
- `papers/lane-tk.diff`: the change against the commit before it (e2236ea), 16 files;
- `papers/lane-brief.md`: the brief the builder was given (items K1-K6, invariants 1-11). It names
  a "map" file: you do not have it and do not need it;
- `work-b/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The builder's report is deliberately not given to you. Do not read the real repository or any other
folder under <home> (running the Python interpreter named below is fine).

What the work is meant to do, in short: three Pulp talents (Scary, Shadow, Handy) give one of two
effects "as the Keeper decides". They no longer get a button after the roll. In a campaign's
channel a participant names the talent in `/check ... declare:` and the bot posts a public request;
a Keeper or assistant presses the effect; the roller then rolls with it, rolls without the talent,
or cancels; nothing is written before the roll. A campaign rule (`talent_pick`: keeper by default,
or player) can hand the pick to players. Outside a campaign, under the player rule, or on the
roller's own hidden roll, the player names the effect. Where only one effect is possible, nobody is
asked. Talent parts with ONE effect, and parts paid with Luck, must behave exactly as before.

The builder stated that NO test reaches these; treat them as priority targets:
- a `/check` in a direct message (no server channel);
- the autocomplete's reading of the other options when Discord passes a raw value and not a choice
  object;
- a skill whose label is a named specialization shown in the request text in bilingual mode;
- "Roll without the talent" pressed twice (it has no request id to replay; only an in-memory flag);
- what a real Discord client does (cannot be covered here; say what the code assumes).

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first. Set PYTHONDONTWRITEBYTECODE=1 for your runs.
- Python: `<venv>/Scripts/python.exe`, with `src` (or your
  copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 100 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot (apps/discord_bot/main.py as a
  program) or connect to Discord: drive commands and views the way the tests do (fake
  interactions; see tests/test_lane_tk.py and tests/test_pulp_roll_talents.py for the pattern).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound: each item
  examined whole, or listed as not covered with the reason.
- No rulebook text in your report.

## Report (your final message, plain text)

Start with the line `AUDIT TK-B`. Then: a one-line verdict; findings ranked
BLOCKER / MAJOR / MINOR / NOTE, each with file:line, the exact sequence that shows it, what you ran
and what came out, and what the player or Keeper would see ("by reading" where you could not run
it); then what you ran overall, what you did not cover, and every denial. Rank honestly: a BLOCKER
or MAJOR is something that gives a wrong roll, loses or duplicates a roll, lets the wrong person
act, shows a hidden result to the table, or stops play. Do not propose designs; say what is wrong.

## Your lens

Drive the Discord layer the way the tests do (fake interactions for different users: a player, a
second player, the Keeper, an assistant, a Keeper of another campaign) and read what each person
would see. Quote text exactly as shown.
1. THE WHOLE FLOW, for each of Scary (Intimidate), Shadow (Stealth) and Handy (a repair skill), on
   a Hard roll in a campaign channel: the autocomplete entries for `declare:`; the request
   message; the Keeper presses one effect, then the other (changing the pick); the roller rolls
   with it. Then again with "Roll without the talent", and with "Cancel". Read every message and
   every button label at every stage: is it clear who must do what next, which talent, which
   skill, which difficulty, which effect was picked and by whom?
2. THE WRONG PERSON. At each stage each button is pressed by: another player, the roller (for the
   Keeper's buttons), the Keeper (for the roller's buttons), a Keeper of another campaign, someone
   with no role. What each sees; that the message and the database are unchanged.
3. WHERE NOBODY IS ASKED. A Regular roll; a roll at the dice maximum; the player rule; outside a
   campaign; a direct message; the roller's own `hidden:true`; a Keeper rolling in their own
   channel. What the player types, what the autocomplete offered, what happens, and whether a
   player who typed only the talent's name is told clearly what to type when they must name the
   effect.
4. A PRIVATE CAMPAIGN (the campaign's rule makes rolls private): the request is public; after the
   roll, what the table sees and what only the roller sees; that the dice and the result never
   appear in the public message; the Keeper's history line.
5. AFTER THE ROLL. The result message of a roll made through a request: its buttons (Luck, other
   talents' parts) work as on any roll; the three talents show no button anywhere; a held but
   undeclared Scary on an Intimidate roll shows a line telling the player what to do next time.
6. THINGS GOING WRONG. Pressing after the roll was made or cancelled; pressing "Roll with it" when
   the talent was taken away meanwhile; two requests open at once; a request left open while the
   same player makes an ordinary `/check`. What is shown, and whether anyone is stuck.
7. LIMITS AND LANGUAGES. Every new message and view within Discord's limits (button labels,
   message length, five rows) in English, Chinese and both; English has no Chinese; in bilingual
   mode no line carries the same language twice; a named specialization as the skill.
8. `/keeper rules talent_pick:` and the rules summary in `/keeper rules` and `/campaign info`.
9. THE DOCS AND THE MANUAL. `src/docs/PULP.md` (the reading of the three talents, the "Talents in
   play" table rows, section 7), `src/docs/CAMPAIGNS.md`, and in `src/docs/MANUAL_TESTING.md` the
   talent sections including the new two-account section: follow each step through the
   fake-interaction layer and report where the bot does something other than the step states.
10. The whole suite on `src`: counts.
