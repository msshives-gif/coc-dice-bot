# Imperium Maledictum on Discord

This English bot records character sheets, tests, opposed results, Fate, wounds, Critical
Wounds and conditions. Give it a separate
Discord application and invite that bot with slash commands enabled and the Send Messages
and Send Messages in Threads permissions. Install the project's Python dependencies.
Work from the repository root.

1. Create a private UTF-8 file named `im.settings` here. Use one `KEY=value` per line.
   Put the application's bot token in `DISCORD_TOKEN` and its numeric application ID in
   `IM_APPLICATION_ID`. Remove any inherited `DISCORD_TOKEN` before launching.
2. Write `im-data/im-content.json` from your copies of the rulebooks. This private file
   is not distributed. To store it elsewhere set `IM_CONTENT_FILE` in the settings file
   to an absolute path or a path relative to `im-data`.
3. Run `python -m apps.im_bot.main`. The bot checks the settings and content, verifies
   its identity, prepares `im-data/im.sqlite3` and registers commands. Use `/help` in Discord.

## Content format

Follow [the invented example](../tests/im_fixture.json) for the UTF-8 JSON object.
Replace its sample data before play. Keep names unique within each list, ignoring case.
Leave colons out of characteristic, skill and specialisation names and short codes.
Use single lines without surrounding spaces. Unknown or duplicate fields stop startup.

- `characteristics` holds nine objects with `name` and `short`, like Spark and Sp.
- Each object in `skills` has a `name`, the short code in `characteristic`, and a `kind`
  of `ordinary`, `attack` or `manifesting`. Its `specialisations` array can be empty.
  Entries need a name and a boolean `subject` for whether to specify a topic.
  Both levels need boolean `restricted` and a `requirement` string, empty if unrestricted.
  Use up to 32 characters per name. Keep skill names distinct from characteristic names and codes.
- In `difficulties`, give each name an integer `modifier` from −1000 through 1000 and
  a boolean `default`. Choose one default, like Cloudy in the example.
- In `bands`, give each name a boolean `passed` and inclusive `min` and `max` bounds on
  the magnitude of SL. Cover zero upwards exactly once per outcome. End each scale with
  `null` for the upper bound.
- `starting_fate` is a nonnegative integer. In `uses`, each name needs a `cost`
  of `spend` or `burn` and a short `reminder` for the player. Discord accepts up to
  25 uses and 25 difficulties. Put general cost notes in `reminders`, an array of
  strings that share 2,200 characters including bullets and line breaks.

Wounds and their tables (core book pp. 211, 214–219, 355–361) need six more entries.
A file without them stops startup with the first one missing, so replace the file and the
code together.

- `wound_scores` names, by short code, the characteristic for each of `strength`,
  `toughness`, `willpower`, `perception` and `agility`. The bot works out Maximum Wounds,
  the Critical Wound allowance and Initiative from their bonuses.
- `wound_notes` holds four short lines in your own words: `maximum` (what being at
  Maximum Wounds means), `dying`, `deadly` (a fatal table row) and `treatment` (shown
  beside every treatment, for how its difficulty changes outside combat).
- `hit_locations`: up to 25 objects with a `name`, the Critical Wound `table` it uses and
  the `units` digits (0–9) that strike it. Every digit appears exactly once; 0 stands for 10.
- `critical_wounds`: one object per table row, with a unique `id`, its `table`, an
  inclusive `min` and `max` severity (`null` for each table's open last row, rows covering
  1 upwards exactly once), a `name`, `effects` and `treatment` summaries, the booleans
  `needs_treatment` (false when the row needs none, so it never counts towards Dying) and
  `deadly`, a `further` line (empty, or what any further Damage to that place does while
  the wound is untreated), and `conditions`: the ones the row gives without a test, each a
  `name`, a `grade` (its step, from 1) and `until` (empty for the condition's usual duration).
- `conditions`: up to 25 objects with a `name`, one to three `steps` (each a `label` and an
  `effect`), the usual `until` and how `removal` works. Gaining a condition again takes the
  next step; the last step stays where it is.
  `at_maximum` is empty, or a line for a condition that changes once it has pushed someone
  past the maximum. The bot shows it on such a hit and asks before healing at the maximum.
- `fumbles`: rows with an inclusive `min` and `max`, a `name` and an `effect`. Together they
  cover every roll of a d10 exactly once.

## Wounds at the table

- `/wound damage` takes damage already reduced by Armour. Wounds stop at the maximum;
  the rest is the excess and brings one Critical Wound with a severity of 1d10 plus the
  excess, as does `critical_hit` below the maximum. Leave out the location and the bot rolls
  it. For a Critical Hit, settle the location before subtracting Armour and pass it in. The
  post lists the row, its treatment, the conditions it added, and whether the character is at
  Maximum Wounds or Dying (more untreated Critical Wounds than the allowance).
- With a score behind the maximum blank, the bot refuses damage and names the score. If
  Wounds end up above the maximum, because a score dropped, the sheet says so and the next hit
  counts from the maximum.
- When an untreated wound says what further Damage to its place does, the post repeats it and
  rolls no Severity for that hit. The GM resolves it.
- A pulled blow never brings a Critical Wound (p. 215). Set Wounds under Edit instead.
- `/wound critical` rolls one directly, for a fall or a Critical Hit without damage.
- `/wound heal` records healing worked out at the table. `/wound treat` marks a successful
  treatment and names the conditions from that wound still on the sheet; remove the ones it ended.
- `/condition add` gains a condition, and again takes the next step. An earlier source and
  duration are kept; if the durations differ, both stay and the GM decides. `/condition remove`
  takes it off. `/fumble` rolls the Fumble table and records nothing on a sheet.
- The last sheet page, Wounds, shows the totals and lists Critical Wounds and conditions.
  Its buttons open each list to add, edit or remove a row by hand, mark a wound treated or
  gain a condition again. A Critical Wound typed by hand lists the conditions its row gives
  without adding them, since they may already be on the sheet.
- The bot does the arithmetic and the bookkeeping. What a result means at the table, and
  when a Dying character dies, stays with the GM.

Back up the database and content together. Existing sheets refer to codes and names.
