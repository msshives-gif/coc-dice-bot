# Play-through: character creation at fdf81a5, checked against the rulebooks

You are testing a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset, in this
repository at commit fdf81a5 (the commit the live bot runs). The owner is about to have players build
Pulp heroes with it for a long campaign and wants a full play-through of character creation checked
against the books.

## The task

Play complete characters through the bot's real creation screens and check every outcome against the
rulebook text.

1. Drive the real Discord-layer code with simulated interactions and a database of your own (in
   memory, or a temporary file outside the repository): the views, menus, buttons and forms in
   `apps/discord_bot/` (`views.py`, `creation_views.py`, `pulp_creation_views.py`,
   `arrange_views.py`), not only the services underneath. `tests/test_discord_layer.py`
   (`fake_interaction`, `set_input`), `tests/test_pulp_discord_creation.py`
   (`test_full_pulp_creation_through_the_views`), `tests/test_arrangement.py` and
   `tests/test_skills_panel.py` show how screens are built and pressed. Use seeded or queued dice
   (`tests/helpers.py` SeqRandom; `pulp_creation_views.make_rng`) so every roll is known.
2. Build at least six characters from nothing to a finished sheet, each through every step a player
   would take, between them covering:
   - Pulp heroes: an archetype with one core characteristic and one with a choice of two; a core on a
     3D6 characteristic and one on a 2D6+6 characteristic; Cold Blooded (its required talent); talents
     chosen and talents rolled; the optional low-pulp hit points and a non-default number of talents;
     an occupation with a formula choice and one with skill choices; all three point budgets, in both
     form modes, with points moved, overspent and refused; a psychic skill with and without the Psychic
     Power talent; quick-fire characteristics typed in.
   - Standard 7e investigators: rolled and typed characteristics; an occupation with choices; the 99
     cap; Credit Rating outside its range; finishing with points unspent.
   - "Rearrange rolls" after a bot roll, with an allowed and a refused arrangement (this limit is the
     owner's house rule, described in docs/PULP.md "Rearranging rolled characteristics"; check the bot
     against that description, not against a book).
   - Review errors appearing and clearing, then Finish; then read the finished sheet
     (`sheet_embed` / `cocbot/ui/sheet_text.py`).
3. At each step and on the finished sheet, compare what the bot rolled, allowed, refused, computed and
   displayed with the book: dice and ranges for each characteristic and Luck; half and fifth values if
   shown; hit points, magic points, Sanity, damage bonus and Build, movement; skill base values;
   occupation and personal-interest point budgets, archetype points; the occupation's skills and Credit
   Rating range; talent counts and archetype talent rules; age rules; anything else the screens state
   as a rule.

## The books (the authority)

Text extracted from the owner's own copies, outside the repository. Do not copy rulebook text into
your report beyond a few words needed to identify a rule; cite printed page numbers.

- Pulp Cthulhu: `<book-text>/pulp-cthulhu-full-text-pypdf.txt`
  (pages separated by `=====PDFPAGE n=====`; printed page = n minus 1). Chapter 2 is hero creation;
  the hero sheet and skill list are near the end.
- Call of Cthulhu Keeper Rulebook, chapters 3 and 4 (creating investigators; skills):
  `<book-text>/keeper-rulebook-ch3-ch4-text-pymupdf.txt`
  (`=====PDFPAGE n=====`; printed page = n minus 1).

`docs/PULP.md` in the repository is the bot's own checklist of Pulp rules with a status for each
(auto, assist, ref, none) and, in section 7, its known limits. A book rule the bot leaves to the Keeper
and says so there is not a finding; report it only if the bot contradicts the book, enforces something
the book does not say, displays a wrong number, or leaves a rule out without docs/PULP.md saying so.
Standard 7e age adjustments are not automated (the README says so).

## What to report

1. For each character: the path taken (archetype, core, dice, talents, occupation, points), the
   finished sheet's numbers, and a table of checks made with book page, expected, bot's value, verdict.
2. Findings, ranked blocker / major / minor / note: each with the steps to reproduce, what the bot did,
   what the book says (page), and file:line where the behaviour comes from if you found it.
3. Anything a player would find confusing or wrong on a screen during the play-through, separately
   from rule findings.
4. Plainly: what you covered, what you could not cover, and every denial.

## Working rules

- Read-only: change no file in the repository. Do not start the bot (`run-bot.cmd`, the entry points
  under `apps/`), do not connect to Discord, and do not read, print or list any `.env` file. Your
  scripts and any database file go outside the repository (your temp directory), or in memory.
- Python: `.venv/Scripts/python.exe` in the repository. No network is needed.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Do
  not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
