# Imperium Maledictum on Discord

This English bot records character sheets, tests, opposed results and Fate. Give it a separate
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

Back up the database and content together. Existing sheets refer to codes and names.
