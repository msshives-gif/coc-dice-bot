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
  controls, and a pending row choice across a restart. A campaign writer also leaves a called Panic
  Check and a crew offer. A reader without campaigns leaves both pending.
- Back up the database and private file together before upgrade. The additive game
  migration `100_mosh_campaigns.sql` reserves one primary Warden, protects seated
  sheets from deletion and records crew offers. Keep the matching earlier file for a
  downgrade. **Restore the pre-upgrade pair before playing on older code.** The older
  reader can start offline with the new tables, but ignores campaign authority and
  lacks the concealed-result guard. Preserve the newer database separately for recovery.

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
  To enable buttons, add at most one optional field to the matching class. Use
  `crew_save` with a Save code for panic, `crew_stress` with a positive integer for
  failed, or `session_edge` set to true for panic_check. Retain the short response for
  manual use. The nearby penalty is a reminder before choosing signs, never inferred.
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
  With once, set either `close_stress` or `all_stress` for an offer to other players.
  For a condition without code that reacts to a nearby failed Save use `echo`.
  These amounts and crew_stress are integers from 1 to 100. Keep face assignments stable.
  The older format still loads. Without these fields use the reminders and track the
  effects manually. Existing uncoded conditions stay manual even after installing the
  optional data. Supply your own short wording.
  See PSG p. 21. Agree on suitable effects with the group before use.

## At the table

Use `/sheet name` to create a draft. Edit opens Details, Stats, Saves, Health and Wounds,
and Stress. Select Skills, Choose skill, an entry and Take. Review the scores and press
Finish. With no arguments `/sheet` lists your sheets. A number opens one, and adding
a name makes a copy. Owners edit and roll. Wardens have separate signed controls. Notes are private. Record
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
Use `/panic` for a separate check. Use the required button for a recorded call. `/rest` uses the lowest Save. Choose the circumstances for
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
  verdict, any Panic requirement and crew effects intact. If a ruling changes the
  verdict, finish any required Panic to unblock rolls. Ignore outstanding offers,
  withdraw mistaken calls and correct Panic and crew effects with the Warden.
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
  Check positions and roll extra dice by hand. A ship incident may call for individual
  Panic Checks. Resolve injuries, retirement and death at the table. The bot keeps
  the entered wound count even if a consequence lowers its maximum.

## Campaigns and Warden controls

Use `/help` and choose Campaigns. Current Wardens also see Running a campaign.

- `/campaign create` normally links this place. The creator is the primary Warden.
  Use `/campaign info` here for the roster and session number. The primary manages
  `/warden assistant`, `/warden channel`, `/warden rename` and `/warden end`.
  An assistant can run play and admit or remove players. Neither Warden plays a
  character in this campaign. Links can cover a channel, thread or forum.
- Finish a sheet and use `/campaign join` with its number. An invitation counts as
  approval. Otherwise a Warden opens `/warden panel`, selects a request and approves
  or denies it. `/warden invite` also approves a waiting application. Each player
  brings one character and a character plays in one campaign at a time.
  `/campaign leave` and `/warden remove` release the sheet unchanged. Ending archives
  the campaign, releases the cast, closes requests and unlinks its places.
- Inspect the cast with `/warden sheet`. It omits personal notes and private reminders.
  Use `/warden adjust` for a signed amount on a score, Stress or its floor, Health,
  Wounds or their maxima. For excess Stress select the relevant score in loss.
  `/warden condition` adds a public reminder or removes a non-private entry by number.
  Confirm the preview. In a linked place the notice names the signer and shows the
  change. Elsewhere only the Warden sees the receipt. The owner can always open
  Warden changes on their sheet. A member’s own acceptances appear under Your crew
  actions. Use the number after # in the Warden’s Conditions list for removal.
  Treat reminder text as public.
- In a linked place confirm `/warden panic`. The owner presses Panic Check required
  or its marked alternative. `/campaign required` reopens the first unanswered call
  here. `/warden waiting` lists each call number, owner, check and channel. Correct a
  mistaken call before it is rolled with `/warden withdraw` and that number. Confirm
  the signed preview. Only that unanswered Panic Check or Save closes. A taken offer
  stays taken. Other calls still need answers before another ordinary roll here. Resolve earlier roll choices first. Relink the original
  place to recover a call after unlinking. Leaving closes that character’s calls.
- Use `/rolls` for recent results in this place. You see your rolls and public rolls
  of your active campaign. Wardens also see its concealed checks. Supply a number
  to reopen a post privately. Anyone who can read this channel can read public results.
  `/warden test` rolls a cast member’s Stat or Save here. The notice and owner log
  identify the signer and sheet. Only current Wardens see the result until one presses
  Reveal here. Reveal is permanent even if the public post fails. Use Post again
  if needed. Reveal before ending or the concealed result stays inaccessible.
- For each numbered crew effect press **I am Close** or **Take crew effect** once for
  your own character. A Warden presses the same button, selects a member and confirms.
  Select a score first if the effect would exceed the cap. Acceptance signs the change
  or creates a required Save for its owner. On a Save choose the signs and enter
  a relevant learned skill by name or code, or leave it blank. Use `/campaign required`
  to see learned skills. For a fixed bonus enter its value and public source together.
  Submit to roll. Closing the form leaves the call pending. Ignored offers do nothing and
  send no reminders. They remain available across restarts and sessions on the
  original linked post. Only other characters present when offered qualify. A departure
  closes that character’s offers as source and recipient, including on rejoining.
  Ending closes all offers. A condition must still be present to take its offer.
- Start each session once with `/warden session` and Confirm. An eligible player uses
  session_edge on `/panic` or **Class [+]** on a required Panic Check. Reopen the
  question or roll for fresh controls after a reset. Check availability on the sheet.

### How we read campaign play

- PSG pp. 18–21 and WOM pp. 23, 32–34, 38. The Warden judges risk, calls Saves for
  threats and decides extra Stress or relief. Use ordinary public rolls and signed
  adjustments. There is no assumed rate of discretionary relief. Failed critical
  checks already require Panic. A separate call adds a check, including for a witness
  or ship incident. A player may initiate a separate check too.
- WOM pp. 25, 31 and PSG p. 29. Prefer open rolls and keep the result. A concealed
  check is a table option. No sheet change or follow-up can disclose its outcome.
  Settle Stress, loss, class and crew effects and critical Panic manually even after
  reveal. The separate covered death procedure is outside this tool.
- PSG pp. 4–5, 19–21, 30–31. The table judges friendship and range at the event.
  Close is roughly a short dash or throw. Adjacent has its own band. Agree how to
  count it. The bot has no map. A failed Panic Check can offer a Save to each Close
  friendly player once, even with multiple draws. A specific failed Save can instead
  offer Stress to those allies. For a nearby class penalty mark disadvantage on the
  affected Save before rolling. It has no separate cost to accept. Rest counts as a
  Save for a general response. Decide class effects tied to its underlying score by hand.
- PSG pp. 18–19, 22. A required Save uses the same learned skill, suspension,
  fixed benefit and verdict checks as a self-started one. Agree relevance before rolling.
- PSG pp. 4, 21, 25. Training can add another class response. A learned skill alone
  does not establish the character’s training history. On failed Panic the post names
  the possible additional response. If acquired, have each affected friendly player
  who was Close make the named Save with `/test`. Record training by hand.
- PSG p. 21. Keep the roller’s stated cost separate from offers to Close crew.
  A whole-crew cost reaches the other players regardless of distance. Decide the
  roller’s share manually at that draw, before later relief. Account for the Stress
  cap and any score loss at that point. Apply each draw once, independent of its timer.
  On a failed Save offer the reactive cost to Close holders of the matching condition.
  For duplicate conditions use one offer per holder and settle stacking by hand.
  Any original instance keeps the offer valid. A new instance cannot revive it.
  If an older offer tied to one instance lapses, handle any remaining cost manually.
  For a new or returning arrival check active timers, Saves and Stress manually.
  A roster change cannot establish a fictional arrival. Track time away yourself.
- PSG pp. 4–5, 18 and WOM p. 52. Count only explicit session uses on linked cast
  checks. A general advantage might have another source. Track unlinked and off-bot
  uses manually. A new session refreshes eligibility without assuming survival,
  advancing High Score, clearing conditions or resting anyone. Track survival by hand.
  Optional difficulty rules, guided creation, combat and medical care remain outside play.
