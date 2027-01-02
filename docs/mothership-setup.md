# Mothership on Discord

Unofficial fan tool. Not affiliated with Tuesday Knight Games.

This English installation is for First Edition. Use a separate Discord application and
database. The code is public. The operator supplies the game data privately from their
own books. Do not distribute the content file or put it in source control.

## Archiving and giving a character

Ask the host to move a character, including if you lose access to the old account.
Giving a sheet in Discord is optional and off unless the host switches it on.
For a campaign seat, the receiver must also belong to a server linked to the campaign if it has one.
If a deleted channel prevents someone from settling a task or roll, ask the host for help.

Open `/sheet` for live sheets. **Every category** marks archived sheets.
Choose **Manage sheets** or pick from the list. **Archive**
clears selections, pending joins and offers. **Restore** under **Archived** brings
back a sheet with its previous status. Drafts stay drafts. To restore or receive
a character you need fewer than 100 live sheets. Names can repeat. You can delete
a live or archived sheet outside a cast. Cards and other made records stay with
their maker. Leave the campaign or ask the Warden to remove you before archiving.
Settle pending rolls and attacks and close any shared build before archiving.

If enabled, choose **Give** on your sheet’s card in a server channel and pick another member.
The channel sees both accounts and the sheet name. Each sheet has one offer. A new
offer replaces it. Changing the sheet cancels it. Use **Offers sent** in the sheet
list to withdraw even if the public post is missing. The recipient has seven days.
From the post or the sheet list they can decline or choose **Accept**, review the
details privately and press **Confirm transfer**. If the sheet changes, the owner
can offer it again. If the other terms change, press **Accept** to review them again.
Finish pending rolls, attacks and shared creation before moving. Bots cannot receive
sheets. The recipient must still belong to the original server when they confirm.
If the post fails, use **Offers waiting** on the recipient’s sheet list.
For a seat on another server, check access with the Warden first. Server membership
does not guarantee access to individual channels.

A sheet without a seat needs no invitation. For a seat, use the sheet’s campaign
number from the giver’s private reply. Ask that campaign’s Warden or assistant to
deny only the recipient’s pending join request there, if any, or the invitation
command will approve it. Then have them run `/warden invite player:@player` in that
campaign’s channel or add `campaign:<number>` with the sheet’s campaign number.
Anyone returning after leaving, removal or denial needs a fresh invitation.
A Warden, assistant or active player in that campaign cannot take the seat.

The invitation must still be open at **Confirm transfer**. If it was withdrawn,
the recipient can press **Accept** on the same open offer after a new invitation.
Taking the seat uses the invitation. The recipient keeps any existing selection
in each scope. Other selections follow the sheet. Pending joins close.
Settle open decisions before archiving or giving. Before confirmation the
private review lists questions that will move or close. Other unresolved
personal work blocks the change. Make any required Panic throw in the original channel. Guided drafts keep
their saved choices.
Past events, rolls, posts and roll codes stay with their original accounts.
After a transfer the bot tries to DM the previous owner and to notify the Warden
and previous owner in linked channels. The sheet list shows the latest settled
offer. The Warden panel shows the five latest moves, including host moves.
Host moves stay in the campaign event log without a DM or a channel post.

Release a sealed Death Save first. Open crew checks and ship berths follow the character.
The new player takes over the hiring player's cards and control, even for dismissed
or dead contractors. A separate controller keeps that role. The receipt lists serving
hires and open quotes only at the table whose seat moves. The receiver needs
a current seat at a card's table to use the inherited rights.

## Setup

Install the project dependencies. Invite the application with slash commands, channel
and thread posting, message history and embeds enabled. Work from the checkout root.

- For [shared testing](TEST_BOT.md), include `mosh` in `GAMES`. Put the content file
  at `mosh-test-data/mosh-content.json`. Stop the previous test copy and run
  `python scripts/run_test_bot.py --universal`.
  The test database defaults to `mosh-test-data/test.sqlite3`. Use one process per token.
- For live play, set `MOSH_APPLICATION_ID` in `mosh.settings` to the live application's
  numeric ID. Run `python scripts/set_token.py mosh` and paste the token at the hidden
  prompt. Restart the service after rotating a token. The live bot uses `mosh-data/mosh-content.json` and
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
  Check and a crew offer. A reader without campaigns leaves both pending. A combat
  writer leaves a damage confirmation. A combat reader checks that two presses
  across the restart produce one Wound. Pressing it in the previous release makes
  the question stale without applying damage.
- Back up the database and private file together before upgrade. The additive game
  migration `100_mosh_campaigns.sql` reserves one primary Warden, protects seated
  sheets from deletion and records crew offers. Keep the matching earlier file for a
  downgrade. **Restore the pre-upgrade pair before playing on older code.** The older
  reader can start offline with the new tables, but ignores campaign authority and
  lacks the concealed-result guard. Preserve the newer database separately for recovery.

- Combat uses the additive game migration `101_mosh_combat.sql`. Install the extended
  private file for combat. Earlier content remains valid on a database without saved
  gear or injury records. On rollback to the campaign release use its content file.
  It can open the migrated database offline and ignores the new tables. It cannot
  settle combat choices, show weapon use or copy the new sheet parts. Preserve the
  newer pair and restore the pre-upgrade backup before resuming older play.

- Care uses the additive game migration `102_mosh_care.sql`. Install the extended
  file with this release. Earlier files still load and support daily recovery. The
  mixed-version check carries an open patient offer and campaign oxygen. Older code
  with its own content can open the migrated database but ignores both and treats
  new reminder codes as manual. Restore the pre-upgrade database and content
  together before playing on older code. Retain the newer pair for recovery.

- Guided entry uses the additive migration `103_mosh_creation.sql`. Back up the
  database and matching content before upgrading. Install the extended private
  file to enable the wizard. With older files use `/sheet name` for typed entry.
  Changes to the starting tables, classes, scores, skills, starting Stress or
  gear profiles can pause an open draft. The operator can restore matching
  content. If the sheet itself changed, check the matching backup first.
  **Switch to typed entry** keeps existing sheet values. With creation tables
  installed, **Start guided again** offers a fresh draft under the working name.
  Check the discarded answers and rolls before confirming either choice. Cancel
  keeps the draft. The journal retains past throws.

  On rollback the previous release with its own file sees a plain unfinished
  sheet and ignores the guided answers. Deleting it loses the draft. An edit
  pauses the guide on return. A sheet finished by hand stays playable and
  editable even if an unused draft remains. Preserve the newer pair and restore
  the pre-upgrade pair before playing on older code.

- Covered saves and horror cards use `104_mosh_death_and_horrors.sql`. It adds
  three tables. Shared migration 019 expands the visibility constraint on saved
  rolls. Take a matching backup first. Complete pending saves before unlinking a
  channel, retiring a sheet or ending a campaign. For rollback keep the newer pair
  separately and restore the pre-upgrade database and private file together.
  Older code cannot check a covered roll and admits the roller to its private
  reader. Do not use it with these saves, even those already opened.

- Credits and downtime use `105_mosh_downtime.sql` and `106_mosh_debt_relief.sql`. Back up the database and
  private file together. Install the extended content, then bootstrap once.
  Older files still support the ledger, debt and session counts. Install the
  matching tables before starting a course or booking. Keep them while work
  is open. Never resume older play on the upgraded database. The earlier
  reader can open it offline but cannot preserve pending work on copies or
  protect the part of the Stress floor due to debt. Save the newer pair
  separately and restore the pre-upgrade pair before rolling back.

- Contractor cards use `107_mosh_contractors.sql` and `108_mosh_contract_terms.sql`. Back up
  content and database together. An older reader leaves a pending wage quote
  untouched but cannot administer cards. Restore the earlier pair before play.

- Migration 110 was retired before release. Reserve it even on a fresh installation.
  Start subsequent game migrations at 111 so an old test database cannot skip a step.

### Changes to existing screens

- Sheet values now show line markers such as headings and numbered lists as plain text.
- Gear and weapon names break Discord tags and escape link brackets so they display as text.
- The ship page now lists and counts people aboard using only results the viewer can read.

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
  manual use. For a panic trigger, optional training names the skill code that
  can lead to that response later. The nearby penalty is a reminder before choosing signs, never inferred.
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

### Optional Death Save data

For PSG p. 29 use the optional top-level `death` list. Enter ten codes in order,
starting with face zero. Use `wake`, `dying`, `coma` or `dead` for each entry.
`tests/mosh_death_fixture.json` is a deliberately invented example of that list.
Use your book for the actual mapping. Without the list, settle new saves by hand.
The face and outcome of an existing roll stay together across content changes.

### Optional creation data

Use the fixture's `creation` object as a shape example. Install combat profiles too.
The three pools `stats`, `saves` and `health` each supply dice, sides and add.
For `credits` supply dice, sides and the two multipliers kit and cash.
List the three `tiers` in ascending order. In `prerequisites` give every skill
above the first tier a list of alternative codes from the preceding tier.
Enter the arrows from the character sheet, including every incoming alternative.

Give each class one row in `creation.classes` using its existing name and response.
Use `adjust` for fixed changes by score code, `choice` for a signed change to
one Stat (zero for none), `wounds` for the final maximum and `fixed` for granted
skill codes. Each alternative in `routes` lists zero-based tier indices. Use
different counts for each alternative so that a set of ticks identifies one
path. The order of the ticks does not matter. Each path needs a legal finish.

Each class's `loadouts` has one row per face in order from 0 through 9. Include
face, armour, weapons and note. Use a profile name for armour, or name and ap
for clothing without a profile. Each weapon has a profile name and optionally
loaded for a smaller initial magazine. Put quantities, loose items and special
instructions in note (up to 100 characters). Supply `trinkets` and `patches`
as separate ordered lists of face and name from 0 through 99. Limit each label
to 65 characters. Use short descriptions of your own.

## Official sheets

Keep the publisher’s files and the field map private. Use separate copies in each
installation’s data folder. The default is `mosh-data` for the service and
`mosh-test-data` for the test application. If you moved the data folder, use that
folder instead. The advanced character sheet is not fillable. Contractors have no
publisher sheet. Horror cards stay in Discord.

1. Save the basic fillable character sheet as `character.pdf` and the fillable ship
   manifest as `ship.pdf` in that folder. Use the original blank editions.
2. Back up the installation’s private `mosh-content.json`. If you set
   `MOSH_CONTENT_FILE`, use that file instead. Relative filenames start in the data
   folder. Merge the top-level `sheet_forms` member of the operator’s private
   `mosh-sheet-forms.json` into that content object alongside `stats` and `skills`.
   Keep the other members. The bot does not load a separate map file.
3. Check the bindings against **this installation’s** catalogue. Each of
   `character` and `ship` is a list with one entry per field, including exclusions.
   Each entry gives the exact `field`, its `kind` and an ordered list of record
   `keys`. See the invented example in `tests/mosh_fixture.json`. Use `text` or
   `check`, with `score:<code>` for scores and `skill:<code>` for skills. Replace
   ambiguous or unmatched labels with the local code. Use `group`, `list`,
   `omit_check` or `omit_text` with no keys for unsupported controls.
   Include both `debtors` and `contribution` to preserve earlier adjustments.
   - A `radio` entry has one key and a `choices` list. Pair each unique PDF `state`
     (including its leading slash) with its `value`, a local class name or the string
     "1" or "0" for the transponder. Check each button’s position against the page.
     Use `career` for class and `class_response` and `class_skills` for the repeats.
   - Declare `preset` only for a known sample in the original blank. Supply the
     exact text including spaces, true for a checked box or the selected radio
     state. See the invented `printed()` map in `tests/mosh_sheet_form.py`.
     Bind the full `damage:1` through `damage:9` track together with `mdmg`.
4. From the checkout, with the service interpreter and pypdf installed, run
   `python -m moshbot.sheet_forms` for the defaults, or
   `python -m moshbot.sheet_forms --folder mosh-test-data` for the test installation.
   For a custom installation, pass `--folder` with the data directory and
   `--content` with the chosen content filename. The check uses these arguments
   directly. Expect 69 fields, three radio groups and one preset for the character,
   and 38 fields, one radio group and nine presets for the ship. The check verifies
   the choices and presets and clears a copy in memory. Correct any mismatch
   before restarting. Replace the old map when upgrading. A missing or invalid binding
   disables the affected form. Other commands still use the core catalogue.

Install the ship data as well for ship commands. Start with an export and use a
viewer that preserves the form structure when saving. Exports clear or replace
samples. Imports handle matching values like other entries and flag them for
review in the private report. Keep each text or check box as a single widget
and each radio group with its original buttons and states. Flattening or
renaming fields can make a file unreadable here. A reprint may need a revised map. Upload only
a copy you are comfortable leaving on Discord. The bot accepts files up to 1 MiB
and values up to 2,048 characters per box. It keeps the values needed for a
confirmation, never the uploaded PDF. Long private reports include the full
review in `Review.txt` next to the controls.

- Use `/pdf export` for your own draft or finished character. Give `sheet` if you
  have several. The file and any overflow notes arrive privately.
- Attach a basic sheet with `/pdf import file:` to make a new typed draft. Read the
  report and check Edit before Finish. Existing sheets stay unchanged.
- A Warden can use `/warden pdf sheet:` wherever `/warden sheet` permits reading
  that character. Supply `campaign` for the same archive checks. The Warden copy
  omits personal notes and private reminders.
- Anyone who can open the manifest with `/ship list ship:` can use `/ship pdf ship:`.
  Supply `campaign` for an archive.
- In a linked channel a Warden can use `/ship import file:` for a new custom ship.
  Supply `ship` to preview changes to an existing ship. Check the private report,
  including old and new values, before Confirm posts the signed change. A retired
  ship cannot be updated. If it changed, request another preview.

Keep the labels on multi-value fields. Write one entry per line, such as
`Max hull = 5`. For a new ship include the name and all three Stats. Give
Thrusters in its own box. Ship equipment
uses lists of name and bonus pairs, such as `Weapons = [["Spoon",2]]`, with zero
bonus for upgrades. Character equipment uses the profile format in the combat
data with the current count in `loaded` and manual tracking in `hand`. Start from
an export to keep these details. Empty text leaves an existing value alone,
even after a label and equals sign. An explicit empty equipment list (`[]`)
clears that list. An unchecked mapped box means off. The private report names
each empty radio group. Choose on or off for the transponder to create a ship.
An empty switch leaves an existing ship’s setting alone.

- The main class mark sets the class. The other two marks repeat it. If the
  main mark is empty, check the class in Edit → Details. An owner’s copy
  lists active studies and their original durations in the same order.
  The bot has no countdown. Track remaining time by hand.
- The weapons panel shows base Battle and a copy of the Battle score. Checks use
  the score in the circle. The preview warns about inconsistent totals. Weapon
  damage has a single stored value, so it stays with the weapon details along
  with upgrades. Leave the adjacent damage pair for manual use.
- For incoming damage the export marks the current result and keeps the exact
  total on the `Mdmg` line. A single mark from 1 through 8 can supply a missing
  total. The last mark needs the exact total. Repeated totals or conflicting
  marks leave damage unchanged. To clear it, remove the marks and enter `Mdmg = 0`.
- The crew count and list follow the viewer’s manifest. Neither transfers people.
  The private export reply includes a recorded retirement reason and any campaign
  oxygen supply visible on the ship page. Both stay in Discord.

The export reply names values kept elsewhere and flags uncertain print fit.
Check the editable values if printed text looks short.
Invalid values are skipped. Conflicting ship totals stop the preview. Compare
equipment counts, output and status by hand when the report flags a mismatch.
Imports never assign crew or change the number of others. Use `/ship crew`.
A copy does not transfer history, pending effects, rolls or ongoing projects.
Character conditions become private reminders without mechanical effects.
Import armour with a name and AP together. DR is optional. For a positive
debtor count, include the amount still contributing to the minimum, even if
zero. It cannot exceed either the count or the minimum. Check the report
for missing or inconsistent pairs.
Unmatched character text goes under a heading in personal notes if it fits.
Check the report for anything left out.

## Guided creation

1. Use `/sheet name:Bud guided:True` or open `/sheet` and choose **Guided creation**.
   Only the owner can press. Each roll post includes the public working name
   and sheet number. Keep personal details for the final private form.
2. **Roll Stats**, then **Roll Saves**. Choose a class and any requested Stat.
   **Roll Health**. Check starting Health, Stress and what triggers the response.
3. Tick skills by tier and press **Take**. You can save a partial set, change
   ticks and take again. The counts determine the class path. Changing class
   clears its grants and choices. The book requires a linked skill one tier
   below each Expert or Master choice (PSG pp. 5, 24, 43). We allow an exception
   after a warning and confirmation. Guided creation, typed entry and PDF import
   all flag it for the Warden. Review shows missing links until corrected.
4. **Roll loadout** or **Skip loadout**. Both draw a trinket and a patch.
   To change class, review the lost skills and class equipment and press the
   red **Confirm**. A new class gets one loadout roll (PSG p. 7). Returning to a class restores its earlier face.
   Previous Stat, Save, Health and credit rolls stay, as do the trinket and patch.
   The Warden sees a note about the replacement.
   Enter purchases manually after Finish.
5. **Name and details** lets you change the name and enter pronouns and a note.
   **Review** shows the resulting sheet. Open a step to check a throw or revise
   a choice. **Finish** saves it for play. Use **Creation rolls** on your sheet
   for the original rolls. Use **Edit** for later corrections.
6. Leave at any time and reopen the draft by number in `/sheet`. After a restart
   a recovered button reopens the screen. Press again to act. Resubmit any
   unsaved form. **Delete** then **Confirm** abandons a draft permanently.
   Public rolls remain in the channel.

## Free dice and bug reports

Use `/roll expr:2d6+1` for public numbered dice, including damage and table rolls.
Add or subtract dice and whole numbers. There are no sheet terms or private option.
It changes no sheet and has no history entry or code. Find recorded tests with `/rolls`.
On a shared bot, use a server channel set to this game. See **Free dice and bug reports** in `/help`.

Send `/report text:What went wrong` here. Add `roll` or `code` for a test you can see here.
The private reply gives the report number or tells you to retry. The limit is 1,000
characters and one report per person every 20 seconds per game database. The host can
read your text, account and channel IDs, campaign role, sheet revision, Health, Wounds and Stress,
recent visible tests, open questions and delivery status. Campaign history is included
for GMs and assistants. A missing or inaccessible test leaves the ticket unlinked.

On a universal host, use `python scripts/reports.py --game mosh --db PATH list`.
Replace `PATH` with this installation’s `MOSH_DB_PATH` (default `mosh-data/mosh.sqlite3`).
Keep the path under the game's data directory. The separate launcher can omit `--db PATH`. Set
`MOSH_ISSUES_URL` to an HTTPS issue form to offer a link, or leave it empty to disable it.
Leave `MOSH_DISCORD_GIVE` unset for host moves only. Set it to `1` and restart to test Discord Give.
Opening the link sends your text and basic game details to that site. Review the optional
file before attaching it yourself. It uses stand-ins for people and omits names and typed
text, but can reveal outcomes. GM files carry a spoiler warning. The host can retrieve
the saved file with `share` even with the link off.

## Who is pinged

| Event | Who gets an alert |
| --- | --- |
| Warden adjustment, damage, equipment, condition, pay, close or completion | Each owner whose personal values change. Session offers and a shared oxygen clock alone change no personal value. |
| Care, contractor, wage or ship result | The named patient when asked, and each owner whose sheet someone else changes. The ship itself has no player. |
| Panic Check, Save, Death Save or ship call | Each player asked to act, including owners with a share or a breach Save. There is no opposed test invitation. |
| Sealed Death Save or concealed test | No alert while hidden. Checking vitals or revealing the test alerts the owner on first publication. |
| A join request | The primary Warden. Invitations, membership decisions, removals and assistant changes alert the person concerned. |

Only the first live post can ping you. Group calls such as distress and breach Saves ping
everyone asked to roll, including the caller. Taking your own share stays silent for you
even when it creates a Panic Check or Save. Two posts for the same
action give you one alert at most. Quiet changes, hidden values, unowned cards and open
challenges have no recipient. Reveal is a new event. Edits, copies, retries and recovered
posts are silent. A new answer after a restart can still alert someone.

The first 100 distinct recipients can get a ping. The post names the rest. If Discord
confirms someone is absent or cannot see the channel, the bot tells the sender privately.
It also names anyone over the limit or whose notification it could not confirm after
a failed post. An inconclusive membership lookup still allows a ping. Discord settings
can mute it. If the bot stops before posting, a ping can be lost. Check outstanding
requests and rolls with the Warden after a restart. A missing alert never settles a question.
Use `/warden waiting` to find outstanding calls and `/campaign required` to reopen them.
**Dismiss an item…** hides it only for you. Use **Undo** now or **Show dismissed…** later to bring it back. Use `/warden withdraw` to cancel a call.

If the bot stops after saving End engagement but before posting, the channel can be
missing the end notice. The bot does not resend it on restart. The Warden can check
`/warden waiting` for pending hits. Pressing Confirm again reports “This was already
saved.” It does not end the engagement again or send another ping.

## At the table

Use `/sheet name` to create a draft. Edit opens Details, Stats, Saves, Health and Wounds,
and Stress. Select Skills, Choose skill, an entry and Take. Review the scores and press
Finish. With no arguments `/sheet` lists your sheets. A number opens one, and adding
a name makes a copy. A copy keeps current Health, Wounds and equipment. The
original keeps its Bleeding and open injury decisions. The copy starts with no
Bleeding or pending payments or choices. Owners edit and roll. Wardens have separate signed controls. Notes are private. Record
final scores including class adjustments on typed sheets. Guided Finish applies
the starting adjustments once. A copy keeps those scores and their origin.
Only the original has its roll archive. Changing class in Details leaves existing
values in place. Only replacing a class after Finish sets the reminder to check
Stats, Saves, Maximum Wounds and skills with the Warden. Draft choices do not
set it. The reminder records a past change. Corrections and changing back leave
it in place. Copies inherit it. Deleting the sheet removes its own record.
With creation data, the skill card and Skills
list flag missing prerequisites by name. Typed entry allows the skill either way.
Without those tables check links manually. In Conditions use Add reminder
for a private note and Remove to end an effect. When a condition suspends a skill bonus,
select that skill under Skills and press Suspend bonus. Until the first choice is made,
roll without a skill. For a repeat, ask the Warden whether to select the same skill or
a different one. Use Suspend bonus again to record that choice.
In **Edit** and on imported PDFs, a Stat or Save outside 0–99 asks for
confirmation. This is the usual percentile scale (PSG p. 18). Effects can move
scores beyond it (PSG pp. 20, 29, 33, 39). The sheet stores whole numbers from
−99,999,999 through 99,999,999. **Confirm** flags the result for Warden review.

In **Details** type a class, including a custom name. Without an installed class
the sheet and rolls remind you to handle class effects manually (PSG pp. 4–5).
The same prerequisite warning applies to guided picks, typed skills and PDF imports. Finish can
leave class blank after confirmation. Fill in every Stat and Save and the Health,
Wounds and Stress counters first. Copying a guided draft creates a typed sheet.
The original keeps its guided answers. **Outside the book** shows the newest
pending exception on private sheets and in the Warden's waiting list. Use
**Mark exception reviewed** on the Warden's sheet view to acknowledge one.
The journal keeps the original note. A copy carries pending notes for exceptions
that it keeps. Reviewing one sheet leaves the other unchanged. If a restart
interrupts review, check the refreshed note and press the button again.

Typed Maximum Wounds cannot be negative.

Use `/test` with a sheet score and optionally one learned skill. Omit the sheet number
when you own just one sheet. The result is public. `/rolls` lists recent rolls here.
Give a number to reopen the post privately, including outstanding buttons.
Choose loss opens the score choices. Resolve this before Panic. Press Panic required
or its marked variant on the same post. Choose Extra draw, Extra draw [+] or
Extra draw [−] separately for each additional table roll. If two rows appear,
agree which to keep and press it. For each relief roll choose Relief, Relief [+]
or Relief [−] before the dice are thrown. The row changes wait for these choices.
Use `/panic` for a separate check. Use the required button for a recorded call. `/rest` uses the lowest Save. Choose the circumstances for
each roll at the table. Finish required actions before rolling again. A pending choice
blocks the next roll by that sheet in the same channel. Other channels remain usable
if the original room disappears. Resolve any inaccessible result by hand.

## How we read the rules

PSG refers to the Player’s Survival Guide and WOM to the Warden’s Operations Manual.

- PSG pp. 4–5, 17, 42–43. Roll each score separately in its printed position.
  Sum ordinary positive dice for quantities. Apply fixed changes once and
  offer any Stat for the personal adjustment. Check stacking with the Warden.
  Start at full Health with no injuries, equal current and minimum Stress and
  the class maximum for Wounds. The response describes a trigger for play.
  Displaying it during setup has no effect on the crew. No sign carries
  into creation. No general reroll is given. Agree exceptions with the Warden.
- PSG pp. 5, 22–24, 43. One incoming arrow from the tier immediately below is
  enough. For a class with a linked chain, build it from the bottom up, then
  choose the extra skill. We allow each skill once, as on a typed sheet.
  Undo and revising choices belong to our draft editor. All rolls stay fixed.
- PSG pp. 5–9, 12–17 and WOM p. 22. Use the printed zero-based table faces.
  Choose equipment or extra cash before seeing either. A rolled kit locks
  the class to preserve its table. Apply named profiles as in the gear editor.
  For stated rounds or charges below capacity, use that initial count. Keep
  listed supply in Notes. Agree loose ammunition, unusual tools, shopping and
  substitutions with the Warden. Check special damage signs on the actual attack.
- PSG pp. 2, 6, 15, 28. Basic clothing can affect protection. The guide lists
  a price and assumes ordinary clothing, but leaves payment on the cash route
  unclear. If skipping a loadout, settle starting clothing and its cost with the
  Warden. Equip it before play. The bot grants no clothing and deducts nothing.
- PSG pp. 4–6, 18, 42. The final name becomes the sheet name. We use private
  Notes for pronouns, personal text, loose equipment, trinket, patch, starting
  credits and initial High Score. The form reserves space for all of them.
  Finish also opens the ledger. Later changes appear on the sheet.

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
  Apply it after selecting the lowest Save. The separate daily Health Save uses
  /recover. Track elapsed time and eligibility by hand.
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
  effect. Choose a fresh sign for each additional draw before rolling. Since these
  draws can change scores and counters, the post waits for the choices before
  applying the rows. Agree on any sign for each timer separately. Duration dice
  are summed once for the reminder. Roll a second pool by hand if needed and
  correct the timer after agreeing on the result.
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
  Check positions and roll extra dice by hand. For a critical ship failure, accept
  the crew offer before answering Panic. Resolve injuries, retirement and death at the table. The bot keeps
  the entered wound count even if a consequence lowers its maximum.

## Campaigns and Warden controls

Use `/help` and choose Campaigns. Current Wardens also see Running a campaign.

- By default `/campaign create` links this place and publicly posts the campaign name
  and number here. Set `link_channel:False` to skip both. The creator is the primary Warden.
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
  Wardens and assistants can also enter a contractor, horror or ship number for a
  private, read-only copy. After the campaign ends, use `/warden sheet sheet:N campaign:C`
  with the record and campaign numbers. This archive excludes released cast sheets.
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
- Start each session once with `/warden session` and Confirm to refresh class uses.
  With no pending check an eligible player can use session_edge on `/panic`.
  Reopen a call with `/campaign required` in its channel. Class options are fixed
  when called. If a class change leaves **Class [+]** missing on a pending Panic
  Check, the Warden can find its number in `/warden waiting`, withdraw it with
  `/warden withdraw` and call again with `/warden panic`.

### How we read campaign play

- PSG pp. 18–21 and WOM pp. 23, 32–34, 38. The Warden judges risk, calls Saves for
  threats and decides extra Stress or relief. Use ordinary public rolls and signed
  adjustments. There is no assumed rate of discretionary relief. Failed critical
  checks already require Panic. Critical ship failures call Panic as each share is
  accepted. A separate call adds another check, for example for a witness. A player may initiate a separate check too.
- WOM pp. 25, 31 and PSG p. 29. Prefer open rolls and keep the result. A concealed
  check is a table option. No sheet change or follow-up can disclose its outcome.
  Settle Stress, loss, class and crew effects and critical Panic manually even after
  reveal. Death Saves use a separate seal that also excludes the Warden.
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
  the possible additional response only for another class with its training skill.
  After a recorded service result the sheet keeps the acquired response,
  and failed Panic can offer the linked Save to the crew. For training entered
  by hand, have each affected friendly player who was Close use `/test`.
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
  advancing High Score, clearing conditions or resting anyone. The player reports survival.
  Apply optional difficulty rules by hand. Finish a guided draft before play.

## Combat data

The optional combat object enables Fights and Wounds in help and two sections on
each sheet. It supplies the following members. Keep range names and Wound codes
stable. A saved weapon keeps a snapshot of its profile. Installing new data changes
future picks. To replace an existing weapon, take a new one and set its current shots.
An invalid saved range or Wound code at startup identifies the weapon by its
sheet weapon number. Restore the missing reference before changing the weapon.

- stat and strength are Stat codes for attacks and the stat/10 expression. ranges
  lists band names from nearest to farthest. See PSG pp. 2, 18, 30–31.
- weapons lists name, range, damage, shots and wound. Use a fixed whole number,
  dice like 2d6+1, or stat/10. Use null for an unlimited weapon and a positive
  capacity otherwise. The optional manual flag starts counted gear in hand mode.
  Optional aa enables anti-armour, minus names one band with disadvantage and
  far with far_damage replaces damage at that band and beyond. Use optional special
  for a short public reminder in your own words. See PSG pp. 2, 7, 12–13.
- armour and cover each list name, ap and dr with optional special. Use a positive
  AP rating and zero for no reduction. Only one suit is worn. See PSG pp. 2, 14–15, 28.
- wounds lists columns. Each has a lowercase code, display name and rows in face
  order from 0 through 9. Every row has face and note. Optional bleeding and minimum
  give increases. stress gives the size of one Stress die. For a score loss supply
  loss (score code) and dice (number of ten-sided dice). Set fatal to true for an
  explicit death without a save. Include other effects and deadlines in note.
  A weapon’s wound is a column code. Append + or - for a sign, separate alternatives
  with | or join two distinct unsigned columns with & for both. See PSG pp. 2, 29, 32.

## Fights at the table

1. Open Weapons on `/sheet`. Choose weapon, select a card and Take, or Type weapon.
   Enter the listed range, damage and Wound code. Append AA to damage if applicable.
   Leave capacity blank for unlimited use. Append hand to capacity for manual tracking.
   Select the weapon to Edit current shots or Edit special. Type exceptional range
   rules in the reminder and apply them by hand. Under Armour & Bleeding choose or
   type the worn suit. Confirm a replacement. Track stored gear and supplies separately.
2. Agree on reach, cover, skill relevance, special effects and signs before rolling.
   On `/attack` select a weapon and actual distance. Add relevant cover, skill,
   advantage or disadvantage. Use damage_plus or damage_minus separately. The post
   shows the weapon, count, range, cover and result. Finish required choices on that
   roll. Reopen it with `/rolls`. A roll selects no opponent and initiates no contest.
3. The receiving player uses `/damage`, or a Warden uses `/warden damage` with a
   cast sheet. Copy the raw amount, Wound code with any sign, applicable cover and
   aa from the post. Agree the sign on each column separately. Append + or - to
   the code when applicable. Choose one alternative or join two required codes
   with &. Each can carry its own sign on /damage.
   For one direct Wound omit the amount and protections and choose direct.
   Check the preview. Confirm once for each actual hit. A refreshed damage
   preview warns when the sheet already took a hit or Bleeding round. Cancel a
   duplicate. A new command is a new hit, even with identical inputs.
4. Open `/sheet` → **Armour & Bleeding**. Keep the agreed result when offered
   two. For each cost choose Effect, Effect [+] or Effect [−]. For excess
   Stress choose a score. Check each preview and Confirm. A previous choice
   of sign does not carry over. The latest injury receipt also offers immediate
   payment if it has the matching buttons and the sheet has not changed since.
   After a sheet change reopen Armour & Bleeding for current controls.
   Resolve these choices before the next hit.
   Press Bleed one round and Confirm each round until treatment. When this will cause
   a Wound, agree on a column and use its labelled button or Bleed with sign
   to enter a signed code. At zero Health, settle additional Wounds and edit
   Health before continuing Bleeding. Set Bleeding to zero
   once stopped. The bot keeps the rate, never advances time and never assumes care.
5. A Warden uses `/warden gear` to add listed or typed equipment, set protection,
   remove gear, set or reload shots, switch counting, edit a reminder, set Bleeding
   or apply a round. Use the weapon number on the cast sheet. Count supplies the
   current shots, rate or face for keep. Choose effect, effect_plus or effect_minus
   separately for each rolled cost. Use reduce with a score for excess Stress.
   These and damage use the ordinary signed preview, linked notice and owner log.
   Ordinary Warden adjustments and direct edits correct counters as typed. They
   bypass hit processing. Use damage for actual hits.

### How we read fights and injuries

- PSG pp. 17–22, 26–28 and WOM pp. 32–34. Attack with Combat as an ordinary Stat
  Check, including one relevant learned skill, cancelled signs, failure Stress,
  overflow, criticals and required Panic. The Warden judges special benefits,
  setbacks and any damage allowed despite failure. A critical hit rolls ordinary
  damage. We found no prescribed multiplier. Resolve surprise, timing and simultaneous
  actions at the table. Track no turns. Apply WOM p. 52 variants by hand.
- PSG pp. 2, 12–13, 17, 19, 21. Sum the dice and add the constant once per throw.
  A damage sign compares two complete throws, keeping more for + or less for -.
  Mark timed effects on the command. They expire by hand. We use ordinary numbered
  dice for sums, zero-based percentile damage, and the printed zero-based faces for
  Wound lookups. For stat/10 show the calculation and leave fractions or negative
  results to the table. Apply extra effects, affected bystanders, Saves, secondary
  damage, recharge and special equipment checks from the reminders manually.
- PSG pp. 2, 12–15, 28, 30–31. Adjacent is contact, Close a short run or throw,
  Long favours rifles and Extreme calls for exceptional reach. The table judges
  feasibility and any general penalty. Apply explicit weapon band exceptions only.
  Mark armour signs on the relevant checks. Cover normally protects against fire.
  Decide exceptions for close fighting. Shooting from cover exposes the firer until their next turn.
- PSG pp. 2, 10–15, 33. The printed oxygen figures need their equipment context.
  Check the worn reminder for supply, stressful use, hazards and repairs. Track
  air, battery charging and protective equipment requirements by hand. A stored
  item keeps its old reminder. Retake it to refresh the description and restore
  its current AP or shot count as appropriate.
- PSG pp. 2, 7, 27 and WOM pp. 33, 52. The owner chose one shot per accepted
  attack, hit or miss. Undo Stress leaves that shot spent. Reload assumes supplies
  and fills the weapon. Track spares, special consumption and action cost manually.
  Count by hand pauses even at zero. Resume counting retains the saved count.
  A listed single-use explosive and a rechargeable tool start in hand mode as
  a precaution. Their descriptions do not set a universal cost per attack.
- PSG pp. 28, 44. Subtract applicable DR first, including on the breaking hit.
  DR remains with the worn item even at zero AP. Anti-armour ignores and destroys
  worn AP on contact, even if DR absorbs everything. Agree whether cover applies
  separately. Sum applicable protection, using the combined AP on the reference
  page. Below AP there is no loss. At equality p. 28 explicitly breaks protection,
  taking priority over the shorter summary. Only excess reaches Health. With both
  protections the text does not allocate destruction. At the combined threshold
  specify breaks. Below it check individual wear by hand. Track cover itself manually.
- PSG pp. 4–5, 28–29, 42, 44. Use zero per p. 28 despite the sheet's lower
  threshold. Take a Wound, draw by type, refill Health and subtract the remainder.
  Repeat for every pool emptied by the same hit, applying protection only once.
  Each Wound gets its own draw from each chosen column. Take any keep decisions
  in order. On reaching maximum Wounds, settle the save. If the hit would empty
  yet another pool beyond that limit, the sheet stops at zero and reports excess
  damage. Decide any further injuries and correct Health manually. For an unusual
  sheet requiring over 100 Wound dice in one hit, resolve that hit by hand.
  Direct Wounds bypass protection and have no stated Health cost. They are available
  even at zero Health. A Wound filling the track offers a Death Save
  unless the row rules it out. Later Health losses alone do not call for another.
  Above the maximum, the post flags the extra Wound for the Warden. Resolve earlier
  deadlines by hand. For a separate save use **Delayed Death Save**. Retire the character by hand.
- PSG pp. 2, 19, 29, 32. Treat signs beside a Wound column as applying to that
  draw. The book gives no total ordering of injuries or universal perspective.
  Agree which result helps whom. The sheet saves two distinct choices until one is
  kept. Equal faces resolve once. A two-column hit rolls twice for one Wound.
  A sign on a column never settles a rolled effect. Choose separately for each
  Stress gain or score loss. For [+] keep the smaller cost and for [−] the larger,
  comparing whole pools. Only the selected amount affects the sheet. The bot
  applies floor increases and cumulative Bleeding. For recurring damage such as
  burns, roll by hand each round and use /damage.
  Apply nearby effects, penalties and timers manually. Bleeding bypasses AP and DR.
  Choose its Wound column at the table. For mixed effects, our order is to raise
  Minimum Stress before rolling Stress. The preview flags that order when possible.
  Correct Stress and score loss by hand for another ruling.

## Checking vitals

Finish any Wound row choice first. A full track or an immediate call from
the chosen row gives the owner or Warden a **Death Save** button. An explicit
no-save result takes precedence. Both triggers on one injury give one roll. Even the person pressing sees only a numbered receipt. No
sheet effect depends on the hidden result. Keep the character down and decide
possible actions at the table. The bot leaves controls available for corrections,
care, pending obligations and anything the Warden permits.

For a separate save due later, track time by hand. When due, open the character
with `/sheet sheet:N` or, as Warden, `/warden sheet sheet:N` in the play channel.
Choose **Delayed Death Save** and confirm once. Use `/vitals sheet:N` to recover
an existing save. Wardens can find sealed saves with `/warden waiting`.

After someone spends a turn, any current campaign member, including a Warden, can
press **Check vitals** in the original channel. On a solo sheet the owner performs
both steps. The result becomes public there once. A second press points to
`/rolls`. Recover missing controls with `/vitals sheet:` and the sheet number.
Concealed rolls and sealed saves keep their code after reveal. Use `/rolls code:a3f91c` with the code shown. Only public rolls advance the number.
This lookup offers **Check vitals** while the save is sealed and recovers the result
if its announcement failed. Only the original channel can open the save.
Older messages can retain buttons. Each press checks current permission
and whether the step is still open. Review changed terms before confirming again.

- An **unrolled** call follows its sheet on leaving, removal or campaign end.
  Agree when and where to roll it and who will check vitals. The owner opens
  `/sheet sheet:N` and selects **Owed Death Save**, or uses `/vitals sheet:N`.
  Once the sheet joins a campaign, use its current play channel. The Warden
  sees carried calls in `/warden waiting` and the end preview, and can use
  `/vitals sheet:N` to roll them. Covered rolls stay with the original table.
  Roll one at a time and check vitals before starting the next.
- Ending a campaign makes its pending seals permanently unreadable. Leaving or
  removing a player prevents opening that character's seals while away. The
  existing confirmations list affected rolls. Check vitals before confirming.
- `/warden channel link:False` unlinks immediately, with no confirmation.
  Check vitals **before** unlinking the original channel or a parent that links
  its threads. A lost link prevents release until the campaign is linked there again.
- Check solo saves before deleting a sheet. Deletion removes the way to open
  them. Correcting Wounds and taking a new hit can create a separate save.
  The table must distinguish a new injury from an attempt to replace a result.

### How we read Death Saves

- PSG pp. 27–29. The Warden would roll a covered d10. We let the owner initiate
  that same procedure. No skill roll or profession is specified for the person
  checking. A scanner is an example. Decide equipment, access and turns at the
  table. Specific injuries can bypass a save or call for one independently.
  On p. 29 the severity 9 entries call immediately except where a save is
  ruled out. Track any round countdowns by hand and use the delayed control
  when due. The book gives no campaign transfer procedure. An outstanding
  call stays available until the owner rolls it. Handle overdose and lack
  of air by hand (pp. 11, 29, 33).
- PSG pp. 19, 29, 32. For the waking result, roll the interval in minutes and
  take the loss from Maximum Health. A dying character has a window in rounds
  for intervention. **Roll duration** gives one interval. If the table agrees a
  sign applies, agree which way helps, roll the same die or pool a second time
  by hand and keep the appropriate interval. Track time by hand.
- PSG p. 29 specifies the loss. The owner or Warden chooses the sign separately
  when pressing **Lose Max Health**. Our reading treats the maximum as a ceiling.
  The same press lowers current Health if necessary and reports both changes.
  Only a maximum below one leaves both values unchanged. Use the recorded loss,
  decide the floor at the table and reconcile in **Edit → Health and Wounds**.
- PSG p. 29. Decide interventions and exceptional treatment for coma at the table.
  Death calls for a new character. No timer, retirement, cure or new sheet starts
  automatically. Editing counters alone creates no roll. A seal protects play
  through the bot. Operators with direct database access can read stored values.

## Warden horror cards

Use `/horror new` in a linked channel. Give a name, Instinct and maximum Wounds.
Add Combat, AP, Health per Wound and notes as needed. The maker owns the sheet.
Every current Warden of that campaign can use `/horror list` with or without a
card number. Add up to four attacks with `/horror weapon`. Supply an attack
number to replace it. No bestiary file is needed.

- Enter fixed damage as 1–4 digits (0–9999). For dice use a count from 1 to 10,
  lowercase `d` and 2–100 sides, with no leading zero on the count or sides.
  Optionally append `+` and 1–3 digits. Use plain digits and no spaces, for
  example `2d6+1`. Put unusual effects in special. For multipliers such as
  vehicle damage (Shipbreaker's Toolkit p. 8), enter the base dice, multiply by
  hand and pass the final amount to the damage command.
- `/horror instinct` checks Instinct by default. Choose `combat:True` for a
  standalone Combat check, including defence. Use `/horror attack` for a weapon.
  Choose signs for the check and
  damage independently. A hit rolls the damage. Open posts show dice, outcome
  and rolled damage. Names, targets, notes and profiles stay private. With
  `secret` only current Wardens can inspect the roll before **Reveal**.
- Agree on the Wound type and cover. Pass the raw damage to `/damage` or
  `/warden damage` and confirm on the character. There is no automatic target.
  For a hit on the card a Warden previews `/horror damage` and presses **Confirm**.
- A card belongs to one campaign. Ending it closes play and the linked list.
  Wardens can still read it with `/warden sheet`. The maker can delete an archived
  card. Past public rolls remain part of channel history.

### How we read horror cards

Unconfirmed Contact Reports p. 2 and PSG pp. 17–19, 28–29. Combat covers fighting.
Instinct supplies missing scores, including Combat. A missing attack does not
prevent the Warden from inventing one. Enter the weapon's own damage when needed.
AP follows character protection. Count one Wound for penetrating damage without
a Health pool. With Health, apply protection once and count every exhausted
pool up to the Wound limit. The preview shows all Wounds gained, survival or
death and the remaining Health. One confirmation saves the hit.
Change tactics on injury. At the Wound limit the horror dies without a save.
Special abilities, critical consequences, individual injuries and exceptions
to ordinary damage are the Warden's calls.

Unconfirmed Contact Reports pp. 19, 39, 42. Track profiles with no Wound
limit, infinite scores or changing values by hand. Use a card only for the
parts it can represent. Avoid inventing a limit just to enter a profile.

Warden’s Operations Manual p. 52 offers an optional rule that discards carry.
Apply it by hand. For one Wound use `direct` if protection and Health need no
change. Otherwise enter only enough damage to reach the first zero after
protection, or edit the character's Health and Wounds with the Warden.

## Care and survival at the table

- Use `/recover` once on a qualifying day. Agree eligibility and signs before
  rolling. On success the character owner or a Warden in the linked campaign
  presses **Restore Health**. This fills the current maximum even if Health
  changed since the roll. Never reroll for an intervening hit. If a manual
  edit or signed adjustment filled Health, choose **Count earlier heal** if
  it used this Save, or **Restore now** if unrelated. Both settle this success
  once. Rest for Stress is separate. Settle a success before another day.
- Use `/treat` with a listed procedure and a patient sheet number. Omit the
  patient for self-care. Another patient must be in your crew here. Use target
  to pick one benefit and maximum for the agreed ceiling of a damaged score.
  For a previous maximum outside 0–99, offer treatment in the linked campaign
  channel. Only a Warden can verify that maximum and press **Apply care**.
  Fill in patient first to choose a public Condition by number. A treater
  cannot see private notes. Give a public injury description to keep it with
  the recovery reminder. For Bleeding, agree that every source has stopped or
  adjust the remaining rate in Armour & Bleeding.
- Add subject and optionally a learned skill and signs only for a check the
  Warden calls. The owner rolls as usual. The patient or Warden accepts the
  result separately. For a fixed benefit press **Apply care**. For a roll,
  the plain button rolls once. Each marked button rolls twice and keeps the
  indicated better or worse result. A new risk or score cost has its own buttons.
  The Warden’s press signs the change. Use the receipt or reopen a test with
  `/rolls`. Offers without a test stay on their original posts. Ignore to decline.
  The first acceptance retires matching open copies. A different offer with
  the same terms is out of date. Offer a new course after acceptance. Clearing
  a Condition or stopping Bleeding elsewhere handles just that part. Press
  **Apply care** to record recovery and resolve any remaining risk. A later
  injury keeps its own Bleeding. Only the offer and its follow-ups settle
  care. Leaving as source or patient closes open campaign
  offers. If a post is lost, check roll history and receipts with the Warden
  before correcting by hand. Never pay again if the post reappears.
- Use `/dose` with the recent dose count including this use for stimulants.
  Name a patient here to offer it to another crew member. The patient or a
  Warden presses **Take dose** to roll the benefit or cost. Resolve **Overdose** separately when
  offered. For exposure medication supply the current level for the temporary
  calculation or track the reduction by hand. Choose the adjusted hazard yourself.
- Use `/hazard` once per agreed interval or exposure. Select the hazard or
  severity, add a Warden-set amount if requested and mark any Save signs.
  A hit uses normal protection. Add wound with any agreed sign in advance if
  Health might run out. Press **Review damage**, choose any missing Wound
  column with its own sign if needed, then Confirm. For an odd half choose
  the agreed rounded amount on the post. The two previews share one payment.
  Use only this route for care damage, including drug costs. Both damage
  commands create separate hits. Agree unusual protection by hand.
- Use `/warden oxygen` with set and a total or roll and a capacity. Enter people
  for the breathing count. The count stays until changed. Check `/campaign info`.
  A Warden presses **Subtract interval** and Confirm once per interval or uses
  use. For exertion use effort with the number involved. Adjust takes a signed
  correction. Competing previews go out of date after a change. Check the
  current supply and reopen the command for a charge still due. Recount by
  hand after roster, activity or sleep changes.
  Campaign roll posts show a low supply warning. Mark the sign yourself.
- Use Conditions to remove ended effects. A Warden uses `/warden condition`
  for public reminders and `/warden adjust` or `/warden gear` for corrections.
  No automatic clock or inventory check. Enter care costs with `/credits change`.

### How we read recovery and survival

- PSG pp. 10, 19, 34. With the recovery aid named in /help, mark advantage
  yourself before /recover and before rolling the same Save against disease
  or poison. It gives no automatic benefit on the separate Stress roll.
- PSG pp. 18–23, 34. Daily recovery checks the specified Save after sufficient
  rest. Success refills Health and leaves Wounds. Failure uses normal Stress,
  overflow and critical Panic. A Rest Save answers a different question, so
  neither command assumes the other happened. No repeat gate or day counter.
- PSG pp. 10, 21–23, 26–29, 32, 34–35. Professional care has no universal provider
  check, failure table or skill gate. Verify supplies, qualifications, facilities,
  cost, time and weekly limits before accepting. We let a discretionary check
  gate the offer. Failure leaves the patient alone. Judge other consequences
  manually. Agree bandaging success and any surgical requirements. Healing a
  Wound counter does not automatically clear injuries, penalties, missing parts,
  Bleeding or unrelated Conditions. Long-term restrictions remain reminders.
  Enter former score maxima yourself. Reducing the floor leaves current Stress.
  We stop reductions at zero and never raise a lower floor by treating it.
- PSG p. 35 and WOM p. 50 do not specify which change takes precedence.
  Treat the whole displayed minimum or protect its debtor contribution.
  If results differ, the patient or Warden chooses on the offer. Both totals
  show how much can still reverse on payoff. The whole reading absorbs the
  difference between the totals. The count stays unchanged. Later payments
  remove reversible points first, up to one per party. New parties still add
  a point each. If the floor changes, request fresh terms before applying care.
  Editing or adjusting the total normally protects the remaining debt part.
  For an agreed lower total use `/warden adjust` with field Minimum Stress,
  the signed change and whole enabled. Only the remaining points reverse.
- PSG pp. 11, 17, 19–21, 32–35. Compare whole pools for a benefit or loss.
  Use ordinary positive dice for quantities and overdose, with a strict
  comparison against the supplied count. Follow the repeat-dose trigger on
  p. 33. Roll percentage risks on a positive hundred-sided die against an
  inclusive percentage, separately from checks. Each course has one risk
  roll. Keep the actual duration and any injury, then clear them by hand. Advantage keeps the higher
  die for overdose and side effects to avoid a low trigger. Apply a random Condition,
  memory loss, pain relief without a stated procedure and overdose saves by
  hand. Explicitly recorded sleep sickness clears with the stimulant. Clear
  other copies manually. Timers roll once for information. Decide signs and
  correct timers by hand. Remove reminders when they end.
- PSG pp. 18–19, 28–29, 32–33. The Warden decides exposure, shielding, equipment
  and timing. Roll the indicated Save for toxic air, exhaustion, thirst on
  exertion, severe radiation, critical oxygen or extreme temperatures. Charge
  failure Stress once even where restated. Offer the listed hit, halving on
  successful resistance to toxic air. Round only by table ruling. Use the
  chosen corrosion rate or apply the stated loss to every score for an acute
  dose. Track hunger, thirst, exhaustion, sleep sickness, heat and cold, delayed
  effects, blackout and fatal deadlines manually from the reminders. Mark
  ongoing signs on each roll. No inference from gear, class, a room or the roster.
- PSG p. 33. Initial oxygen uses the supplied capacity and an independent
  throw. Subtract breathing people once and charge exertion separately. We
  floor supply at zero. Both thresholds are strict and cumulative. At zero
  resolve the immediate survival deadline and the applicable warnings at the
  table. Personal air and tank exceptions remain manual.

### Private care data

The optional care object uses the invented fixture’s layout. Keep short reminders
in your own words. Lists use unique codes and names and a note per row.

- Optional aid names the recovery aid for pre-roll guidance (up to 24 characters).
- treatments supplies roll (null for table-called checks), recovery and alternative
  effects. Target a score code, wounds, minimum (decrease), floor (reduce to),
  condition, bleeding or injury. Use amount or a score pool with dice and sides.
  Zero means full recovery for scores or Wounds and marks a nonnumeric procedure
  for a condition, injury or Bleeding. Optional risk and accident give a percentage
  and consequence. A rolled loss adds loss (score code), sides and delay (days die).
  Those sides govern the loss alone. Each alternative has its own benefit pool.
  Use null recovery for a rolled complication with no other lasting reminder.
- drugs supplies duration and sides for the minutes pool. Add health (die),
  stress (relief), overdose (die) and after (repeat threshold), or damage (die)
  and reduction (temporary exposure steps).
- hazards supplies effect and optionally save. Use damage or decay with amount,
  manual with a maximum amount, toxic or deadline with sides, or cryo or remind.
  Put triggers, durations and table rulings in note.
- oxygen supplies die, hours, effort per person, descending warning and check
  multipliers and a note for exclusions and manual follow-up.

## Credits, shore leave and training

On a finished sheet, use **Credit history** for entries and reasons. Guided
creation puts the rolled credits there at Finish. A PDF draft carries any accepted
opening credits into Credit history. Do not add them again. Other typed sheets
and sheets finished before this feature start at zero. Agree on the current balance
before entering it once. Old Notes may describe starting money. A copy takes
the current balance, debtor count and contribution, High Score and recorded response.
The first entry identifies the source sheet and the amount carried. Earlier history,
unfinished work, death in service and unclaimed session points stay on the
original. Copying creates a distinct character.

- Use `/credits change` with a signed amount and a reason, check the balance and
  confirm privately. Use another entry for a correction. A Warden uses
  `/warden pay` with a sheet or omits it to change every active balance by
  the same amount. Check each total before confirming. A shortfall stops
  the entire payment. Use a public reason. As with other Warden changes,
  the linked channel gets the signed receipt and the sheet keeps the change.
- Use `/credits debtors` or `/warden adjust` with field Debtors. Count a dangerous
  party once, however many loans you have with them. Add one on the first
  consequential debt and remove one when clear. Record names, loan terms,
  interest and payments by hand. The bot stores only the count and its effect.
  If you included a debt by hand, remove that increase from Minimum Stress
  before entering the count. Check the inclusive total in Edit. A higher
  floor can raise current Stress. Payoff lowers only the remaining contribution.
  The linked channel sees the receipt even for an owner change.
- The Warden starts a session with `/warden session` and Confirm. If you
  survived, press **+1 High Score** on the post, or use `/downtime survived` in a
  linked channel. Claim once before leaving or the next session start.
  Only participants seated at that start qualify. The Warden can sign
  corrections with `/warden adjust` and field High Score. If the campaign
  has no linked channel, ask the Warden to record the claim that way.
- Agree the port and time with the Warden. `/downtime shore` rolls the price there.
  Press **Cancel quote** or confirm the displayed cost. Then the owner
  chooses the Save button with the appropriate sign. On success, choose a
  conversion sign if offered. When two amounts appear, the owner or a
  Warden in the linked campaign presses the agreed reading. Use `/downtime allocate` with a Save and amount, then
  Confirm. Repeat for other Saves or omit the amount to put all remaining
  points in one. Resolve this stay before booking another.
- Choose a skill with `/downtime train`. Use full_time for dedicated study. Check the
  fee and duration before confirming. The sheet keeps a reminder. When the
  table agrees the term has passed, use `/downtime complete` or `/warden complete`
  with that skill, then Confirm. No timer runs. A manually added skill
  closes without a duplicate when its course is completed.
- For the special service skill, completion opens a separate owner check.
  Choose its sign on the receipt. Survivors use `/downtime service` to choose the
  remaining skills and, on success, a different Stat to reduce. Confirm
  the choices together. A fatal result stays on this sheet. Retire it by hand.
- Booking, training, gains and rolls are public. Use `/downtime status` to recover
  the current steps privately after a restart or a lost post. An older roll
  shows the original offer. Check remaining points on the sheet. Resolve
  disputed costs, elapsed time and eligibility with the Warden.
- Before a shore Save or service check, the owner may use `/downtime status`
  with one learned skill the table agrees applies. Press the desired sign
  there. The original roll buttons still work without a skill.
- To abandon a paid course use `/warden close` with its skill and confirm.
  Omit the skill for a paid stay before its Save. No refund or charge occurs.
  For an agreed refund use `/warden pay` separately.

### How we read downtime

- PSG pp. 5–6, 18 and WOM pp. 48–50. Use whole credits. The pay guidance
  depends on skills, travel, danger, expenses and negotiation. Agree the
  amount at the table. Debt raises the Stress floor once per significant
  party, independently of the balance. A loan does not authorize an
  overdraft.
  High Score counts survival only. All optional difficulty settings stay out.
- PSG pp. 17, 19–21, 38–39 and WOM p. 53. Use zero-based percentiles for
  a percentile price and positive dice for other quantities. Compare whole
  pools, favouring lower prices and higher conversions. Each roll takes
  its own sign. An inherent advantage cancels a selected disadvantage.
  Agree safety, duration and any penalty for a short stay by hand.
- PSG pp. 20, 39 and WOM p. 53. Success resets Stress to the minimum.
  The text leaves two possible conversion bases. Count only Stress above
  the minimum or count all current Stress, both measured at the Save.
  Cap both by the same port roll, the maximum on critical success or no
  limit at an unlimited port. Equal totals need no ruling. If they differ,
  even at zero, the receipt records the choice. Spend one point per Save
  increase in any combination. A normal failure resets to the floor before
  the usual failure cost. A critical failure keeps the original Stress,
  takes the normal cost once and requires Panic. Resolve any overflow first.
  No Undo Stress on a downtime check. It would leave the related changes
  in place. Correct disputed results with the Warden.
- PSG pp. 24–25. At enrolment require one incoming link from the previous
  tier. Dedicated study halves the ordinary term. Additional help is a
  table decision. Service replaces ordinary training and has a fixed term.
  PSG pp. 19, 22 allow a relevant skill on either linked roll. Keep the original
  class and gain its counterpart’s response on survival. Apply fixed skills
  once. Settle an existing benefit by hand without an automatic extra pick.
  PSG pp. 5, 24–25, 43. The higher-tier choice needs a link from a skill
  currently held, including a fixed grant. If no eligible set remains,
  omit the skill choices and settle substitutes by hand. A critical success
  offers the higher-tier alternative. A fatal check ends service without
  grants or a further Panic roll for the dead character. PSG pp. 18–20, 25
  leave the order open on death. Keep applied Stress and any excess on the
  roll. Scores stay unchanged while the Warden rules on the outstanding loss.

### Optional downtime data

Supply `downtime` with the creation graph. Follow the invented fixture.
Use `save` for the shore Save code. Each entry in `ports` has name, dice,
sides and rate for the price, convert and die for the conversion pool,
and plus for inherent advantage. Two zeroes mean unlimited conversion.
List `courses` in creation tier order with tier, years and cost.
In `service` supply career, years, zero cost, fixed skill codes starting
with the class’s training code, stat, shift, and the success, failure
and expert pick counts. Keep skill codes, tiers and class links stable.
The saved course retains its price and duration across content updates.

## Contractors

In a linked campaign channel use `/contractor hire` with a name and your active,
finished sheet. Add a beneficiary. Pick an occupation or leave it blank for a
random job. A chosen job previews its numbers. With no choice, Confirm rolls
d100 for the job. In either case Confirm rolls Loyalty and publishes the hire. **Pay first month** charges your character.
The Warden omits the sheet to place employer-supplied staff and may supply a
custom occupation with Combat, Instinct, Maximum Wounds and salary together.
Solo players keep contractors in Notes.

- Open `/contractor list` for the roster. Select a card for equipment, payment
  controls. Open **Contractor history** to page through earlier events. Its maker can also open it through `/sheet`. The hirer's
  sheet lists their hires. Use `/contractor control` to let another player roll
  and handle hits. The maker or Warden can assign control. Omit the player to
  return it, including when handing it back yourself. If the maker has left,
  control goes to the Warden, who can choose another campaign player.
  The table judges who has a character in the scene (PSG 41).
  The maker, controller or Warden can use
  `/contractor rename` to correct the name or select an occupation label.
  The numbers stay unchanged. Use `/contractor adjust` for numeric corrections.
- Use `/contractor check` for Combat, Instinct for other tests and Loyalty when
  interests clash. A successful Save favours the crew. Failure favours the
  contractor. The Warden can conceal a roll and use Reveal. Critical doubles
  leave the effect to the Warden. The four scores leave no Stress or Panic
  track (PSG 19–21, 40).
- A Warden can use `/contractor motivation` to type a motive, roll separately
  for a notable hire or clear it. PSG 40–41 leaves disclosure open. We default
  to Warden-only. Set shown to share it privately with the hirer and controller.
  Use **Override Loyalty** on a success when a motive conflicts. Even a critical
  success becomes a plain failure. The dice stay visible. A Warden can also
  use `/rolls number:N` in the original channel. The reason stays private.
  A concealed Save spends the penalty immediately. Its public reminder stays
  until Reveal adds the use to history. Before this card's next Loyalty Save,
  reveal the roll or press **Clear owed reminder**. Otherwise a public roll
  without the displayed [−] could give away the concealed Save. Clearing
  posts a public notice that the reminder was cleared. The result stays private.
- Enter kit using `/contractor gear` and `/contractor weapon`. Choose a class
  for a random loadout or use the job's basic gear. PSG 7 and 41 leave class
  selection to the table. A loadout replaces armour and attacks. Record other
  gear in Notes. The armour reminder identifies traits to apply by hand.
  Give distance for an installed weapon on `/contractor attack`. Its range
  rules select damage and check signs as for characters (PSG 2, 41). Judge
  reach, ammunition, armour signs and other effects at the table. For typed
  weapons agree range effects by hand. Choose damage signs separately. Opposite
  signs cancel and like signs give no extra dice (PSG 19).
- Apply each hit separately with `/contractor damage`. Armour, reduction, cover
  and Anti-Armour work before counting one Wound for any penetration. A direct
  Wound skips protection. Reaching the limit kills the contractor outright
  (PSG 28–29, 40–41). The Warden describes the injury, decides care and uses
  `/contractor adjust` for signed corrections. We find no contractor injury or
  treatment procedure in PSG 34–35, 40. Settle arrears with the beneficiary.
- Use `/contractor pay` at each month's start. There is no clock. Use hazard
  for dangerous work. Roll extra months (PSG 40) or enter the agreed number
  from the job terms (WOM 48). The cap is the installed pool's maximum,
  normally five months. For a larger job multiplier calculate the total
  by hand, use `/credits change` or `/warden pay` and put the settlement in
  Notes. The hirer's sheet pays. To split costs, transfer each crew share
  with a matching debit and credit via `/credits change` or `/warden pay`.
  The Warden must choose covered for employer payment, even for a supplied
  hire. If the paying sheet is deleted, the Warden can still record coverage
  or enter zero. There is no reassignment of the payer. Otherwise press
  **Pay** or **Not paid** on the quote.
  Recover it with `/contractor list` and the card number. Enter amount for a
  partial payment against the open quote or one salary month. Zero records
  refusal. Multiple shortfalls still give just one [−] on the next Loyalty Save.
  Resolve any creditor consequences separately with `/credits debtors` if the
  party qualifies (WOM 50). Correct charges with `/credits change` or `/warden pay`.
- After a job use `/contractor loyalty`. Review the pay record and judge survival
  and full payment at the table. A job adds one. We reserve the two exceptional
  dice options for Wardens (PSG 41). The bot refuses an award before rolling
  if its maximum could take Loyalty past 99. Agree a correction by hand if needed.
- Before leaving or ending play, settle pay and transfer control or use
  `/contractor dismiss`. Cards remain in the campaign when a hirer dies or leaves.
  Former members can read cards they made through `/sheet`. Ask the Warden
  to manage a card or invite its maker back. Receiving the hiring character
  grants access to an inherited card only with a current seat at its table.
  Ending closes open quotes without payment. Original makers who still own
  their cards and campaign Wardens can read archived cards. Use
  `/contractor list campaign:N` if a different table uses the channel.
  For a replacement start `/sheet name:<name> guided:True`,
  roll fresh character stats including Combat, choose skills and dismiss the
  original card (PSG 41). Nothing converts automatically.

Use `/ship crew` for contractors aboard. The table handles collection, job offers,
character pay (WOM 48), ship finances, Morale and optional difficulty rules.

### Optional contractor data

Add `contractors` following the invented fixture. Without it keep hires in Notes.
Supply up to 100 inclusive `hire` ranges covering 00–99 once each, with distinct
single-line names up to 32 characters, salary in whole credits, combat and
instinct from 0 to 99 and wounds from 1 to 99. Use no @ in names or motives.
Provide `motivations` as an empty list for typed motives only or one name per
face, up to 100 characters each. Supply dice and sides for `loyalty` with an
addend that keeps results in 0–99, for `hazard` and for up to two `extreme`
pools. The hazard maximum cannot exceed 999 and exceptional pools must
be distinct. Supply `raise` as an integer from 1 to 99. Loadout rolls require
both creation and combat data.

## Ships

### Installation and data

Back up the database and private file together. Migration `109_mosh_ships.sql`
adds ship cards, installed items and current berths. Migration
`111_mosh_ship_repairs.sql` adds one table for numbered issues.
`112_mosh_ship_combat.sql` adds enemy cards, engagements, sealed movements
and pending hits. `113_mosh_ship_economy.sql` adds ship terms and recorded
fitting changes. Rehearse on a copy first. After combat writes, stop before
reverting even if the old build starts. Follow the [112 rollback checks](code/release.md)
and keep the executable and private file together.
An older bot will ignore open issues, so avoid playing across versions. Without the optional `ships` object, keep
the ship in Notes. Follow the invented example in `tests/mosh_fixture.json`.

- `list` accepts 1–30 profiles. Supply a unique name, make and model,
  jump, class, thrusters, battle, battle_base, systems, hull, crew, cryopods,
  escape_pods, fuel capacity in fuel, hardpoints and upgrades (slot counts).
  Supply weapons as name and bonus pairs, installed as upgrade names,
  output as an integer or a dice and sides object, needs_weapon as a boolean,
  cost in credits, page and a short original note. Use the individual SBT
  profiles on pp. 10, 12, 14, 17, 19, 20, 23, 25 and 26. Preserve the printed
  total. It must include every installed weapon bonus. Verify all nine
  profiles separately, counting fighters as well (SBT p. 29).
- `megadamage` runs in total order starting at zero. Each row needs total,
  name and a short effect in your own words. Supply each code once. Use
  fuel_leak, weapons_offline, navigation_offline, hull_breach, life_support
  and finally destroyed. The last row covers higher totals too. Navigation
  needs chance (percent), and destruction needs dice (count in dice,
  sides and a unit word). These fields are optional on other rows.
  Percentile dice run from 00 through 99. A chance triggers below the
  given percentage (our convention, PSG p. 17 and SBT p. 35).
  For fire, put spread and local corrosion damage in the effect. Set the
  row's optional `smoke` to the code of a toxic hazard from care. Its die
  and Save supply the smoke reminder.
- `rules` needs crew_stress, jump (dice and sides) and `breach_save`.
  Set `ships.rules.breach_save` to the Body Save code. The recovery rule
  is independent. Use the fire Wound column for explosions or give its code in
  `ships.rules.explosion`. Keep these bindings consistent across installs.
  Install care for the shared oxygen roll. Pending rolls keep their recorded
  results. Live restrictions follow the installed tracker.

### Optional economy data

Install `ships.economy` with the other private tables. Use the invented
example in `tests/mosh_fixture.json` for structure only. Without this part,
use Notes for equipment and work out bills, supplies, distress and company
finances at the table. Existing travel, repairs and combat still work.
A Warden seeing an inactive economy warning on a manifest should restore
the matching content before using the stored terms and fittings.

- SBT pp. 2, 30 and 40. `prices` holds `core` and a `fuel` map keyed by
  Class digits 1–9. Omit unlisted grades. Money is whole credits from
  zero through 999,999,999,999. Under `payers` supply `company`, `military`,
  `owner_operator` and `freelancer`. Each maps `refuel`, `cores`, `repairs`,
  `upgrades` and `weapons` to `covered`, `approved` or `crew`.
- SBT p. 12. Optional `rest_model` pairs the exact listed profile `name`
  with `extra` (1–99), a manual Stress reduction on successful Rest.
- SBT pp. 5, 28–30. Give every entry in `fittings` a unique `name`,
  optional `aliases` for existing equipment, `kind` (weapon, minor or major),
  Class I `price` (null for negotiation), `time` and `port`. Keep names
  and labels to 40 characters each. Weapons require `bonus` (0–99) and
  may give a Class I `resupply` rate and `defensive` flag. Match names
  without regard to case. Write original `reminder` text (120 characters)
  with a `topic` of battle, movement, travel, repair, rest or none (manifest
  only). Use single lines without mentions.
- An upgrade may have one `effect` object. Use `code` and the matching
  parameters. For `score` give `field` (thrusters or systems) and `amount`.
  For `max_fuel` and `upgrade_slots` give `amount`, for `max_hull` a
  `value`, for `hardpoint` a price `factor`, for `jump` a `rating`.
  For `output_step` give `steps` as pairs of output strings, old then new.
  For `capacity` give `field` (crew_capacity or cryopods) and `per` Class.
  The codes `class_step`, `rest_sign` and `ignore_hit` need no parameters.
- SBT p. 41. `bankruptcy` has `start` (pool with `add`), `failure` (pool
  with a credit `multiplier`) and two lists, `critical` and `success`.
  Each lists four distinct outcomes by `name` and `code`. Supply `upgrade`
  and `repair` with minor or major `kind`, a pool or fixed `count` for
  repair, a pool for `raise`, and either a `pay` pool with `multiplier`
  or a `salary` pool. Pools use `dice` (1–10) and `sides` (2–100).
- SBT p. 33. `distress` needs a `die` (2–100) and ordered `rows` with
  inclusive `low`, `high` and an original `name`. Cover zero through
  die size minus one. Give responding rows a pool and `unit`. A row
  may name an installed `save`, optional `sign` of minus and a `loss` pool.

### Optional upkeep data

Add `upkeep` under `ships`. With only the older tables, Wardens manage
starting wear and repairs in Notes. The extra actions and check purposes
require upkeep. Existing open effects remain attached to their ship.

- `issues.die` takes 2–100. Cover faces zero through die minus one once
  each in `issues.rows` using inclusive `low` and `high`. Use the d100
  table on SBT p. 39 for the private installation. Give each row a
  `kind` (minor or major) and a single-line `name` up to 48 characters.
  Optional `effect` is a reminder up to 120 characters. Avoid @ in both.
  Use the optional row key `reminder` to show an issue in context.
  `air_supply` names it on campaign info and oxygen changes without
  spending extra air. `travel` shows its required effect text on jumps
  and travel spends. These labels also apply to existing issues with
  the same face and name. Stored losses keep their original rolls.
  Write original summaries. Set `effects` to a list of up to four
  objects with a `code` and the matching parameters below.
- `repairs` needs `start`, `minor_days` and `major_cost`. Each has
  `dice` (1–10) and `sides` (2–100). Include `add` (0–10) for start,
  keeping the maximum at 20 entries. Also give `maintenance` and
  `after_battle` their own `failure` and `critical` counts (1–4 each).
  Follow SBT pp. 35 and 38. The fixture uses different dice.
- Bind `minor_repairs` and `major_repairs` to the two text areas of the
  ship form. Export prints numbered open issues and effective numbers.
  Inspect omissions for overflow or an undecided capacity. Import reports
  repair text without creating issues. On updates it skips impaired numbers
  to avoid counting losses twice. The private export notes give stored
  bases and individual losses. On any import with repair text, compare
  those notes with the form first. Put the bases back in the PDF if
  effective Battle or reduced slots conflict with the fitted equipment.
  Re-upload after correcting any conflicts. If wear was imported in the
  numbers, restore the bases with `/ship adjust` first. Use
  `/ship issue ship:N move:add` for missing work. Adding by face applies
  the effects with fresh rolls. A typed name only records a reminder.

### Running a ship

1. In a linked campaign a Warden previews `/ship new`. Pick a model or give
   three Stats for a custom ship. Unspecified custom numbers start at zero.
   Give `crew` for a custom ship's capacity. Without it the manifest shows
   capacity as not set and never warns about crowding. Typed Battle uses your score. The table checks for working weapons
   before rolling. Without them Battle fails automatically (SBT p. 35).
   For custom fuel the starting amount also sets capacity. Use `/ship adjust`
   to change a maximum before raising its current value. Wardens can rename
   with `/ship set`. `/ship retire` previews retirement and its cleared crew
   before Confirm. During a fight the reason menu stays empty for both ships until
   a Warden ends the engagement with `/ship engage ship:N move:end` on the crew ship.
2. Members read `/ship list` privately. Select a ship for history. Its maker
   can also use `/sheet`. Use `/ship crew ship:N move:board` or
   `/ship crew ship:N move:leave` for your seated character. Boarding
   another ship moves the character. Wardens can specify sheet, contractor
   card or the new total of others. A contractor’s maker or controller may
   place that contractor. Dismissing a contractor clears its berth.
   Check the roster before rolling. Record station assignments in Notes.
3. Aboard players and Wardens may update the manifest, change the transponder,
   move fuel and make public checks. On `/ship check` use one learned skill
   if relevant. A Warden specifies its helper aboard. To roll without a
   skill, omit `skill`, `helper` and `helper_effects` together. Pending skill loss
   must be settled first. A suspended bonus contributes zero (PSG p. 21).
   Record the reading with `helper_effects` and set the signs separately.
   The ship history keeps the full list of helper reminders.
4. On failure use **Take my Stress**. A Warden may accept all outstanding
   ship shares together. The same control applies to crew-wide Panic effects.
   Decide proximity individually for Close effects (PSG p. 21). Excess
   waits for an individual Stat or Save selection.
   The recipients are fixed at the roll. Leaving the campaign closes a share.
   The first post names owners with shares. Edits show open shares silently.
   Shares and check receipts, including breach Saves, can notify up to 100 owners.
   The sender gets a private list of any others to alert.
   On a critical failure each acceptance calls Panic for that character.
   Reopen calls with `/campaign required`, also after restarting. Wardens
   use `/warden waiting` to find calls and offers and `/warden withdraw` to
   cancel a mistaken call. Use `/rolls` in the original channel to reopen the
   post. No ship Undo. Correct accepted Stress through `/warden adjust`.
5. Wardens preview one hit with `/ship damage`. Confirm rolls any dice.
   Use `/ship fuel` to spend, add or siphon fuel, buy cores or jump.
   Correct core counts with signed adjustments. Correct ship numbers with `/ship adjust`. This records a
   new entry without rolling effects or undoing calls. Keep deck details in Notes.
   Use `/ship repair` for work. Use cargo for the freight list. For temporary
   restoration keep the total unchanged (SBT p. 37). Resolve affected
   checks by hand, including Stress for everyone aboard on failure and
   Panic on critical failure. The tracker still enforces the current row.
6. Leaving removes your berth. Ending the campaign closes open ship offers
   and called checks. Its confirmation counts them. When play ends, the
   maker and campaign Wardens can use `/ship list campaign:N`, including
   after a relink.

### Readings and manual steps

- SBT pp. 4–7 and PSG pp. 18, 21. The same three scores serve for checks
  and Saves. Roll below the target with the installed failure cutoff.
  A normal critical success stands. Failure costs everyone aboard Stress.
  Critical failure adds Panic. Our delivery uses individual acceptance so the
  roller never changes a different player’s sheet. Contractors have neither
  track (PSG p. 40). The Warden handles people without eligible sheets.
  SBT p. 7 allows ship-wide signs but its example uses a helper’s condition.
  Choose either reading at the table. True includes helper conditions,
  false considers ship-wide effects only. Omit the option to record just
  the sign. The bot does not infer signs from reminders (PSG p. 19).
- SBT pp. 4–6, 8–9, 10–26, 28–29 and 33. Use combined jump and class
  notation. Class-0 craft without ship scores require custom numbers.
  Turning off identification can attract enforcement. Crew capacity is for
  humans. The displayed total includes all recorded passengers. Exceeding
  capacity warns only. Check breathers yourself. The profiles state tank
  size. Our defaults of a full tank and zero cores are editable.
- SBT pp. 4, 35, 37, 42 and PSG p. 28. Our armour reading subtracts Hull.
  Smaller hits leave Hull intact. Equality breaks it with no excess.
  Add only the remainder and use just the resulting row. A zero increase
  never repeats a consequence. At destruction roll the evacuation interval
  once and track time manually. Pods stay visible. A leak adds one unit
  per fuel spend. Lost navigation blocks Thrusters and the hit checks
  for data loss. Battle automatically fails without operational weapons.
  The table decides whether this costs Stress. Use signed sheet adjustments.
- SBT pp. 4, 35 and PSG pp. 29, 33. A breach calls Body per eligible sheet.
  On failure the Warden issues one explosive Wound with `/warden damage`
  using direct and the matching kind. Resolve critical ejection manually.
  For life support use the proposed `/warden oxygen` roll after correcting
  the breathing count. One supply serves the campaign. Track radiation
  increases after the first interval and judge emergency power yourself.
- SBT pp. 4, 35 and PSG p. 32. Each round, track the rapid spread of fire.
  In burning areas apply 10 corrosion damage via `/warden damage`. Check
  smoke throughout the ship separately. A rebreather or armour supplying
  oxygen protects against smoke. Each exposed player uses `/hazard` for
  1d10 damage each round, halved on a successful Body Save. Resolve
  exposure for people without sheets by hand.
- SBT pp. 2, 30–31. Spend one fuel per travel month up front and one to
  change course. A jump requires a drive and consumes one core. Roll its
  duration at confirmation. Allow about two weeks to approach a jump point.
  Pay approach fuel separately. Time dilation and travel estimates stay
  with the Warden. No clock advances automatically.
- Crew ship checks are public. See [Ship economy](#ship-economy) for
  equipment, bills, distress and Bankruptcy.

### Ship combat

Install `ships.battle` in the private content file. Follow the shape of the
invented example. Without it, run the fight with `/ship check` and
`/ship damage` and track range and bids yourself.

- `ranges` holds 2–25 entries from closest to farthest. Give each a unique
  `name` of 1–24 lowercase English letters and an integer `evade` minimum
  from 1 to 9999. Set `reach` to the last band ordinary weapons can reach.
- Use integers for `failure` and `fumble` (own damage, 1–999), `critical`
  (output multiplier, 2–99), `class_step` (exact Class difference for
  advantage, 1–9) and `morale` (die size, 2–100). Use SBT pp. 32–35 for
  the actual settings. Preserve band names while engagements are open.

**Prepare and open** (SBT pp. 4–7, 32, 34–35). Wardens, including assistants,
use `/ship enemy` with a listed model or all three typed scores. A typed card
accepts Class, Hull, starting fuel, armed status and fixed or dice output.
Missing numbers start at zero. Positive output implies armed unless overridden.
Listed weapons decide armed status on a model. No crew, starting wear,
maintenance, upgrade automation or PDF on enemy cards. Use `/ship list` for
their private section and select a card to read its notes, numbers, tracker,
engagement and movement history. The primary Warden holds the cards, including
those created by assistants. Wardens can correct them with `/ship adjust`,
apply manual hits with `/ship damage` and close them with `/ship retire`
after ending combat. Keep the campaign number to read archived cards.

Use `/ship engage ship:N move:open enemy:E band:<band>`. Our convention is
one pairing per vessel, with the band stored until it changes. Play extra
opponents with separate checks and manual damage. Opening tells those aboard
and shows the enemy name and Class even at long range. This is our disclosure
choice. The Warden describes what sensors actually reveal. Public dice and
outcomes can give clues to hidden values, including weapons being offline.

**Move** (SBT pp. 32, 34–35, 37). The Warden seals first with
`/ship move ship:E course:pursue fuel:N` or chooses evade or maintain.
Resealing replaces the choice privately. The latest seal at Confirm applies.
A replacement during a crew preview is marked in the Warden's history.
Changes to the enemy's available fuel or movement restrictions cancel the seal
regardless of the order. The crew can tell it was cancelled and sees the next seal notice.
Only the order and burn stay hidden. Seal again before declaring. A player whose active sheet is aboard
or a Warden uses the same command on the crew ship. Confirm spends both bids
and reveals the courses. The evade minimum counts toward the bid. Pursuit can
cost nothing. By our convention, navigation offline permits only maintaining.
Leaks cost extra on a spend. Choose how overlapping leaks combine. If counting
leaks changes advantage, the Warden chooses at reveal. Otherwise compare bids.

- For opposing courses use the two Thrusters buttons or
  `/ship check ship:N subject:thrusters`. A Warden rolls for the enemy.
  The next check on each side settles the exchange. Higher burn gets
  advantage, equal burns give neither side a sign. Checks in the exchange
  are public. Use the command for extra signs or a crew helper.
- Success beats failure, a critical success beats ordinary success, and
  ordinary failure beats critical failure. Shift one band toward the winning
  goal. Ordinary ties hold. For matching critical results or matching active
  goals the Warden decides with `/ship engage ship:N move:range band:<band>`.
  A range correction cancels unfinished movement. Spent fuel stays spent.
  If navigation fails before a required roll, set the range by hand or end.
  Wardens can resume unfinished movement on `/warden waiting`.
- Maintain costs nothing and lets the other side achieve its goal without a
  check. Our calls are to hold if both maintain and stop at either limit.
  Decide escape and boarding at the table.

**Attack** (SBT pp. 6–7, 35, 37 and PSG pp. 18–19, 21). Inside reach each
side uses `/ship check ship:N subject:battle` on its own ship. The same
people roll as for movement. A Class advantage applies to both check and
output at the specified difference. For a wider gap assume the larger ship
wins head-on unless the Warden decides otherwise. Add any sign manually.
Like signs count once, opposite signs cancel. For manual effects decide which
rolls are affected at the table (SBT pp. 28–29). Use `advantage` and
`disadvantage` for the check, `output_advantage` and `output_disadvantage`
for output. Set both sets separately when the effect applies to both. Our reading multiplies the rolled total on a critical success.
For crew failures use the Stress offers and follow any Panic calls.
Enemy checks take no helper or skill. Outside movement and attacks the
Warden may conceal an enemy check with `secret:True`.

Wait for both attacks before the Warden presses **Apply hit**. Each hit
belongs to its target. Start with the roll you want. If several opposing hits
match in that fight, choose the other roll explicitly. The preview names the
pair. Apply the first alone to keep the other hit pending.
Choose whether to combine before Hull or add the failure after Hull, even
for a lone failure. Fragile ship readings are separate. Confirm resolves
the tracker at the resulting total. A smaller incoming hit leaves Hull
intact. Reaching Hull removes it and passes the remainder through.
The destruction row stops ordinary action. Crew receipts are public.
Enemy receipts stay private and the table sees that the hit was applied.
Use **Void mistaken hit** on an attack or in the reading choices to cancel a pending hit.
For repeated mistaken checks, use the group Void button on `/warden waiting`.
Review the roll numbers before confirming. It clears up to 40 pending own failures
for one ship in one engagement. It leaves opposing hits and Stress alone.

With no working weapons, Battle fails automatically and the opposing attack
succeeds without check dice. The Warden chooses whether failure damage
applies and handles any automatic failure Stress with `/warden adjust`.
If neither ship can shoot, settle the conflict manually. Use `/ship damage`
for output that a typed crew manifest does not specify.

A listed model marked `needs_weapon` with only defensive equipment can
make the check but inflicts no hit, including through an opponent's failure
(SBT pp. 23, 29). With economy installed, a recognised offensive weapon
counts even after import. A custom fitted weapon also counts. For older
unidentified equipment use the original model flag. Without economy only
the original flag decides defensive status. Long lists appear on the
manifest. Wardens can arm a bare model with a spare hardpoint using
`/ship fit ship:N move:install item:<weapon>`.

**Morale and ending** (SBT pp. 17, 33, 35, 37 and PSG pp. 17–19). After an
enemy takes damage, the Warden uses `/ship check ship:E subject:morale`.
Set `disadvantage:True` for patrol craft on routine police duty. A low result
favors a hail. When a zero appears choose between counting it as zero
(by analogy with the distress table) and as the highest face. The bot shows
both outcomes, including the choice of die. A result strictly below the
current total allows a ceasefire offer. This check stays private. Players decide
whether to surrender. Use `/ship engage ship:N move:end`. Review each vessel’s hits
from this engagement and earlier ones in the campaign, plus any movement that
will lapse. Only hits from this engagement appear on the new end post. **Cancel** keeps the engagement open.
**Confirm** checks the preview again before ending play. Unrevealed orders stay private. Use the end post for outstanding hits and follow the crew
report prompt below. A report while a hit waits cannot cover later
Megadamage. Applying the hit names the crew aboard. Calls for individual
Saves notify the affected players. Wardens can reopen hits from any fight in the campaign
on `/warden waiting`. Apply or void them before retiring or deleting either
vessel. Archiving freezes outstanding decisions and blocks those deletions
permanently. Nothing advances a turn or counts rounds.

**At the table** (SBT pp. 28–29, 32–33). Handle scanning, detection, hailing
delays, transponders, boarding craft, fighters, countermeasures,
point defence, missiles, particle beams, long-range railgun shots, targeting
sensors, jamming, signature changes and fuel injector bids manually.

### Wear and repairs

- SBT p. 38. At Confirm, `/ship new` rolls 1d5+1 starting issues. Set
  `condition:False` to skip. A new import also skips. On these and older
  ships the Warden can roll once with `/ship issue ship:N move:start`.
  To finish setting the condition by hand use `/ship issue ship:N move:manual`.
  This closes the starting roll option without adding issues. Closing
  entries never resets this option.
- SBT pp. 6–7, 35 and 38. Once a year, crew aboard or a Warden use
  `/ship check ship:N subject:systems purpose:maintenance`. A lead
  engineer aboard may warrant `advantage:True` if the Warden agrees.
  After a fight in which the ship gained MDMG, use
  `/ship check ship:N subject:systems purpose:after_battle`.
  Our reminder counts a hit that increased the total since the last
  such check. Earlier recorded hits can prompt on first view after the
  upgrade. Nothing rolls on viewing. Correct mistaken totals with
  `/ship adjust`. If no battle report is owed, the Warden can confirm
  `/ship issue ship:N move:dismiss_report` to clear the prompt without
  a roll. This covers all hits so far. A later increase from a hit
  prompts again. Decide when the fight ends. Both checks add one issue
  on failure or two on critical failure, alongside the usual crew Stress
  and critical Panic procedure. Our reading applies the general failure
  rule to the after-battle check too. Success adds nothing.
- SBT pp. 38–39. Wardens use `/ship issue` to add by face, add a typed
  minor or major name without automatic effects, strike errors or worsen
  an entry. Our convention counts repeats separately. To merge a repeat
  with its predecessor use **Same issue** and confirm the strike. Fixed
  and struck entries leave the manifest. History retains the signatures.
- SBT p. 38. A Warden or crew member aboard can use
  `/ship repair ship:N target:issue entry:E` for minor work during
  flight. Allow roughly 2d10 days. Under pressure or short of supplies,
  ask the Warden before confirming. Resolve any requested Stat Check
  with `/test`. Failure needs more time and materials. On critical
  failure cancel the repair. The Warden uses
  `/ship issue ship:N move:worsen entry:E` to make it major.
- SBT pp. 35, 37–38 and 40. Major work is for Wardens in port and can
  take months to a year. Select the entry or use
  `/ship repair ship:N target:hull amount:1` or
  `/ship repair ship:N target:megadamage amount:1`. Set the number of
  points needed. Each point or major issue costs a separate 1d5 times
  Class in mcr. We leave Class 0 pricing to the table. The company pays
  approved bills, the military covers mission costs, and freelancers and
  owner-operators pay their own way. No automatic payments. Use
  `/warden pay` or `/credits change` in credits. Repairs stop at the
  effective maximum. Restoring a tracker row never replays its hit.
  Retired or destroyed ships cannot take work. Use `/ship adjust` only
  to correct a stored value.

### Ship economy

**Bills and fuel** (SBT pp. 2, 30–31, 38, 40). A Warden sets
`/ship set ship:N employer:company` or chooses military, owner_operator,
freelancer or none. Check the payer on each bill. Approval and payment
are manual. Use `/credits change` for your own sheet or have the Warden
use `/warden pay`. Our convention charges ammunition to the weapons
category. The bot never assumes how a crew splits a cost.

Crew aboard or a Warden can use `/ship fuel ship:N move:add amount:K`
or `move:cores`. The quote assumes purchase in port. Agree on missing
prices. With `move:siphon`, K leaves the source. Use `source_class`
for an unrecorded vessel and deduct its fuel manually. A Warden can
instead enter `source` to update both tanks together, including a
wreck still on the books. The enemy tank stays private. A lower adjacent
Class gives half, a higher adjacent Class double. Our conventions use
equal exchange within a Class and require whole pairs when halving.
More distant grades cannot mix. No leak surcharge applies on filling.

**Fitting and removal** (SBT pp. 4–6, 28–29). A Warden uses
`/ship fit ship:N move:install item:<name>`. Check the port and allow
the indicated time yourself. A weapon uses a hardpoint and adds its
bonus to total Battle. We count one slot per upgrade. Price scales by
Class. Each recorded hardpoint increase still fitted counts toward the
next price step. Include earlier unrecorded mounts by entering a total
`price`. Supply a total for Class 0, variable prices and custom work.
Give custom items a `kind` and custom weapons a `bonus`. Use `price:0`
for work paid elsewhere.

Our reading never lowers a maximum or drive rating at installation.
For crew or cryopod capacity choose between the Class figure as a new
total and adding that much when these differ. Enter `increase:K` to add a
smaller amount within the allowance. Check the preview before paying for
a zero gain. We do not recalculate earlier
work on a Class change. Choose whether current Hull also gains the
increase or needs repairs. A repeat at the same Hull maximum adds nothing.
For stacking effects choose whether another copy adds its effect
or occupies a slot in name only. The receipt records the reading.
For output outside the listed steps, use `/ship set ship:N output:2d6`
with the agreed expression (0–999 or 1–10 dice with 2–100 sides).

Use `/ship fit ship:N move:remove item:<entry>` for removal or loss.
Select the entry from suggestions. The stored difference is reversed.
Clear conflicting loads, current amounts or later output steps first.
For jump, maximum Hull and either capacity, remove later fittings on that
field first. Check and undo corrections to the raised figure before removing
the fitting, then reapply any corrections still needed. Our ruling floors
current Hull at zero if damage has already used the added Hull.
A model or import without recorded changes loses the name only. Correct
figures with `/ship adjust`. Replacing weapons or upgrades by import
drops the fitting records for that group. Check the form totals.

Our convention treats a berth as being aboard for medical Rest advantage.
A matching preinstalled name counts. Separately, for a listed model with
its own Rest benefit (SBT p. 12), the result reminds the Warden to apply
extra relief by hand on success, respecting Minimum Stress. At a hit the Warden can spend a
matching safeguard, including against fixed damage. Ignore one hit,
replace the fitting and leave the tracker and report status unchanged.
For a pair, apply separately to ignore just one. Conditional equipment
appears as reminders. Track shop supplies, emergency power, scanning,
concealment, laboratory use, hangars, cosmetics, stasis and weapon
specials manually. Agree on injector bids, targeting and travel modifiers
before rolling or spending. No time is counted.

**Weapon supplies** (SBT pp. 2, 30, 34–35, PSG p. 19). We count a crew
Battle check within a pairing as firing, including automatic success.
On ending, resupply is owed. Crew aboard or a Warden uses
`/ship fit ship:N move:resupply` in port when all rates are known. We price each
mounted weapon separately. Otherwise use `/ship fit ship:N move:resupply price:<credits>`
with the agreed total for just the unpriced weapons, or the entire cost
for a typed ship with no weapon list. For fights opened before supply
tracking, check the end post. If the bot cannot attribute firing, the
Warden moves ready to owed with the signed correction below when needed.
Our reading counts
the next fight even without firing. It opens short with disadvantage
on Battle checks alone. This applies while short even outside a managed
fight and never changes output dice. Like other signs, equal signs do not stack and
opposite signs cancel. The following fight opens empty, so Battle fails
automatically. The Warden chooses whether the opponent automatically
succeeds as against disabled weapons or rolls normally. Review extra
damage at Apply. Resolve automatic failure Stress manually. The Warden
handles enemy supplies and records outside fights with
`/ship adjust ship:N field:resupply amount:1`. Signed steps follow
ready, owed, short, empty.

**Owner operations** (SBT p. 41, WOM pp. 39, 48, 50–51, PSG pp. 18–19).
Selecting owner_operator first rolls the starting Save at Confirm.
Changing employer hides it and preserves it. The table calls for the
yearly or quarterly roll. We allow crew aboard or a Warden to use
`/ship check ship:N subject:bankruptcy`. Use the usual Save rules,
including doubles, the high failure band and optional signs. With a penalty
to all rolls (SBT p. 39), decide whether this is ship business subject to
that penalty or a separate company roll. The post records your choice.
Neither reading changes the dice for debt or awards.

On success, open **Choose outcome** on the roll. One confirmed choice
settles it for everyone. Our ruling caps a raise at 99 and shows any lost
points. Retirement forfeits open choices. Check the counts before signing.
Redeem an upgrade with `/ship fit ship:N move:install item:<name> price:0`.
Track the number of repairs left and use
`/ship repair` with `covered:True` for awarded major work as Warden.
Our reading treats these as vouchers. For crew bonuses choose one roll
shared by all or a roll per eligible player sheet aboard. Use the printed
Warden pay commands once. Agree salary rates and handle other people
manually. The roster at confirmation determines the listed recipients.

Failure increases the ship debt. Critical failure leaves the amount to
the Warden. Use `/ship adjust ship:N field:debt amount:-K` for a repayment,
positive amounts for new debt, and field bankruptcy for Save corrections.
Enter and read ship debt in whole credits.
The example includes everyone in Stress while the general Save rule
points to the roller. Accept individually as agreed. Our reading assigns
no automatic Panic to a company. Decide personal consequences manually.
Each player uses `/credits debtors amount:1` if a new lender counts
personally toward Minimum Stress. Agree terms, interest and instalments
at the table. No loans or salaries run on a schedule.

**Distress** (SBT p. 33). Crew aboard or a Warden uses
`/ship distress ship:N` even after destruction, before retirement.
Confirm rolls the response using zero as the first face. We call each
eligible player sheet aboard when required. Answer on the post or in
`/campaign required`. Any distress disadvantage joins the other signs.
On a failure, lower every Stat and every Save on that sheet. The Warden rolls
the indicated loss by hand. Agree whether to roll once per failing sheet or
once per field. Run each numbered `/warden adjust` on the call with a negative
amount. Resolve people without sheets by hand.

Keep trade and cargo income, crew shares, tickets, shuttles, towing,
small craft and hangar operations at the table. The freighter estimate
does not assign a recipient. Handle customs, contraband and salvage as
Warden rulings (SBT pp. 2, 14, 17, 19, 29–30).

### How open effects work

These are our implementation choices for SBT p. 39. The book leaves
stacking, rounding and some consequences to interpretation.

- `score` lowers `field` (thrusters, battle, systems, max_hull or
  upgrade_slots) by `amount` (1–100) or a `dice` and `sides` pool
  rolled once on opening. Values bottom out at zero. Current Hull is
  capped while impaired. We preserve the stored values until changed.
- `maintenance_sign` gives disadvantage on annual maintenance only.
  `all_rolls_sign` gives it on every ship check. Decide separately about
  personal rolls aboard, travel times, malfunctions, work durations and
  other dice. Apply those rulings manually. As on other
  checks, multiple sources of one sign count once and opposite signs
  cancel (PSG p. 19).
- `fuel_leak` costs one additional unit per spend. With the tracker leak
  (SBT p. 35), choose whether the two overlap or add. `fragile` adds
  `amount` (1–100) to each hit. Choose whether to add it before comparing
  Hull or to the remainder afterward. Review the choice at Confirm.
- `core_failure` and `jump_delay` take `chance` (1–100 percent).
  Check the core first. We stop on failure without consuming a core.
  Rule on the jump and consumption manually. Correct cores with
  `/ship adjust`. A delay replaces the normal travel time (SBT p. 31)
  with a pool using `dice`, `sides` and a `unit` word up to 16 letters.
  Decide between simultaneous replacement durations at the table.
- `capacity_half` halves capacity. For fractions choose either adjacent
  integer, including for oxygen (SBT p. 35 and PSG p. 33). Check the
  number of breathers separately. `minimum_stress` gives an `amount`
  (1–100). Wardens adjust each affected sheet individually with
  `/warden adjust sheet:N field:minimum amount:1`. Use the actual amount,
  track boarding and departures, and reverse only applied changes when
  they end. Ship actions never edit a passenger's Minimum Stress.
- `low_air` and `cryo_delay` require the row's `effect` text. The first
  names the ship on campaign info and oxygen changes. Match the campaign
  supply to the right vessel. When low, handle the extra daily loss
  with `/warden oxygen move:adjust amount:-1` using the actual loss.
  The second adds the extension to a passenger's cryosickness offer
  and saved reminder. Track time yourself (PSG pp. 32–33).
- `hazard` needs an installed care code in `hazard`. Use `/hazard` for
  each exposed player. Check shielding first (PSG p. 33). Follow text
  reminders manually, including oxygen loss, journey changes, longer
  cryosickness, temperature, power, range and legal complications.
