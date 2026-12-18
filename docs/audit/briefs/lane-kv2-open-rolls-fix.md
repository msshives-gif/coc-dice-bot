# Lane Kv2: fix round after the first reviews of lane Kv

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head a95cab0, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.
The dispatcher runs the final suite, commits, and sends your work to independent reviewers. Before
any edit, send a short repair statement to `main` with SendMessage (for each item: the class of
defect, where it is repaired, which check catches it), then carry on without waiting for an answer.

## What happened

Lane Kv (commit 631f585: a campaign participant can no longer hide a `/check` in the campaign's
channels; the campaign's private-rolls rule is retired; `/pulp heal` is posted for participants;
and item V8: nothing leaving `RollTalentService.check` or `apply` after its commit is a
`CharacterError`) was reviewed by two independent reviewers. Read both reports whole (read-only;
never commit them or name their folder in any repo file: a test forbids it):
- `docs/audit/reports/audit-bm-open-rolls-screens.md` (review A)
- `docs/audit/reports/audit-bn2-gpt.md` (review B)
The lane's brief is `briefs/lane-kv-open-rolls.md` in the same folder. Since then one unrelated commit landed
(a95cab0: `/character create` and a campaign's ruleset); do not touch its code.

NOT yours (the owner is deciding; do not change them): a participant's private edits of their
sheet (`/character skill`, the sheet editor: review A's M0, review B's MAJOR 1), and `/roll
hidden:true` by a participant (review A's note 5). Leave both exactly as they are.

## The items (each whole, or untouched and reported)

### Z1. After the commit, nothing reads as a refusal (review B, MAJOR 2)
V8 named one class of exception (`CharacterError`); the reviewer showed a second (`CheckTargetError`,
which callers also read as "refused, nothing written") doing the same damage. This is the second
finding at one decision point, so the repair is the class, not a second name: in
`cocbot/pulp/roll_talents.py` `_after_commit`, EVERY `Exception` raised by the read after a commit
leaves as `RollStored` (the original as its cause). No list of classes; cancellation
(`BaseException` that is not an `Exception`) passes through as it is. Verify that `RollStored`
itself is caught by no handler that treats it as a refusal, in any caller.
Pins, in the fault census of `tests/test_lane_tk.py`: after the commit, for both roll buttons, each
of `CheckTargetError`, a `CharacterError` subclass (kept), `sqlite3.OperationalError` and a plain
`RuntimeError`: one roll, the request closed and finished, the roller told the `/rolls` warning,
every later press refused as closed. Keep the two before-the-commit controls. Census counts are
changed by hand with the arithmetic in a comment.

### Z2. The other two callers answer a stored roll (review B, MINOR 1)
An ordinary `/check` (`apps/discord_bot/main.py`) and the after-roll talent button
(`apps/discord_bot/roll_views.py` `_apply`) let `RollStored` escape with no answer. Each answers
the caller, privately, that the roll was made and stored and to look at `/rolls` (reuse the
Keeper-picks warning's string if its words fit both; otherwise one new string, English and
Chinese). Nothing else about either caller changes; the after-roll button's message is left as it
is (the replacement is stored and `/rolls` shows it). Pins: one test per caller with the failure
planted at the read after the commit: the answer, shown only to the caller, in English, Chinese
and both; the rows stored (one roll; for the button, the replacement and its talent row).

### Z3. Three planted mistakes that survived the suite (review B, MINOR 2)
Add to `tests/test_lane_kv.py`, expected values written by hand:
- `/pulp heal` by a participant in a campaign's channel is posted for EVERY kind and option the
  command takes (the reviewer made one kind caller-only and nothing failed); outside a campaign
  each stays caller-only.
- Changing another rule on a campaign whose stored rule says private keeps "private" in the new
  rules row, byte for byte in that field, and everything still reads as public.
- The `hidden` option's description on `/check`: its exact text, written in the test, which must
  say a campaign's players cannot use it in the campaign's channels.
Also from review A's lens 1: a cell for the Luck button on a `/check` by a participant (prompt
shown only to the player, updated result on the public message) under a stored public and a
stored private rule; and the participant cells run once more in a second channel linked to the
same campaign.
For each of the three surviving mistakes, plant it in a scratch copy and report the failing count.

### Z4. Docs the code contradicts (review B MINOR 3; review A MINORS 1-3, NOTE 4)
- `docs/ROADMAP.md` lines 44-46: the campaign slice's "public/private rolls" rule and the open item
  "delivering private rolls to Keepers by DM" are made true (the rule is retired in this fork; the
  open item is replaced by what the fork does: rolls open to the Keeper, private channels).
- `docs/ROLLS.md` section 1 describes the time before rolls were stored, under the heading "What
  exists today": make the heading and first lines say it is the starting point the design answered
  (do not rewrite the design). Section 6: "no command writes a new one" is false for a talent
  applied, by a button still on screen, to a roll stored private before the change (a new private
  roll and a new history line): say so, in agreement with `docs/PULP.md` ("logged for the Keeper
  like the first roll").
- `docs/PULP.md` Talents in play, the paragraph on a roll press that fails: it must not say a roll
  exists in every such case (a failure before the commit closes the request with nothing rolled;
  the warning still points to `/rolls`, where the player sees whether it was made).
- `docs/PULP.md` section 7, the entry on Discord refusing the first reply to `/pulp talent_add`,
  `/pulp talent_remove` or `/pulp table`: check each of the three against the code now and make the
  entry true (the reviewer found `/pulp table` then stores nothing and reaches no one).
- `docs/CAMPAIGNS.md` "Rolls are open to the Keeper; private channels" and `README.md` (the Keeper
  bullet): the first sentence promises every roll; say exactly what is open (a participant's
  `/check` and Pulp actions) and keep the list of what can still be hidden in the same paragraph
  (README: one clause and the pointer).
- `docs/MANUAL_TESTING.md`: the Luck line near 185 (the prompt is shown only to the player; the
  result and the updated result are seen by both); the two-account section: the Keeper's hidden
  step uses a number (`/check 50 hidden:True`) since the Keeper has no investigator in that set-up,
  and the heal step says the campaign must be a Pulp campaign (or the set-up makes it one).

### Z5. Limits (docs/PULP.md section 7; one line each, own words)
- An ordinary `/check`, or a request's "Roll without the talent", delivered twice with the same
  interaction id stores two rolls (only a declared part makes a roll repeat-proof); Discord
  delivers an interaction once.
- A stored private rule is carried into later rule versions unchanged and no command sets it back
  to public; it is read as public everywhere.
- A participant's `/pulp heal` is posted but leaves no line in the campaign's history.
- The declare list still offers the Keeper's choice while `hidden:True` is typed; the command is
  then refused.
- When Discord refuses a public post of a campaign action, the player still gets the result
  privately (the Keeper's history keeps the change).

## Invariants this round must keep (the closing review checks them)

1. Everything lane Kv pinned still passes unchanged (`tests/test_lane_kv.py`, the Kv changes in
   other test files), and `tests/test_lane_tk.py`, `tests/test_lane_r.py`, `tests/test_lane_hr.py`
   pass whole.
2. Before the commit nothing changed: a refusal is still a refusal with nothing written.
3. The suite's time: it is at 127 s of a 150 s budget. Keep new tests cheap (share set-up, no
   sleeps, no new whole-matrix runs); report the seconds of `tests/test_lane_kv.py` and
   `tests/test_lane_tk.py` before and after.
Then say plainly which claims NO test reaches (an UNCOVERED list).

## Stop and report (do not improvise past these)

- An item needs a mechanism this brief did not name.
- A fix needs a second condition at a decision point, or reopens something lane Kv or the
  Keeper-picks work closed.
- You are about to add a check, helper or tool nobody asked for.
- You find another exception path after a commit that Z1 does not cover: report it, do not widen.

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
- Python scripts go in files, not through a heredoc or standard input. Scratch copies go under
  `<scratch>/kv2-pins`.
- Do not commit. Do not edit anything outside the worktree and that scratch folder.
- No rulebook wording anywhere.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE KV2`)

1. Per item Z1-Z5: done / partly / not done, with files and functions; for Z1 the list of callers
   and what each does with `RollStored`.
2. Each finding of the two reviews you were given, by its label: closed by which item and test,
   or left and why.
3. Design decisions you took that this brief left open, each in one line; exact new strings.
4. Planted mistakes and failing counts (Z1: the narrow catch restored; Z2: one per caller; Z3:
   the three survivors).
5. Existing tests changed, each with the reason; census counts changed, with the arithmetic. The
   suite result: counts and seconds; the two files' seconds before and after.
6. Upstream files touched: file, lines changed, why it could not be smaller.
7. UNCOVERED claims, every denial, every long-running job.
