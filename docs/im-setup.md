# Imperium Maledictum on Discord

This English bot records character sheets, tests, opposed results, Fate, wounds, Critical
Wounds, conditions, weapons, armour and gear. Give it a separate
Discord application and invite that bot with slash commands enabled and the Send Messages
and Send Messages in Threads permissions. Install the project's Python dependencies.
Work from the repository root.

1. For live play, create a private UTF-8 `im.settings` with `IM_APPLICATION_ID` set to
   the live application's numeric ID. Run `python scripts/set_token.py im` and paste the
   token at the hidden prompt. Clear any inherited `DISCORD_TOKEN` before launching.
   Restart the service after rotating a token.
2. Write `im-data/im-content.json` from your copies of the rulebooks. This private file
   is not distributed. To store it elsewhere set `IM_CONTENT_FILE` in the settings file
   to an absolute path or a path relative to `im-data`.
3. Run `python -m apps.im_bot.main`. The bot checks the settings and content, verifies
   its identity, prepares `im-data/im.sqlite3` and registers commands. Use `/help` in Discord.

For [shared testing](TEST_BOT.md), include `im` in `GAMES` and put the private test
content in `im-test-data/im-content.json`. Stop the previous test copy and run
`python scripts/run_test_bot.py --universal`.

## Free dice and bug reports

Use `/roll expr:2d6+1` for public numbered dice, including damage and table rolls.
Add or subtract dice and whole numbers. There are no sheet terms or private option.
It changes no sheet and has no history entry or code. Find recorded tests with `/rolls`.
On a shared bot, use a server channel set to this game. See **Free dice and bug reports** in `/help`.

Send `/report text:What went wrong` here. Add `roll` or `code` for a test you can see here.
The private reply gives the report number or tells you to retry. The limit is 1,000
characters and one report per person every 20 seconds per game database. The host can
read your text, account and channel IDs, campaign role, sheet revision, Wounds and Fate,
recent visible tests, open questions and delivery status. Campaign history is included
for GMs and assistants. A missing or inaccessible test leaves the ticket unlinked.

On a universal host, use `python scripts/reports.py --game im --db PATH list`.
Replace `PATH` with this installation’s `IM_DB_PATH` (default `im-data/im.sqlite3`).
Keep the path under the game's data directory. The separate launcher can omit `--db PATH`. Set
`IM_ISSUES_URL` to an HTTPS issue form to offer a link, or leave it empty to disable it.
Leave `IM_DISCORD_GIVE` unset for host moves only. Set it to `1` and restart to test Discord Give.
Opening the link sends your text and basic game details to that site. Review the optional
file before attaching it yourself. It uses stand-ins for people and omits names and typed
text, but can reveal outcomes. GM files carry a spoiler warning. The host can retrieve
the saved file with `share` even with the link off.

## Who is pinged

| Event | Who gets an alert |
| --- | --- |
| A GM applies damage, criticals, healing, treatment, conditions, standing, XP awards or corrections | Each owner whose values change, including group awards and session resets. |
| Wounds, conditions or combat results | The owner if someone else changes their sheet. A card without a player is silent. |
| An incoming attack | The aware target's player when a defence is due. Open opposed tests invite everyone silently. |
| Care | A fresh successful public offer alerts the patient. Failed or repeated offers are silent. Recovery, ongoing effects and checks that settle a condition alert the owner when someone else changes their sheet. |
| Corruption | The owner on a visible change by someone else or a new decision for them. Reviews, unchanged totals without a new choice or entry, reopened items and private displays are silent. |
| Standing reminder | Confirming dismissal changes the owner's sheet and alerts them. A mission reminder alone is silent. |
| Influence request | A new request alerts the primary GM in a separate line in the original linked channel. The old test edit, review, withdrawal and retries are silent. Check **Influence requests** if the channel was unlinked. |
| Talent request | The primary GM on a new request. Approval or denial alerts the asker. Withdrawal, reviewing the XP request list and editing an old post are silent. |
| Extended task | GM operations to open, count, correct or set the goal or limit are silent. Check the task for progress. |
| Concealed GM test | No alert until the first live Reveal, which alerts the sheet owner. |
| A join request | The campaign GM. Invitations, membership decisions, removals and assistant changes alert the person concerned. |

Only the first live post can ping you. You never ping yourself. Two posts for the same
action give you one alert at most. Quiet changes, hidden values, unowned cards and open
challenges have no recipient. Reveal is a new event. Edits, copies, retries and recovered
posts are silent. A new answer after a restart can still alert someone.

The first 100 distinct recipients can get a ping. The post names the rest. If Discord
confirms someone is absent or cannot see the channel, the bot tells the sender privately.
It also names anyone over the limit or whose notification it could not confirm after
a failed post. An inconclusive membership lookup still allows a ping. Discord settings
can mute it. If the bot stops before posting, a ping can be lost. Check outstanding
requests and rolls with the GM after a restart. A missing alert never settles a question.
Use `/gm panel`, `/xp requests` and `/rolls` to find pending actions.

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
their maker. Leave the campaign or ask the GM to remove you before archiving.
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
For a seat on another server, check access with the GM first. Server membership
does not guarantee access to individual channels.

A sheet without a seat needs no invitation. For a seat, use the sheet’s campaign
number from the giver’s private reply. Ask that campaign’s GM or assistant to
deny only the recipient’s pending join request there, if any, or the invitation
command will approve it. Then have them run `/gm invite player:@player` in that
campaign’s channel or add `campaign:<number>` with the sheet’s campaign number.
Anyone returning after leaving, removal or denial needs a fresh invitation.
A GM, assistant or active player in that campaign cannot take the seat.

The invitation must still be open at **Confirm transfer**. If it was withdrawn,
the recipient can press **Accept** on the same open offer after a new invitation.
Taking the seat uses the invitation. The recipient keeps any existing selection
in each scope. Other selections follow the sheet. Pending joins close.
Archive gives up your personal Fate and roll choices and cancels solo extended tasks.
The private result lists their numbers. Restore cannot undo that choice. Resolve attacks
and shared rolls first. An expired attack invitation blocks Archive with no time limit.
Only the starter can use **No answer** on a player attack until the attacking
sheet changes hands. Then the current owner can settle it, as can the original
campaign's GM and assistants while that campaign is active and linked there.
Attacks from cards retain their [card permissions](#attacks-at-the-table).

Both players see outstanding Fumbles in the private Give review. If an expired
attack could expose one, the starter must use **No answer** first. The giver can
roll a Fumble from `/rolls number:N` in its original channel or use **Offers sent**
and **Review open choices** to leave that numbered Fumble unrolled. This records
a permanent choice, even if the offer is withdrawn. The receiver can then press
**Accept** again. If the channel is gone, a host move records outstanding Fumbles
as unrolled, including any still waiting for **No answer**.
Settle open decisions before giving. Before confirmation the
private review lists questions that will move or close. Other unresolved
personal work blocks the change. Finish or cancel personal extended tasks in their original channels. Wait for
roll and Fate windows to close. Guided drafts keep their saved choices.
Past events, rolls, posts and roll codes stay with their original accounts.
After a transfer the bot tries to DM the previous owner and to notify the GM
and previous owner in linked channels. The sheet list shows the latest settled
offer. The GM panel shows the five latest moves, including host moves.
Host moves stay in the campaign event log without a DM or a channel post.

Finish a fight and settle attacks first. Waiting Influence releases on transfer. Talent requests tied to the former player close.

## Playing in a campaign

You can play without joining a campaign. Everyone can open Campaigns in `/help`.
A GM or assistant also sees Running a campaign.

1. Use `/campaign create name:` in a channel or thread. You become the primary GM.
   By default the bot links this place and publicly posts the campaign name and number here.
   Set `link_channel` to False to start without a link. Until you link a place, there
   are no public announcements. Give invited players the campaign number and tell
   them to add `campaign:<number>` to `/campaign join`. The campaign keeps a copy of
   the rules profile in effect when you created it. Read the fixed rulings under **Rules** on the GM Console or in `/campaign info`.
2. Use `/campaign info` to see the campaign number, GM, players and linked places.
   With `/gm channel`, the primary GM can link the current place or choose a
   `target`. Link a forum to include all its posts. A direct link on one post wins
   there. Set `link` to False to remove a direct link and reveal any inherited link.
   GM commands default to the campaign linked here. To act elsewhere, add
   `campaign:<number>`. In an unlinked place the bot can select your only eligible campaign.
3. Use `/gm invite player:` to invite someone. They join with `/campaign join sheet:`
   and their finished character's number. Without an invitation this sends a request.
   Another application replaces the pending one. Open `/gm panel` to pick a request
   and approve or deny it, or specify `player` to open it directly. Inviting a player
   who has already applied approves that request.
4. Each player has one active character per campaign. A sheet can play in one campaign
   at a time. To play in two, use `/sheet` with `sheet` set to the original number
   and `name` set to a new name. Join the other campaign with the copy. Drafts and
   combatant cards cannot join. GMs cannot play a character in a campaign they run.
5. A test counts for the campaign when you use your cast character in a linked
   place. Other sheets and tests with a typed value and no character play as usual.
   Each side of an opposed test keeps its own history. You can still change your
   own roll in the original place within the usual time and cost limits after a
   membership or link change, even after the campaign ends. An open invitation
   from a campaign needs that campaign's link for someone else to answer.
   You still record your own wounds and conditions. For campaign XP, a GM uses
   `/gm award` with an amount and a reason. Choose one `sheet` or set `everyone`
   to True for the whole cast. Check the recipients before confirming. Each gets
   the full amount. Use `/gm take-back` for one character’s latest award.
6. Use `/campaign leave campaign:<number>` before deleting a cast sheet. A GM can use `/gm remove`
   to release a player, close a request or revoke an invitation. Check the details
   before confirming. Leaving keeps the character and its conditions and wounds.

The primary GM can use `/gm assistant` with `enabled` set to True or False to grant
or revoke an assistant's role. Assistants can manage players and requests. Only the
primary GM can manage links, use `/gm rename` or confirm `/gm end`. Ending archives
the campaign, releases its cast, closes requests and invitations and removes its links.

The commands for `damage`, `critical`, `heal`, `treat`, `condition`, `remove-condition`,
`fumble`, `corruption` and `influence` moved from `/gm` to `/cast` for GMs and assistants.

### Extended tests

Use an extended test for work that takes several attempts (core pp. 190–191).

1. In a linked channel a GM or assistant uses `/extended open` with the lead
   character’s sheet, a public name, subject and SL goal. Pick a difficulty
   and optional target modifier. The GM sets the pace and can set a public
   attempt limit with **maximum**. Leave a secret deadline off the post.
   Outside campaigns, a player can record agreed terms on their own finished
   sheet in an unlinked channel. This creates a solo task. The opening post
   warns that a total below zero fails the task even on the first attempt.
2. In that same place, use `/test` with **task**, your sheet and the agreed
   subject. Leave difficulty blank to use the task default, or enter the
   difficulty agreed for this roll. Its post shows the choice. The task
   modifier still adds to yours.
   The GM can allow different skills across attempts or contributors.
   Each participating cast member rolls once in the attempt. A helper
   rolls separately instead of giving the lead Advantage.
3. Check the pending contribution on each roll. Use the normal controls
   for conditions, Fate and, in combat, Superiority. Review the rolls in
   `/rolls`. Once everyone is ready, the GM or solo owner checks
   `/extended list` for the lead sheet and uses `/extended count` once.
   Before counting, use **Exclude roll** in `/extended edit` with the
   roll number to discard a mistaken contribution. Fate stays spent.
   Count accepts all waiting results together. A pass adds at least one SL.
   A miss costs at least one. The task line explains why +0 counts as +1
   and −0 as −1. A Critical or Fumble has no extra effect
   on this arithmetic (pp. 187–191, 196, 213, 220). We read simultaneous
   work on p. 191 as one attempt. Add everyone's contributions before
   checking for a negative total, regardless of roll order.
4. The task completes at or above its goal. A negative total fails it,
   as does using the final attempt below the goal. Open a fresh task
   for a retry. Before the task ends, the GM or solo owner can use
   `/extended edit` to replace the running total, goal or attempt limit
   (zero removes the limit), close or cancel. Every edit that ends the task
   asks for **Confirm**, even with no rolls waiting. Check the roll numbers
   it lists. If the waiting rolls change, review the new question.
   Changes are signed. Ending a task discards any uncounted rolls and
   keeps payments. The journal keeps counted readings fixed.

For patron Influence (pp. 192–193), settle or withdraw a pending request
before counting. A shared adjustment counts only for the reading the GM
shared. A private decision keeps the original SL in the public tally.
The GM gets the roll number privately and handles any correction by hand.
Consider that effect before counting a roll that might end the task.
Settled rolls take no more patron requests.

The task post names what remains by hand. The GM tracks time and hidden
deadlines, approves subjects and settles opposition and special consequences.
Secret GM rolls stay separate because the tally could reveal a result.
If a lead leaves or is removed, a current GM can still list, close or
cancel the task in its original channel. Unlinking lists open tasks
privately for the GM. Relink the same campaign to resume. The confirmation
for `/gm end` names the tasks it will close and any waiting rolls it will
discard. The summary reports discarded rolls only when there were some. Copying a sheet
leaves that play history behind. Deleting the lead removes the tracker.
Recorded tests remain.

### The campaign patron

In a linked place, `/patron action:create` opens one shared post. Everyone in
the channel can read it. The active cast and current GMs choose directly on it.
Each save updates the post, showing who chose what and whose turn comes next.
Use **Choose a step** for corrections, **Done with Boons** to hand over and
**History** to check changes. A change that would discard other choices asks
for confirmation first. Once anyone has pressed **Done with Boons**, removing
an extra Boon during drafting always warns about the GM’s part, even if the
GM has yet to choose anything. If two people save together, the second sees the
winner’s choice and gets any unsaved form text back privately.

**GM view** opens the private steps. A GM can also use **Take over privately**
or start alone with `/patron action:private`. Any current GM can continue.
The table gets a notice when private work starts and the public card at
**Finish**. Check the suggested payment and party fields first. The question
lists each positive starting score by kind, name and value, including positive
contact rows, or says that none will be shared. Other scores, contact notes,
intel, Liabilities and both GM notes stay private (core pp. 17, 28, 42–45, 192–195).

After changing the choices, check **Influence** in GM view. Resolve each
flagged row by editing it, keeping the override or using the new proposal.
Then **Accept rows** and check the party fields before confirming **Finish**.
On the finished card, **View patron** opens the public details and History.
A GM uses **GM view** to edit. On the Influence step select a row to share.
**Reveal now** publishes the signed score and UTC date once. Turning on
**Players follow this row** shares the score immediately and publishes changes.
Turning it off preserves the last disclosure. Each row has its own identity.
A private edit, even a rename, leaves the last disclosed name, kind, score and
date on the party card. The GM sees the same line beside the live row.
A followed rename is announced. **Move row** moves the selected row to an
empty slot or swaps two rows, including their switches. A new row starts
unseen. Choose **Faction** or **Contact** beside an empty row in the editor.
Both kinds can have private notes in **Contacts**. Editing a filled row
preserves its kind. To change it, clear all fields, save the removal, then
add a new row. If another GM changes or moves your selection, check the
refreshed row before pressing again. A removed selection clears.

Removing a known row takes it off the current card and stops following.
Earlier disclosures stay in History. Private saves use the same general
notice. Use **Liabilities** to reveal an entry once. Removing a disclosed
entry leaves it visible as a past discovery (core pp. 37–44, Guide pp. 35–37).

A reveal of a standing or Liability, turning on follow, or a followed change
also posts the signed line as a new message. Private changes only update the
board. The change is saved first. If delivery fails, check the channel before
pressing **Post again** on the private notice. A newer revision supersedes
the retry. Check **History** for earlier disclosures. If the board was
deleted, its replacement carries the signed line once.

**Accepted limit.** A restart between saving a change and posting its
announcement loses that announcement. The board shows the saved value
when refreshed. Restarting never posts the announcement twice.

**Payment grade** lets the GM put either rate first (core pp. 28 and 312).
No money moves. A cast sheet links to the finished patron in its campaign’s
linked place. Open the sheet again after leaving to see the updated links.

During shared drafting, `/patron` brings the post to the bottom for everyone,
even when a GM runs it. To leave the post in place, use **GM view**. Pressing
an expired GM control after 15 minutes or a restart also reopens the current
GM view privately. An expired confirmation never applies the change.
If the post cannot be edited, the bot tries a replacement.
If posting fails, check channel permissions and use the command again. A GM
working alone uses the same command to resume privately.
Ending a campaign closes its patron and history to everyone. Previously
delivered messages remain readable wherever Discord retains them.

### Personal Influence

Use **Next** on `/sheet` to reach Details and **Influence** beside **XP log**.
The owner and anyone who can read that sheet see the character's rows.
There is no link from these choices to the patron's private grid.

- **Add Influence** takes a faction and a signed rating. Leave the contact blank
  for the faction itself. For a contact enter their name, the same faction spelling
  and their individual rating. Use distinct names for different people. Record
  a temporary bonus in SL on that contact. Select a row to **Edit** or **Remove**.
  Enter the new value, excluding talents. Corrections are private. To reverse
  an edit, enter the old value again. Before renaming a faction with contacts,
  edit each contact to move it to the new spelling. A duplicate row is refused.
  Check the faction on any talent separately.
- Guided creation transfers the saved faction at handoff, including a redirected
  choice. A suppressed grant gives no standing. Type a contact as `Fife, Hill`.
  Agree their starting rating with the GM and edit the unrated row before rolling.
  On upgrade, a legacy contact transfers only if its faction matches a known
  name in the installation or on that sheet, ignoring case and extra spaces.
  Otherwise the old text stays visible for manual entry. Older hand-made sheets
  and sheets seeded at upgrade remind you to check Notes and the old text.
  Press **Dismiss Notes reminder** in Influence or ask a GM to use
  `/cast influence sheet:1 checked:True` without row fields. Editing standing
  also clears the reminder. Copies keep the rows and reminder state.
  New hand-made sheets start empty. New guided sheets skip the reminder
  (core pp. 56–73, Guide pp. 44, 50–55).
- The sheet names talent sources. Unconditional grants count automatically.
  The bounds apply to a contact by itself and to a faction including those
  grants (core p. 192). Both editors take the base without talents. A base
  outside the scale is allowed if the total fits. When a talent change pushes
  a total past the scale the bot caps it and marks it on Influence, Talents
  and the test choices. A mission loss starts from the capped value.
  Check conditional grants with the GM and include them by hand only when
  applicable (core pp. 113, 115). Agree experienced starts and rivalries,
  then record the standing, money and XP separately (core p. 90).
- A GM can read the rows through `/gm sheet`. Use `/cast influence` with a sheet,
  faction and new rating. Include a contact name to change that contact.
  Omit temporary to preserve it, set it to zero to clear it, or use
  `remove:True` to delete a row. Confirm the preview. The signed change goes
  to **GM changes** and to the channel only when linked to that campaign.
  For any GM sheet change, if that link status changes after preview, Confirm
  refuses the change. Run the command again even if you chose the campaign.
- At mission end discuss who was identified, the effect of the party's actions
  and any patron involvement. The GM judges gains, losses, exceptional increases
  and patron changes. Enter the agreed ratings before using `/gm mission` once
  with a unique mission name. The name is used once across the campaign,
  even if the cast changes. Case and extra spaces do not distinguish missions.
  Check the proposed negative contact groups and faction drops across the cast.
  If a talent caps a faction’s total, the preview can show the stored base
  dropping by more than one step for a single loss.
  Press **Confirm** or cancel and handle disputed
  groups by hand. We propose one group in entry order per faction. If the
  loss would cross the lower bound, both preview and receipt name the skipped
  faction. Settle that group by hand. The other groups proceed as shown.
  Positive contacts prompt a reminder. Resolve any downtime
  attempt, including a fumble, by hand and edit the affected ratings. The bot
  tracks neither downtime nor elapsed time (core pp. 193–195, 232).
- On a social test the person leading the interaction chooses **influence**
  on `/test` or `/answer`. Select a faction or a contact from that sheet's
  suggestions. Search for the exact name to put it ahead of partial matches
  in the first 25 choices. Shortened labels end with a distinguishing number.
  A contact includes their faction. Select the temporary version
  only when it applies. The GM can do the same on a secret `/gm test`.
  The post names the row and includes its SL in the calculation. **Set added SL**
  changes only the typed amount. Fate and condition effects work on the saved
  reading. Both opposed sides use their own selections. Agree applicability,
  attitude and access by hand. After a final failed social test with the
  contact, clear temporary SL by hand (core pp. 187–195, 220).
- To invoke the patron, omit personal faction standing. For a contact choose
  **contact only** and then ask on the post. After a decline, or if you
  cannot ask, press **Restore personal faction** on the open roll. This
  records the faction saved at the throw, keeps the contact and closes Ask
  for the test, including after later edits. Keep faction SL out of the typed
  adjustment. A roll using your faction explains why Ask is disabled. The GM still chooses the applicable
  patron row privately (core pp. 42, 193).
- If a social test also qualifies for Superiority in this fight, apply the
  bonus on the roll. The contact and any selected temporary SL stay in place.
  Changing the reading closes a waiting patron request. Ask again on the
  updated roll or use **Restore personal faction**. The patron adjustment
  uses the latest reading and stays separate from the recorded roll.

**Installation.** Back up the database and content together. Add the optional
top-level `personal` object to the private file. Its integer fields are `low`
and `high` for rating bounds, `usual` for the ordinary faction ceiling,
`contacts` for the group size, `step` for a transfer and `test_sl_per_point`
for signed test SL. Without it, recorded rows remain visible and the page says
to handle the rules by hand. Migration 114 adds storage. Startup seeds handed
sheets once. An older preview seed is upgraded in place. A guessed, unrated
contact whose faction cannot be verified reverts to its original text. Rated
contacts and removed rows stay as the player left them. Before rollback restore
the earlier content file and settle new
personal rolls and confirmations. Earlier code ignores the new tables and
cannot interpret rolls with personal snapshots. Keep the tables in place.

### Influence on a test

Merge `patrons.test_sl_per_point` from the private release fragment into the
installed patron data and restart with the new code. This positive integer
sets the signed SL adjustment per point. Omit it to handle requests by hand.

- For a social interaction, have the player press **Ask for patron’s Influence** on the test. Check recognition and the applicable standing (core pp. 42, 192–194).
- Open **Influence requests** wherever you can use `/gm panel`. Use **GM review** and retry in the original linked test channel. If it was unlinked, link it again. The player can still withdraw there. Choose a row, then apply privately or confirm a reveal of the result and standing. **Post again** retries the test card update.
- A newly revealed standing updates the board and posts the signed line in the board’s channel, even for a test in a thread or another linked channel. If delivery fails there, the GM gets the channel name privately. Check its campaign link and use `/patron` there to repost the board.
- The GM preview, private decision and reveal apply the patron adjustment to the current result, including any personal contact and Fate, then enforce the condition's SL ceiling or forced failure (core pp. 187–188, 192–193, 356–357).
- **Decline** needs no row. Its optional reason is public. Without the rate, a GM can still decline a waiting request or handle the result by hand.
- In an opposed test, check the opponent’s final SL and both comparisons in GM review (core p. 190). The public comparison stays as rolled. The GM settles the contest.
- Narrate a private result. The journal and `/rolls` keep the original reading. A new reading closes a waiting request. The player can ask again while their personal faction is omitted. The owner’s sheet shows the latest decision and **Influence requests** keeps each one, marked **Earlier reading** when the test has changed. A decline keeps its public reason. A private answer stays private. A reveal is marked as shared.

After a GM reveals a secret test, the character’s owner can also find it in
the channel’s recent `/rolls`. Reveal still allows no Fate spending.
Secret tests keep their code after reveal. Use `/rolls code:a3f91c` with the code shown. Only public tests advance the number.

### Official character and party sheets

Install the optional `pypdf` version from [requirements.txt](../requirements.txt).
Put your unedited fillable character and party blanks in `im-data/` as
`character.pdf` and `party.pdf`. Keep the two-page character form intact.
Merge the operator’s private `sheet_forms` object into the top level of
`im-data/im-content.json` (or the configured content file). Keep all other
members. Each of `character` and `party` is a list of bindings with a record
`key`, a unique PDF `field`, `kind` set to `text`, and an exact `preset` when
the blank comes with a value. Spaces count. For each skill’s base box, give
the short characteristic code in `score` so its calculation can be checked. Use `parent.child` for named
children. Keep the map private alongside the blanks.

From the checkout run `python -m imbot.sheet_forms --positions`. For a different
installation give `--folder` and `--content` (relative to that folder or absolute).
Check both clearance results and compare the printed row order with the pages,
including the skill columns and the three equipment columns. Restart after changing
the map. A missing blank or a bad binding disables that form independently.
The patron has its own installation check below.

- `/pdf export` makes a private copy of your character, including drafts. Choose
  `sheet` if you have several. Only live sheets appear in suggestions or qualify
  for automatic selection. Enter an archived sheet’s number to export your own copy.
  **Personal notes print on the owner’s copy.**
- `/gm pdf` takes a sheet number and optionally a campaign number. The same
  GMs as for `/gm sheet` can read it. Personal notes, talent notes and private
  row notes stay hidden. Combatant cards have no character form.
- `/pdf import` takes a filled character file up to 8 MiB. Keep the original
  editable boxes. Enter a printable name up to 70 characters. The command
  creates a new draft in your collection (limit 100 live characters). Review the private report
  and editor, then choose Finish. No existing sheet changes.
- `/pdf party` gives an active member a private copy in a linked channel.
  A GM may give a campaign number, including an archive. It shows up to six
  active characters in join order, a finished patron and the current Superiority
  pool when available. Fill the remaining sections by hand. Party import would
  bypass consent to join, patron decisions and the encounter log. Use those
  separate controls instead.

The character copy shows scores split into their starting and purchased parts,
training, Fate, wounds, relationships, talents, afflictions and equipment.
Calculated values are checked on import. Advances become sheet values without a
purchase log. Use `/xp award`, `/xp manual` and `/wound corruption` for the
corresponding history. A campaign supplies the patron. Review talent grants,
ammunition and gear settings separately. Only critical wounds in the exported
format can be read back. Unmatched talents go into talent notes if they fit.
Guided details and handwritten extras go into labelled personal notes as space
allows (400 characters per notes field). Check the private report for anything
left out. Track powers and warp charge by hand. Conditions, money, sundries,
extra Fate and overflow rows have no printed slots. Check fit warnings before
printing. Long reports arrive as attachments.

### Official patron PDF

Install the optional `pypdf` version in [requirements.txt](../requirements.txt)
and place your own **blank, editable** official patron form at
`im-data/patron.pdf` under the bot checkout. Keep this file private. No settings
change is needed. The bot checks the file on use, so a missing or incompatible
form leaves the rest of the game available. Use a pristine original. The
bot checks the editable fields, widgets and default values but cannot
verify the page artwork. A successful check is reused while the path, file
size and modification time stay the same. Touch the file after replacing
it if your copy tool preserves both size and timestamp.

From the checkout, run `python -m imbot.patron_form` with the service's
Python interpreter and account. This read-only check runs the isolated
helper on the installed blank without loading settings or opening the
database. It prints the field count on success or one reason on failure.
Check the service log for that reason if a download or upload fails.

The helper needs permission to start with `-I` and set its limits. Install
`pypdf` in the service virtual environment. Isolated Python ignores user
packages and `PYTHONPATH`. Each run has four seconds and a 192 MiB limit.
On Linux this caps **virtual address space**, including mapped libraries
and stack reservations. A lower service hard limit still applies. Windows
limits committed process memory. If a future environment exceeds the cap,
check the service limits and retry in a clean virtual environment with
the listed dependencies. If that still fails, measure peak address space
on the host before setting a different `memory` on `forms.Limits` in `imbot/patron_form.py`. Allow
for concurrent helpers and repeat the check, a fill and a read under the
service account. Keep the limit in place.

- Press **Sheet (PDF)** on a finished patron to download the party copy.
  **GM view** offers **Party sheet** and **GM sheet**, including during a
  draft. Both downloads are private. A draft has `draft` in its filename.
  The PDF stays editable. Check any boxes named in the reply before printing.
- Attach a filled editable PDF of up to 1 MiB to the **sheet** option of
  `/patron` in the linked place. Only a current GM can do this. Use the
  attachment option directly, since a file posted to the channel is public.
  The bot keeps no uploaded file. Discord can retain attachments.
- Use one name per line in each list. The Duty grant comes first in Boons.
  A lone hyphen marks a skipped Liability. **NOTES 1 is public background.**
  **NOTES 2 is private.** A line of three hyphens separates the two GM notes.
  Prefix a literal separator or a leading backslash with a backslash.
  A contact score on the party copy has **contact** after the faction.
  The party gets the last disclosed scores and revealed Liabilities. The GM gets signed live scores,
  contacts and intel in the eleven numbered rows. For a new contact on the
  GM copy, start **Contacts** with `[contact]` and put a space before any notes.
  A new row without this marker is a faction standing. Keep the marker when
  moving a contact or changing its score. Use `[faction] ` to quote notes
  that begin with a marker on a faction row.
  If more than eleven scores were disclosed, **View patron** shows them all.
  The party file lists the remaining public lines in its otherwise empty
  **NOTES 2** box. The download reply also names them.
- Check the private preview. Pick a replacement or drop an unrecognised
  entry. Free writing is allowed in the same places as in the editor.
  A dropped or blank single choice keeps a compatible existing value.
  **Public fields only** skips the file's GM entries and rows. Manual rows
  and finished grids stay intact. Automatic draft rows follow changes to
  the choices, just as in GM view. This scope is the default for a party
  copy, including earlier exports from this record and recognisable edited
  party rows. A file has no row IDs. **Everything** keeps each unchanged row
  in place first, including edits to private notes. A moved row or changed
  score keeps its identity only if its faction name and kind are unique in
  both grids. This can match a replacement to a followed row. Use separate
  saves to remove a row and add a replacement. Other replacements start
  unseen with following off. Check which scores the preview says Confirm
  will announce and which lines it will remove.
  **Everything** also replaces GM entries. A clean party copy supplies no
  live rows, so this can clear a manual or finished grid. An edited copy
  can supply live rows, including the starting pairs still on the form.
  Check **Will clear**, **Will replace** and **Will fill** before confirming.
  Switching scope draws a new preview.
  Each **Confirm** saves the scope shown on its own preview. Check the
  details below the summary. GM History shows replaced private values.
  Dismiss to leave the record alone.
  After a restart or expiry, attach the file again.
- A new patron starts as a private GM draft. Review the choices and rows,
  then finish in GM view. An update keeps the current phase. On a shared
  draft or finished patron the table sees which public fields changed.
  Previous starting scores on a finished patron stay fixed.
  For a new patron, compact positive scores alone look like party scores,
  even when typed by hand. Enter those rows in GM view. An empty grid gets
  the usual proposed starting rows once the Duty is known.

Two exports can run together. Further downloads wait up to ten seconds
for a slot. Uploads have two separate slots, with one upload at a time
per campaign. Repeated saves or compression can exceed the PDF structure
limits. If that happens, fill a fresh copy. Printing to PDF loses the
editable fields.

### Rollback limits

Leave migration 110 in place and restore the previous private file without
`patrons.test_sl_per_point` when reverting to the release with migration 109.
It ignores the requests and private answers. A shared score stays shared.
Settle waiting requests first if you need an answer during the rollback.

Migration 109 adds a disclosure log. A patron finished before this migration
keeps its starting pairs marked **At creation**. Each pair matches a live
row by name and score, taking repeated matches in grid order. Gaps and
nonpositive rows are skipped. Unmatched pairs stay on the party card.

Restore the matching content file **with the code** when rolling back.
The preceding validator rejects `patrons.mission_days`. Leave migration 109
and its data in place. The preceding release shows the original starting
scores (even for rows since removed), plus public History. It ignores new
switches and later disclosures on the card. On return, unchanged slots keep
their identities and switches. Each row changed or moved by the older writer
starts unseen with following off. The first GM view names paused switches
privately. GM History keeps the warning. Check those rows before sharing again.

Migration 108 adds only the campaign patron and its history. The preceding IM
release can start on this database with its matching earlier content file. It
rejects the new `patrons` key. It cannot open a patron, including through
character commands. Keep both tables for the upgrade back. The older release
cannot update or close a draft directly. Back up the database and private
content together and observe the campaign and secret-test limits below.

**Once a secret test exists, do not run an older IM release without secret-test support
on this database, even for read-only play.** Anyone in the original place who asks for the
roll number can see the entire result in those versions. Before rolling back, have the GMs
reveal the outstanding tests or explicitly accept that disclosure. Ending a campaign leaves
its hidden tests in the database and prevents the GMs from revealing them later.

Count unrevealed tests across all campaigns, including ended ones, with this read-only command.
Substitute the actual database path if different.

```sh
python scripts/reports.py --db im-data/im.sqlite3 im-unrevealed
```

Once campaigns or talent requests are in use, stop all bot writes during a rollback.
Keep play paused and fix forward before allowing writes again. Older versions can
leave a purchase request open when a sheet leaves, even if it later rejoins.
Migration 107 keeps older Delete commands from removing active cast sheets, but
the older bot shows only a generic error. It cannot credit new rolls to campaigns
or process campaign decisions and follow-ups on campaign rolls.

## Content format

Follow [the invented example](../tests/im_fixture.json) for the UTF-8 JSON object.
Replace its sample data before play. Keep names unique within each list, ignoring case.
Leave colons out of characteristic, skill and specialisation names and short codes.
Use single lines without surrounding spaces. Unknown or duplicate fields outside the optional sheet map stop startup.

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

The following members are optional. Leave them out to keep manual play. Install the code
before adding them. Older readers reject the extra keys.

- Each condition step and each Critical Wound row can carry a `play` list. Each item has
  an `op`. The optional `on` list names alternatives and `exclude` takes precedence.
  Use `stat:short`, `skill:name`, `spec:skill:name`, a test kind, `attack` or `defence`.
  A parent skill includes its specialisations. A characteristic names a direct test.
  Target triggers are `against`, `against_melee`, `near` and `far`. Put a target effect in
  its own item. Without a trigger the item concerns the holder.
- Use `advantage`, `disadvantage`, `difficulty` (a difficulty name in `value`), `limit`
  (highest passing roll in `value`) or `cap` (the sheet's toughness bonus limits SL).
  A `when` clause makes a modifier situational, including `fail`. An unconditional
  `fail` or `blocked` asks before a throw.
  `undefended` and `critical` describe effects on an incoming attack. A step can
  `include` another condition's initial step by `name`.
- For timing, supply `when` and `damage` (fixed `amount` or a die's `sides`, with optional
  `stop` on excess), `gain` (condition `name`) or `check` (`test` key, optional `difficulty`,
  `once`, `clear` on success, condition names in `success`, `failure` and `extra` on failure,
  and an optional `until`). Use `manual` or `note` with `when` for a table decision.
  `record` repeats the Critical Wound's summary. `linger` retains an item after treatment.
- Top-level `care` supplies the maximum check's `test` and `fail` condition, `rest`
  multipliers for ordinary and full-day rest, and the healer's `skill`, required
  `advances`, `bonus` characteristic and `difficulty` pair. Each treatable Critical Wound
  can supply its own `care` pair. Pair order is in combat, then outside combat.
  See the invented examples in `tests/im_fixture.json` (core pp. 185–191, 211–219, 356–361).

Weapons, armour and gear (core book pp. 118–145; Player's Guide pp. 76–93) need seventeen more entries.
A file without them stops startup, as above, and says it is for an earlier version of the bot. Every row of a list with an `id` gets a unique lowercase id of
letters, digits and hyphens (up to 24 characters): sheets store it. A *trait text* is a trait's name, or its name
with a parameter in brackets: a whole number for a trait that takes a rating, a condition for one that takes a
condition, a range for one that takes a range. Use `null` where the book prints no number.

- `availability` and `ranges`: names in order, easiest and nearest first.
- `traits`: `name`, `takes` (`none`, `rating`, `condition` or `range`) and a short `summary`.
  `trait_roles` names the trait whose armour adds to one other piece (`stacks`, taking none), the shield's
  trait (`shield`, taking a rating) and the trait that wears armour down (`rend`, taking a rating).
- `gear_notes`: two short lines in your own words, `fitting` (how a modification is fitted, shown beside every
  modification on a weapon) and `field` (what happens when a force field reaches its Overload, shown on a field).
- `qualities`: `name`, `flaw`, the whole-number changes `sl` (on tests with the item), `armour` and
  `encumbrance`, a `weapon_trait` a weapon gains, a trait the item `loses`, a boolean `repeats` (an item may have
  it more than once) and a `summary`.
- `weapon_types`: `name`, `group` (`melee`, `ranged` or `explosive`), `powered`, the `traits` that hold only
  while switched on, and a `note`. Up to 25: the list picker offers them as categories.
- `weapons`: `id`, `name`, `type`, `skill` and `specialisation` (from `skills`), `damage`, `bonus` (characteristic
  short codes whose bonus adds to the Damage; the higher counts), `range`, `magazine`, `encumbrance`, `cost`,
  `magazine_cost`, `availability`, `traits`, an item `table` it rolls on, the `qualities` it always comes with,
  `reload` (`magazine`, or `recharge` for a weapon that refills itself rather than taking spares), the
  `ammunition` it is loaded with when taken (an ammunition `id`, or empty), what a launcher `fires` (an explosive
  specialisation, or empty), the other specialisations of its skill it is `also` used with (an explosive printed with
  two, such as a thrown one that a launcher can fire too, p. 134), and a `note`. A launcher loaded with an explosive
  weapon takes that weapon's Damage and traits, leaving out the traits that take a range, and shows its note.
- `ammunition`: `id`, `name`, a `damage` change, a `range` it sets, `magazine` (`half` or empty), `traits` it adds,
  `removes` (each a `trait` and the `weapons` it leaves, all when empty), the weapon `types` it fits, the weapons it
  `excludes`, a trait it `needs`, a `cost` multiplier, `availability` and a `note`.
- `modifications`: `id`, `name`, `kind` (`sight`, `combat` or `support`), `sl`, `range_steps`,
  `magazine_multiplier`, `encumbrance`, `traits` it adds, traits it `removes`, `raises` (a rated `trait` and `by`
  how much), `cost`, `availability`, what it `fits` (shown as written), and the same in fields the bot checks:
  the weapon `groups` it fits, the weapon `types` (empty for any of those groups), the traits the weapon `needs`
  and the traits it must be `without`, and `discretion` (true where the book leaves the fit to the GM: outside the
  groups or traits the bot warns instead of refusing; a listed type always holds). Then a `note`.
- `armour_areas`: a `name` and the hit `locations` it covers. `armour_types`: `name`, `powered` (worn and switched
  on, it weighs nothing), the `strength` a powered type adds while switched on (0 for the rest) and a `note`.
  Fewer than 25: the picker offers them, and force fields, as categories.
- `armour`: `id`, `name`, `type`, `areas` (empty for a shield), `armour` (`null` for a shield), the `worn` and
  `carried` Encumbrance, `cost`, `availability`, `traits` and a `note`. `force_fields`: `id`, `name`,
  `protection` dice such as `1d10+5`, `overload`, `encumbrance`, `cost`, `availability` and a `note`.
- `gear`: `id`, `name`, `category`, `encumbrance`, `cost`, `availability`, the `limit` a worn item adds to the
  encumbrance limit, and a `note`. Up to 25 categories.
- `item_tables`: a `name`, the `die`, `once` (true for a table rolled once for the item, false for one rolled for
  each use or target) and `rows` (`min`, `max`, `name`, `effect`) covering every roll once.
- `encumbrance`: the conditions for a load `over` the limit and for one more than `double` it.
- `cover`: a `name` and the `armour` it adds against a ranged attack. `npc_roles`: a combatant card's role, with the
  `allowance` of Critical Wounds it takes before it is defeated (`null`: its Toughness Bonus, and Dying as a
  character). `attack_traits`: which trait (by its name in `traits`) does each thing the attack applies:
  `pierces` (rating), `blunted`, `overcharge` (rating), `burst`, `close`, `parry`, `heavy` (rating), `rapid` (rating),
  `reliable`, `unstable`, `flame`, `inflicts` (condition), `spread` and `blast`. `defence`: the skill a target
  opposes a melee attack with unarmed (`melee`), the skill and specialisation it dodges with (`dodge`,
  `dodge_specialisation`), the weapons entry that is the unarmed profile (`unarmed`) and the armour types whose
  wearer ignores a Critical Hit that does not Wound (`critical_exception`). `inflict_rules` (optional): for listed
  `weapons`, a `condition` they give at its stronger step from a final SL (`major_from_sl`) or at a hit location
  (`major_at`), or that their own entry's note governs (`manual`: the GM gives it). A file without cover,
  npc_roles, attack_traits and defence is for an earlier version and is refused at start-up.

### Patron data

The top-level `patrons` object is optional. Without it, the bot starts and
`/patron` reports that patrons are unavailable. Keep names stable across updates,
including while a draft is open. At startup the bot checks saved references
against the installed section. Restore a compatible catalogue if the bot
reports a campaign number and missing kind of entry. Catalogue diagnostics
use zero-based positions for private names. The invented example in
[the fixture](../tests/im_fixture.json) illustrates the following fields.

- `factions` maps each faction name to an object mapping duty names to their
  granted Boon names. `motivations` and `demeanours` are lists of names.
  `extra` is the creation allowance for additional Boons.
- `boons` and `liabilities` map names to objects. Use an empty object for no
  automatic adjustments. Optional `changes` maps faction names to signed
  starting Influence adjustments. `contact` on a Boon adds a separate contact row
  with the given score. `pay` moves the suggested grade by a signed number of
  steps. `adjust` is a short private reminder for a choice the GM applies by hand.
  Use distinct names for separate permitted variants. Omit temporary effects.
- `home` is starting Influence with the patron's own faction. `low` and `high`
  bound stored scores. Allow space for contact rows within the eleven form rows.
  Each row holds a faction, a score, contacts and free-text intel. The GM checks
  the starting proposal and any manual adjustments before accepting the rows.
- `grades` maps grade names in ascending order to daily amounts. `default` names
  the starting grade. The GM checks the adjusted suggestion against the grade
  chosen for the party. Set `mission_days` to the positive whole number of
  daily rates for a successful mission. Installations without it display
  only the daily rate. The GM PDF retains the editable grade alone.
- Optional `guide` maps alternative faction names from `factions` to objects with
  `home` naming a main faction and `paths` mapping each philosophy to its list
  of first additional Boon choices. This choice counts toward `extra`. Mark an
  entry in either choice catalogue with `"guide": true` to offer it only on
  this route (Player's Guide pp. 25–37).

Use the entries themselves for adjustments (core pp. 18–41). The GM checks
situational effects and keeps later changes to related fields in sync by hand.

### Experience data

Install the code and private file together. Older code rejects the added fields and a missing field
stops the new code at startup. Back up both the content and the database first.

- `characteristic_costs` lists inclusive `min`, `max` and `cost` for the **new** score. Cover 20 through
  60 at least, in order with no gaps or overlaps (core book p. 90).
- `skill_costs` gives `advance` and `cost` in order from the first through the fourth step. An optional
  inclusive `through` shares a price across consecutive steps. Skills and
  specialisations use the same prices and independent counts. `talent_cost` is the price per taking
  (pp. 90–92, 102). Talent purchases need the talent selector and eligibility checks.
- `training_discount` is the reduction for qualifying specialisation training (pp. 29, 30, 33, 36).
  Use positive whole XP amounts. The reduction must leave a positive price at every step.
- `xp_sources` lists each source's `name`, `kind` and `targets`. A `facility` applies the training reduction
  to a named `skill:specialisation` or all specialisations of a skill (`skill:*`). A `first` source sets
  the first price of a named specialisation to `value` (Player's Guide p. 96). A `multiply` source
  multiplies each price for a named skill by `value` (core p. 222).
- `xp_prerequisites` pairs each dependent `training` (a `skill:specialisation`) with what it `requires`
  (one step in a skill or specialisation, core pp. 94, 96, 101).
- `xp_rewards` holds up to six suggestions for `/help`, each with a `name` and positive `min` and `max`
  amounts. Use equal bounds for a fixed amount (pp. 85, 312).

### Guided creation data

Use the same version of code and private content. Back up both with the database before
upgrading. Startup checks the catalogue against saved sheet entries, including grants
already applied to drafts. An incompatible file stops startup and the error identifies
the file and the fault. Keep IDs, short codes and choices stable when updating content.

Older releases may allow edits to guided sheets or miss later steps. Keep them offline against an
upgraded database. For a rollback, restore the matching code, content and database
backup together before allowing writes. Preserve a copy of any newer data first.
If the older release edited or finished a guided draft, the bot can still start.
Opening that sheet takes the owner to the ordinary editor. The private warning lists
the steps recorded as applied. Check the actual sheet and XP log with the GM before
entering any outstanding grants or XP by hand. The operator log identifies the sheet.
The same fallback applies to incompatible pending picks. Keep the original records for
comparison. An older release can also copy a sheet without its guided history.

- `creation_constants` supplies the starting base, dice count and sides, pool and per-score
  minimum and maximum, increase, skill and specialisation caps, award amounts, chart die
  size, restricted skill and its required talent ID. See the example for the field names.
- `origins`, `factions`, `duties` and `roles` are ordered arrays of packages with an `id`,
  a display `name`, optional `note` and ordered `groups`. Give each group a `kind`, a positive
  `count` and an array of distinct `options`. One option grants it automatically.
  Use short codes for `stat`, names for `skill`, skill and specialisation joined with a colon
  for `spec`, and IDs for `talent`. Append a colon and option to fix a talent choice.
  Join simultaneous talents with `+`. Use `kit` for equipment names (space plus space
  separates simultaneous items) or `item` for equipment needing a description.
- Each origin has a `book` of `core` or `guide` and inclusive `max`. For `faction_rolls`,
  supply `column` (core origin ID or `guide`), inclusive `max` and `faction` ID.
  In each chart, use increasing upper bounds ending at the highest die face.
- Each faction and duty supplies its own full grants, `influence` name, `level` and
  `solars` (an amount or a pair of dice count and sides). Link each duty by `faction` ID.
  Flags cover a `contact`, an origin that can `suppress` Influence and a faction that can
  `redirect` it with GM approval. Roles can name a talent ID in `automatic`, `excludes`
  or `unlock`. The last opens `extra` specialisations for the matching field and topic.
  Use catalogue IDs for all talents. Optional draws use the catalogue's random table.

- `kit_entries` links each known kit label to a section and catalogue entry. List extra
  qualities and a modification ID if fitted. Use an empty string for no modification.
  `implants` and `supplies` give name, cost and availability. Put weapon IDs with
  disputed load prices in `manual_loads`. List compound labels in `kit_bundles` and supply exceptions
  in `kit_uses` (name, count). Mark rolls requiring manual settlement in `manual_results`
  by side and upper bound. Service prices are agreed separately.
- `archetypes` gives names and suggested origin, faction and role. Each `detail_charts`
  entry has a title, field group and results with text and an inclusive maximum up to
  100. Set repeat to zero for a single draw. For a last result calling for two draws,
  give the highest acceptable face on those draws. Use `detail_dice` for age and
  height formulas with a base, dice count and sides. Keep the order of `questions`
  stable because answers use their position.

## Creating a character

For ordinary entry use `/sheet name` or **Enter a finished sheet**. For guidance use
`/sheet name guided:True` or **Guided creation**. Open your sheet again with `/sheet`
to resume. Only the owner can press. Rolls go to the channel. If delivery fails, check
**Review** or **Details** for the recorded results. Reopen an interrupted form to type again.

1. **Suggest** shows starting combinations (core p. 362). Choose how to set characteristics (core p. 50). After rolling, keep the order,
   arrange the latest set or replace the whole set. Arrange takes the rolled scores.
   Point buy takes the amounts to add. Enter one named value per line in any order,
   using a colon after each name. A list of numbers alone still follows the displayed order.
   Each method shows its award.
2. Choose or roll an origin, then a faction (core pp. 51–73, Guide pp. 38–55). Agree on
   the chart with the GM. Select the whole duty or make the faction picks. **Reset picks**
   retains the method. Apply each package together. Resolve variable increases and contact
   ratings with the GM. Record permission for restricted training when prompted.
3. Choose a role, enter the patron's decision or start a prelude without a role. Fill in options and subjects as requested
   (core pp. 74–80, Guide pp. 56–59). Check the creation limits across steps.
4. **Back** and **Review** let you inspect the work. **Redo** removes that step's
   grants and award. **Reset picks** keeps its method and possible award.
   A red confirmation lists any dependent picks that must reset with it,
   pending prices, Creation XP payments and credit to reverse, and purchases
   returned with a faction change. Rolls stay recorded, including talent rolls.
   **Use saved roll** restores the rolled origin or
   faction and its award. Choosing instead earns no award for that step. If an earlier
   correction affects later training, review the flagged picks. Ask the GM about keeping
   a faction rolled on a different origin's chart. Agree when to draw an optional talent
   with the GM (core p. 74). Check **Review** and later **Details** for decisions to
   record in Notes, standing to check in Influence and unresolved results to enter in **Talents**.
5. Check **Equipment** (core pp. 81, 119, 132–133). New grants use catalogue
   statistics for linked items. On sheets handed over earlier, replace placeholder
   weapons and armour from the catalogue and set weights by hand. A selection buys one item at its displayed price from your starting
   money. **Redo** returns all purchases together. Replacing the faction
   includes those returns. Use **Confirm** to flag a second purchase in the limited
   band for GM review (core p. 81). Check manual items, loose loads, fitting,
   weights and disputed prices. Update Gear after handoff.
6. Roll or type personal details. Each roll replaces the field except connections,
   which accumulate. Agree ties with the other players, who may object. Check goals
   with the GM. The free text questions are optional (core pp. 81–88, Guide pp. 60–61).
7. Check derived values, choose a hand and agree with the GM whether to roll once,
   choose or skip Divination (core pp. 88–89). Accept the step.
8. **Price advance** or **Price talent** shows one purchase (core pp. 90–92, 102).
   **Edit again** revises it. **Cancel** discards the proposal. **Save** checks the
   terms again and pays. Saved proposals survive restart. The first payment credits
   the rolled award. **Redo** here reverses every payment and that credit in the log.
   After handoff, record an agreed manual cost with `/xp manual`.
   If a rolled effect needs a manual correction (Guide p. 66, core pp. 222–223),
   advances and direct Finish pause. Return any paid advances with Creation XP
   **Redo**, reselect wanted talents and continue to the editor before spending.
   Removing a talent after handoff leaves its XP spent. Agree corrections with the GM.
9. Use **XP ready** and **Review**. Open a step to fix it and return. **Finish** hands
   the sheet to play. After the role, **Continue to editor** locks the guided steps
   for manual completion instead. Save or cancel any preview first. Either handoff
   credits the award if still due. Until then, play, ordinary edits and XP awards
   are blocked. Read saved answers in **Details** and use Notes for later amendments.
   Agree any experienced start with the GM (core p. 90). Award only additional XP.

Point buy, creation training limits and restricted topics
can be exceptions by agreement (core pp. 48, 50, 74, 76, 97, 110). The bot
asks once at Apply for the restricted fields and topics that lack permission.
An excluded role still requires a different choice. Guided grants, typed edits
and imports ask about a resulting characteristic above 60 (core p. 90). Values must fit 1–100 and training must fit 0–4 advances.
Owner and GM see the latest **Outside the book** note privately. On the GM
sheet use **Mark exception reviewed** to clear it and reveal any older note.
The journal retains the decision. A copy carries pending notes for exceptions
that it keeps. Reviewing one sheet leaves the other unchanged. If a restart
interrupts review, check the refreshed note and press the button again.

## Experience at the table

1. The GM sets the award. On a character or a draft outside guided creation, use `/xp award` with the amount and an optional
   reason. Choose the sheet, check the new totals and confirm. Include manually entered starting XP or a goal reward once. The GM
   settles transfers on retirement or death by hand (pp. 85, 89). Combatant cards have no XP.
2. Use `/xp spend` or open **XP log** on the details page and press **Spend XP**. Type a characteristic
   name or code, or a skill. For a specialisation, give the parent skill, specialisation and any required
   subject. Check restrictions and custom training with the GM. Leave both price fields blank to see
   possible adjustments. If one applies, reopen the form and enter its name and the size of the change
   as a positive amount. The GM confirms access to training, completed reading or a mutation.
3. Check the sheet, change, actual cost and remaining XP. **Cancel** leaves everything alone.
   **Confirm** buys one advance. A change to a load condition is announced like a manual score edit.
   The receipt stays private.
4. To buy a talent, press **Talent** in **XP log** or use `/xp spend talent:True`. The list is the Talents
   list: creation-only talents are left out, and a talent you cannot buy now is greyed with the reason (the
   price against your XP, its requirements, a ceiling or every option already held). The card shows the
   requirements and whether you meet them, what only the GM can allow, and the price. A talent with an option
   or subject asks for it first. **Confirm** takes the talent and spends the XP together (core pp. 90, 102).
   Another taking that would add nothing (the same talent with the same choice, or no choice, when it does not
   stack) is refused, and a ceiling counts every taking you hold, whatever its source. Enter a blank score a
   requirement reads before buying. Where the card says the GM allows it (a permission or another taking),
   confirm only with your GM's agreement. Where it says the GM checks a requirement the bot has no record of
   (a faction, Influence, another player), confirm only if your GM has checked it: the log line keeps that
   it was your word. A talent bought this way is removed only by **Take back** in **XP log**. Take back removes
   that taking and the talents it granted on the sheet (its linked grants) and undoes their effects. It is
   refused, with the row greyed and the reason, while a talent bought with XP still needs it, or while a later
   taking of it or of a talent it granted is on the sheet. What you recorded by hand stays: powers in Notes, or a
   result you entered after its table roll. The question and the receipt say so. A talent already on the sheet
   cannot be paid for afterwards.
   Use `/xp manual` with the amount and reason for a power or price the GM settles. Confirming
   changes only XP. Record the benefit separately. The GM handles combined adjustments, power discounts
   and a familiar's share of an award (Player's Guide pp. 35, 101, 103, 108).
   For a combined price, first take back any paid advances on that value in **XP log**. Enter the
   agreed total steps by hand, then record each cost with `/xp manual`, including the earlier purchases.
5. In **XP log**, select an entry and press **Take back**. Withdraw awards newest first, after returning
   spending that would leave a negative balance. Refund any live manual expense independently.
   Undo purchases on the same value newest first for exactly what you paid. The history remains visible.
   Undo all purchases on a value before correcting it by hand. Remove dependent training before dropping
   its last prerequisite, even for granted steps. The bot cannot establish a continuing waiver from a
   GM's earlier approval (core pp. 90, 92).

Starting increases count in the score and granted steps count toward the limit. Neither is a purchase
(pp. 48, 50, 74). Creation XP follows the same rules as later XP. A purchase adds one point to the
natural characteristic up to 60. A higher starting value stays in place. Where the table has no price,
ask the GM. Each skill and each specialisation can reach four steps independently (pp. 90–92).

## Talent data and play

The content file also needs these keys. Use the invented examples in `tests/im_fixture.json`
for the format. Keep the real tables private. Back up data and content together before upgrading.

- `talents` holds stable ids, names and aliases, book and page, category and handling,
  ordinary requirements, source restrictions, exclusions, repeat policy, maximum, option
  type, summary, effects and hooks. A requirement can combine named checks with
  `all` or `any`. Use `manual` for a fact only the GM can establish.
- `talent_options` and `talent_ladders` reference the id and supply their own effects and
  hooks. Ladder steps start at two. Hooks name the triggering subjects, reminder, SL
  calculation and whether it always applies. Each trigger is an alternative. Join conditions
  with `&` to require all of them. Summaries and reminders accept `{bonus:Sp}`,
  `{mul:3:adv:Whistling}` and `{add:2:bonus:Sp}` in the example installation.
  Keep ids and choices stable. Startup checks saved talents, ranks, options and subjects.
  Restore compatible content if an existing entry can no longer be read.
- `random_talents` and `talent_mutations` use increasing inclusive percentile upper bounds
  ending at 100. The first has choices of ids, the second has positive and negative entries.
  Use `positive_note` or `negative_note` for manual steps that belong on the row and receipt.
  `talent_aliases` maps alternative test names to skill or skill:specialisation keys.

On **Talents** in `/sheet`, open **Add from list**, search and pick a card.
**Take** opens a form with the name filled in. Supply the option or subject on the card.
Blank count means one. Record different options separately. To convert an old name,
choose **Add by name** and enter its displayed number including the #. Add a space and
a corrected name if needed. Conversion records an existing talent. It leaves Fate unchanged
and makes no draws or child grants. Add earlier results by name. While older names remain,
training still settles restrictions as before the upgrade. After conversion the bot checks
restricted paths against recorded grants. Use the same topic on the grant and specialisation
(up to 32 printable characters, without a colon or a lone dash).

Enter the source of the grant. Append `gm` for an approved exception. For example,
`xp gm` records an approved purchase. Adding the talent here charges no XP: to pay for a
talent in play, buy it from **XP log** instead (see Experience at the table). Creation waives
ordinary requirements at acquisition. The GM checks missing requirements now, separate
permissions, disputed repeats and whether earlier grants count toward a purchase limit.
Removing a Fate grant reduces both total and available points to a minimum of zero.
Adding one increases available points only if the pool was full and above zero.
If removal hit the floor or the pool was empty, check both values on the Fate form
before the next session. Restore any unspent points and account for burns.

Remove the newest taking first. Automatic grants disappear with their parent. A choice
added by name is independent, so remove it by hand if its parent goes away. Draws are
shown at the table. Follow the row for changes the player or GM must make by hand. See core pp. 55, 74, 90, 102–117
and the player guide pp. 39, 62–67.

The attack calculation accounts for talents that affect range penalties, targeted
strikes and aimed shots before reading the dice (core pp. 104–106, 189, 207, 210–212).
Tests and attacks show matching reminders on the roll. Use the arrows to read more.
Press the signed SL button once if the situation applies. Check earlier results with
`/rolls`. Pay separate costs with `/fate other` and make any separate test with `/test`.
Mark uses on the row and reset them at the indicated interval. Confirm `/fate session`
at the start of a session to reset session uses along with Fate (core pp. 48, 108).

## Gear at the table

- What the table sees: a change from a command or a page button is posted to the channel when it is something
  the table would see, and the presser gets the screen privately. Posted: reloads and recharges, item table rolls
  and their clearing, and every condition the load adds, holds or lets go; all wounds, Critical Wounds,
  conditions and fumbles. Private: taking, typing, editing, fitting, wearing, switching on and removing gear, money,
  Fate payments and sessions, and finishing a sheet. The same rule applies to every game on the shared screens.
- The Weapons, Armour and Gear pages each hold one list. **From the list** opens a picker: choose a category,
  search (every word must match), page through, and open a card; **Take** adds it. A weapon taken from the list
  arrives loaded with its usual ammunition and its own qualities, with one spare magazine (p. 132); one that
  recharges has no spare. **Type a weapon**, **Type armour** and **Type an item** add
  rows by hand. A row's numbers are copied when taken, so the table can change them under Edit.
- A weapon line shows its Damage with the wielder's bonus, its range, magazine and traits, after its qualities,
  modifications and loaded ammunition. An ammunition trait it already has keeps the higher rating (W36); the
  weapon keeps its own traits unless the ammunition names one it removes (W37). A powered weapon has its traits
  while switched on, and is switched on when taken (W32).
- `/reload` (or Reload on the row) fills the magazine and uses as many spares as one fill takes (more for an
  enlarged magazine); it refuses a full magazine, a weapon with no magazine, and one without enough spares (W31).
  For card weapons, see [Rolling from combatant cards](#rolling-from-combatant-cards).
  A weapon that recharges has **Mark recharged** instead. On a full weapon either button is shown greyed out, and
  works again once a round is spent. Weapon numbers count across all sheets, so the number
  alone finds the sheet; with no sheet chosen, the suggestions come from every sheet.
- A modification the weapon cannot take is refused and nothing on the form is saved; where the fit is the GM's
  call, the row says it is not listed and to keep it only if the GM allows it. The fitting note shows beside it.
- **Roll** on a weapon with an item table posts the roll. A table rolled once keeps the result on the row; a
  second press is refused, and **Clear the roll** (posted) lets it be rolled again when the GM allows. A table
  rolled for each use or target is posted every time and nothing is kept. What a result changes is typed under
  **Traits and fittings** (traits, qualities) or **Edit** (Damage, range).
- The Armour page gives each hit location the highest piece worn there plus one piece that adds to others
  (W15). Losses to the `rend` role's trait are typed per location under **Fittings and damage**; a piece that adds to others can be
  marked as worn over the rest, so the GM knows which one that trait lowers first (W16). Shields show their braced
  bonus and force fields their protection; only one field is on at a time, and switching one on switches the
  other off. Switched-on armour of a type with `strength` adds it to Strength for Encumbrance, weapon Damage and Maximum
  Wounds (G7); the row says that Strength tests do not count it, so the GM adds it there. Wounds already taken stay
  when the suit comes off: a sheet then above its maximum says so.
- The Gear page counts Encumbrance: weapons, armour (worn or carried), gear (a worn item counts one less,
  p. 122) and the typed sundries (W45). The limit is the Strength and Toughness bonuses, plus one worn bag (W44).
  Above the limit the bot adds the first condition, above twice the limit the second (W43). A condition already
  on the sheet is held by the load too, and the post says whether that gains a step is the GM's call. While the
  load holds a condition the Wounds page says "held by the load" and it cannot be removed or renamed by hand. When
  the load comes down the bot takes away only what the load alone added and nothing has touched since; a
  condition that was there before, or was gained again, raised or edited meanwhile, stays. With a score
  behind the limit blank, the page says which, and the load's conditions stay until it can be worked out.
- Specialisations have their own page: add one, select it to edit or remove it; removing one asks first.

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
- With the optional tables, read each roll for modifiers already counted. Press a situational
  modifier once if it fits. It uses the same throw. The result remembers the sheet at the throw,
  including load conditions and the target's effects. Public rolls omit private names.
  Use `/rolls` privately for the names and instructions you can read. The rolling GM can
  apply situational effects before revealing a secret result. If the action is barred or has
  an automatic outcome, cancel or confirm the throw with the GM. Confirming an automatic
  failure still gives a failure. Fate cannot be spent on it. A +1 SL purchase disappears
  when the roll's restrictions would cancel its benefit.
- Use the Wounds page or the roll to apply a due effect. Track turns, elapsed time,
  movement, expiry, equipment, recovery from injuries and exceptional circumstances by hand.
  A press means it is due now. Open a fresh page for the next occurrence. Press **Check at
  maximum Wounds** on the hit or the Wounds page. The result records any condition immediately.
  A combatant card uses its profile for the check and asks for a missing value. A card defeated by its
  Critical Wound count has no further maximum check (p. 317).
- For natural recovery use **Rest** or **Full day** on Wounds. For another active cast member
  use `/wound aid` in the linked channel. Choose the patient before rolling, specify combat
  if applicable and optionally select a Critical Wound by number. The patient or GM presses
  **Apply treatment** on success. Check any equipment, specialist and surgery requirements
  before confirming. The Wounds page records recent uses and extra opportunities from new
  Critical Wounds. A repeat asks first. The table decides when a day has passed.
- `/wound heal` records healing worked out at the table; at Maximum Wounds with a condition that changes there, it
  asks first. `/wound treat` marks a successful treatment and names the conditions from that wound still on the
  sheet; remove the ones it ended. Critical Wound and condition numbers count across all sheets, so a number
  alone finds the sheet.
- `/condition add` gains a condition, and again takes the next step. An earlier source and
  duration are kept; if the durations differ, both stay and the GM decides. `/condition remove`
  takes it off, and says so when the sheet does not have it. `/fumble` rolls the Fumble table and records nothing
  on a sheet; name a sheet and the post says whose it is, or "no sheet".
- The Wounds page shows the totals and lists Critical Wounds and conditions.
  Its buttons open each list to add, edit or remove a row by hand, mark a wound treated or
  gain a condition again; removing a condition asks first. Those changes are posted for the table. A Critical Wound typed by hand lists the conditions its row gives
  without adding them, since they may already be on the sheet.
- The bot does the arithmetic and the bookkeeping. What a result means at the table, and
  when a Dying character dies, stays with the GM.

## Rolling from combatant cards

The maker can roll and edit a card. In linked places the campaign's GMs, including assistants,
can also do this for cards belonging to that campaign. A card needs no player or cast seat.
Existing cards can keep their original defence values and leave the profile and weapons empty.

Use `/gm sheet sheet:N campaign:C` with the card and campaign numbers for a private,
read-only copy. The GM and assistants of the campaign where the card was made can
read it even after unlinking or ending the campaign. A copy belongs to the campaign
where it was copied. Linking a channel later does not bring old cards into the campaign.

- Use `/combatant profile` to replace the optional totals in one private form. Put one name and
  total on each line, separated by a space. Use the short or full characteristic name, a
  skill, or `Skill (Specialisation)`. Remove a line to clear it. An unlisted skill or
  specialisation uses its characteristic if entered (core p. 316). The original explicit
  melee and dodge values take priority for those defences.
- Use `/combatant weapon` once per attack. Give the total score to roll with that weapon.
  Pick a catalogue entry (and a compatible payload for a launcher) or give a name, skill,
  Damage including any bonus, and optional traits. Give a range only for a ranged weapon.
  Catalogue Damage can need a characteristic on the profile. Give a weapon number to
  replace a row. Use `/combatant disarm` to remove one. Check numbers privately with
  `/combatant list card:N`. Catalogue guns start full. For a typed gun, set **distance**
  and **capacity**. Omit capacity to see **Ammo by hand**. Replace that row to add a capacity.
- A card pays at the attack roll, even on a miss. A single shot costs one, or zero on a
  weapon capable of bursts. A burst costs one. Either volley costs its rating. Overcharge
  doubles the cost (core pp. 123–125, 132, 212). An empty gun cannot fire.
- In `/combatant list card:N`, choose the magazine and press **Reload** (also offered
  when short). The maker and current campaign GMs can see the count and refill it.
  Check spares and spend the action at the table (core p. 209). For **Mark recharged**,
  check elapsed time instead (PG p. 85). A full weapon greys out its refill button.
  For the optional enemy shortcut (core p. 125), press **Count by hand** on that weapon.
  **Resume counting** restores the saved count. Copies keep the setting and start full.
  A replacement keeps the counting setting and as many loaded rounds as will fit.
  With no new capacity, count by hand. Adding a first capacity starts the weapon full.
  Old attacks keep their original weapon details. **Reload**, **Mark recharged**,
  **Count by hand** and **Resume counting** reply privately to the person acting.
  Profile and weapon edits are announced only in a channel linked to the card’s
  campaign. Elsewhere the maker gets a private reply.
- Choose the card as **sheet** in `/test`. For opposition, turn on **opposed** and
  have the other side use `/answer`. One GM can play two different cards. For a secret
  test in a linked place use `/gm test`. Reveal shows the public reading. Conditions and
  reminders work as on a sheet (pp. 185–191, 356–357).
- Choose the card as **sheet** in `/attack`, then a weapon row and a target. A campaign
  GM can target an active cast member even before that player rolls here. Answers, hit
  location, Armour, Critical Wounds and the check at maximum Wounds use the same process
  as a sheet attack (pp. 211–215, 316–317). Players keep their Fate options. Cards have
  no Fate pool (p. 220). The post gives names, dice, SL and observable results. The
  profile, weapon arithmetic and card totals stay private. Use `/rolls number:N` to
  check the full reading for a card you manage. A player can sometimes work out a card
  weapon’s Damage from their own change in Wounds, their Armour and the public SL.
  Public dice and SL also narrow down a card’s target number. The affected player sees
  their Wounds before and after and any worn-down armour on their private copy.
- The maker and current campaign GMs can finish a card’s rolls, including a defence
  and Apply. A defeated card cannot start a test or attack (pp. 197, 317). An unarmed
  melee defence without a shield has Disadvantage (p. 211).
- Check special rules and any extra trait effects by hand. The GM adjudicates morale.
  There is no bestiary lookup or turn tracker.

## Superiority and Resolve

Superiority belongs to the party against the current foe (core pp. 187, 196–199).
Each campaign holds one total. Open `/campaign info` to see it. The GM can also
see recent changes in `/gm panel`. Outside a linked campaign there is no bonus.

- In `/gm superiority`, a current campaign GM chooses **New foe** and the party’s
  preparation total. Count useful intelligence, scouting and plans by hand.
  **Set**, **Raise** and **Lower** take an amount. **Gain** and **Loss** use the
  configured increments. Each change has a signed campaign announcement and log entry.
- Preparation has a ceiling. It gives no SL bonus or Resolve comparison.
  Choose **Start combat** before the first round, including a surprise round.
  At the end of a surprise round choose the applicable **Surprise round ends**
  action once. It switches to combat and changes the total. Combat has no stated
  ceiling. The bot accepts up to nine digits and stops losses at zero.
- The GM calls gains for defeated leaders, elites, enough troops in one turn
  and exceptional tactics. Record losses for each party member’s first Critical
  Wound, defeat or an unexpected setback. Track those triggers, flight, disputed
  retreats, special abilities and separate Fate effects by hand (pp. 197, 208–209, 220).
  Apply reminds the GM about a card defeat or a possible first Critical
  Wound on a cast member. The GM decides whether it counts.
  Choose **End combat** after the fight, including any escape tests allowed
  for a coordinated retreat (p. 209). The bot resets to preparation at zero.
  This reset is a table control. The book gives no general end total.
  Choose **New foe** for different opposition, even at the same total.
  During a fight, confirming **End combat** or **New foe** permanently removes
  the option to use Superiority on that fight’s open rolls. Starting combat
  again cannot restore it.
- In combat on a public cast test or attack, the roller can press **Use Superiority**
  after the dice, during the normal adjustment window and before settlement.
  Open `/rolls number:N` on your own side of an opposed roll to change it.
  The displayed amount adds to SL and stays in the pool. If it changes,
  the old button redraws the roll for a fresh choice. Each character
  may use it once per turn: count that by hand. The bot prevents a second
  use on the same test. Reopen the roll after a gain if the button was grey.
  A saved bonus stays with that test through rerolls and later pool changes.
  Rolls from preparation, earlier encounters or without a recorded encounter
  cannot take the bonus. A restriction that leaves the reading unchanged
  disables the button. Checks that settle a condition immediately, including
  the maximum Wounds check, allow no later adjustment. A GM can correct the
  consequence by hand. A patron request for a previous reading
  needs a fresh request. If the GM already answered privately or publicly,
  **Use Superiority** asks first. Cancel keeps the answer. Fate changes can
  still move that answer to an earlier reading without this warning.
  Secret GM tests and cards have no player bonus.
- In `/combatant profile`, enter **Resolve** followed by a space and the effective
  score on its own line. Remove the line to clear it. The maker and campaign GMs
  can read it privately. Adjust for a leader, home ground or weak motivation by hand.
  In combat at the start of the NPC’s turn check the current comparison on a private
  `/rolls` copy. If the party total is higher, treat the NPC as Desperate unless
  the GM decides otherwise. At zero consider whether the NPC would fight at all
  beyond defending themselves or their honour. The GM decides whether the NPC
  flees, surrenders or keeps fighting. Once per encounter, when an allied NPC
  succeeds with an ability that normally costs the party Superiority, lower
  the enemy’s Resolve by hand instead (pp. 197, 317–318).

The private JSON object `superiority` supplies positive integers `preparation`
(the ceiling), `gain` and `loss`. Without it, the campaign page flags the
missing settings and the bonus is unavailable. The fixture values are invented.

## Corruption at the table

Open **Wounds** for the balance, threshold, limits and row summaries. **Talents**
shows the same balance. It starts with recorded grants on upgrade. Reconcile
earlier off-sheet changes with a signed amount and `correction:True`. Converting
an old name records it without another grant. Each new grant includes any extra
for that taking. Removing it takes back at most the available balance. Replacing
the same taking restores only what removal took, even after a change of option
or an extra-gain row (core pp. 50, 103, 221–224 and guide pp. 64–67).

- Use `/wound corruption` for your own sheet or `/cast corruption` for a cast member.
  Enter a positive exposure. The GM chooses the subject and modifier. **Take full**
  skips resistance. **Resist** rolls an ordinary test. For pre-roll options including
  Fate, the owner opens **Private details** and chooses **Test options** for the skill.
  A successful resistance reduces the amount by the positive SL, down to zero.
- If the sheet says a threshold test is due, wait for the GM to call for **Test** next adventure. On either
  test use the roll or `/rolls` for adjustments, conditions and reminders. Have the
  owner roll to use their Fate. A GM rolling on their behalf cannot spend it.
  Only a test rolled during this fight can use the party’s Superiority.
  This includes resistance or a threshold test if called during combat.
  A check outside combat gets no bonus. The player rolling
  for their own active cast sheet chooses before Apply (core pp. 187, 196,
  221, 224). A GM rolling for the player
  cannot make that choice. The GM can change the campaign total while a
  decision is open. An applied bonus keeps the value at the press.
  **Apply Corruption** takes the latest displayed result once and closes the roll.
  Late adjustments are refused. **Cancel this test** closes it without applying
  it and retains any costs. The original decision remains open. A separate test
  can be settled by entering the net exposure or using a manual threshold result.
- An owner or current campaign GM can finish a decision. Omit the amount to resume
  after a restart or sheet edit. **Take full** and **Apply Corruption** retire
  the choices on the public post used. Other copies can still show old buttons.
  The owner can also press **Post Corruption choices**
  on Wounds or Talents. Reviewing a decision adds no entry to **GM changes**
  on the first page of the owner’s sheet. Finish any open
  decision before copying. A copy carries its own Corruption balance, rows,
  any check still owed, and personal Influence.
- While an exposure, roll, draw or loss decision is open, finish it before changing
  the balance, related talents, threshold scores or rows, including through XP.
  A GM entering a correction can confirm cancellation as part of that change.
  Spent Fate and losses already paid stand. An unkept result or held loss is discarded.
  A correction closes an open threshold roll but keeps the check owed.
  Influence edits remain available. They affect neither balance nor threshold.
  A check waiting for the GM to call it still allows edits. It disappears from
  the controls while the balance is within the threshold. Undoing the change
  brings back an unpaid check, including after Take back and repurchase,
  a talent removal and return, or a score advance and refund. A new gain
  rechecks the threshold. Once settled, a check stays settled until a new gain.
- In **Mutations & Malignancies**, add by kind and name. A listed name supplies
  its summary. Select a row to edit or remove it. A GM uses `kind`, `name` and
  optional `summary` on the command. Supply `row` to edit or just `row` and
  `remove:True` to delete. Newly granted pairs appear on the sheet together.
  Removing the taking or refunding its XP removes its unchanged rows. Edited
  rows stay. Replacing that taking restores the same pair without another roll.
  Existing talent rolls count too, including recognised alternate spellings.
  The installed chart sets the extra gain for names it recognises. Otherwise
  the saved extra applies.
  The GM handles manifestation, exceptions, takeover and row effects apart from
  the configured extra gain (core pp. 222–224). Combatant cards have no track.
- For a GM-agreed loss enter a negative amount (core p. 225). The GM decides
  qualification, amount and timing. A correction up or down skips extras and
  creates no check. A reduction stops at zero.
- The channel sees amounts and change notices. Read names, summaries and limits
  privately. **Private details** also shows any paired alternative. A GM outside
  a linked channel receives a private receipt and can resolve by hand. Use a linked
  channel for rolls. The owner can read signed GM changes in the sheet log.
  Private roll reminders use the rows held at the throw. Concealed tests omit them.

### How we read Corruption

- With the protective talent (guide p. 67), the bot skips the threshold test
  as the licensed Foundry system does. There is no loss or draw. The book
  describes the protection without settling the loss. Exposure and gains
  work as usual. Wounds and Talents name the protection.
  A check already saved under the earlier reading can still be finished.
  To close it without loss, cancel any open test, then choose **Cancel threshold check**.
  For an old held loss, use **Resolved by hand**, then **No loss**.
  Adding protection suspends an unpaid check. Removing protection restores
  that check if still above threshold. If a gain leaves the total at or below
  the threshold, it clears the paused check. Settled checks stay closed.
- **Keep result** is required for each threshold draw, including a Malignancy
  or **Roll alternative** pair (guide p. 66). Only an ordinary rolled Mutation
  offers the owner **Burn Fate instead** under **Private details** to reject it and restore the loss
  (core p. 220). Agree before keeping it on someone else's behalf.
- Successive gains before the test leave one check outstanding. After success or
  completing a failed check, test again on the next gain above threshold.
- The bot applies resistance talents only to exposure tests, as the licensed
  Foundry system does. The book uses similar terms for resisting a gain and
  testing above threshold (core pp. 112, 221, 224 and guide p. 65). On exposure,
  the configured SL bonus and Advantage each apply once. On a threshold test,
  check `/rolls` privately for the reminder. Earlier rolls keep their original benefits.
- The channel can infer an extra gain when the gain exceeds the announced
  exposure, or possible immunity from **Gained 0**. The public post does
  not identify the source. Agree at the table how to handle those clues.
- **Cancel this test** followed by a new test gives a free re-roll under the
  same trust as **Cancel exposure**, and the channel sees that the test closed.
  Agree with the GM before cancelling or rolling again.

### Optional Corruption data

Install the private `corruption` object at the content root. See the invented
example in `tests/im_fixture.json`. Give `skills` in physical then spiritual order,
an optional `special` under the latter, `exposures` for the amount guide, `burn`
for a listed Fate use and `limit` for the GM reminder. Optional `advantage`,
`bonus` (with a positive whole number for `sl`) and `protected` name talent IDs.
Both sides of every talent pair must match a chart name or alias. Each of `mutations` and
`malignancies` has increasing inclusive percentile bounds in `max`, a unique
`name`, a `summary` and optionally `extra` for automatic additional gain. The
optional `aliases` map relates spellings in the talent chart to these names.
Keep names stable. Without this object, the track, manual entries and saved
summaries still work. Use the book for missing tests and draws.

Migration 113 only adds tables. Restore the earlier content before reverting
the code. The older writer ignores this track, including when it copies a
sheet or changes talents. Pause changes on affected sheets during rollback
and reconcile any changes before resuming.

## Attacks at the table

- `/attack` names a weapon on your sheet and a target: your own sheet or card, a sheet that has rolled in this
  channel, or a card made here; any other number gets one answer ("There is no sheet with that number at this
  table."). Options tick the situation: the distance (beyond the weapon's range: Disadvantage), Aim, cover, a
  chosen location and whether the GM rules it exposed (then the cover gives no Armour there), a charge, a burst, a
  volley (Advantage and Damage, or the spread), an overcharge, an unaware target, a pulled blow (with the GM's
  leave); with the usual difficulty, modifier, Advantage, Disadvantage and added SL. The attack's own write takes
  the rounds, the charge or the grenade it uses on a player sheet. An empty weapon or one short of a volley is refused.
  SL bought on a melee attack before the target answers can be cancelled by the Advantage of no defence.
- The post shows the target's answers as buttons on a row of their own: dodge, no defence, oppose with each melee
  weapon (or unarmed), each with or without a held shield, and against fire from outside the target's Zone brace a
  shield. The target's player answers for a sheet. A card's maker or a GM of its linked campaign answers for it. Anyone else is
  told privately who can. The target can choose **No defence** to decline. The answer writes only the answering test.
  When nobody answers in time, the starter records the timeout with **No answer**
  from their private copy (`/rolls number:N`). If the attacking sheet has since
  moved, its current owner or a GM of the still active, linked campaign can do so.
  For a card attack its maker, a current GM of its linked campaign or the target's player can
  record the timeout. A former GM gains no rights from having started the roll. An unaware
  target makes no answer.
- The result is then pending on the newest post: who won, where it struck, the Damage with the SL or the margin, a
  force field, Armour with cover, a braced shield and the weapon's traits, the Wounds, a Critical Wound with its
  conditions, the conditions the weapon gives, the wear on the armour, a shield's loss, and a defender's Critical
  struck back. Players may still use Fate on their own tests. The result is worked out again. The player of the
  record it lands on presses Apply (with several pieces of armour that could be worn down, Apply names the piece)
  or No effect; a blow struck back is the attacker's to apply on their own record. An Apply on a result that has
  changed since is redrawn instead. After an Apply neither test takes Fate. A miss needs no press. A side that
  fumbled gets a button to roll the Fumble table; a weapon it destroys is removed from the sheet.
- Named, not computed: Blast, others near a Spread hit, Flak's +1 against explosives, two weapons at once, hazards,
  a tie at equal skill, a field switched on after the attack and a weapon whose entry governs its own condition.
  Their posts say so and close with "Close: settled by hand".
- `/combatant new` makes a card (Maximum Wounds, a role, Armour as one number or by location, the Toughness
  Bonus, the targets it opposes melee and dodges with, a weapon and its Damage), `/combatant edit` changes it and
  `/combatant list` lists yours. A card takes Wounds, Critical Wounds and conditions like a sheet; its role says
  when it is defeated: by a count of Critical Wounds (which a typed number changes), or, for a role with the full
  allowance, as a character by its Toughness Bonus (which it then needs). A card is counted apart from sheets
  against the limit, is marked as a card where records are listed, is never anyone's only sheet, and is copied as
  a fresh card offered as a target in the channel where the copy is made.

### How we read conditions and injuries

- A roll that would pass outside its allowed range counts as a marginal failure
  (−0 SL). On an attack, a double then counts as a Fumble (pp. 187, 213, 356–357).
- Against a target that cannot act, the automatic melee Critical upgrades a hit.
  A miss gives no Critical Wound. This leaves the separate rule for a successful
  double that loses an opposed roll unchanged (pp. 213, 215, 357).
- The bot applies a condition's Disadvantage to skills and specialisations
  that use the affected characteristic, as the licensed Foundry system does
  (core pp. 185–186, 356–357). A condition that lists both a skill
  and its characteristic counts once. A second condition it includes counts
  separately. Situational penalties still need a press.
  Open `/rolls` privately to see the source.
- A Critical Wound's characteristic penalty applies automatically on a
  direct test when configured. For a skill using that characteristic, the
  GM decides whether the injury applies (core pp. 185–186, 216, 360).
  The book leaves the scope open and the Foundry scripts could not be
  linked to that injury. If it applies, add one to **Disadvantage** before
  rolling unless the wound already lists that skill.
- The bot reminds you of injury penalties that last until recovery. Treating a
  Critical Wound does not tell the bot when the injury heals (pp. 216–218, 358–361).
- At maximum Wounds, the public outcome says only whether a condition was gained.
  Check the sheet privately for its name (pp. 214–215).

### Where play differs from Foundry

- Choose Superiority after seeing the dice, following the worked example on
  core p. 187. Foundry asks before the throw.
- On character sheets the bot counts magazine use by firing mode (core
  pp. 123–125, 209). Weapons with a burst or volley option spend ammunition
  when using that option. Foundry decrements the magazine on every ranged attack.

Back up the database and content together. Existing sheets refer to codes and names.
