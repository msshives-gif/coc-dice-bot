# Trace: mechanics baseline for "no hidden rolls for players in a campaign's channels". Read-only.

You are tracing, not designing and not reviewing. Produce a map of how the existing code works so a
builder can be briefed against facts. Work ONLY in the frozen copy `<scratch>/kv-src` (export of commit
5c21b9b of a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset; Python 3.12,
discord.py, SQLite; not a git repository). Do not read the real repository or any other folder
under <home>

## What will be built on this map (context only; do not design it)

The owner, who is the Keeper, decided that the Keeper must always be able to see every roll as it
happens. Today a private roll is shown only to the person who rolled. He will give each player a
private Discord channel shared with the Keeper and link it to the campaign (a campaign can have
several linked channels). The bot will then:
- refuse a participant's own "hidden" option in a campaign's channels, pointing them to their
  private channel;
- stop honouring the campaign rule that makes every roll private, for rolls and for every other
  play action that follows it; a campaign set that way behaves as public;
- keep hiding available for a Keeper's or assistant's own rolls, and for anyone outside a campaign;
- remove the two special cases the newest work (the Keeper picks a talent's effect before the
  roll) carries for hidden and private rolls.

## What to trace, each as numbered entries with file:line

A. Every place that decides or reads whether something is private, hidden or ephemeral in play:
   the `hidden` option of every command that has one (list every command and its options), the
   campaign rule `roll_visibility` (dataclass field, default, validation, the `/keeper rules`
   option and its choices, the summary texts), `CheckPlan.private` and anything like it for other
   actions, and every call that sends a message with `ephemeral=` in the roll and play paths
   (`/check`, `/roll`, `/rolls`, Luck spending, the `/pulp` commands and tables, Sanity, healing,
   Luck recovery, talent actions, the Keeper-picks request and its result), with the condition
   that makes it ephemeral or public. A table: action -> who decides privacy -> what is public,
   what is ephemeral, what is stored.
B. What is stored for a private action and who can read it later: `rolls.visibility`, the
   `campaign_events` rows written only for private actions (which kinds, which code writes them,
   under which condition), `pulp_events`, the Keeper panel's history and detail screens (what they
   list, how many, in which order), `/rolls` (whose rolls, what a Keeper can see of a player's).
C. Who is who at a roll: how the code tells a participant (a player with an active investigator
   in this channel's campaign) from a Keeper, an assistant, a member without an investigator, and
   an outsider, at the moment of a `/check` and of each `/pulp` action; which hero and which rules
   each of them rolls with in a campaign channel.
D. Linked channels: how a campaign gets several channels (`/keeper channel`, `/campaign create`),
   what a second linked channel changes for rolls, play actions, the Keeper panel, autocomplete
   and creation (anything that assumes one channel per campaign, or that lists a campaign's
   channels), and what is stored per channel.
E. The newest work's handling of hidden and private rolls: in `cocbot/pulp/roll_talents.py`
   (`settle` and its callers) and `apps/discord_bot/roll_views.py` (the request view and where the
   result goes), every branch that depends on `hidden`, `plan.private` or the roll's visibility,
   and every test in `tests/test_lane_tk.py` that pins one of them (test name, what it asserts).
F. Tests and docs that pin today's private behaviour anywhere: every test whose setup uses a
   private campaign or `hidden=True`, or asserts `ephemeral`, a `campaign_events` 'roll' row, or
   the Keeper's history line for a private action (file, test, what it asserts); the pinned
   upstream strings for campaign rules (which include `roll_visibility`); the sections of
   `docs/PULP.md`, `docs/CAMPAIGNS.md`, `docs/MANUAL_TESTING.md` and `README.md` that describe
   hidden or private rolls (file and line ranges).
G. Upstream's share: which of the files and functions in A-B come from the upstream project and
   which from this fork (the fork's own code lives in `cocbot/pulp/`, `cocbot/rulesets.py`,
   `cocbot/ui/pulp_text.py`, `apps/discord_bot/pulp_*.py`, `data/pulp/`, and marked blocks
   elsewhere), so a builder knows where a change must stay small.

## Format (binding)

- Numbered entries per section (A1, A2, ...), each ending with a status: `[v file:line]` when you
  read the code there, or `[c]` when it is inferred and needs verifying.
- A who-reads-what table for: the `hidden` option, `roll_visibility`, `plan.private`,
  `rolls.visibility`, the private `campaign_events` rows.
- A final UNKNOWNS section listing what you did not trace.
- No narrative, no design ideas, no recommendations, no rulebook text.

## Delivery

Your FINAL MESSAGE is the baseline itself, complete, starting with the line
`MECHANICS BASELINE KV (frozen export of 5c21b9b)`. Do not write it to a file. After the UNKNOWNS
section add: the five facts a builder is most likely to get wrong, and every denial.

## Working rules

- Read-only: change nothing. Do not start the bot, do not connect to Discord, do not read, print or
  list any `.env` file.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less). You
  should not need to run tests.
- Do not check or estimate the time to pace yourself. The scope above is the bound: each section
  traced whole, or listed under UNKNOWNS with the reason.
