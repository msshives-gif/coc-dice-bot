# Review of "out-of-date screens" (lane R) on a Discord dice bot

You are reviewing a change to a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset
(Python 3.12, discord.py, SQLite). Work ONLY in these frozen copies (exports, not git repositories;
other agents are editing the real repository, so do not read that):

- Code under review: `<scratch>/rv5-src` (export of commit fb39810).
- Before the change: `<scratch>/rv5-base` (export of commit 9f1126c).
- The change as a diff: `<scratch>/rv5-lane-r.diff`.

Python with the bot's dependencies: `<repo>/.venv/Scripts/python.exe`
(run it with the frozen copy as the working directory; `-p no:cacheprovider` for pytest;
PYTHONDONTWRITEBYTECODE=1). `tests/test_lane_r.py` and `tests/test_discord_layer.py` show how to
drive services, views and forms with simulated interactions against a temporary database.

## What was built (claims to check, not truth)

Three earlier review rounds each found another way a screen left open in one panel acts on state
changed from another panel or command. This change replaces spot fixes with one mechanism: every
investigator has a revision number (migration 106); every write to an investigator's own rows adds
one to it as the first statement of its transaction (`touch`); every screen that can write sends the
revision it was drawn from; when the two differ, nothing is saved, the player is told the screen was
out of date, and the current screen is drawn. Commands typed fresh and play-time actions send no
revision and always proceed. It also fixes four small screen items and makes the homebrew occupation
form ask before clearing picks and points.

Papers in `docs/audit` (the only files you may
read outside the frozen copies and the Python environment): `briefs/lane-r-stale-screens.md` (items R1 to R7 and the
checks that had to be built), `reports/lane-r-stale-screens.md` (the builder's account, its choices, its UNCOVERED
list), `census-writes.md` (a count of writers and entry points made before the build), and the
reviews that led here, `audit-g-b-gpt.md` and `audit-g-a-opus.md`.

## Your lens: screens

screens, in ordinary use first and then with two panels.
1. Ordinary one-panel use must never be refused. Play a standard 7e creation and a Pulp creation
   end to end through the real views and forms with simulated interactions, using ONE panel the way
   a player would: every step, forwards and backwards, every form, every confirmation, the sheet
   editor's every button, Rearrange, the Pulp options, the ruleset switch, naming specializations,
   the interest screen, Review, Finish; then as a finished hero the sheet forms, `/character skill`,
   a roll with Luck spent, `/pulp` actions, and back to the sheet editor that was opened before the
   roll. Record every "out of date" message you get. Each one in a flow where the player changed
   nothing elsewhere is a finding: say exactly which earlier action made the screen stale and
   whether a player would understand it. Screens that stay on a message after a save (the sheet
   editor after a form; a step after an auto-save) must carry the new revision.
2. Two panels. For every screen and form that can write (enumerate them yourself from
   `apps/discord_bot/`; then compare with the builder's table of 35 entry points and name any it
   lacks): draw it, change the investigator from a second panel or a command, then use the first.
   Nothing may be saved; the message must say why; the screen drawn afterwards must be the current
   one and must then work. Replay the reproductions: the finish confirmation after a ruleset switch,
   a prefilled characteristics form after a Luck spend, a stale interest removal, a stale Save
   choices, a stale Rearrange, a stale homebrew form.
3. The four small items: "Edit again" after Add skill then Back; Back from naming two ticked family
   skills; a skill refusal in the viewer's language; the `/character skill` receipt after removing
   a specialization's last value. And the homebrew form asking before it clears picks and points.
4. Every screen you pass stays within Discord's limits (button label 80, select label and value
   100, 25 options, 5 rows of 5, modal title and input label 45, embed description 4096, field
   1024, total 6000), and the out-of-date reply works for an interaction that was already answered
   and for one that was not.
5. What should not have changed: with one panel and no change elsewhere, the outputs of a creation
   are the same as in the before copy (compare).

## Report

1. Findings ranked blocker / major / minor / note. For each: the class of defect (not only the one
   example), the invariant it breaks, file:line, exact steps or a script that reproduces it, and what
   the player or Keeper would see.
2. For each item R1 to R7: done as claimed, partly, or not.
3. What you ran (commands, counts, result lines) and what each run proves.
4. What you did not cover, and every denial.

A finding needs evidence from the code or from a run; say plainly when something is a suspicion you
could not reproduce. Do not pad: no finding is a valid result. A newly imagined edge case that would
not stop play at the table is a note, not a major. A major needs: a write that escapes the revision;
an out-of-date screen that saves; a screen in ordinary one-panel use that is refused as out of date
or cannot be completed; data lost, minted or left half-written; or a regression from the before copy.

## Working rules

- Read-only: change no file in the frozen copies or anywhere in `<home>`. Scripts
  and databases go in your own temp directory or in memory. Do not start the bot, do not connect to
  Discord, do not read, print or list any `.env` file. In scripts, build unusual characters with
  chr() and not with backslash-u escapes.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full suite takes about 165 seconds; run single test files unless you need all of it. Do not check
  or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
