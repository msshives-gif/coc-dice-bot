# Build lane S: skill specializations (fill in the blank), and Lore for standard 7e

Working directory: <repo> (git repository, branch main; Git Bash
syntax). A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset. Read `AGENTS.md`
first. HEAD is the commit of an earlier lane (creation-flow UI: the sheet's buttons, auto-saving occupation
choices, Review notes, migration 103; see `git show --stat HEAD`); the tree is clean. Build on top of
it and do not undo it. Lines in the baseline may have shifted by that commit: find the function, not
the line. Four tests list migration names or new columns: tests/test_occupations.py,
tests/test_pulp_storage.py, tests/test_playthrough_fixes.py, tests/test_arrangement.py.

## What the owner asked for

"We should add specialization support with fill in the blank values; if there is a short list of
suggestions in the rules, you can include those as options too." A play-through found that Pilot,
Other Language, Survival and Lore are single generic skills on the sheet, so it cannot tell French
from Arabic. He runs a long globe-trotting Pulp campaign; heroes will hold several languages.

## Substrate

`docs/audit/mechanics-baseline-skill-keys.md` (local, not committed) is the map of how skill keys
flow, pinned to commit e43450b. Treat every entry as a claim to challenge; where you find one wrong or
missing, trace it yourself with file:line and tell the dispatcher at once if it changes the design.

## Design (decided by the dispatcher; implement this, do not redesign)

**D1. A specialization is a real skill, created when first named.** A named specialization is a new
row in `skill_defs` whose key is `<parent>__<slug>` (for example `language_foreign__french`), with
the parent's category, base, derivation and ruleset, an English name "<Family> (<Label>)" and a Chinese
name built the same way from the parent's Chinese name, plus aliases for the full name with and without
the space before the bracket. Migration `104_specializations.sql` adds two nullable columns to
`skill_defs`: `parent_key` and `spec_label`. Because every reader re-queries skill definitions per
request (baseline A2), the new skill then works everywhere: points, picks, the sheet, the creation
panel, /check.

**D2. Four families in this lane:** `language_foreign` ("Language"), `pilot` ("Pilot"), `survival`
("Survival"), `lore` ("Lore"). Suggestions, names from the books only: pilot: Aircraft, Boat,
Dirigible, Balloon; survival: Desert, Sea, Arctic; lore: Dream, Necronomicon, UFO, Vampire, Werewolf,
Yaddithian; language: none in the rules. Art/Craft, Science, Own Language and the choice a talent asks
for (Fast Load's firearm) are out of scope: list them in docs/PULP.md section 7 as not yet named.

**D3. One module owns the mechanism:** `cocbot/specializations.py`: the families and their
suggestions; `clean_label` (trim, collapse spaces, 1 to 24 characters, first letter upper-cased,
refuses line breaks and the characters * _ ~ | ` > # @ : and brackets); `slug` (lower-case ASCII
letters and digits with single underscores; a label with none becomes "u" plus a short hash);
`ensure(conn, parent_key, label) -> key` (returns the existing child whose slug matches, whatever
its spelling, else inserts definition, names and aliases in one transaction; safe if two requests
race); `parent_of(conn, key)`; `children(conn, parent_key)`; `is_family(key)`. A cap of 200
children per family, refused with a message.

**D4. General lists do not grow.** `all_skill_keys` leaves out rows with a `parent_key`, so the
pinned totals (baseline G1) and "Show all skills" stay as they are; `skill_offered` accepts a child
under its parent's ruleset rule. Wherever a list is about one investigator (the creation panel in full
mode, the Interest picker, the archetype-points list, the /check autocomplete), that investigator's own
specializations are present because they hold picks, points or a value.

**D5. A family's generic skill cannot gain points; it has to be named.** `allocate`,
`allocate_batch` and `allocate_archetype` refuse a change that raises points on `pilot`,
`language_foreign`, `survival` or `lore` itself, with a message that says to name the
specialization and lists the suggestions. Lowering points on one is allowed (old data).

**D6. Occupations.** A fixed slot whose skill is a family's generic becomes a choice the hero must
make: it yields a pick position (so it counts in "N occupation skill choices still to make" and
appears as a group on the Choices step), its options are that family's specializations, and
`occupation_skills` contains the chosen specialization in its place (the bare generic is not an
occupation skill). In `choose` and `any` slots, picking a family's generic leads to naming it: the
pick stored is the specialization, never the generic. The same family may fill several slots with
different specializations (two languages). Existing picks of a bare generic (none in the live
database) are treated as not yet made.

**D7. One screen names a specialization:** a view with a select of that family's existing
specializations and its suggestions (existing first, no duplicates, at most 25), and a "Type
another…" button opening a one-field form (placeholder: the suggestions, or an example). It is reached:
(a) on the Choices step, for a family group or after a family's generic is ticked; choosing saves
the pick (the lane-U auto-save rule applies: saved at once unless occupation points would be refunded);
(b) from the Interest picker ("Other skill"), when a family's generic is picked: choosing a listed
one opens the interest-points form for it; typing a new one uses a two-field form (name, interest
points) so one submission does both;
(c) on the Archetype points screen: each family generic the archetype allows is shown as the hero's
specializations of it, plus an "Add a specialization…" button; a newly named one is listed on the
screen (carried in the view's state) until points are saved on it.
The view follows the display language and Discord's limits.

**D8. Archetype skills.** `archetype_skill_keys` (and what `evaluate_archetype_batch` allows) includes
a specialization when its parent is allowed and the hero holds it (picks, points or stored value) or
has just named it; the bare generic stays listed only as the "name one" entry and cannot take points.

**D9. Pulp talents.** Where a talent names a family's generic, it covers that family's
specializations: Linguist's bonus die applies to a check of any `language_foreign` specialization
(`check_modifiers`); the Lore talent's unlock applies to any Lore specialization
(`unlock_warnings`).

**D10. Lore for everyone.** The same migration clears `lore`'s Pulp-only flag: the Keeper Rulebook
lists Lore as an uncommon standard skill (p. 56, pp. 68-69). A standard 7e investigator with points on
a Lore specialization gets a Review note that Lore is uncommon and needs the Keeper's agreement; a Pulp
hero keeps the existing Lore-talent note. Update docs/PULP.md (items 1.16, 1.17, "Skills under each
ruleset", section 7) and the tests that pinned Lore as Pulp-only (baseline G1), saying which.

**D11. Display.** Full names everywhere. In the creation panel's English table (18-character name
column, cocbot/ui/skills_panel.py) a specialization whose full name does not fit is shown with a short
family name ("Lang (Mandarin)", "Surv (Arctic)") before falling back to truncation.

**D12. /check.** "Language (French)" resolves by name or alias; the hero's specializations appear in
the autocomplete with their values. Checking a bare generic still works at its base, as now.

## Invariants your tests must pin (expected values by hand, from this brief)

- I1 Naming the same label twice (any letter case or spacing) gives one definition; two different
  labels give two; another player sees and can pick a specialization someone else named.
- I2 `all_skill_keys` totals do not change when specializations exist; the hero who holds one sees it
  in the panel (full and short list), the sheet, the /check autocomplete, and can roll it.
- I3 A hero can hold two languages, each with its own points from the right budgets; an occupation
  with one fixed Other Language gives occupation points to exactly the language chosen for that slot,
  and a second language takes interest points only.
- I4 The bare generic never gains points through any form or service call; the refusal names the
  suggestions.
- I5 An occupation with a fixed family skill cannot be finished until it is named; changing the named
  specialization refunds occupation points as any changed pick does.
- I6 Archetype points go to a specialization only when the archetype lists its family; Linguist's
  bonus die reaches "Language (French)"; a Lore specialization without the Lore talent warns (Pulp)
  and notes "uncommon" (standard 7e).
- I7 Labels: refused characters are refused with a message; a 25-character label is refused; a
  non-Latin label works and gets a stable key.
- I8 Migration 104 on a database at 103 with rows: additive, existing rows unchanged, lore's flag
  cleared; a fresh database; running twice.
- I9 Every new screen within Discord's limits in English, Chinese and bilingual mode; an English user
  sees no Chinese (a specialization label typed in Chinese is the player's own text and is exempt:
  say how your test treats it).

## Tests, docs, verification

- New tests in `tests/test_specializations.py`, driving services and the real views with mocked
  interactions (see tests/test_skills_panel.py, tests/test_arrangement.py, tests/test_discord_layer.py).
  Each invariant gets at least one test you saw fail before the change.
- Update existing tests whose expectations legitimately change, and list them.
- Full suite before you report: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider` (about
  125 seconds; 717 passed, 3669 subtests at HEAD). It must pass; give the result line.
- Docs: README.md (Investigators and Pulp sections), docs/PULP.md (a subsection "Specializations"
  under section 1 saying what the bot does, own words, page numbers for the suggestion lists; section 7
  for limits), docs/MANUAL_TESTING.md steps. No rulebook text: names, numbers and page references only.
- Every user-facing string in cocbot/i18n.py in English and Chinese, in one new block; refusals as
  `Msg` codes.

## Stop and report instead of continuing when

- the design above cannot be implemented as stated because a baseline entry is wrong (report the
  trace);
- a change needs a mechanism not named here (a new table, a cache, a background task, a change to how
  interactions are answered);
- a fix needs a second condition at the same decision point, or reopens something already closed;
- you are about to add a check, helper or tool nobody asked for;
- a tool you need is denied.

## Report (required fields)

1. `baseline`: path and the entry IDs relied on.
2. `baseline gaps`: mechanics you needed that it lacked, traced with file:line (material ones were
   reported at once).
3. Per design item D1 to D12: done / not done, files and functions, the tests that pin it.
4. `regime coverage`: behaviour for a standard 7e investigator, a Pulp hero, a finished investigator,
   and an investigator in a campaign.
5. `verification`: the suite result line; the invariant tests you saw fail before the change.
6. `UNCOVERED`: claims no test reaches.
7. Every denial, and every long-running job (what, how long, why it could not be split).

## Working rules

- Do not commit, do not push, do not start the bot (`run-bot.cmd`, entry points under `apps/`), do not
  read, print or list any `.env` file. Leave your work uncommitted in the working tree. Never edit
  migrations 100 to 103.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout of
  270000 ms or less. A job that truly needs longer is started in the background and polled in calls
  of 4:30 or less, and reported. Do not check or estimate the clock to pace yourself; the work is
  bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
- Working files are CRLF on this Windows clone (git autocrlf); keep each file's existing line endings.
