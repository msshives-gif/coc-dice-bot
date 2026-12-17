# Review B of lane Ha: what the player and the Keeper see (journeys through the screens)

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py,
SQLite, pytest running unittest-style tests). One round of work, "lane Ha", was just built by
another agent and has NOT been reviewed. Work ONLY in:
- `<scratch>/rv10-src`: a frozen copy of the code after the work (commit 0113735; not a git repository);
- `<scratch>/rv10-papers/lane-ha.diff`: the change against the commit before it (a44feb6);
- `<scratch>/rv10-papers/lane-brief.md`: the brief the builder was given (the requirements; its
  sections H1-H8 and invariants 1-10). The brief names a "map" file: you do not have it and do not
  need it.
Do not read the real repository or any other folder under <home>

What the work is meant to do, in short: `/character create` takes a campaign choice (with "No
campaign"); the draft is stored as made for that campaign and follows its rules live; a new campaign
rule caps starting skill values (on at 80 by default, 0 = off) for skills that have points, with
Credit Rating and a skill with no points exempt, lowering always accepted, Review blocking Finish;
for Pulp the number of talents comes from the campaign; joining a campaign only notes skills over
its cap. With no campaign everything must behave exactly as before.

The builder's own report is deliberately not given to you. The builder did state that NO test
reaches these claims; treat them as priority targets:
- the lowering exception in `allocation_error` (said to be reachable only through reconcile);
- the join note on the approve path (only a direct join is tested);
- `/pulp table random_talents` using the campaign's talent number;
- the talent number written at Finish on the path with an occupation;
- the ruleset-mismatch warning kept in the notes at Finish;
- the "unlisted" line on the Campaign screen; autocomplete past 24 campaigns;
- a real ON DELETE SET NULL (the test simulates a gone campaign);
- the Campaign button on the Pulp options panel for a finished hero.

## Rules

- Read-only: change nothing in rv10-src. Write your own scripts and scratch copies only under
  `<scratch>/audit-ha-b` (create it), if your sandbox allows; otherwise reason from reading and say
  so.
- Run Python with `<venv>/Scripts/python.exe` and the frozen
  copy as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 90 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot (apps/discord_bot/main.py) or
  connect to Discord: drive screens the way the tests do (fake interactions).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (pass a timeout of 270000 ms or less);
  anything longer runs in the background with a log, polled, and is reported.
- Do not check or estimate the time to pace yourself. The scope below is the bound: each item
  examined whole, or listed as not covered with the reason.
- No rulebook text in your report.

## Report (your final message, plain text)

Start with the line `AUDIT HA-B`. Then: a one-line verdict; findings ranked
BLOCKER / MAJOR / MINOR / NOTE, each with file:line, the exact sequence that shows it, what you ran
and what came out, and what the player or Keeper would see; then what you ran overall, what you did
not cover, and every denial. A finding you could not reproduce by running something is labelled
"by reading". Do not propose designs; say what is wrong.

## Your lens

Drive the Discord layer the way the tests do (fake interactions calling the commands' callbacks and
the views' components) and read what a person would see. Report text exactly as shown.
1. CREATE. `/character create` in: a server with no campaign; one campaign; two campaigns with and
   without the option; in a campaign's own channel; in a direct message; with "No campaign"; with a
   campaign id typed by hand that the player may not choose; with a ruleset option the campaign does
   not accept; for a Keeper of the campaign. For each: is a form opened, what does the message after
   creation say, which ruleset and campaign does the draft have, and does the autocomplete list
   match. A player with no campaigns must see exactly what they saw before.
2. A WHOLE DRAFT, TWICE (7e, then Pulp), made for a campaign with cap 80: every step's header line;
   the help text on the points forms; try to put a skill at 81 through each form and each command
   that spends points, and read the refusal; reach Review with a skill over the cap (lower the cap
   as Keeper mid-draft) and read Review; spend down and Finish. Is every message clear about which
   skill, which value, which cap, which campaign, and what to do? Any message that names an
   internal key (with "__") or is in the wrong language is a finding.
3. THE CAMPAIGN SCREEN. Open it from the sheet editor and from the Pulp options panel; change the
   campaign; choose "No campaign"; choose a campaign of the other ruleset; go Back from each origin;
   with 30 campaigns; for a finished hero; with the screen left open while the draft changes in
   another panel (the bot answers out-of-date screens with one standard message and a redraw: check
   the new screen does that, saves nothing, and that the redrawn screen works).
4. PULP TALENTS. A campaign with 3 talents and one with 0: the options panel, the Talents step,
   Review, Finish, then join that campaign and read what the Keeper is told. Lower the campaign's
   number after the player chose three.
5. THE KEEPER. `/keeper rules` showing and setting the cap (80, 0, 29, 201); the rules summary in
   `/campaign info` and the roster footer for both rulesets; a finished hero with a skill over the
   cap joining directly, by request and approve, and by invite: what each side sees, and what the
   campaign history shows.
6. THE SHEET. "Made for" on a draft and on a finished hero, in the campaign's channel, in another
   channel, in a direct message, after the campaign is archived or deleted.
7. LIMITS AND LANGUAGES. Every new or changed screen within Discord's limits (5 rows, 25 options,
   label and embed lengths) in English, Chinese and both; English screens contain no Chinese.
8. THE DOCS. `docs/PULP.md` (the new section and section 7), `docs/CAMPAIGNS.md` and the new part
   of `docs/MANUAL_TESTING.md`: follow each manual step through the fake-interaction layer and say
   where the bot does something other than what the doc says.
