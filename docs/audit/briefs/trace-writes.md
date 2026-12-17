# Census: every write a creation or sheet screen can make (read-only)

You are measuring, not designing and not reviewing. Work ONLY in the frozen copy `<scratch>/r-src`
(export of commit 9f1126c of a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset;
Python 3.12, discord.py, SQLite; not a git repository). Do not read the real repository.

## Why (context only; do not design it)

Three review rounds each found another way a screen left open in one panel acts on state that was
changed in another panel (a refund confirmation, an interest removal, a finish with unspent points, a
finish after the ruleset was switched). The next builder will add one revision number per
investigator: every write to a draft bumps it, every screen remembers the revision it was drawn from,
and every write made from a screen compares the two inside its transaction. To brief that builder, the
complete list of writes and of screens is needed. A missed entry is a hole, so completeness matters
more than commentary.

## What to list, each as a numbered entry with file:line

A. Every service-layer function that writes anything belonging to one investigator (the
   investigators row, skills, skill points, picks, talents, archetype, characteristics and their
   rolls, bio fields, creation notes, status, active flag, archive, delete, ruleset, Pulp options,
   specialization definitions made or removed with a save): the module, the function, what it
   writes, whether it applies to drafts only or also to finished investigators, how it begins and
   commits its transaction (who calls BEGIN, who commits, who rolls back), and any existing
   expectation argument (`expect`, `expect_unspent`, `expected_version`, DX1 or similar).
B. Every Discord entry point that reaches one of those writers: each view button, select, and modal
   submit in `apps/discord_bot/` (creation_views.py, pulp_creation_views.py, views.py,
   arrange_views.py, keeper_views.py, pulp_views.py, and any other), and each slash command in the
   cogs and main.py. For each: the class and callback, the writer(s) it calls, whether the screen
   showed the player any value that the write depends on (a number, a list of choices, a status), and
   whether it is a confirmation step.
C. How a screen is drawn and what it carries: the render functions (`render_step` and the others),
   the state object or dict passed between screens (every key in use and where it is set and read),
   the `Ctx` object, how a view re-renders after a save, and where a single place exists (or does
   not) through which every screen is drawn and every screen's state passes.
D. Play-time writers that touch the same investigator while a creation or sheet screen could be open
   (rolls spending Luck, `/pulp` actions, Keeper adjustments, campaign joins): list them with their
   existing guards; mark which change values a creation or sheet screen displays.
E. Existing concurrency tools in the code: every use of `BEGIN IMMEDIATE`, version columns
   (`state_version`, `rules` version), request-id idempotency, and the `updated_at` columns (who
   writes them and with what resolution).
F. The tests that drive two panels or stale screens today (names and what they pin), and the test
   helpers for simulated interactions.

## Format (binding)

- Numbered entries per section, each ending `[v file:line]` when you read the code there, or `[c]`
  when inferred. One table for B with a row per entry point (count the rows and state the count).
- A final UNKNOWNS section. No narrative, no design ideas, no recommendations.

## Delivery

Write the census to `<scratch>/census-writes.md` (the only file you may create outside your own temp directory; write
it with a short Python script or shell redirection; build unusual characters with chr(), never with
backslash-u escapes). Your final message is at most 25 lines: the path, the counts per section, the
five facts a builder is most likely to get wrong, and every denial.

## Working rules

- Read-only apart from that one file: change nothing in the frozen copy or anywhere in
  `<home>`. Do not start the bot, do not connect to Discord, do not read, print or
  list any `.env` file.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Do
  not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
