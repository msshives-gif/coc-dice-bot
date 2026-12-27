# Mothership on Discord

Unofficial fan tool. Not affiliated with Tuesday Knight Games.

This English installation is for First Edition. Use a separate Discord application and
database. The code is public. The operator supplies the game data privately from their
own books. Do not distribute the content file or put it in source control.

## Setup

Install the project dependencies. Invite the application with slash commands, channel
and thread posting, message history and embeds enabled. Work from the checkout root.

- For testing, put the test application's token in DISCORD_TOKEN and its numeric ID in
  MOSH_APPLICATION_ID, one KEY=value per line in a private UTF-8 file named
  `mosh.test.settings`. Remove any inherited DISCORD_TOKEN. Separately set
  `MOSH_TEST_BOT_ID` in the environment to the test application's numeric bot ID
  from the Discord Developer Portal. It must match MOSH_APPLICATION_ID in the file.
  Put the content file at
  `mosh-test-data/mosh-content.json`. Run `python scripts/run_test_bot.py --game mosh`.
  The test database defaults to `mosh-test-data/test.sqlite3`. Use one process per token.
- A separate installation uses `mosh.settings`, `mosh-data/mosh-content.json` and
  `mosh-data/mosh.sqlite3`. Its launcher is `python -m apps.mosh_bot.main`.
  Keep any MOSH_DB_PATH override inside that installation's data directory.
  To use a different content file, set MOSH_CONTENT_FILE in the installation's settings.
  Relative paths start in its data directory. The file must be separate from the first
  installation's private files.
  The launcher checks content before login. Bootstrap checks the migration identity and
  validates saved references before command sync. Never rehearse an upgrade by connecting.
- The [invented fixture](../tests/mosh_fixture.json) demonstrates the format and can
  exercise the screens offline. Its names, effects and thresholds are examples.
  Replace the entire fixture for play. Run `python tools/proof/record_all.py . .replay/mosh --game mosh`
  with a new output directory to check the offline cases.
- The offline cross-version check uses [mosh_screens.py](../tests/mosh_screens.py)
  when both trees provide it. It carries finished sheets, pending loss and required Panic
  controls, and a pending row choice across a restart. Against a release without this
  script it skips this game. Use two copies of the current tree for the first rehearsal.

## Private data

Use a UTF-8 JSON object. Follow the fixture for required members. Keep codes stable and
use trimmed single-line labels. The validator reports zero-based indices. A duplicate or
unknown field stops startup. Back up database and data file together.

- `stats` and `saves` are lists of code and name pairs. Each list fits one form.
  Keep names and codes distinct across both lists. Use a lowercase letter followed by
  lowercase letters, digits or underscores. Reserve rest and panic for the commands.
  A new score is allowed at startup. Owners can repair finished sheets in Edit without
  another Finish step. A missing score blocks a roll or a pending choice until entered.
- `classes` accepts a name or an object with name and an optional trigger/response pair.
  Use panic for a failed Panic Check, panic_check for a check or the requirement to make one,
  failed:<code> for failure on a specific Save or nearby:<code> for a conditional reminder
  to someone making that Save near a member of the class. Use the Save code in both cases.
- `skills` lists objects with code, name, tier and integer bonus.
  The operator enters finished scores, including any class adjustments. See PSG pp. 4–5, 22–23.
- `rules` contains failure (start of the automatic failure band), minimum (starting
  Stress and floor), cap (also the Panic die size) and stress_gain (failure cost).
  Include recovery with a Save code in save and the qualifying length in hours.
  See PSG pp. 5, 18–21.
- `panic` has one object per face, in order. Set face, name and the applicable effects.
  stress adds points, relief gives the die size to subtract, minimum raises the floor,
  wounds lowers Maximum Wounds and extra adds direct table draws. condition is a lasting
  entry. Its optional code is reverse, panic_minus, rest_minus or mute. Without a code
  the post names the reminder for manual handling. manual names a step for the table.
  Put a one-time crew instruction in the optional once field. Keep manual limited
  to the ongoing effect when a timer is present. For rolled durations supply duration
  with dice (count), sides and unit, plus manual.
  For fixed durations use timed set to true and include the length in manual.
  Supply your own short wording.
  See PSG p. 21. Agree on suitable effects with the group before use.

## At the table

Use `/sheet name` to create a draft. Edit opens Details, Stats, Saves, Health and Wounds,
and Stress. Select Skills, Choose skill, an entry and Take. Review the scores and press
Finish. With no arguments `/sheet` lists your sheets. A number opens one, and adding
a name makes a copy. Only the owner can edit or roll. Notes are private. Record
class adjustments and check skill prerequisites by hand. In Conditions use Add reminder
for a private note and Remove to end an effect. When a condition suspends a skill bonus,
select that skill under Skills and press Suspend bonus. Until the first choice is made,
roll without a skill. For a repeat, ask the Warden whether to select the same skill or
a different one. Use Suspend bonus again to record that choice.
The editor accepts scores from −99,999,999 through 99,999,999. This reserves room for
a sign in the form. The books give no lower limit. A loss outside the range stops for
a check with the Warden. Typed Maximum Wounds cannot be negative.

Use `/test` with a sheet score and optionally one learned skill. Omit the sheet number
when you own just one sheet. The result is public. `/rolls` lists recent rolls here.
Give a number to reopen the post privately, including outstanding buttons.
Choose loss opens the score choices. Resolve this before Panic. Press Panic required
or its marked variant on the same post. For each relief roll choose Relief, Relief [+]
or Relief [−] before the dice are thrown. The row changes wait for these choices.
Use `/panic` for a separate check, including one the Warden requests. `/rest` uses the lowest Save. Choose the circumstances for
each roll at the table. Finish required actions before rolling again. A pending choice
blocks the next roll by that sheet in the same channel. Other channels remain usable
if the original room disappears. Resolve any inaccessible result by hand.

## How we read the rules

PSG refers to the Player’s Survival Guide and WOM to the Warden’s Operations Manual.

- PSG pp. 17–19, 22–23. Compare strictly, after a relevant skill bonus.
  Fixed outcomes override the comparison. Matching digits make the result critical.
  On /test and /rest enter bonus and reason together only for an explicit fixed benefit
  (e.g. PSG p. 11 for Rest). The reason is public. The input limits are 1–999 points
  and 60 characters. The bot trims spaces. Use letters, numbers, spaces, hyphens and
  apostrophes so the reason cannot imitate a link, mention or part of the result.
  There is no general free modifier. Settle exceptions by hand.
- PSG pp. 19–20, 22. Treat each sign as present or absent. Opposite signs cancel.
  Compare outcome ranks before comparing relief. On equally ranked successful Rest
  dice, use greater relief for advantage and less for disadvantage. Otherwise keep
  the first tied die. For tied lowest Saves show the first listed. Both dice stay on file.
  We allow a relevant learned skill on Rest under the general Save rule on pp. 19 and 22.
  Apply it after selecting the lowest Save. On the first qualifying rest each day use
  /test separately for the Health Save named on the post. On success edit Health up
  to its maximum. Leave Wounds alone. Track elapsed time and eligibility by hand.
- PSG pp. 5, 18, 20, 37 and WOM pp. 34, 52. Examples allow discretionary Stress.
  Use automatic failure Stress. Optional settings are out. Undo Stress reverses the
  failure charge and any chosen loss before later sheet events or rolls. It leaves the
  verdict and the Panic requirement intact.
- PSG pp. 20–21. Charge failure once, including failed Rest. Respect Minimum Stress on
  reductions. Raising the floor lifts current Stress when necessary. If the proposed
  floor exceeds the cap the post asks the Warden to settle that increase manually.
  The player selects the relevant score for overflow. No extra failure charge for Panic.
- PSG p. 21. Use current Stress at the press. Equality triggers the row. The selected
  Panic die identifies the row directly. Escaping beats any row. When both dice fail
  differently, agree with the Warden which effect is better or worse and press that row.
  Extra table draws bypass the comparison. Resolve children in order before the parent.
  After five draws, complete any outstanding draws and deferred parents manually as
  the post directs. An excess incurred before relief still costs a score point.
  Decide separately whether a standing sign applies to relief. Keep the larger amount
  for [+] or smaller for [−]. The post lists the draws and previews their effects
  in resolution order. Check which signs are in force at the current relief step.
  Each press shows the die and the next outstanding choice. At the cutoff resolve
  each remaining draw fully and raise the floor at the indicated points.
- PSG pp. 19, 21, 32.3. A sign on Panic can have a narrower scope than a standing
  effect. The bot rolls each extra draw and each duration once and shows the dice.
  The table decides separately which of these rolls take a sign. Where needed roll
  a second result manually, agree on the better or worse outcome and correct the
  sheet or reminder. Duration dice use the specified count and sum.
- PSG p. 21. Apply a one-time crew cost once per draw. Keep only the continuing
  effect and duration in the timer. Reading a later post incurs no new crew cost.
- PSG pp. 21–22. The text leaves repeated skill choices open. Existing suspensions
  still give zero during a repeat ruling. Each entry expires separately. Identical
  explanations appear once. A retired effect code falls back to a manual reminder,
  while an owner's private reminders stay private.
- PSG pp. 4–5, 20. Before marking Rest signs, agree whether the class response for
  the lowest Save applies. The post flags that decision for a matching class or a
  possible nearby effect. The bot does not apply the response.
- PSG pp. 4–5, 19–21. Apply reverse to successful doubles before choosing a die,
  including the fixed success. Apply panic_minus and rest_minus on the matching rolls
  before cancelling signs. A skill selected for mute contributes zero until removal.
  Other conditions and timers prompt action by name. Remove entries as they expire.
  Check proximity, class responses, limited uses, crew effects and extra rolls by hand.
  A ship incident requiring Panic needs individual checks.
  Resolve injuries, retirement and death at the table. The bot keeps the entered wound
  count even if a consequence lowers its maximum. No campaign membership, signed
  Warden changes, guided creation, fights, medical care or session tracking here.
