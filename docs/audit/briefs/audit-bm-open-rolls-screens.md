# Review A of lane Kv: what each person sees, by running it

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py
2.7.1, SQLite, pytest running unittest-style tests). One round of work, "lane Kv", was just built by
another agent and has NOT been reviewed. The owner runs the game as Keeper and decided: "The keeper
should always be able to see all rolls". He will give each player a private Discord channel shared
with him and link it to the campaign, so the bot stops making private rolls for players in a
campaign's channels. Work ONLY in `<scratch>/rv18`:
- `src/`: a frozen copy of the code after the work (commit 631f585; not a git repository);
- `papers/lane-brief.md`: what the lane was asked to build (V1-V7, invariants 1-8);
- `papers/v8.md`: one more item given to the same builder (V8), from the review of earlier work;
- `papers/map.md`: a trace of the code BEFORE the lane, made by another agent on an older commit.
  Its entries are claims, not facts: line numbers have moved and some entries describe code since
  changed. A wrong entry is a finding;
- `papers/lane-kv.diff`: the lane's whole change against the commit before it (5afbf6a);
- `work-a/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The builder's report is deliberately not given to you. Do not read the real repository or any other
folder under <home> (running the Python interpreter named below is fine).

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first. Set PYTHONDONTWRITEBYTECODE=1 for your runs.
- Python: `<venv>/Scripts/python.exe`, with `src` (or your
  copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 130 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot or connect to Discord: drive
  commands and views the way the tests do (fake interactions; see tests/test_lane_kv.py and
  tests/helpers.py).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound.
- No rulebook text in your report.

## Severity

A BLOCKER or MAJOR is something that: lets a player with an active investigator in a campaign roll
dice or change that investigator's values in the campaign's channel with the result shown only to
the player; refuses, exposes to the table, or changes a Keeper's or assistant's own hidden roll, a
hidden roll outside a campaign, or `/roll hidden`; breaks a roll stored private before the change
(its message, Luck flow, talent, `/rolls` tag, the Keeper's history line); gives a wrong roll,
loses or duplicates a roll; makes a stored rules row unreadable; or stops play. A newly imagined
edge case that does none of those is a MINOR or a NOTE; say so plainly and do not inflate it.
What a real Discord client displays cannot be seen from here and is out of scope: say "by reading"
where you could not run something.

## Report (your final message, plain text)

Start with the line `AUDIT KV-A`. Then `VERDICT: NO BLOCKER OR MAJOR` or `VERDICT: REOPEN` with
the reason in one line; findings ranked BLOCKER / MAJOR / MINOR / NOTE, each with file:line, the
exact sequence, what you ran and what each person would see; for each numbered point of your lens,
what you ran and what came out (counts); what you did not cover; every denial. Do not propose
designs; say what is wrong.

## Your lens (fake interactions for a player, a second player, the Keeper, an assistant, a server
member with no investigator in the campaign, someone outside any campaign, a direct message; quote
text exactly as shown)

1. YOUR OWN TABLE, written by hand from `papers/lane-brief.md` BEFORE you read
   tests/test_lane_kv.py, then driven through the real commands: who (the seven above) x the
   campaign's stored rule (public; private, written into the rules row by hand since no command
   can set it now) x hidden (false, true) x action (`/check`; `/check` declaring one of the three
   Keeper-picks talents on a Hard roll; a Pulp Luck spend after a roll; `/pulp table`;
   `/pulp heal`; a talent change; `/keeper luck_recovery`; `/roll`). For each cell: public,
   shown only to the caller, or refused with which message; the `rolls.visibility` stored; whether
   a line was added to the campaign's history. Then compare your table with the one in
   tests/test_lane_kv.py cell by cell: every difference is a finding about one of the two.
2. THE REFUSAL. A participant's `/check hidden:true` in each of two channels linked to the same
   campaign: the message in English, Chinese and both; nothing rolled, nothing written (dump the
   database before and after); Luck not spent when a talent with a Luck cost was declared; the same
   through the declare autocomplete and through a Keeper-picks request's "Roll with it" (can any
   path reach a hidden roll for a participant?). A participant whose investigator is archived,
   who left the campaign, or whose campaign is archived: which rule applies and is it the right one.
3. WHO STILL HIDES. The Keeper's and an assistant's own `/check hidden:true` in their campaign's
   channel, with and without a personal investigator; a member without an active investigator; an
   outsider; outside a campaign; a direct message; `/roll hidden:true` everywhere, including by a
   participant in a campaign channel (the brief leaves `/roll` as it was: report what it does and
   whether a participant can use it to roll a skill unseen).
4. HEALING AND THE OTHER ACTIONS. `/pulp heal` by a participant in a campaign's channel is posted;
   outside a campaign it is not. Then search for yourself: every command, button and form that
   rolls dice or changes a participant's investigator in a campaign's channel and answers only the
   caller. List each with file:line and what the Keeper can and cannot see of it afterwards.
5. OLD ROWS. Make, without a command, a roll stored private for a participant in a campaign (see
   how tests/helpers.py does it, then check that helper makes the same rows the old command made:
   `papers/lane-kv.diff` shows the old code). Then: its Luck prompt and outcome, a talent applied
   to it afterwards, `/rolls` for the player and the Keeper, the Keeper's history with its talent
   detail, in English, Chinese and both. A campaign whose stored rule says private: `/keeper rules`
   with no argument, with another rule changed (is the stored value kept, and does anything now
   say private?), `/campaign info`, the Keeper panel.
6. THE KEEPER-PICKS REQUEST after the change: a participant's request, pick, roll with it, roll
   without, cancel, under a stored public and a stored private rule: the result is the public
   message every time; the request's text no longer promises anything private.
7. THE MANUAL. Follow every step of `src/docs/MANUAL_TESTING.md` that the diff changed, including
   its new two-account section from first step to last in order, through the fake-interaction
   layer; report every step where the bot does something else. Read the new private-channels
   section of `src/docs/CAMPAIGNS.md` as a Keeper who has never done it: is any step missing or
   false against the code (the link command's name and options)?
8. The whole suite on `src`: counts and seconds.
