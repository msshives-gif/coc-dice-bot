# Review thread: "Rearrange rolls"

The change after 05856cb that lets a player place the numbers the bot rolled on the characteristics,
with the owner's limit (`docs/PULP.md`, "Rearranging rolled characteristics"). It was written by the
dispatcher (Claude), read by two reviewers who did not see each other's findings, fixed, and read
once more.

| Reader | Brief | Report |
|---|---|---|
| x1, Claude Opus | `briefs/audit-x-rearrange.md` | summarised below (not kept verbatim) |
| x2, GPT through the Codex CLI | the same brief | `audit-x2-gpt.md` |
| y1, Claude Opus, closing read after the fixes | `briefs/audit-y-rearrange-closing.md` | summarised below (not kept verbatim) |

## How the rule was chosen

The first design judged one trade at a time: a number rolled on stronger dice could not move to a
weaker-dice slot holding a lower number. A search over small cases showed three such trades put a
2D6+6 roll among the 3D6 characteristics for a lower roll, so the finished arrangement is judged
instead: for each rank of dice below the top one, the group on those dice or weaker, sorted, against
its rolls, sorted. With two ranks this is the only reading that survived; with the Pulp core as a third
rank, three candidate readings differed in corner cases and the cumulative one was kept (the core
never ends below its roll; exchanges may chain through a 3D6 roll).

## Findings

| Finding | By | Outcome |
|---|---|---|
| The docs and the screen described the limit slot by slot ("a stronger-dice roll moves down only in place of a roll at least as high"), which the code does not enforce: which slot of a group holds a number never matters. Accepted examples: SIZ's 55 on a 3D6 characteristic that rolled 30 after another gave its 80; a Pulp core roll reaching SIZ by way of a 3D6 roll that became the core | x1, x2 | Wording rewritten in group and trade terms in the module docstring, five strings (both languages), `docs/PULP.md` and the README. Both examples are written into `docs/PULP.md` and pinned as allowed. Whether groups or single slots are meant is put to the owner |
| No independent statement of the rule in the tests: the pairing search rebuilt the same groups | x1 | New test compares the code with what single trades can reach (same dice trade freely; across dice the weaker side gives up at least what it gets) over every arrangement of three sets of rolls. x2 had run the same comparison over 814,380 arrangements and y1 over 160 more sets, with no disagreement |
| A refusal test accepted any exception | x1 | Asserts the refusal code |
| The refusal text and the docs said rearranging ends "until the next roll", but putting the rolled numbers or the core back restores it | x1, x2 | Texts corrected. A core moved away and back stays pending on the Archetype step: recorded in section 7 |
| Two open screens on one draft: saving the second overwrites what the first saved | x2 | Accepted limit, section 7. The result is always an allowed arrangement |
| A mapping with one characteristic under two spellings was accepted by the service | x2 | Refused and pinned |
| If the process stops between a migration's own COMMIT and the runner recording it, the next start fails on a duplicate column | x1, x2 | Not changed: the runner works this way for every SQL migration, 100 included |
| "Taken together ... better numbers" is false in ordinary reading for a refusal where the group's total falls | y1 | Wording changed to the exchange statement and the entry-by-entry comparison; pinned with y1's case |
| "Typing a number over a roll ends rearranging" was too strong: typing the rolled numbers in another order keeps it | y1 | Texts say "a number that was not rolled" |
| "The tests check that the two statements agree" overstated three sets of rolls | y1 | Reworded |

## Checked and found sound

x1 and x2: every path that writes characteristics, the core or the ruleset; stale and forged screens
(the service re-reads the record and judges again; nothing is written on a refusal; another user gets
"not found"); the editor's rows and every Discord limit over 900 rendered screens; migration 101 on a
database at version 100 with rows, on a fresh one, and run twice; SIZ, INT and EDU never ending below
40; the Pulp core refusal text being right whenever it is shown. y1: the trade statement equals the
code; the fix-round items are done; English and Chinese say the same thing.

Not checked by anyone: the screen in a real Discord client, and the live database.

## Mutation checks (dispatcher)

In a scratch copy, each of these made tests in `tests/test_arrangement.py` fail: a tolerance of 5 in
the comparison; judging only the 3D6 group; the service skipping the rule; the record ignoring a moved
core; Save left enabled on a refused arrangement; the record ignoring typed values; a core re-roll
keeping the record; a finished investigator allowed.

Full suite after the last change: see the commit message.
