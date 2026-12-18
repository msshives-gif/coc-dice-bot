# Lane Kv3: /roll hidden by a participant in a campaign's channel is refused

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head 67d7528, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.
The dispatcher runs the final suite, commits, and sends your work to independent reviewers. Before
any edit, send a short repair statement to `main` with SendMessage (what changes, where the one
decision lives, which check catches it), then carry on without waiting for an answer.

## Why

Lane Kv (commits 631f585 and 67d7528) made a campaign participant's `/check hidden:true` refused in
the campaign's channels, because the owner, who is the Keeper, decided "The keeper should always
be able to see all rolls". It left `/roll hidden:true` (the plain dice roller,
`apps/discord_bot/main.py` `roll`; nothing stored) as it was. Both reviewers pointed out a player
can still roll a d100 unseen there. The owner, asked, answered: "Refuse roll hidden".

## What to build (each item whole, or untouched and reported)

### R1. The refusal
`/roll ... hidden:true` by a participant (a player with an active investigator in this channel's
campaign: exactly the people `plan_check` in `cocbot/campaigns/checks.py` refuses) in a campaign's
channel is refused: nothing rolled, an answer shown only to the caller saying why and what to do
(rolls in this campaign's channels are open to the Keeper; roll without `hidden`, or use the
private channel with the Keeper). The refusal comes before the dice expression is read, so a bad
expression with `hidden:true` gets the refusal, as `/check` refuses before resolving anything.
Reuse lane Kv's message if its words are true for `/roll` as they stand; change it only if not.
ONE decision: "is this caller refused a hidden roll here" is answered in one place that both
`plan_check` and `/roll` use (in `cocbot/campaigns/checks.py`); not a second copy of the test.
`plan_check`'s behaviour and its tests do not change.
Unchanged: `/roll` without `hidden` for everyone; `/roll hidden:true` by a Keeper or assistant, by
a member without an active investigator in the campaign, by an outsider, outside a campaign's
channels and in a direct message.

### R2. Words and docs
- The `hidden` option's description on `/roll` is made true (at most 100 characters).
- Every sentence in `docs/CAMPAIGNS.md`, `README.md`, `docs/PULP.md`, `docs/ROLLS.md`,
  `docs/MANUAL_TESTING.md` and the catalogue (`cocbot/i18n.py`) that says `/roll hidden` works
  everywhere, or lists it among what a participant can still hide, is made true; the two-account
  manual section gets the step (the player's `/roll 1d6 hidden:True` in a campaign channel is
  refused; the Keeper's is shown only to the Keeper; the player's in a channel of no campaign is
  shown only to the player). Find them yourself and list what you changed.
- English and Chinese for any string; no rulebook wording.

## Invariants and the checks that pin them (build the checks with the code)

Expected values are written by hand from this brief, in `tests/test_lane_kv.py`.
1. The `/roll` cells of that file's table: who (every row it has, including the participant in the
   second linked channel) x stored rule x hidden (false, true): posted, shown only to the caller,
   or refused with the message; for a refusal, no dice were rolled (the dice function was not
   called) and nothing was written.
2. The refusal in English, Chinese and both; a bad expression with `hidden:true` by a participant
   gets the refusal; without `hidden` it gets the expression error as before.
3. One decision: a planted mistake in the shared function changes both `/check` and `/roll`
   (show it); `tests/test_lane_kv.py`, `tests/test_lane_tk.py`, `tests/test_lane_r.py` pass whole.
For each invariant a planted mistake in a scratch copy that makes a test fail (what, the count).
Then say plainly which claims NO test reaches (an UNCOVERED list).

## Stop and report (do not improvise past these)

- The item needs a mechanism this brief did not name (storing `/roll` results, a history line).
- Sharing the decision would change what `plan_check` does or need a second condition in it.
- You are about to add a check, helper or tool nobody asked for.

## Working rules

- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less). The full
  suite takes about 130 s:
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  from the worktree. Any job you had to run longer or in the background is listed in your report
  with why it could not be split.
- Do not check or estimate the time to pace yourself; the item list is the bound.
- The suite is at 128 s of a 150 s budget: keep new tests cheap (extend the existing table; no
  new whole-table runs).
- Python scripts go in files, not through a heredoc or standard input. Scratch copies go under
  `<scratch>/kv3-pins`.
- Do not commit. Do not edit anything outside the worktree and that scratch folder. Never name
  the git-excluded working-papers folder of the owner's clone in any repo file.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE KV3`)

1. R1, R2: done / partly / not done, with files and functions; where the one decision lives and
   who calls it; every doc sentence and string changed.
2. Design decisions you took that this brief left open, each in one line; exact strings.
3. Invariants 1-3: the test names; the planted mistakes and failing counts.
4. Existing tests changed, each with the reason; counts changed, with the arithmetic. The suite
   result: counts and seconds.
5. Upstream files touched: file, lines changed, why it could not be smaller.
6. UNCOVERED claims, every denial, every long-running job.
