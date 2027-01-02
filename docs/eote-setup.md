# Edge of the Empire setup

Unofficial Star Wars fan tool. No affiliation with or endorsement from Fantasy Flight Games,
Edge Studio or Lucasfilm.

This English installation supports typed sheets, campaigns, Destiny, public checks and concealed GM checks.
The person rolling sees the pool privately before any dice are drawn.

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
Settle open decisions before archiving or giving. Before confirmation the
private review lists questions that will move or close. Other unresolved
personal work blocks the change. An archived sheet cannot help on a check. Restore it before choosing it.
Past events, rolls, posts and roll codes stay with their original accounts.
After a transfer the bot tries to DM the previous owner and to notify the GM
and previous owner in linked channels. The sheet list shows the latest settled
offer. The GM panel shows the five latest moves, including host moves.
Host moves stay in the campaign event log without a DM or a channel post.

Use or withdraw any Destiny reservation held by the departing player or for the character first.

## Installation

For [shared testing](TEST_BOT.md), include `eote` in `GAMES` and put the installation's
content file at `eote-test-data/eote-content.json`. Stop the previous test copy first.

```
python scripts/run_test_bot.py --universal
```

For a separate installation supply the content in the game's data directory. EOTE_CONTENT_FILE
can select a different input there. Validate before login with the loader in
`eotebot/content.py`. Bootstrap checks references from existing sheets before installing the
tables. Keep codes stable. A missing or invalid required table stops this game. Error indices start at zero.
Use the [offline database procedure](adding-a-game.md#5-how-a-game-plugs-into-the-existing-setup)
before connecting. The identifying migration is `eotebot/schema/001_eote_sheet.sql`.

For the universal launcher include eote in GAMES. Keep each game's database and inputs separate.
The launcher connects to Discord. Follow the [release guide](code/release.md) to enable
the game and set a channel or server default.
For a rollback across migration 020, follow [the stored reference check](code/release.md).

## Supplying tables

Follow the [installation tables and PDF bindings](eote-tables.md) for required data,
optional prices and other tables. Use the [invented fixture](../tests/eote_fixture.json)
for structure. Keep your installation private.

### Optional talent trees

Install **trees** with **advancement** for checked paths. Supply all three nonempty lists
below. Give each entry a unique `key` and a unique `label` within its list. Labels
ignore case for matching. Use one trimmed, printable line of up to 55 characters.
Avoid the at sign, asterisk, vertical bar, angle brackets and backtick. Keep commas
out of specialisation labels. To make a key, lowercase the label, replace each run
outside a–z and 0–9 with one underscore, trim edge underscores, then take the first
30 characters. Start with a letter. For example, Silver Spindle gives `silver_spindle`.

| List | Fields besides key and label |
| --- | --- |
| `careers` | `skills` holds eight distinct installed skill keys. Give each career at least one specialisation. |
| `specialisations` | Set `career` to its career key. Give `skills` four distinct keys. Overlap with the career is fine. Include the three arrays below. |
| `talents` | Use a boolean for `ranked` and either `active` or `passive` for `activation`. Omit descriptions and prices. A talent may appear many times or never. |

Read each drawing from the top, left to right. Each line below describes a list of lists.

| Field | Shape and meaning |
| --- | --- |
| `rows` | Five rows of four talent keys. Box 1 is top left, box 4 top right, box 20 bottom right. |
| `right` | Five rows of three flags for the gaps between columns. For example, [1, 0, 1] connects the first pair and the last pair. |
| `down` | Four rows of four flags. The first row covers the gap below row 1. For example, [0, 1, 0, 0] joins only the second column across that gap. |

Enter integer 1 for a line and 0 for a gap. Each line works both ways. Every box must
connect to the top by some route. Leave the start implicit. Prices come from
`advancement.talents`. Keep the installed tree and talent keys used by saved boxes,
including archived sheets. Missing keys stop startup. If a correction changes a
box's talent, the sheet shows both names for the GM to settle.

### Optional weapon list

For a priced picker, add a `weapons` array under `combat`. Omit it or use
an empty array for typed entry only. Each row needs all ten fields.

- Give each row a unique `key` (a lowercase letter then up to 29 lowercase
  letters, digits or underscores, all ASCII) and a unique `label` of up to 45 characters.
- Use installed combat keys for `skill` and `band`. Close skills use band order zero.
- Use integers for `damage` (0–9999), `rating` (0–99, zero for a dash),
  `encumbrance` and `price` (each 0–999999999). The boolean `adds` can be
  true only for a close skill.
- Map quality keys to ranks in `qualities`. Use 1–99 for ranked qualities,
  zero for unranked, or an empty object for none. The comma-separated keys
  with ranks must fit the 180-character editor, including any added stun quality.
- Both weapon and gear rows accept optional `page` (positive integer),
  `rarity` and `hp` (nonnegative integers), and `restricted` (boolean).
  Missing numbers stay off the card. Missing flags mean false.
- On a weapon, `stun_setting` requires a separate quality with role `stun_damage`.
  Use `stun_no_pierce` only for a setting that loses Pierce (p. 166).
  Set `stun_half` for eligible paired profiles only. For Brawl give `unarmed`
  the same rank format as `qualities`. The higher rank wins for each key.
  Weapon `notices` is an optional list of catalogue selectors stored on purchase.
  The [table guide](eote-tables.md) lists automatic roles and reminders.

For invented examples see `tests/eote_fixture.json`.

### Optional creation tables

To offer guidance, install `creation` alongside `trees` and `advancement`. See the
[invented example](../tests/eote_fixture.json) for the shape. Use the tree naming rules.
Enter numbers, labels and references only. The loader checks every range for gaps and overlap.

- `picks` gives career and specialisation counts. A species can override the pair.
  `credits` gives the starting amount and the dice for money kept until play.
- In `species`, give all six scores by key, both threshold bases, XP and the page.
  A skill grant picks `count` different keys from `from`. An empty list means outside
  skills. The count must fit after excluding each possible career and its first
  tree together. Repeat a talent key once per free rank. Options add XP to the base.
- In `obligation`, give the d100 bands for types and the separate two-type result.
  Order party sizes from small to large. The last includes larger groups.
  Each extra has a cost and a bonus in XP or credits.
- In `motivation`, give the d10 categories and two-category band, plus a d100 table
  per category. Write the top face as 100. Supply two or more categories for a
  two-category roll. Mark the strain source with `"strain": true` on one
  characteristic. Older tables can use the Willpower key or label. Display
  order does not affect thresholds (p. 94).
  The soak source supplies the wound bonus.

## Official sheets

Export and import omit weapons, injuries, experience, credits, talents and gear.

For the host's blank, bindings and offline checks see [Official sheet bindings](eote-tables.md#official-sheet-bindings).

- Owners use `/pdf export` for a private copy of a draft or finished character. Supply
  `sheet` to choose one. GMs use `/gm pdf` with the participant's sheet number and an
  optional campaign, under the same active cast rules as `/gm sheet`.
  Personal notes never print on owner or GM copies. Leave the appearance box unbound.
  Unreadable roll results stay hidden. Check the
  print warnings and editable values. History, completion and membership stay in the game.
- Attach a filled copy with `/pdf import` to make a **new draft** of your own. The usual
  name rules and 100-sheet limit apply. Discord may retain uploads. Keep the export's
  editable structure, including field names and check boxes. Use an unencrypted PDF
  up to 8 MiB with at most 2,048 characters per text field.
- Enter total soak including its base. A draft missing the base uses `+extra`. Tick
  ranks from the left without gaps. Use Y or N for career status. The number after the
  mark preserves list order. With no mark, ticks count as non-career and an empty row
  is absent. Use N to keep an explicit non-career row at rank zero.
- Review the private report and editor before Finish. The report names incorrect numbers and inconsistent rows. Keep Motivation and Obligation separately.
  Extra text, including appearance details, goes into notes under its field name when
  space permits. The report names populated unsupported controls and anything else
  left out. Long reports arrive as files.

The publisher's vehicle, base and group sheets have no fillable form, so they are left out.

## Free dice and bug reports

Use `/roll expr:2d6+1` for public numbered dice, including damage and table rolls.
Add or subtract dice and whole numbers. There are no sheet terms or private option.
It changes no sheet and has no history entry or code. Find recorded tests with `/rolls`.
For recorded symbol dice use `/test subject:Dawn pool:2 Tide` with the invented data.
On a shared bot, use a server channel set to this game. See **Free dice and bug reports** in `/help`.

Send `/report text:What went wrong` here. Add `roll` or `code` for a test you can see here.
The private reply gives the report number or tells you to retry. The limit is 1,000
characters and one report per person every 20 seconds per game database. The host can
read your text, account and channel IDs, campaign role, sheet revision, wounds, strain and their thresholds,
recent visible tests, open questions and delivery status. Campaign history is included
for GMs and assistants. New reports and share files omit the sheet’s earned experience, available experience and credits. A missing or inaccessible test leaves the ticket unlinked.

On a universal host, use `python scripts/reports.py --game eote --db PATH list`.
Replace `PATH` with this installation’s `EOTE_DB_PATH` (default `eote-data/eote.sqlite3`).
Keep the path under the game's data directory. The separate launcher can omit `--db PATH`. Set
`EOTE_ISSUES_URL` to an HTTPS issue form to offer a link, or leave it empty to disable it.
Leave `EOTE_DISCORD_GIVE` unset for host moves only. Set it to `1` and restart to test Discord Give.
Opening the link sends your text and basic game details to that site. Review the optional
file before attaching it yourself. It uses stand-ins for people and omits names and typed
text, but can reveal outcomes. GM files carry a spoiler warning. The host can retrieve
the saved file with `share` even with the link off.

## Who is pinged

| Event | Who gets an alert |
| --- | --- |
| Public attack | The targeted player. |
| Player hit on a card awaiting Apply or Decline | The primary GM, once. Misses, fully soaked hits and attacks by a GM or assistant give no such alert. |
| End encounter or withdraw initiative | Seated players receive the initial recovery invitation. Restoring a post sends no second alert. Withdrawal alerts the affected player. Redrawing the order sends no alert. |
| Treatment | A player patient gets an alert only for an outstanding Apply or Decline choice. Failed, ineffective and self treatments send none. Only GMs can target cards for treatment. A GM settling a player’s treatment alerts that player. |
| GM follow-up on an attack | One notice to the player for a GM marking damage, saving an injury or rolling a new injury against their sheet. A single action gives one notice even if it does both. Cards and self-actions stay silent. |
| Experience award | Each recipient once, including a whole-cast award. |
| GM spend causing strain | The player whose track changed, once. Card changes and reminders send none. |
| Cast adjustment | The owner whose wounds, strain, available experience or credits someone else changes. A session or Destiny pool update alone alerts nobody. |
| Destiny reservation | A GM reservation alerts the named player. A player reservation alerts only the primary GM. Withdrawal is silent. Spending a reserved point alerts its holder on publication. |
| Named contest or answer | The invited owner or the person whose challenge was answered. An open invitation is silent. |
| Public opposed or assisted check | The named participants can get an alert even when there is no button to press. |
| Concealed GM test | The public notice gives no alert. First live Reveal alerts the acting, opposing and helping owners and anyone whose reserved point was spent. |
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
Check `/gm panel` for applications and `/rolls` for recent checks.

If the bot stops after saving End encounter but before posting, the recovery
invitation and its pings can be missing. The bot does not resend them on restart.
The GM can open `/cast encounter` and choose **Restore here** to publish the
invitation. Tell the players directly. Pressing Confirm again reports “This was
already saved.” It does not end the encounter again or ping the cast twice.

## At the table

- Open `/sheet` to list your sheets. Give a name to create one, a sheet number to open one,
  or both to copy. Owners can still edit after joining. In **Edit**, enter final values and both thresholds.
  Under **Skills**, use **Choose skill**, pick an entry and press **Take**. Select its row
  and **Edit** to set rank and career flag (1 for yes, 0 for no). Removing a row resets both.
  Review the draft, including Skills, then press **Finish** and **Confirm**. Finish leaves the
  sheet editable. **Delete** asks for confirmation.
- On `/test` choose a skill and the GM's difficulty. Give the sheet number if you have several.
  Agree on favourable and adverse dice, upgrades, downgrades and removals before rolling.
  Use reason to explain effects publicly. Check the private preview and press **Confirm** to
  post here, or **Cancel** and enter corrections.
- For skill checks on `/test`, `/answer` and `/gm test`, leave **adjustments** blank or pair counts
  with names in any order. Use spaces or underscores, for example
  `adjustments:2 boo upgrade_difficulty 1 1 remove setback`. Counts for each adjustment
  add up to at most 20. Spelling ignores case. The preview shows the order applied.
  Use add difficulty (dif), boost (boo), setback (set), upgrade ability (upa), upgrade difficulty (upd),
  downgrade ability (doa), downgrade difficulty (dod), remove setback (res) or remove boost (reb).
- For a sheetless roll give a label and a pool, for example
  `/test subject:Dawn pool:2 Tide` with the invented data. Use a count followed by a die name
  or key, separated by spaces. You can also use the three-letter forms in `/help`,
  such as `2 tid` for that example. Repeat for each group. Omit adjustments and the sheet.
  Typed pips never set the session totals. Typed checks use Destiny spends and matching
  reservations just like skill checks. Resource rolls show separate
  pip counts without a verdict. Mixed checks retain their skill verdict (pp. 14, 23, 27, 278).
- Use `/rolls` in the same channel for recent rolls. Enter the public number or use
  `code` for a six-character roll code. A private pool preview creates no roll until you confirm it.
  Concealed rolls keep their codes after Reveal and never take a public number. Rolls in
  other places and saved rolls whose posts failed can leave gaps in your channel.
  An inaccessible roll gets the same private reply as an unknown one.
  A saved result keeps the old labels and faces. Open `/help` for check inputs and manual steps.

### Guided creation

Use `/sheet name:Leaf guided:True` or **Guided creation** on the list. Without the
tables, start with just a name. **Enter a finished sheet** also starts a typed draft.
By default the owner presses privately. The channel sees the name, public rolls and summaries
at Apply and Finish, including Obligation. Pick a name you can share.

For group creation add `open_build:True` to that guided command in a **private
server channel**. Read the private warning, then choose **Open build here**
to share. **Cancel** keeps the draft private. Anyone in the channel can
edit, finish or delete a shared draft. The card
names the last person to press. Shared roll posts and summaries name the
roller or confirmer. The log records who made each change, including purchases
and edits in sheet sections. Treat every entry as public, including notes.
Only the owner can **Stop sharing**. Use it before setting a secret Motivation.
After a restart the owner can press the shared card for **Post it again** or
**Stop sharing**. Reopening by sheet number in the original channel also
reposts a shared draft. Finishing, deleting or switching
to typed entry also ends sharing.

1. Think about your background. It changes no numbers (pp. 34–38). Add it in Notes later.
2. On **Obligation**, pick the party size or use **Agreed value** with the GM.
   Table 2-2 suggests starts by party size (p. 40). The input range is 1–999.
   The group normally totals 5–100 (p. 43). A higher total pauses XP spending. Roll d100, choose with permission or discuss
   your own label with the GM (pp. 38–39). Our reading of the two-type result is to
   reroll a repeated type or another split. For an odd start above 1 choose
   which type gets the extra point. The channel sees every throw.
3. Toggle bonuses under **Extra Obligation** or choose **None**. Each can be taken
   once. When the combined cost exceeds the original amount (p. 40), check
   the new total before confirming. Lowering the start keeps your extras and
   asks about any excess. Notes flags the exception for the GM.
   The minimum of 5 applies to the character's total including extras, not each
   share (pp. 43, 311). Below 5, confirm a proposal for GM review after choosing extras. A start of 1 would
   leave a zero share on a split. Settle exceptions and the allocation of extras
   with the GM and correct Notes. The GM handles group debts, the chart and the
   session roll (pp. 40–41).
4. Choose a species and any form it offers. Tick any skill choices and press **Take**. Check its scores, bases, XP,
   free ranks and page. Handle other abilities, equipment, recovery and implant
   exceptions by hand (pp. 43–53). For an unlisted species, continue typed.
5. Choose a career, then a free specialisation within it. Pick different skills
   within each group. Tick both menus and press **Take** together. For outside
   grants, save each group on its own step. To revise a choice, untick it and
   press **Take** again. Usually take four and two, or six and three where specified
   (pp. 34–35, 46–47). Overlap can give rank 2. The cap includes species ranks
   (p. 92). Our reading treats both sets of flagged skills as career skills before
   picking any outside grants. A later tree can turn a ranked skill into a career
   skill (p. 93). The preview names affected skills before Finish. Ranks stay.
   Review outside grants with the GM and adjust in **Skills** if needed. To take your
   free ranks from a purchased specialisation instead, agree with the GM and
   correct **Skills** after Apply (p. 35).
6. Use **Review** to revisit a choice. Confirming a career change clears the tree and its
   picks, career picks and outside grants. Keep the species' own short-list choice.
   Changing just the tree clears bonus and outside picks. A new species replaces
   the old form and species picks. Earlier career and bonus picks stay up to
   the new allowances, in pick order. A new species rank displaces a bonus pick
   if the combination would exceed rank 2. The reply names what was cleared.
   Check **Apply** before **Confirm**. This saves the scores, skills and flags,
   granted talents, starting XP and credits. Check equipment for your selected
   form separately (p. 48).
   The channel gets the species, career, tree and Obligation. A free talent counts
   toward rank but opens no path. Removing it refunds nothing.

7. Check party Obligation with the GM. Above 100, pause XP spending until
   below 100 (p. 43). Use **Skills**, **Advancement** and **Talent trees** for
   purchases (pp. 92–93). **Back to guided creation** returns to the draft.
   **Skills → Train** spends XP. **Edit** corrects ranks and career status
   without charging XP. Reconcile corrections with the GM. Open **Talent trees**
   to buy from the list or see held ranks in **Talents**. Unspent XP carries over.
8. **Save thresholds** after spending. Review flags a later change to Brawn or
   Willpower. Save again or keep the numbers and check effects by hand (p. 94).
   Use **Wear** for listed armour. Edit typed protection, talent and species effects after Finish.
9. Roll **Motivation** or choose or invent one with GM permission (pp. 94–97).
   For a pair, choose two different categories, one at a time. The second
   selection rolls both entries. **Keep secret** before rolling for privacy.
   With permission, roll a **False front** too. Both rolls stay private.
   Tell the GM the real result and share the cover story yourself. Returning
   to public rolls removes the cover. Previous channel posts remain.
10. For listed gear and weapons use **Pick from list → Add and pay**.
    **Add free**, typed entries and edits leave credits unchanged. Without a
    weapon list use **Add weapon**. Deduct typed costs with **Adjust credits**
    on **Weapons** before Finish. Check restricted items with the GM and handle
    sundries yourselves (pp. 97–98). **Name and details** reserves space for
    the guided lines. Edit background, appearance and personality here.
    Agree a starting ship together. A group proposing its own needs GM
    approval and a price up to 120,000 credits (p. 99).
11. **Review** links to each check. **Finish** then **Confirm** writes Obligation,
    form and Motivation to private Notes. When the lines no longer fit, shorten
    your details first or copy the lines from the receipt. Existing text stays.
    Finish also rolls pocket money publicly, adding it to unspent credits for
    play (p. 98). No advance spending of this roll.

Use the Join button after Finish if offered, or use `/campaign join`.
Reopen by number to resume. Copy interrupted entries from the private reply. Confirmation buttons
survive a restart. Open the applied foundation via Review or Back from XP.
**Undo foundation**
previews clearing scores, training, talents, thresholds, armour protection, all gear and both
profiles of paid weapons. Confirm to
return to Apply. Your answers, name and personal notes stay. Reapplying
restores the starting totals, including anything spent on removed purchases.

Before Apply, **Continue typed** discards the answers after confirmation.
After Apply it keeps the purchases and adds guided notes. Complete a typed
sheet and roll pocket money yourself. **Copy** leaves the guided answers
and pending note lines on the original. Changed creation tables, incompatible
keys or picks, or changes to the selected career or tree can pause a draft.
Restore the matching installation or continue typed to keep applied purchases
and recover the last saved guided lines, subject to room in Notes. With the
current tables installed, **Start guided again** offers a fresh draft under
the same name. Review the answers, rolls and applied purchases it will erase.
The journal retains roll history.

On a typed draft, Edit and PDF import ask before accepting a characteristic
of 6 (creation normally stops at 5, p. 30). A player can finish with Species
or Career blank. Check missing grants and career skills manually, then use **Edit → Details**.
Enter every characteristic and both thresholds first. The private sheet and
GM waiting list show the latest **Outside the book** note. On the GM sheet,
**Mark exception reviewed** clears one at a time. The journal retains it. A copy carries pending notes for exceptions
that it keeps. Reviewing one sheet leaves the other unchanged. If a restart
interrupts review, check the refreshed note and press the button again.

### Advancement and gear

Apply sets the starting totals. For typed drafts use **Edit → Experience and credits** to enter starting experience from your species (pp. 43–53) and your balance. Start with 500 credits plus any agreed Obligation increase. Ask the GM before buying restricted goods. Keep the balance. After shopping, roll 1d100 and add the result to credits for play. You cannot use that roll for creation purchases (pp. 97–98).
After a session a GM or assistant can preview `/cast award` with amount and public reason in a linked channel. Omit **sheet** for all active player sheets. Check every recipient before **Confirm**. Cards have no experience, credits or inventory.
Take a skill at zero, set its career flag and select **Train**. In **Advancement**
raise a characteristic before Finish. Enter your career and free first specialisation
in **Details**. Separate multiple names with commas.

- With trees installed, **Buy specialisation** quotes the price and highlights which
  bonus skills it will mark. **Mark career skills** also checks your career and every
  listed tree. Confirm to mark missing flags. New skills start at zero.
- Open **Talent trees** and select a name. On a phone, press **List view** to read
  each box in row order. Each line starts with the position and mark, followed by
  the full name, price and links. “via 1B” points to the second box in the top row.
  The bot remembers your choice across trees and Advancement purchases while it
  runs. **Grid view** switches back. The GM can inspect both layouts on a read-only sheet.
  **Reachable** counts paid choices with an open path. **Affordable** counts those
  you can pay for now (`+`). A `~` means you need more XP. A dot marks a box out
  of reach and `!` means the entry opens no path. A `#` marks a held box. An `=`
  marks a free repeat already in effect. Recording it is optional and it stays
  out of both counts. **Buy talent here** lists full names and prices. You can also
  start with **Buy talent** in Advancement. Check the box and balance before confirming.
- **Talents** shows each entry and any problems. For an unmatched entry on a
  listed tree, use **Place on tree** to select a vacant matching box. Compare
  the original payment and row price. Placement moves no experience. **Remove talent**
  asks first and gives no refund. Check for broken paths before confirming. Agree corrections
  with the GM and edit available experience.
- Use **Other (typed)** for an unlisted specialisation. Without trees, type every
  purchase. Declare career membership and mark the bonus skills yourself. Enter
  talent, tree and row, checking links and prior purchases on your own drawing.
  For a name outside the list on a second tree, choose the paid rank or free entry.
  Without advancement prices the bot cannot quote purchases.

Without gear rules, supply load penalties manually. In **Gear**, enter per-unit load
and carrying bonus or **Pick from list** and **Add and pay** or **Add free**.
During creation the restricted warning asks you to get GM permission (p. 97).
**Remove item** asks first and gives no refund. Agree any resale price and edit credits.

For listed armour, **Wear** and **Take off** preview the change in soak and both
defences. Load drops by three per worn piece,
down to zero (pp. 152, 168). Unlisted armour gets only this load adjustment.

The sheet and Gear show how Brawn, worn listed armour and other soak add up.
Use **Edit → Soak and defence** for other protection, including unlisted armour.
If you previously counted a listed suit by hand, remove that amount once from
your typed entries. Loading the sheet leaves them alone. Each defence uses the
higher of its typed value and the best worn rating, capped at four. If an increase
should apply on top, include it in a typed total or add missing setbacks at the table.
Check those increases again after changing suits.

Each listed code counts once (p. 207). For different suits the table decides
whether they count separately. **Add soak** sums them. **Keep the better soak**
takes the highest. Where the totals differ, Gear shows both. Select worn armour
to switch. A copy keeps the choice. Without a recorded choice, including on
older sheets, the sheet starts with the best suit. The current list supplies
protection each time you open a sheet, export it or start an attack.

### Opposition, competition, help and fear

Use the private preview to check the names and the pool before pressing **Confirm**.
If a sheet or a seat changes, review the new preview or run the command again.

- **Opposed** checks take one roll. In **against**, search for a cast member and a
  skill, for example `Bud #7 · Star Sewing` with the invented data. Select the acting
  skill first. Social suggestions come first for each matching character. Choose
  either suggested reply when there are two. The post identifies your choice.
  For an NPC enter two numbers,
  characteristic then rank, such as `3 1`. Omit **difficulty**. On a public check
  the named defender gets a notification and has nothing to press. Typed numbers
  identify no owner. A GM can use an open typed pool on `/test`
  or conceal a pool or cast skill with `/gm test`. Leave out purple and red dice in a
  typed pool. A cast opponent also sets **target** for a typed GM roll. Omit that
  option or use the same sheet. For a concealed check the channel and sheet log
  show only the usual GM notice and public spends. That notice sends no ping.
  Opposition and help stay private until **Reveal**. The first live Reveal shows
  the full details and alerts the acting, opposing and helping owners and holders of spent reservations.
  **Post again** stays silent even if the original delivery failed.
  The GM pressing the button gets no alert. Later copies and lookups are quiet.
  Older concealed checks saved without recipients reveal without alerts.
- **Competitive** checks take two public sheet rolls. On `/test`, choose the GM's
  difficulty and enter competitive (com) in **against** for an open invitation.
  Add a cast number, as in `com #7`, to invite and notify just that sheet's owner.
  Another player here has 15 minutes to press **Answer competition**, enter a finished
  sheet number and skill, submit, then **Confirm**. For help, adjustments, a reason
  or Destiny use `/answer` with the competition number and skill. Both players roll
  against the opening difficulty. The first accepted answer closes the invitation.
  A named invitation needs the original sheet active in the cast. The GM can
  invite its owner back. Start again if time runs out or the sheet is gone. Look up either roll
  with `/rolls` to see the comparison.
- **Assisted** checks use **helper** on any of these skill rolls. Choose another finished
  sheet in the cast, or another finished sheet you own outside a campaign. Agree the
  helper's action with the GM. The public result names the helper and alerts the owner. If
  both ratings improve, begin **adjustments** with the rating to borrow, characteristic
  (cha) or rank (ran), for example `ran 1 boo`. Enter any extra help or the Assist
  manoeuvre as boost (boo) dice in **adjustments**.
- **Fear** uses a finished sheet. Search **difficulty** for Fear, the level or
  the modifier. Choose an entry with the GM's upgrade if one applies. The number
  after the plus sign counts upgrades, so leave those out of **adjustments**.
  Use the **subject** menu to see both skills. The second requires preparation,
  no surprise and GM permission. With the invented data try Crackle and Kite Mending.
  Fear and competition use separate checks.
- Review the cost before pressing **Confirm**. The default applies strain to
  your own sheet on `/test`. If the GM wants the alternative when eligible,
  start **adjustments** with stagger (sta), before any helper choice or dice.
  A concealed `/gm test` shows the cost privately. The GM handles the cast
  sheet separately so a change cannot give the result away. Use `/rolls` for
  the original outcome and recorded cost.

### Campaigns and sessions

1. The primary GM runs `/campaign create` in the playing channel. By default the bot links
   this channel and publicly posts the campaign name and number here. Set
   `link_channel:False` to skip both. See `/campaign info` for the
   cast and linked places. Use `/gm channel` for links, `/gm rename` for the name and
   `/gm assistant` for another GM. An assistant can invite, review, remove, sign and roll.
2. Use `/gm invite` or have the player request entry with `/campaign join sheet`. The GM
   opens `/gm panel`, picks the application and approves or denies it. Only finished sheets
   can join. `/gm sheet` includes the public Obligation line when available.
   Notes and secret Motivation stay private. In a linked place, use `/cast adjust`
   for a signed change to wounds, strain, credits or available experience. Review privately, then confirm to notify the owner.
   The sheet keeps the signed entry and shows threshold warnings.
3. Check Obligation by hand. Confirm `/gm session` to roll in player order, post the pip totals
   and replace any previous pool and reservations. Use `/destiny view` to see both sides,
   reservations and the last five changes. All active cast players get a die. Subtract any
   absent players’ pips with a signed correction using `/destiny set`.
4. Agree the roller's choice first. For an upgrade select **destiny** on `/test`, `/answer` or `/gm test`.
   Before the throw, the other side may use `/destiny reserve`. A GM names the affected sheet.
   A player omits it to oppose the next eligible **open** GM check. The response is committed
   before the roller sees the final pool. The person who reserved can use
   `/destiny withdraw` until the throw. If the pool changes, Confirm shows a fresh
   preview for another confirmation. If your role or the channel link changed, rerun the command. Cancel spends nothing. Enter other effects separately.
5. Use `/gm test` for a concealed cast skill or a GM's own typed check. The table sees a notice
   and any public expenditure. A GM can use **Reveal** on the private result in the original
   place, including via `/rolls`. Reveal is permanent. **Post again** retries delivery.
   A GM rolling for a player always rolls concealed and cannot select that player’s light
   spend. To include one, agree it by hand, enter `adjustments:1 upa` and record the flip
   with `/destiny set`. For an open check the player can use `/test` directly.
6. Use `/campaign leave` or `/gm remove` to release a sheet and its reservations. The primary
   GM can use `/gm end` to archive the campaign. Hidden rolls stay hidden. Members at closing
   can read the final pool with `/destiny view campaign` and the number.

### Encounters

In a linked channel a GM opens `/cast encounter`. Run it again in any
linked channel to find the current post. **Restore here** moves the controls to a
fresh post, preserving slots and claims. Use it after a missing or failed post.
During recovery **Open next encounter** gives up all remaining claims.
Press **Roll initiative** for your seated character. A GM selects a finished card and publishes its name and pool on Confirm.
Choose a skill, enter adjustments as on `/test`, choose whether to use Destiny and
check the preview before **Confirm**. Use **Withdraw initiative** as GM to allow
a replacement. A late arrival can roll immediately. Fill the displayed player and
NPC slots yourselves each round. Nobody has to pass control to the next player.

Slots are historical even after departure. Withdraw any you want to discard
before ending. Use **Second manoeuvre** to pay immediately. Each new press can cost again. Check your turn limit, other extra moves
and injury effects yourself. Outside an encounter edit the sheet or use `/cast adjust`.
**End encounter** asks first. Cancel leaves play open. Confirm closes the card and posts **Recover strain** for each seated player.
Pending hits and treatments remain open. Check pending hits first. Roll once per sheet with either offered skill. Confirm clears one strain per remaining
success, stopping at zero. Sleep, Archive or opening the next encounter ends an unused
offer. Ending the campaign or unlinking that place closes the encounter and offers
without starting another recovery. Superseded posts are disabled where Discord permits the edit.
A stale press refuses privately and retries the edit. For a nemesis agree whether to use an ordinary
check, then edit strain on the card.

### Fighting

1. Open **Weapons** on your sheet. Use **Pick from list** if available or select
   a row to edit or remove. For manual entry choose **Add weapon**.
   Type its name and combat skill. In the next box enter damage, critical rating and reach,
   separated by spaces. For example, with the invented tables, `+4 2 nes` adds the close
   damage characteristic and `6 2 rid 3` has fixed damage and optional encumbrance 3. Use the nearest band for close
   attacks. Separate qualities with commas and put a space before a required rank.
   The note appears on the public post. Find full words and abbreviations in **Fights**
   in `/help`. A key also works. A listed purchase keeps its special reminders
   on both profiles, including after editing or copying. Earlier purchases and
   typed rows need your own reminders in the note.
2. A GM can create a rival, nemesis or minion group with `/cast card` in a linked channel. The maker
   edits, finishes, copies and deletes it like a sheet. Cards stay with the campaign,
   outside the character limit and the cast. Its GMs can roll them on `/test`,
   `/gm test` and `/attack`, and choose them in **against**. Share only names,
   weapons and notes suitable for public use. Players see the name and number of
   each finished card except a defeated group in the **target** suggestions of `/attack`, so finish a card
   when its name may be known. GMs see the kind and surviving group size. Your acting sheet
   is omitted. On an individual card, players can
   work out a card’s effective soak by subtracting the amount dealt from the public
   damage total.
3. Choose a weapon by autocomplete in `/attack`. Pick the actual distance for a ranged
   attack. For **target**, pick another cast member or a finished card from the
   suggestions by name and number, or enter its number directly. Add adjustments,
   Destiny or a reason as on a check. Review the pool privately and confirm for a public
   throw. A changed sheet or table requires a new preview. Without a target, resolve
   defence, soak, damage and criticals at the table.
   Read the weapon notes before confirming and on the result. The GM checks
   firing requirements, valid targets, premature explosions and affected areas.
   Decline an inapplicable hit and pass its critical. Decline a result below a
   stated injury minimum and apply that minimum manually (pp. 160–165).
4. The target player or a GM here can **Apply hit** or **Decline hit**. A card needs a
   campaign GM. If a card or sheet changed, review the fresh result and press again.
   Use `/rolls` to reopen it. The original damage stands. Wounds stop at twice
   the threshold (p. 216). Public group results show losses and survivors. Individual cards show damage dealt. Check
   soak privately in `/rolls` and the tracks on the card. Settle pending hits and
   injuries before moving or deleting either record. Use `/rolls pending:true` in a
   linked channel for open attacks involving you. GMs see the whole campaign. Use
   the number in the original channel. Opening a result again sends no alert.
   Any current campaign GM can settle a card. Unlink and End list affected attacks.
   Confirming records outstanding card decisions as unsettled at the end. It also
   closes the attacker’s open critical purchase against a card. Relinking
   keeps those decisions closed. Players can still settle their own incoming hits.
5. Within 15 minutes the attacker can **Buy critical** or pass. Enter the number of
   triggers to spend together. **Decline hit** skips only the track change. Use
   **Pass critical** to give up a purchase explicitly. When a bought injury and
   a threshold injury coexist, agree how many to keep. For one result, apply one
   injury and decline the other. Or pass the purchase before rolling it.
   The die is fixed. The preview assumes the current injury count. Apply checks
   that count again and records the count and final row. After a change, reopen
   the attack and check the new total before accepting.
   The GM resolves the stated effects and any death. Treatment can remove an injury.
   For a manual correction the owner or card maker can remove it in **Injuries**. Archiving gives up your optional purchase.

### Spending symbols

Without spending data resolve remaining symbols manually. With the table installed, use **Spend advantage** as roller or a card’s GM, or **Spend threat** as campaign GM. Pick a price privately, including triumph or despair where offered. Give a count for strain or use **Other agreed spend** with a public description and both amounts, entering zero where unused. Confirm to update the post. Reopen it with `/rolls` in the original channel.
Strain changes immediately. Recover only up to current strain. Rivals and groups take it as wounds and cannot recover strain. Only standard activations on successful attacks have fixed menu prices. Use **Other agreed spend** for manual conditions, exceptional activations and missing or changed activation terms. Apply effects yourselves. Use **Buy critical** for an eligible hit. After 15 minutes the buttons grey out on the next redraw. Settle late spends and exceptions at the table. Archive or transfer closes optional spending.

The private End encounter preview works after a restart. Confirm checks the current post, cast and initiative before ending play.
The two-button choice for a repeated talent outside the installed list expires on restart. Without trees this applies to every such choice. An old press reports that it is unavailable. Start again from Buy talent. Nothing was charged by the expired press.

### Groups and recovery

On a minion card edit **Group and wounds**. Enter the size, one member's threshold
and the total wounds so far. Use one profile and list only group skills. The bot
derives their ranks from survivors. Roll one check or attack for the entire group.
A GM decides the hit before applying a purchased critical. No injury die is rolled.
Defeated groups cannot act or oppose. Confirm attacks on the fallen only if intentional.
The GM decides who died and who dropped out. Edit group wounds for healing.

For medical help use `/test` with Medicine, or Mechanics for droids. Select your own
sheet or a card you can roll and set **target** to the patient. Without a target you
get an ordinary check. Concealed `/gm test` stays ordinary even with a target.
Only a campaign GM can treat a card. The public pool can suggest its health band.
Treat seated patients (even yourself) in a channel linked to their campaign.
Drop **difficulty** and **against**. Choose **Treat** for
tracks or one stored injury. Select **No proper equipment** if needed. Check the
pool and Confirm. A success applies to your own sheet immediately. For another
patient the owner or an eligible campaign GM chooses **Apply healing** or **Decline
healing** on the post. A card needs a GM. Settle that offer before treating the
same patient again, even for self-care or after a fight. Use `/rolls pending:true`
in a linked channel to find the original room and roll number. After an edit reopen the original number
in `/rolls`. The roll caps healing at the damage present then. Apply caps it again
at current damage. A check with no benefit counts but needs no decision. Decline if the selected injury is already gone. Settle pending care before Archive or a move. Campaign end
and unlink close pending care for cards there.

**Dismiss an item…** in `/rolls pending:true` hides it only for you. Use **Undo** now or **Show dismissed…** later to bring it back. Pending care still blocks another treatment.

On **Recovery** the owner or card maker can preview and confirm **Stimpack** for
living patients or **Repair patch** for droids. Check supplies and timing yourself.
**A day has passed** clears both counts only. **Rest a night** also heals wounds and
clears strain. **Rest a week** always skips the roll. For **Week with check** select
an injury, then optionally choose a second in the preview for a triumph. A terminal result has no recovery level. Resolve its effects at the table.

### Before confirming a hit

- For unarmed Brawl enter `+0 5 engaged`, with Disorient 1 and Knockdown. Add
  the Brawl weapon's bonus and qualities to that profile, keeping the better
  rank for duplicate qualities. Listed Brawl profiles include those qualities
  when the list supplies `unarmed`. Use the weapon rating or edit it to 5.
  For soaked strain instead of wounds, add a second weapon row with the passive
  Stun Damage quality. Choose the row when you attack (pp. 157, 211).
- Buying a listed switchable weapon adds a **· stun** row. The first row
  carries the load and price. Choose the row in `/attack`. Switching is an
  incidental (errata for p. 157). The second row deals soaked strain and
  reaches at most Short. Close weapons stay close. The p. 166 exception drops
  Pierce. Edit and remove each profile separately. For typed weapons enter the
  second row yourself. A permanent strain profile keeps its printed reach.
  Apply active Stun separately as unsoaked strain (pp. 157, 160–161, 207).
- For the eligible stun-only versions on p. 160, agree half price with the GM.
  Use **Add free**, put the load on the stun row, remove the other profile and
  use **Adjust credits** in guided Weapons or **Edit → Experience and credits**
  otherwise. The offer excludes heavy blasters.
- Enter `-` for a missing numeric critical rating, for example `6 - short`.
  Advantage buys no triggers. A triumph can still pay for a trigger on a penetrating
  hit under the general rule. Check any weapon exception first. Pass and settle
  by hand if the weapon rules preclude it (pp. 158, 160–161, 205–206).
- With the corresponding roles installed, Accurate adds a boost per rank and
  Inaccurate adds a setback per rank. Cumbersome adds one difficulty per point
  of missing Brawn. Superior adds one damage and one advantage. Inferior
  subtracts one damage and adds one threat. The damage floor of zero applies
  after including the characteristic. Automatic symbols enter before cancellation,
  so spending and critical offers use the adjusted balance (pp. 23, 154–157, 211).
  On older installations supply only missing adjustments (`boo`, `set`, `dif`).
  If damage or symbols are missing, settle changed hits and spends by hand.
- Track ammunition, setup and recharge. Auto-fire is optional. If using it,
  name targets first and add `1 dif`. Target the highest difficulty and defence
  first. The GM decides if these differ or tie (p. 155).
  Resolve extra hits, Blast damage and ongoing effects yourselves. For Cortosis
  armour use a profile without Pierce or Breach. Check readied Defensive or
  Deflection increases with the target and add missing setbacks up to defence
  four (pp. 155–157 and errata for pp. 206–207).
- Stay within two manoeuvres per turn. Check the cost on the encounter receipt (p. 200).

## How we read the rules

- Creation ends at **Finish**. Multiply the new rank by the skill rate, then add the non-career surcharge. Caps are 2 in creation and 5 later. Direct score purchases stop at 5 and end with creation. Apply talent increases by editing the score (pp. 92–93, 300).
- The free first choice belongs to your career (p. 35). We warn about a known mismatch
  and leave the sheet intact. For later purchases multiply the rate by the resulting count
  of nonempty names and add the outside surcharge if applicable (pp. 93, 300).
  We match career labels ignoring case. An unknown career gets the outside price
  with a warning and the recognised names. Correct Details before confirming.
  Earlier self-declared purchases keep their original price. Settle errors by agreement.
  Bonus career flags grant no ranks on purchase.
- Start anywhere across the top. Buy each position once. Follow drawn links in either
  direction through held boxes back to the top (pp. 93, 128, 300). A disconnected
  holding stays visible but opens nothing until reconnected.
- Pay the row price for each ranked purchase. A species grant counts as a rank
  without payment and opens no path. Keep it. An unpaid purchase marked as missing
  a rank opens no path and gives no rank. Remove that entry and buy again.
  A corrected drawing that conflicts
  with a saved position also blocks passage there until the GM settles the mismatch.
- Reaching an unranked talent held elsewhere opens the way automatically at no cost
  (pp. 93, 128). No entry is needed on the second tree. A disconnected copy opens
  nothing. We apply the same treatment to repeats within a custom tree. We match
  typed names ignoring case across the sheet. We keep only the broad activation category
  from the list (pp. 128–131). Apply timing and effects at the table.
- We reserve saved positions first. Then we read older entries in entry order.
  Tree, row and talent must identify a single vacant box. Ambiguous or conflicting
  entries stay typed with a reason. Only **Place on tree** saves a correction.
  Removing a name from Details suspends reach there until you restore it.
- We keep earned and available totals separately. Awards raise both, purchases and signed experience corrections affect only available. Unused points carry over. Check party Obligation before buying. Above 100, wait until below 100 (pp. 30, 43, 301).
- Only listed rows and weapons count (pp. 152, 158, 168, 180, 183). We floor worn armour at zero per piece and add all threshold bonuses. Count small objects in tens, or twenties packed together, and enter carried creatures separately. Handle lifting at the table.
- Threshold is five plus Brawn and bonuses. Each excess point adds a setback on Agility and Brawn checks before removals. At excess of at least Brawn, pay two strain for each manoeuvre with **Second manoeuvre** or edit strain (p. 152).
- Combat menus cover public attacks and ordinary public skill rolls with a sheet or card during an open encounter, determined at roll time. For concealed checks, free pools, initiative, fear, care, rest, recovery and other checks agree remaining spends with the GM (pp. 23, 199, 205–207, 219–220, 298–300).
- The GM spends negative symbols even for cards. Agree delegation separately. Only strain repeats in the menus. Check target, weapon, damage, activation prices and repeat exceptions at the table (pp. 155–157, 206–207). A triumph keeps its success and can replace the full advantage price for one trigger or activation. Critical purchases use advantage first. Older purchases without payment records close menu spending (pp. 155, 205–207, 390).

- **Initiative** (pp. 198–199). Choose Cool for preparation and Vigilance for
  surprise or doubt. Compare remaining successes first, then remaining advantage.
  Failure and threat contribute zero to their respective counts. A player beats
  an NPC on equal counts. Equal slots on the same side share a rank marked =.
  A group makes one check using its current group rank. Use alternative starts
  from pp. 322–323 manually. The bot tracks neither turns nor rounds.
  Ranking spends no symbols. Handle Cool triumph strain relief (p. 108) and
  Vigilance details and first-round manoeuvre effects (p. 119) at the table.
- **Groups** (pp. 389–390 and FAQ). Multiply headcount by one threshold. Keep wounds
  cumulative. Equality leaves the member standing. Each survivor beyond the first
  adds a rank to a listed skill. Count strain as wounds, including stun. A rival
  can pay for a move in wounds, a minion cannot volunteer. Apply a critical as
  one current share. From zero that leaves all standing. If direct defeat takes
  precedence, including for a lone minion, decline and edit wounds manually. Editing size keeps the entered wounds and
  recalculates survivors. Crossing the combined limit adds no critical.
- **Recovery** (pp. 199, 219–221). The invitation addresses players. Agree separately
  about nemeses. A week includes seven nights. Optionally roll Resilience against the chosen
  severity. Success removes the injury, failure adds one wound of healing. A triumph
  removes a selected second injury on success. Without a second choice, remove
  one manually in **Injuries**. On failure, agree whether triumph needs success
  or works independently. In the latter case remove another injury manually.
  Stims lose potency with use, patches have a fixed amount and both have daily limits.
  Neither cures an injury. Apply the daily reset when enough game time passes.
- **Treatment** (pp. 113, 176–177, 219–220). At or below half threshold use the first
  level. Above half through equality use the middle one. Beyond threshold use the
  highest. An injury uses its own severity instead. Add the appropriate self and
  equipment increases. On success clear wounds by net successes and strain by net
  advantage, or remove the selected injury alone. The post deducts advantage
  allocated for strain. For elective relief or combining wound and injury care
  agree the symbols on p. 113 and correct the tracks manually. Add the advanced
  kit boost yourself and track its scene supply and depletion (p. 177). If there are no wounds, confirm
  to allow strain alone or cancel to require a wound. Check eligibility for droids
  and tools yourself. A dark point can oppose the player doing the work or improve
  a GM card's check. A patient is never an opponent. Target-only reservations
  wait for an opposing check (pp. 27–28).
- **Timing** (pp. 113, 219–220). One attempt per patient in an open encounter
  includes failed checks and injury care. If weekly injury care is separate, use
  ordinary `/test` without target and edit manually. Agree whether the weekly
  limit is per healer or per injury. The private preview shows local attempts
  including the healer’s own. Check other rooms yourself. Even without an
  encounter the preview identifies earlier local care. Cancel if still treating this as
  the same encounter, or confirm for a separate interval. Check the previous injury
  attempt against a week in the fiction. The post date helps locate it, and does
  not measure game time.

- Use the skill on the weapon. Close attacks use a fixed difficulty. At range, use the
  actual band up to the weapon's reach. At contact the ranged skill determines the
  increase or prohibition. For an engaged shooter aiming farther away, add
  `1 dif` for Ranged (Light) or `2 dif` for Ranged (Heavy). Gunnery cannot fire
  while engaged. If the target is engaged with an ally of the shooter, also type
  `1 upd`. Apply additions before upgrades. On a successful shot with despair
  in that case the GM picks another engaged victim. Decline the original hit,
  pass the purchase and resolve the redirected shot by hand (pp. 21–22, 204–205,
  208, 210–212). A GM using a card spends dark. Its target
  determines whose reserved response applies under the target setting (pp. 27–28).
- Check the computed melee and ranged defence separately. Apply general defence to both,
  choosing the best applicable source and adding explicit increases, up to four.
  Each point supplies a setback. For the first hit add the indicated characteristic
  only for a plus profile, then add net successes. Subtract soak once, reducing
  it by one per piercing rank and ten per breaching rank down to zero. Passive
  stun damage still faces soak and goes to strain. Resolve other strain costs
  separately without soak (pp. 103, 120–121, 155–161, 205–207 and the errata).
- A penetrating hit, including stun, can cause a critical. Count one trigger per
  unspent triumph plus one for each full rating paid in net advantage. Roll once
  and add ten per extra trigger, existing injury and applicable vicious rank.
  A hit taking wounds from at or below threshold to above it rolls a separate
  critical on Apply. For that roll the weapon modifier is unclear. The post gives
  both readings of the same die and the target chooses one. The stored severity
  and effect are reminders only (pp. 157, 205–206, 214–218).
- Further wounds while already over threshold (pp. 214–216) could mean a fresh
  critical or just more damage. Apply marks the damage up to the cap. The group
  decides about an extra injury and rolls it manually if due.
- Rivals take critical injuries normally, including on crossing the wound threshold.
  The GM can choose outright death and decline the injury. Rivals convert strain
  to wounds. For the separate track use the wound threshold as the strain threshold.
  Track it by hand or use a nemesis card for the two tracks and adjudicate
  defeat as a rival. A defeated rival's fate is the GM's choice. A nemesis uses
  player thresholds and incapacitation. Apply the table's decision about death
  separately (pp. 214–218, 389–391).

- **Opposition** (pp. 20–22, 24). Take the larger opposing rating as the number
  of difficulty dice and change as many to challenge dice as the lower rating.
  Apply additions, upgrades including Destiny, downgrades and removals in order.
- **Social checks** (pp. 105–113, table 3-3 and the correction to p. 113).
  The two suggested defences are alternatives. The roller chooses one. A GM
  can agree a different defending skill. For characteristic-only resistance
  (p. 111), type the rating followed by a zero rank. This route sends no
  defender alert. The table handles relationships and
  the effect of the conversation.
- **Fear** (pp. 298–300). The GM decides when to check and whether preparation
  permits the other skill. We use the suggested effects. Threat after cancellation
  triggers strain based on remaining failures. A failed check with no threat
  still gives the setback. A tie has no remaining failures. At the indicated
  threat count stagger can replace strain on the first turn. If the GM changes
  the decision afterward, remove the posted cost once if it was applied. The
  GM uses `/cast adjust` in a campaign. Elsewhere the owner edits `/sheet`.
  Advantage and threat work on either outcome. Special symbols survive
  cancellation (pp. 12–14). On success with despair, the GM can use the
  suggested difficulty increase or treat success as protection from that
  fear penalty and choose another consequence. The table handles later bonuses, penalties,
  spending, cancellation, exceptions and checks against the same source.
- **Competition** (pp. 25, 27–28). Each roll has its own spends and only matching
  reservations apply. Two failures draw. Otherwise compare successes first, then
  triumphs, then advantage. The text uses both net and total counts. We show both
  comparisons, counting the success in a triumph in each before cancellation.
  Net uses remaining positive symbols and total counts faces before cancellation.
  Page 25 specifies a draw when both fail but leaves one failure unclear. If
  only one roll passes, net favours it. The failed roll can still lead on face
  totals, so we show both outcomes in that case too.
  An agreed winner stands. If the readings disagree the table picks the reading.
  The GM resolves a tie, including whether to roll again.
- **Assistance** (pp. 25–26, 201). Mix one character's characteristic with the
  other's rank for that skill when the helper improves either. If both improve,
  we suggest the pairing with more dice, then more upgrades, preferring the
  helper's characteristic on a tie. The preview gives the alternative. If neither
  improves, approved help adds one boost. Only one helper contributes a rating.
  Check access, timing and any additional assistants with the GM. In structured
  play a nearby ally's Assist gives a boost on the next check within its window.
  Track that window and any stacking at the table.

- Compare rank and characteristic. Start with the higher count and convert the lower count.
  Missing skills use rank 0. The level adds dice. Keep boosts and setbacks together, upgrade
  before downgrading, then remove. An extra upgrade adds a base die that another can convert.
  Excess downgrades and removals do nothing and appear on the post (pp. 18–22).
- Triumph contributes success and despair contributes failure. Cancel opposite counts in
  each pair. The special effects survive, even together. A tie on success fails. Resource
  pips stay separate (pp. 12–14, 23–24, 27).
- After starting purchases, set wound threshold from species and Brawn, strain threshold from species and Willpower. Check soak before Finish (p. 94). Later score changes affect soak, leaving
  thresholds alone. Typed extra excludes worn listed protection. Both defence fields start at 0
  (p. 31) and end at 4 under the [publisher's correction to p. 206](https://cdn.svc.asmodee.net/production-edge/uploads/2021/09/eote_errata_v20.pdf).
- Before each session the GM checks Obligation (p. 41). On a trigger, lower each strain
  threshold by 1 for this session, or by 2 for the affected character instead. On doubles
  those reductions become 2 and 4 respectively. Apply the reduction by hand before checking
  recovery. Record the original, edit the threshold and restore it after the session.
  If the temporary value falls below 1, track it outside the editor.
- Above either threshold the character is incapacitated. Resolve a Critical Injury on crossing
  the wound threshold. Track wounds up to twice that value. Equality causes no new
  incapacitation. For recovery from wounds, p. 215 allows equality in one passage, while
  its sidebar and p. 216 suggest going lower. The table chooses. Strain recovery allows
  equality on p. 216. Strain has no threshold-based cap.
- The session starts with one Force die per active player, excluding GMs. Add one point
  of the corresponding colour for each pip. The pool is public. Players use light, GMs
  dark. Spending converts one point to the opposite colour after the action. A point
  returned by a check cannot fund that same check (pp. 11, 14, 27–28, 315–316).
- The roller chooses first. Each response upgrades difficulty once. The GM and each player
  have a personal limit of one point. Pages 27–28 leave two questions open for NPC checks.
  Open **Rules** on the GM Console to see both choices. By default any player can answer
  and the side answers once. The primary GM can limit eligibility to the target or allow
  one answer per eligible player. Review the listed reservations before confirming.
  The save releases them and notifies their holders. With target eligibility the GM names the target on an
  open `/test` when light is reserved. Other players’ reservations wait for their turn.
  Concealed GM rolls leave all player responses pending (p. 289).
- Upgrade ability for the roller and difficulty for the response (p. 21). On a concealed
  player check the GM can only upgrade difficulty. For Impossible, get GM permission and
  have the player roll the sheet with **destiny** off. The attempt itself costs one light
  point without an upgrade. The player cannot pay again (p. 18).
- The GM can hide an adversary's roll (p. 289). A concealed roll for a cast member is an
  additional table tool. Obtain GM approval for a story change, then use `/destiny story`
  with a public reason. The bot flips a point. The table decides the consequences (p. 316).

## Manual steps and accepted limits

- For defence increases, type the total including the best source and update it when you change armour. Taking a suit off leaves that entry in place.
- Reopen any Superior or Inferior attack preview left open across the equipment upgrade. Confirming the old preview misses both the ±1 damage adjustment and the automatic symbol.

The GM decides access to restricted purchases and whether the wearer’s despair
drains a shield. Use **Take off** while depleted. Load counts as carried until
**Wear** restores protection (pp. 97, 170). Check environmental conditions,
coverage, concealment and recharge at the table (pp. 169–170). Players pay strain
for lost free manoeuvres (p. 152). Add item dice in **Adjustments** and agree
cybernetic changes with the GM before editing ratings. Count replacements
against the implant limit of Brawn, or six for droids (pp. 47, 173). Track attachments and
hard points by hand. Edit affected profiles and notes, including both modes
of a switchable weapon (pp. 173, 187–195). Check readiness, activation costs,
extra hits and durations at the table. The GM handles area damage and rounds.

For typed drafts, supply the species, starting totals, first tree and free ranks yourself (pp. 34–35).
Use **Edit** for talent effects on ratings, thresholds, protection and pools. Track limited
uses yourself. The Force tree (p. 277) and supplement trees use typed entry with links
unchecked. Official PDF exchange omits talents.

Assign slots and track rounds yourselves. Resolve extra hits, quality effects, talent activations,
next-check dice, rerolls, conditions, environmental damage, group healing and time in bacta or oil baths (p. 220).
For manual wound changes, roll any consequent critical separately. During play track
Obligation, Motivation, rarity, black-market checks, sales, attachments, hard points, modifications,
vehicles and Force use yourselves (pp. 150–151, 187–195, 236). Enter final creation values and weapon profiles from your own
materials. There is no History undo. Agree timing for multiple checks in one action and
talent costs before rolling. For a manual spend the GM can correct the pool with a reason.
A GM correction preserves reservations. Withdraw them first if they exceed the new totals.

Use final ratings, 1–6 for characteristics and 0–5 for ranks (pp. 15, 19, 30, 59, 92).
Recheck creation limits and career benefits after typed edits. Cybernetics can bring a characteristic
to 7 or a rank to 6 (p. 173). Some adversaries exceed ordinary ratings (p. 15). For either
exception, build the complete pool by hand and enter it with `/test` using the pool option.
Account manually for any soak difference from the linked rating (p. 31). The editor takes
up to nine digits for strain, thresholds and extra soak. Keep up to
100 sheets. Checks support up to 20 dice and at most 20 per modifier. Use short public
labels and reasons (60 characters). Symbols are plain words. Ordinary rolls and signed reasons
are public. Keep private information out of weapon notes. For a session too large to tag all players
in one message, roll at the table and use the signed correction.
