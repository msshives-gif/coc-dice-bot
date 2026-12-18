# Review B of lane Kv: the rules, the record and the tests (independent reconstruction)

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
- `work-b/`: yours, for scripts, scratch copies and logs. Write nowhere else.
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

Start with the line `AUDIT KV-B`. Then `VERDICT: NO BLOCKER OR MAJOR` or `VERDICT: REOPEN` with
the reason in one line; findings ranked BLOCKER / MAJOR / MINOR / NOTE, each with file:line, the
exact sequence, what you ran and what each person would see; for each numbered point of your lens,
what you ran and what came out (counts); what you did not cover; every denial. Do not propose
designs; say what is wrong.

## Your lens (run your own scripts in your work folder; quote what came out)

1. RECONSTRUCT THE READERS YOURSELF from `src`, before reading `papers/map.md`: every place that
   decides whether a result is shown only to the caller (search for `ephemeral`, `private`,
   `hidden`, `visibility`, `roll_visibility`) in `cocbot/` and `apps/discord_bot/`. For each:
   what it reads, and whether a participant's action in a campaign's channel can still reach the
   caller-only branch. Then diff your list against the map's "who reads what" table and against
   the lane brief's V1: anything the lane left reading the stored rule, or any second place that
   decides the same thing differently, is a finding.
2. THE ONE DECISION. `plan_check` in `cocbot/campaigns/checks.py` refuses a participant's hidden
   roll. Show every path into a stored `/check` roll (the command, the Keeper-picks press, a
   replay of the same request id, anything in `RollService` or `RollTalentService` callable from
   a command) and that each passes through it; whether the refusal can leave a transaction open or
   anything written; whether it fires for anyone the brief says may still hide (V2), in particular
   a Keeper who is ALSO a player with an active investigator in the same campaign, and a player in
   campaign X rolling in a channel of campaign Y.
3. THE STORED FORMAT. `roll_visibility` still validates and round-trips "private" byte for byte;
   the pinned upstream strings pass; `set_rules` refuses an explicit private and accepts public;
   changing another rule on a campaign whose stored value is private: what is stored afterwards
   and is anything honoured as private anywhere; old `rolls` rows re-reading their own rules
   snapshot (map fact 4) with private stored.
4. V8 (`papers/v8.md`). In `cocbot/pulp/roll_talents.py`: after either commit, can anything that
   leaves `check` or the apply path still be a `CharacterError` (which callers read as "refused,
   nothing written")? Enumerate every statement after each commit. Then every caller: what does
   each do with the new exception (the Keeper-picks view must close the request and point to
   `/rolls`; an ordinary `/check`; the after-roll talent button)? Is any caller's handling now
   wrong or unreached? Plant a `NotFound` at the read after the commit and report what each
   caller shows and stores.
5. THE TESTS. tests/test_lane_kv.py: is any expected value taken from the code under test; does
   the table really drive the commands; are the old-row helpers in tests/helpers.py faithful to
   what the old command stored (compare with the removed code in the diff)? tests/test_lane_tk.py:
   the builder lowered hand-written census counts (awaits, matrix cells, failure cases, fault
   cases, strings). For each lowered count, derive the new number yourself from the code and say
   whether it is right and whether any coverage of a still-existing path was dropped with it.
   Every other changed test in the diff: does the new assertion still pin something, or was a
   failing test made to pass by weakening it? Plant ten mistakes of your own in the lane's code
   and report which survive the suite.
6. STRINGS. Every catalogue key the diff added, changed or removed in `cocbot/i18n.py`: used,
   present in English and Chinese, placeholders equal, within Discord's limits (an option
   description is at most 100 characters); no removed key still referenced anywhere; no remaining
   string that promises a private result to a participant in a campaign.
7. UPSTREAM FILES. The fork keeps changes to upstream's files small. For each upstream file in the
   diff (`cocbot/campaigns/*.py`, `apps/discord_bot/main.py`, `campaign_cog.py`,
   `cocbot/ui/keeper_text.py`): could the change be smaller without losing the behaviour?
8. DOCS AGAINST CODE. `src/docs/PULP.md` (Table outcomes, Talents in play, section 7),
   `src/docs/CAMPAIGNS.md`, `src/docs/ROLLS.md`, `src/README.md`, and `src/docs/ROADMAP.md`: any
   statement about private or hidden rolls the code contradicts.
9. tests/test_lane_r.py whole, and the whole suite on `src`: counts and seconds.
