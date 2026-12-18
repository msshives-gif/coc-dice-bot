# Lane Kv: the Keeper sees every roll: no hidden rolls for players in a campaign's channels

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`; the dispatcher gives the head commit when it starts you; the tree is clean). Read
`AGENTS.md` there first. Do NOT commit, push, or start the bot. The dispatcher runs the final
suite, commits, and sends your work to two independent reviewers.

## Why

The owner is the Keeper. His words: "The keeper should always be able to see all rolls", then, on
the dispatcher laying out the change below, "Perfect". Today a private roll is shown only to the
person who rolled (Discord cannot show that message to a second person); the Keeper's copy is a
line in the campaign history he has to go and look for. He will give each player a private Discord
channel shared with him and link it to the campaign (a campaign already takes several linked
channels, and every linked channel behaves the same). A player who wants a roll kept from the
table rolls it there, in the open, where the Keeper sees it as it happens. So the bot no longer
needs private rolls for players in a campaign, and must stop making them.

## The map of the existing code: claims to challenge

`docs/audit/mechanics-baseline-hidden-rolls.md`
(read-only; never commit it or name that folder in any repo file: a test forbids it). Traced on
5c21b9b by another agent, before the fix round of the Keeper-picks work that precedes you: line
numbers in `roll_views.py`, `roll_talents.py` and `tests/test_lane_tk.py` will have moved, and its
section E describes code that fix round changed. Entries are `[v file:line]` (read) or `[c]`
(inferred). Verify what you rely on; a wrong entry is a finding to report. Its ids are used below.

## What to build (each item whole, or untouched and reported)

### V1. A participant's roll in a campaign's channel is never private
A participant is a player with an active investigator in this channel's campaign (C2).
- `/check ... hidden:true` by a participant in a campaign's channel is refused, nothing rolled,
  with a message that says why and what to do: rolls in a campaign's channels are open to the
  Keeper; for a roll the table should not see, use your private channel with the Keeper.
- The campaign rule that makes rolls private (`roll_visibility` "private") is no longer honoured
  anywhere: not for `/check` (A4), not for the play actions that follow it through
  `private_outcome` (A14, A16, A20, A21, A22: Pulp Luck spends, `/pulp table`, talent changes,
  `/keeper luck_recovery`, a talent's Luck paid through `declare:`). A campaign whose stored rules
  say private behaves as public in every one of them.
- One decision, in one place per layer, that every reader uses: find the readers yourself (the
  map's table "who reads what" is the starting list) and report the list you end with.

### V2. Hiding stays where there is no Keeper to see for
A Keeper's or assistant's own `/check hidden:true`, anyone's outside a campaign, a member without
an active investigator and an outsider in a campaign's channel (they roll their personal hero,
C3), and `/roll hidden:true` everywhere: exactly as today (shown only to the roller; a stored
`/check` is stored private; no line in any campaign's history).

### V3. Healing is seen too
`/pulp heal` by a participant in a campaign's channel posts its result in the channel (A17: today
it is always shown only to the player and leaves the Keeper no trace). Outside a campaign it stays
as it is. The no-dice lookups (`/pulp wound`, `/pulp talents`, `/pulp reference`) stay as they
are. Report any other play action you find that rolls dice or changes a participant's values in a
campaign's channel and shows the result only to the player: do not change it without it being
listed here; list it.

### V4. The rule's storage and the Keeper's command
- `roll_visibility` stays a stored field that reads and validates as today, "private" included:
  it is one of the four fields upstream always serialises (byte-pinned strings, F13), and every
  stored roll re-reads its own snapshot of the rules (B2, fact 4). No migration, no rewrite of
  stored rows.
- `/keeper rules` no longer offers the option (A6). Setting the rule to private through the
  service is refused with a message that says the setting is retired and what replaces it; setting
  it to public is accepted. Tests that call the command's callback by position (the map's lane-Ha
  notes; find them) are updated and listed.
- The rules summary (A7: `/keeper rules`, `/campaign info`, the Keeper panel footer) never says
  rolls are private, whatever is stored.

### V5. What is already stored keeps working
- A roll stored private before this change stays private in everything that reads the stored row
  (A9-A11, fact 3): its message, its Luck prompt and outcome, a talent applied to it, `/rolls`.
- The Keeper's history keeps showing the "private roll" lines already in the database, with their
  talent detail (B7, B8, E6): that code stays. No new such line is written for a participant
  (B3: the three writers need a private participant action, which can no longer be made through
  any command).
- The many tests that build a Keeper's history line from a participant's hidden roll in a
  campaign channel (F1-F11, fact 2) can no longer make it that way. Keep what they pin about
  reading old rows, and feed them rows made at the service level with a plan built by hand (or
  another way that does not go through a command); say which way you chose and list every test
  changed. A test that pinned "a private campaign makes X private" becomes a test that X is public
  under a stored private rule.

### V6. The Keeper-picks request loses its two special cases
In the Keeper-picks work (map section E, as changed by its fix round): "the roller's own hidden
roll names its effect itself" and "private campaign: public request, private result" can no
longer happen for a participant. Remove those branches, their strings and their docs lines, and
change their tests to the new rule (a participant's hidden request is refused like any hidden
roll; the result of a request is always the public message). Nothing else about that flow changes.

### V7. Words and docs
- Every string that promises a private result in a campaign (A8; the `hidden` option's own
  description, A2) is made true; strings no code uses any more are removed; English and Chinese.
- `docs/PULP.md`, `docs/CAMPAIGNS.md`, `docs/MANUAL_TESTING.md`, `README.md`, `docs/ROLLS.md`
  (F14 lists the ranges): rewritten to the new rule, with a short section on private channels:
  the Keeper creates a channel per player in Discord (the player, the Keeper, any assistants, the
  bot), links it with `/keeper channel link:`, and everything rolled there is a campaign roll both
  see. Say plainly that the bot cannot tell whether a linked channel is private: that is Discord's
  permissions. Manual steps a person can follow with two accounts. No rulebook wording.

## Invariants and the checks that pin them (build the checks with the code)

Expected values are written by hand from this brief. New tests go in `tests/test_lane_kv.py`.
1. The table, authored, driven through the commands: who (participant; Keeper; assistant; member
   without an active hero; outsider; anyone outside a campaign; direct message) x stored rule
   (public, private) x hidden (false, true) x action (`/check`; `/check` with a Keeper-picks
   request; a Pulp Luck spend; `/pulp table`; `/pulp heal`; a talent change; `/keeper
   luck_recovery`; `/roll`): one of {public, shown only to the caller, refused with which
   message}, and what is stored (`rolls.visibility`; a history row or none).
2. No command writes a "private roll" history line for a participant, in any cell of the table.
3. Old data: a roll row stored private (made by hand) keeps its private Luck flow and its
   `/rolls` tag; a stored "private roll" history line with talent detail still renders as before.
4. The stored format: the pinned upstream strings pass unchanged; a rules row saying private
   reads, validates and is honoured as public; setting private is refused, public accepted.
5. `/keeper rules` has no visibility option; the summary never says private.
6. The Keeper-picks flow: every lane Tk and Tk2 pin still holds except the two special cases,
   whose tests now pin the new rule.
7. `tests/test_lane_r.py` passes whole (a new writer, form or view its lists require is added).
8. Every new or changed message passes the limits and catalogue scans in English, Chinese and both.
Then say plainly which claims NO test reaches (an UNCOVERED list).

## Stop and report (do not improvise past these)

- An item needs a mechanism this brief did not name (a table, a migration, a log channel, a
  message to the Keeper outside the channel, logging public rolls to the history).
- Keeping an upstream file's change small is impossible for an item: say which file and why. The
  fork's own code is in `cocbot/pulp/`, `cocbot/ui/pulp_text.py`, `apps/discord_bot/pulp_*.py` and
  marked blocks elsewhere (map section G).
- A fix needs a second condition at a decision point this brief defines, or changes what a
  Keeper's own hidden roll or a roll outside a campaign does.
- You are about to add a check, helper or tool nobody asked for.
- The map is wrong in a way that changes the design: report at once with SendMessage to `main`.

## Working rules

- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less). The full
  suite takes about 100 s:
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  from the worktree.
- Do not check or estimate the time to pace yourself; the item list is the bound.
- Python scripts go in files, not through a heredoc or standard input. Scratch copies go under
  `<scratch>/kv-pins`.
- Do not commit. Do not edit anything outside the worktree and that scratch folder.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE KV`)

1. Per item V1-V7: done / partly / not done, with files and functions; the list of readers (V1).
2. `baseline`: what you verified in the map; `facts relied upon`; `baseline gaps`.
3. Design decisions you took that this brief left open, each in one line.
4. Invariants 1-8: the test names that pin each, and for at least six a planted mistake in a
   scratch copy that makes the test fail (what was planted, the failing count).
5. Existing tests changed, each with the reason (group them by kind), and how the old-row
   fixtures are now made. The suite result: counts and seconds.
6. Upstream files touched: file, lines changed, why it could not be smaller.
7. UNCOVERED claims, anything found under V3's "list it", limits written to docs, every denial.
