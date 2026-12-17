# Lane Tk: the Keeper picks the effect of Scary, Shadow and Handy before the roll

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head e2236ea, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.
The dispatcher runs the final suite, commits, and sends your work to two independent reviewers.

## Why

Three Pulp talents (Scary, Shadow, Handy) give "one level easier OR a bonus die, as the Keeper
decides", at no Luck cost. Today the player may name either effect before the roll with
`/check ... declare:`, or press one fixed button on the roll message afterwards. The owner (who is
the Keeper of the campaign this bot serves) decided, in his words:
- "Those three should be before the roll."
- "Let the player pick bonus die or level easier for those three. Or if it's doable player selects
  use talent -> keeper picks effect with a button -> player confirms or declines use -> roll
  happens."
The dispatcher told him the second flow is doable and what follows below; he has not objected. The
points marked (dispatcher) are the dispatcher's design, not the owner's words.

## The map of the existing code: claims to challenge

`docs/audit/mechanics-baseline-keeper-pick.md` (read-only;
never commit it or name that folder in any repo file: a test forbids it). Traced on e2236ea by
another agent; entries are `[v file:line]` (read) or `[c]` (inferred). Verify what you rely on; a
wrong entry is a finding to report. Its ids (A12, B4, D8, H4 ...) are used below.

## What to build (each item whole, or untouched and reported)

### K1. No button after the roll for a part with two effects
A part whose data gives two effects (B4, B5: exactly Scary/intimidate, Shadow/stealth,
Handy/repair) gets no button after the roll, in any campaign or none, and the service refuses an
attempt to apply one after the roll. One decision, every reader (fact 4 of the map lists them):
the display, the refusal, the line shown on the roll message for a held part that was not declared
(it tells the player to name the talent in `declare:` before the roll), the docs table
(`docs/PULP.md` "Talents in play": the test of H7 builds the expected rows from the data, so the
status text for these three rows changes in the test's rule and in the doc together), and the
manual. Parts with ONE effect keep their button exactly as today.

### K2. A campaign rule: who picks
`CampaignRules` gains a field (suggested `talent_pick`): "keeper" (the default) or "player".
Follow the pattern of the newest rule end to end (section G): default dropped from `to_json` so
the pinned upstream strings stay green unchanged, validation with its own message, a
`/keeper rules` option added LAST with two choices, the rules summary for a Pulp profile, the
docs (`docs/CAMPAIGNS.md` rules table, `docs/PULP.md`). (dispatcher)

### K3. One function decides how a declared two-effect part is settled
In the service layer, with no Discord in it and no call that makes a roll (H4: a new `cocbot/`
function that calls `.check(` becomes an investigator writer in lane R's scan), one function
answers for a `/check` about to be made: which effects are possible for this part on this roll
(the existing `effect_possible`: easier only above Regular; a bonus die only below the dice
maximum), and who settles it:
- none possible: refused as today (`rt_impossible`);
- exactly one possible: that effect, no question to anyone (dispatcher: on a Regular roll only the
  bonus die exists, so nobody is asked);
- two possible: THE KEEPER when all of these hold: the roller is a participant of this channel's
  campaign (the plan has a campaign context, A4), that campaign's rule says keeper, and the roll
  is not hidden by the roller's own `hidden:true` option; otherwise THE PLAYER names it, as
  today (refusal `rt_choose` lists the two values when none was named).
A campaign whose rolls are private by its own rule (`roll_visibility` private) still asks the
Keeper: only the roller's own `hidden:true` hands the pick to the player (dispatcher; a hidden
roll's request could not be shown to the Keeper without revealing the roll: A12, fact 1).

### K4. `declare:` for these parts
- The value may name just the talent, or talent and part, with no effect ("scary",
  "scary:intimidate"). With one possible effect it resolves to that effect. With two and the
  player settling, it is refused with `rt_choose` as today. With two and the Keeper settling, the
  request of K5 starts; an effect the player typed anyway is ignored and the request says the
  Keeper picks in this campaign.
- Autocomplete (A3): where the Keeper settles, ONE entry for the part saying the Keeper picks the
  effect (value without an effect); where the player settles, the two entries as today; where one
  effect is possible, that one entry.

### K5. The request (apps layer, in `apps/discord_bot/roll_views.py`)
When K3 says the Keeper settles it, `/check` does not roll. Its first response is a PUBLIC message
in the channel (never ephemeral, whatever the roll's visibility): who asks, the talent, the skill
and the difficulty required, and that a Keeper picks. It carries a view with:
- one button per possible effect, for a Keeper or assistant of this campaign
  (`CampaignService.require_keeper`, checked on each press, F3); anyone else who presses gets a
  short ephemeral answer and nothing changes;
- for the roller, at every stage: "Roll without the talent" and "Cancel"; anyone else gets the
  short ephemeral answer.
When a Keeper presses an effect, the message is edited: it names the Keeper's pick and the roller
now also has "Roll with it". Until then "Roll with it" is not offered. A Keeper may press the
other effect to change the pick until the roller has rolled or cancelled.
When the roller presses:
- "Roll with it": the roll is made through the SAME path as `/check` with the stored arguments
  and the declared value talent:part:effect, planned afresh at that moment (the hero's values and
  the campaign's rules as they are now), with the ORIGINAL command's interaction id as the request
  id, so a second press replays and cannot roll twice (A10). Every refusal of that path (the
  talent no longer held, the effect no longer possible, and the rest) is shown to the roller and
  the request stays open.
- "Roll without the talent": the same, with no declared value.
- "Cancel": nothing is rolled; the message says the request was withdrawn.
After a roll the view is closed. Where the result goes:
- a public roll: the request message itself becomes the roll's result message, with the usual
  result buttons (Luck, one-effect talent parts), exactly as a `/check` result;
- a private roll (the campaign's rule): the request message is edited to one line saying the roll
  was made and is hidden, and the roller gets the result as an ephemeral follow-up with its usual
  buttons; the Keeper's record of it is written as for any private roll (A12).
Nothing is written to the database before the roll: a request is only the message and its view.
The view lives as long as the result buttons do (the existing window, D3); after that, or after a
restart of the bot, its buttons no longer answer (the same known limit as D9: add it to
`docs/PULP.md` section 7). No persistent view, no new table.

### K6. Strings, docs, manual
- Every string in `cocbot/i18n.py`, English and Chinese, in a block marked `BEGIN lane Tk` /
  `END lane Tk`; buttons within 80 characters; nothing rendered in both languages is passed as a
  parameter of another catalogue message (pass a message, so bilingual mode shows each language
  once).
- `docs/PULP.md`: the reading of the three talents (lines around 373-416 and the table rows), the
  new rule, section 7 limits (a waiting request is lost at a restart or after the window; a
  roller's own hidden roll names its effect itself). `docs/CAMPAIGNS.md` rules table.
  `docs/MANUAL_TESTING.md`: the talent sections (H8) rewritten where they press Scary's, Shadow's
  or Handy's button, plus steps a person can follow for K3-K5 with two accounts (player, Keeper).
  No rulebook wording: names, numbers, page references, our own words.

## Invariants and the checks that pin them (build the checks with the code)

Expected values are written by hand from this brief, never computed by the code under test. New
tests go in `tests/test_lane_tk.py`; the existing tests of D8 that pin the old button are changed
to pin the new rule, each change listed with its reason.
1. The census: exactly three parts have two effects (kept from B5), none of them ever gets a
   button after the roll (every difficulty, every net dice from -5 to +5, in a campaign and
   outside), and the service refuses applying one after the roll, writing nothing. Every part
   with one effect has the same button as at e2236ea (an authored table).
2. The settling table (K3), authored: for each of the three parts x difficulty (regular, hard,
   extreme) x net dice (0, +5) x who (participant in a keeper-rule campaign; in a player-rule
   campaign; outside a campaign; a Keeper rolling in their own campaign's channel) x hidden
   (false, true): one of {refused impossible, this one effect, the Keeper, the player}.
3. A request rolls nothing: after `/check` starts a request there is no new row in `rolls`,
   `roll_talents`, `campaign_events` or `pulp_events`, and the investigator is unchanged.
4. Who may press: a Keeper and an assistant can pick; the roller, another player, and a Keeper of
   ANOTHER campaign cannot (short ephemeral answer, message and database unchanged); only the
   roller can roll or cancel.
5. One roll: "Roll with it" pressed twice gives one roll (the second press replays the first);
   after a roll or a cancel every button of the request refuses or is gone.
6. The roll is the declared roll: its talent row is how "declared" with the Keeper's effect, the
   difficulty or dice changed exactly as a `/check declare:talent:part:effect` would (compare with
   a hand-written expectation for one Hard roll per effect, with fixed dice), the message and the
   Keeper's history line read as for a declared part.
7. Fresh at the roll: if between the request and the press the hero lost the talent, or the
   Keeper switched the rule to player, or the campaign's visibility changed, the press behaves by
   the state at the press (refusal shown and nothing written; or the roll made under the new
   visibility).
8. Private campaign: the request is public, the result is not: the public message never shows the
   dice or the level, the roller's follow-up is ephemeral, the Keeper's record exists.
9. The rule: an older rules row reads "keeper"; "player" stores and reads; other values and
   wrong types are refused; the default profile serialises as before; `/keeper rules` sets it
   and the summary shows it for a Pulp campaign.
10. Every new message and view passes the limits and catalogue scans in English, Chinese and
    both; no line in bilingual mode carries the same language twice.
11. The out-of-date-screens tests (`tests/test_lane_r.py`) pass whole; any new writer, form or
    view its lists require is added (H3-H6), and the source scan of H6 holds for every new edit
    of a message in `roll_views.py`.
Then say plainly which design claims NO test reaches (an UNCOVERED list). The test fakes (E7) have
no `message.edit` or `edit_original_response`: design the view to answer through the pressing
interaction's own response and follow-up, or extend the fakes in the tests and say so.

## Stop and report (do not improvise past these)

- An item needs a mechanism this brief did not name (a table, a persistent view, a notification
  to the Keeper outside the channel, a change to how rolls are stored).
- A fix needs a second condition at a decision point this brief defines (K3's rule), or changes
  what a one-effect part does, or what a Luck-paid declared part does.
- You are about to add a check, helper or tool nobody asked for, or to edit a file under
  `data/sql/`, or upstream files beyond a few lines.
- The map is wrong in a way that changes the design: report at once with SendMessage to `main`.

## Working rules

- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less). The full
  suite takes about 95 s:
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  from the worktree.
- Do not check or estimate the time to pace yourself; the item list is the bound.
- Python scripts go in files, not through a heredoc or standard input. Scratch copies go under
  `<scratch>/tk-pins`.
- Do not commit. Do not edit anything outside the worktree and that scratch folder.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE TK`)

1. Per item K1-K6: done / partly / not done, with files and functions.
2. `baseline`: what you verified in the map; `facts relied upon` (entry ids); `baseline gaps`
   (mechanics it lacked or had wrong, with file:line).
3. Design decisions you took that this brief left open, each in one line.
4. Invariants 1-11: the test names that pin each, and for at least six of them a planted mistake
   in a scratch copy that makes the test fail (what was planted, the failing count).
5. `regime coverage`: participant / Keeper rolling / outside a campaign / direct message; rule
   keeper / player; public / campaign-private / roller-hidden; Regular / Hard / Extreme.
6. Existing tests changed, each with the reason. The suite result: counts and seconds.
7. UNCOVERED claims, limits written to docs, long-running jobs, every denial.
