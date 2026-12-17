# Review thread: the skills panel and the point forms

The change after 5b348d8. The owner found the Skill points screen showed occupation skills five at a
time, left out skills holding only archetype points and did not show the Credit Rating range, and chose
a single alphabetical list "like a full character sheet skills panel". While it was being reviewed he
reported, from the live bot, that the two spending modes did not seem to work and that values showed as
zero when a second budget's form was opened. Written by the dispatcher (Claude); read in three rounds.

| Reader | Brief | Report |
|---|---|---|
| z1, Claude Opus | `briefs/audit-z-skills-panel.md` | summarised below (not kept verbatim) |
| z2, GPT through the Codex CLI | the same brief | `audit-z2-gpt.md` |
| aa1, Claude Opus, closing | `briefs/audit-aa-skills-panel-closing.md` | summarised below |
| aa2, GPT through the Codex CLI, closing | the same brief | `audit-aa2-gpt.md` |
| ab1, Claude Opus, confirmation of the last changes | `briefs/audit-ab-point-forms-confirm.md` | summarised below |

## What the owner's report turned out to be

Reproduced by driving the forms against a temporary database:

| Finding | Outcome |
|---|---|
| The Archetype points form ignored the mode: in add mode, +10 on a skill holding 20 archetype points left it at 10 | Fixed: the form and its save follow the mode; its title names the mode |
| Every form field was labelled "{skill} · now N (base B)", N being that budget's points, so a skill at 51 read "now 0" on the Interest form | Fixed: fields read "Archaeology = 51 · interest 0"; single-skill forms carry the value in the title (found still missing by aa1 and aa2) |
| The forms' mode fell back to "set" whenever the screen was reached from another step, so +10 typed after a visit to Review became a total (found by aa2) | Fixed: the mode is remembered per player; a number typed with a sign while the forms set points is refused with an explanation |
| The mode button named the current mode and read like an action; "set totals" read like the skill's value | Reworded: "Forms set points · switch to add/remove" and the reverse; help text says points, not the skill's value |

## Findings on the panel

| Finding | By | Outcome |
|---|---|---|
| A talent's starting value (Mythos Knowledge: Cthulhu Mythos 10) shown as 0 in the full list | z2 | Fixed: untouched skills show the value the sheet holds |
| "Only skills with points" did not describe the short list, which also holds untouched occupation skills; the Key spoke of a base after every value | z2 | "Show fewer skills"; Key reworded |
| Ordinary rows up to 40 characters wide, the Credit Rating row most of all | z2 | Tighter rows (`20+30o+10i`); the range moved into the name column as `Credit (10-40)`; widths documented |
| "Max 99 per skill" shown to Pulp heroes, who have no cap (older than this change) | z2 | A Pulp help text without it |
| Fixed reserves cut the list short while the embed had room; Review stopped at three fields | z1, z2 | The list is packed after every other field is in the embed; more continuation fields |
| Skills whose derived base cannot be worked out were silently left out of the full list; later, the forms showed 0 where the panel showed `?` | z2, aa1, aa2 | Shown as `?` in the list and in the forms |
| `pack` returned a dash, reading as "no skills", when not even one line fitted, and a test pinned it | z1, z2 | It returns the count of skills not shown; test corrected |
| No test of the embed-room arithmetic | z1 | A long bilingual screen with a formula-choice occupation and points on every skill is tested for the limit and for every skill being listed or counted |
| In Chinese and bilingual mode the occupation mark looked like the no-mark dot | z1 | Three distinct marks outside English |
| Help text promised moving points "in one go" on a screen whose forms hold one skill, and said "any skill" although Cthulhu Mythos is excluded | aa2 | Reworded |
| A test of the Archetype form could not tell a set-mode parse from an add-mode one | aa1 | A case that differs between the two added |
| `docs/MANUAL_TESTING.md` and `docs/OCCUPATIONS.md` still named the old buttons and labels | aa1 | Updated |
| The Interest skills screen still showed a number where the list and the forms showed `?` | ab1 | Fixed and pinned |
| The sign check did not catch the full-width plus and minus a Chinese keyboard types | ab1 | Caught too |

Accepted and written into `docs/PULP.md` section 7: the list is a table in English and a plain list
otherwise; a row with points from all three budgets can wrap on a narrow phone; the full-list choice and
the mode last until the bot restarts; a very full screen ends its list with a count; Review does not
list a talent's starting value; the Interest skills list and its menu still stop at 25 skills (older).

## Checked and found sound

z1, z2: the numbers on every row against the creation check for both rulesets; every old field, button,
form and menu still present or replaced; Discord's limits over 4,728 catalogue renders and 480 stress
renders; 780 interactions each answered once; the toggle isolated between players. aa1, aa2: every
round-Z item closed; all three budgets in both modes with refunds, moves, overspending and junk input
over 603 interactions and 52,611 compared rows with no mismatch; 4,554 screens and 18,630 forms within
limits; English and Chinese strings agreeing.

Not checked by anyone: a real Discord client (phone wrapping, how the marks look in each font).

## Mutation checks (dispatcher)

In a scratch copy each of these made tests in `tests/test_skills_panel.py` fail: archetype-only skills
dropped; form marks ignored; the Credit Rating range dropped; rows unsorted; Review cut at 15; the full
list ignoring the ruleset; the toggle shared between players; `pack` losing its note or ignoring the
total; the menu total omitting archetype points; the Archetype form parsing or saving in set mode
whatever the mode; the mode not remembered, or shared between players; the sign guard off; the
single-skill title without the value; a label showing a budget's points as the skill's value; a
talent's stored value ignored; Pulp heroes told of the 99 cap.
