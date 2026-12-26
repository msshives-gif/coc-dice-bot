# Manual Discord testing checklist

Automated tests cover rules, persistence, ownership and the command callbacks
with mocked interactions. These steps cover what only a real Discord client can
show: modal rendering, ephemeral visibility, autocomplete and button behaviour.

**Setup:** a private test server (commands register globally; `DISCORD_GUILD_ID` is not needed), two Discord
accounts (A and B), and a fresh database (`COC_DB_PATH=data/test.sqlite3`).

## Imperium Maledictum campaigns

Use the separate [IM test application](im-setup.md) and invented characters.

1. Create a campaign in a channel, link a forum and check `/campaign info` in two posts.
   Create a different campaign in one post. Unlink that post and check the forum takes over.
2. Invite a player. Check that join suggestions omit drafts and combatants. Join, then
   try joining the other campaign with that sheet. Follow the copy instructions.
3. In one thread, make a test with a cast character and another with a non-member.
   Check the GM sees no additional sheet controls. Try deleting the cast sheet.
4. Have another player apply. Follow the public post to `/gm panel`. Try replacing
   the request before approval. Try a denial after a restart and use **Resume**.
5. Keep a Leave or Remove confirmation open through a restart. Confirm twice.
   Check for one announcement and a private answer to the repeat. End the campaign
   and check that all links are gone and released sheets retain their values.

## Imperium Maledictum guided creation

Use the separate [IM test application](im-setup.md) on two phones.

1. Open `/sheet` in the same channel on both accounts. Page forward and back.
   Check both ways to start on every page. Restart the test bot with a name form open.
   Submit the form. Check for private instructions to reopen `/sheet` and no new sheet.
2. Use **Guided creation** on A and `/sheet name guided:True` on B. Roll and keep
   scores. Check that each account resumes its own draft. Try a test and an XP award
   on A's draft. Both should direct A privately to **Continue to editor**.
3. Roll origin and faction, take a duty, enter a patron's choice and apply the role.
   In **Review**, change the score order. Check the other three awards and their picks.
   Reset the duty picks. Redo the origin, restart, then **Use saved roll**. Check the
   old dice, including any talent results, and try a stale control on another panel.
4. Check the GM decisions on the completed step and **Review**. Block public posting
   for a roll. Look for a private direction to the stored result and no duplicate post.
   Restore posting. Press **Continue to editor** twice and check one XP credit.
   Read **Details**, edit a kit weight without changing its description and **Finish**.
5. On B, buy equipment. Check the limit and balance refusals. Return purchases and
   check that kits stay. Roll appearance, type goals and answer a question. Choose
   a hand, roll a Divination and price an advance. Restart before **Save**. Check that
   the preview survived. Revise, save twice, buy a talent and try a blocked grant change.
6. Redo XP and check the log after buying again. Fix one answer from **Review**,
   **Finish**, then try the old panel. Test and attack with the finished sheet.

## Imperium Maledictum experience

Use a separate test application and the [IM setup](im-setup.md) for this check.
Keep the live application offline from the test installation.

1. On a phone, open `/help`, read the starting card and every topic in its menu, and check the three XP commands. Give A a draft, a finished
   sheet and a combatant. Check that `/xp award` suggests only A's two sheets. Try B's number and
   the combatant number. A should get a private refusal in each case.
2. Check the new totals and confirm an award with a reason. Open `/xp spend` and enter a characteristic code near a price
   boundary. Check the sheet, old and new score, price and remaining balance fit on screen.
   Cancel, reopen, then confirm twice. Check one debit, one advance and one purchase in **XP log**.
3. Buy training with a subject and an agreed discount. Check the explanation and actual debit.
   Buy another step on the same row. The earlier purchase's **Take back** should be greyed out.
4. Open two refund prompts for the latest purchase. Confirm one after restarting the test application.
   Try the stale prompt. Verify one refund of the amount paid, the restored row and the log's
   **Next** and **Previous** buttons on a long history. B should see no XP receipt.
5. Record a cost and reason with `/xp manual`. Check that only XP changes. Try to withdraw the newest
   award while its points are in use, then undo the spending and withdraw the award.
6. Change a load condition with a purchase, then block public posting and refund it. Check for one
   public announcement on purchase, one private refund receipt and one short private delivery notice.

## Creation and editing (account A)
- [ ] The job title hint appears on Create and draft Bio. It disappears on a finished investigator.
- [ ] `/character create` opens a form; submit name "Ada", occupation, age 31. The reply is visible only to A, shows a Draft sheet and the editor buttons.
- [ ] On a phone no editor label is cut off. Row 1: **Roll**, **Occupation & skills** (and **Rearrange** after a bot roll); row 2: **Bio**, **STR-APP**, **INT-Luck**, **Skill**, **HP·MP·SAN**; row 3: **Make active**, **Rules**, **Archive**, **Finish unchecked** (last).
- [ ] Submitting age `abc` shows a clear error and creates nothing.
- [ ] **STR-APP** and **INT-Luck** forms pre-fill current values; saving updates the sheet; HP/MP/SAN/DB/Build/MOV appear once their inputs exist.
- [ ] **Roll** on a sheet with values asks for a second click, then fills all nine values (multiples of 5, SIZ/INT/EDU ≥ 40).
- [ ] Leave only Luck blank on a Pulp hero. Reach Archetype from Review and from the step menu. Both rolls must ask before replacing anything. Repeat with only Luck filled and with quick-fire characteristics.
- [ ] **Skill**: "Spot Hidden" 70, then "侦查" blank → skill removed.
- [ ] **HP·MP·SAN**: HP above max is rejected; blank HP resets to max. On a draft a blank box keeps following the starting value (closing sweep P): save Luck with the other three blank, raise CON and POW, Finish: HP, MP and SAN are full. A finished hero's SAN label names the value a blank gives (POW now, less a package's Sanity).
- [ ] Set HP below max, then lower CON: HP drops only if it is now above the new max. Raise CON again: HP does not heal. With HP blank (full), HP follows the new max.
- [ ] **Finish unchecked** is disabled until all characteristics and Luck are set; afterwards the status reads "Basic sheet complete", the message says full CoC 7e creation is not checked, and Roll/Finish buttons disappear.
- [ ] `/character create` "Harvey" — second investigator; "ada" as a name is rejected as a duplicate.

## Selection and checks
- [ ] `/character list` shows both, ⭐ on Ada (auto-selected as the first one), and a line saying Ada is chosen for this server. Selecting Harvey from the menu opens his editor.
- [ ] `/character select` autocompletes only A's investigators; select Harvey → `/check listen` footer shows "Harvey · A".
- [ ] `/check spot hidden` uses the trained value; `/check dodge` uses DEX/2; `/check STR`, `/check luck`, `/check SAN`, `/check 力量` work.
- [ ] `/check` autocomplete lists the active investigator's trained skills first.
- [ ] `/check 60 bonus_penalty:2` and `-1` show candidate rolls; `/check 150` errors privately.
- [ ] In a second server (or DM) with no selection there, `/check dodge` asks A to select an investigator; `/character select … everywhere:True` sets a default that then works there.
- [ ] Back in the first server, `/character select Bram everywhere:True` says the server's own choice still applies; `/check listen` still uses the server choice; `/character unselect` then switches this server to the default.

## Two users
- [ ] Account B creates "Bram" and selects him. A's and B's `/check listen` show their own investigator names.
- [ ] B's `/character select` / `/character view` autocomplete never shows A's investigators, and typing `Ada` returns "no investigator named". (Panels are ephemeral, so cross-user clicks are covered by the automated tests.)

## Lifecycle and persistence
- [ ] Archive Harvey (two clicks) → disappears from list; `/check` falls back to the next scope or base values.
- [ ] `/character restore Harvey` works; `/character delete` on a live investigator is refused; on an archived one asks for confirmation.
- [ ] Finish a new draft: the message says "(as created)" was saved; `/character list show_archived:True` shows it; `/character restore` brings it back as a finished investigator.
- [ ] `/character copy Harvey`: "Harvey (copy)" appears, not active, with the same sheet; change its HP and Harvey's stays. `/character copy Harvey name:Harvey` is refused (name taken).
- [ ] In a campaign's channel (account B, not its Keeper), finish a draft: a **Join <campaign>** button follows; pressing it joins or sends the request as `/campaign join` would. Outside a campaign channel no button appears.
- [ ] Restart the bot: investigators, skills and selections are unchanged; startup log reports "0 migration(s) applied".
- [ ] `/character view public:True` posts a dated snapshot. Edit the sheet, then turn a page. The page and its time refresh together. After 15 minutes of inactivity only the buttons disappear.
- [ ] Archive a draft whose characteristics are all filled in but which was never finished; restore it: it is still a Draft.
- [ ] With 11+ investigators (archived count too), `/character list show_archived:True` shows page buttons; Next/Previous work and nothing is cut off.

## Milestone 2 — occupations and skill points
- [ ] Leave Keep and Take open without characteristics. Change the occupation elsewhere. Both old buttons report a stale screen and leave the new choice alone. Archive the draft and check that Keep refuses it.

Use a fresh draft with characteristics entered (account A).

### Occupation
- [ ] Editor shows **🧭 Occupation & skills**; on a draft without characteristics it explains they come first.
- [ ] The Occupation step opens on its ways in, not on a list: **Browse by letter** (ranges of at most 25), **Search**, **Custom occupation**; a Pulp hero with an archetype also sees the archetype's suggestions first. After a letter or a search the message itself leads with what was found (the count and the names, or a bold "No occupation matches") and lists them under the menu's caption, each with its Credit Rating range and formula, ending "Choose an entry to see its card." With an occupation held, it is shown at the top with the points balance and a **Keep** button.
- [ ] **Search** finds by English (`doctor`) and Chinese (`医生`) names; a single match goes straight to its card.
- [ ] A long search (`a`) turns its pages with **◀ ▶** under the buttons, the page said in the menu's caption ("(page 1/6)"), and an entry picked from page 2 opens its card; the letter ranges, Search, Custom and Keep stay where they were.
- [ ] Choosing **Accountant** shows its card and changes nothing. Check the occupation points for each formula, Credit Rating 30–70 with the money at each end, skills with their current values, choices in words and the "not yet verified" note. **Back to the list** returns to the same list. **Take Accountant** confirms the save and opens the first unfinished step. With characteristics filled and Age pending, Take and Keep both show Age.
- [ ] With occupation points spent, another occupation's card lists what would be returned and its button reads "Take … and return N points".
- [ ] `/character occupation` autocompletes in English and Chinese and answers with the same card and buttons.
- [ ] **Custom occupation**: name "Ghost Hunter", range `10-40`, formula `EDU*2+POW*2` → 8 free choices. A bad range (`40-10`) or formula (`EDU*3`) is rejected with a clear message. Account B cannot find A's custom occupation.

### Choices
- [ ] Each choice shows only allowed skills (e.g. Soldier: Climb or Swim); skills already used elsewhere are not offered; "any skill" choices use the category picker (see the M2 UX section).
- [ ] After the last choice the Points step opens automatically.
- [ ] **One form, phone** (Antiquarian): the step lists every group, filled or open, and **Fill in choices** opens one form: Art and Craft as a radio group (its last option "Another Art/Craft (named next)"), Language(Foreign) as a text box with three example names, Social as a radio group. Fill all three and send: "✅ Saved: …"; the step shows them ticked. Open the form again: the three answers are already chosen and typed. Send it again untouched: "Nothing changed" and nothing is cleared. Type `!!!` as the language: it is refused by name, nothing is saved, and the form opens with the other answers still in it.
- [ ] **One form, desktop** (Film Actor, "two of" Charm, Fast Talk, Intimidate, Persuade): the tick-box group greys out the other boxes once two are ticked. Give Charm 20 occupation points, then swap Charm for Persuade in the form: nothing is written yet, the step says "Dropping Charm returns 20 occupation points" with **Confirm** and **Cancel**; **Cancel** keeps Charm, **Confirm** saves the swap and the 20 are back in the budget. Private Investigator: pick "Another Firearms (named next)": the rest is saved, "Firearms needs naming", and the naming screen opens for it.
- [ ] **What a form cannot hold**: an Accountant's "any 2 other skills" is a button named for it (**Choose: any 2 other skills**) that opens its panel; **One group at a time** opens the old one-group panels, and **All groups** there returns to the step.

### Points
- [ ] Budgets show "used / total / left" for occupation (formula) and personal interest (INT×2) separately.
- [ ] **Type occupation points** opens one box with every occupation skill and Credit Rating, one a line with its points.
- [ ] Occupation points on a non-occupation skill (via **Other skill** is interest only; `/character allocate skill:Climb occupation_points:10`) are refused.
- [ ] A skill above 99, Cthulhu Mythos, overspending either budget, or Credit Rating above the range are refused with a clear reason, and **nothing in that form is saved** (see the M2 UX section).
- [ ] `/check accounting` uses base + points immediately.
- [ ] **Private Investigator** (EDU×2 + DEX or STR ×2): the Points step offers a characteristic choice with the higher one marked *suggested*; picking the other changes the budget, and the choice is still there after reopening.

### Review and resume
- [ ] Review lists blocking problems (missing choices, Credit Rating out of range, overspending) and notes (unspent points, unverified data, the age line). **Finish creation** stays disabled until there are no problems.
- [ ] With unspent points the button reads **Finish (N points unspent)…**; the first click asks for confirmation, the second finishes.
- [ ] During occupation creation, `/character skill` is refused and the editor's **Skill** button is disabled; **Review & finish** opens the Review step.
- [ ] On a draft with hand-entered skills from before choosing an occupation (e.g. Cthulhu Mythos 30, Listen 60): Review blocks finishing and lists them; **Discard** Cthulhu Mythos (convert is refused), **Convert** Listen (points are spent, value kept); then finishing works.
- [ ] Make another investigator active. Follow the original draft's footer with `/character creation` and its investigator number. The first unfinished step opens with saved work intact.
- [ ] Finish in another panel. Follow the old footer's **After Finish** command to the same sheet. Archive it and try an old creation button after restart. The recovery hint offers **/character restore** with its number.
- [ ] Check the age split preview, a choice awaiting a refund, and a new specialization on the archetype and package points screens. None promises an immediate save. Reopen before saving and check that the sheet is unchanged.
- [ ] Picking a different occupation after spending points asks for confirmation; interest points survive the change.
- [ ] After finishing: badge "Created (occupation rules checked)", creation steps disappear, `/character skill` edits work again.
- [ ] An M1 investigator (no occupation) still finishes with **Finish unchecked** and its message says the occupation rules were not checked.

### Age at creation (lane AG; A, a channel not linked to a campaign)
- [ ] `/character create` with age 52, **Roll**, then **Occupation & skills**: the Age step opens first and says, for this investigator, 10 points off STR/CON/DEX, APP −10, 3 EDU checks and MOV 2 lower. **Split the points**: the boxes hold an even split (4/3/3); type 10/10/10: nothing is saved and the total is named; type 4/3/3: the preview shows each characteristic before and after; **Save these** shows each EDU check (roll, against what, the gain or none). Review's notes read "Age 52: −10 from STR/CON/DEX, APP −10, 3 EDU checks: applied".
- [ ] On that draft, **Bio** with age 65: the reply says what is undone (each characteristic back) and what is done again (60-69), with **Undo and change the age** and **Keep the age**; **Keep** changes nothing; **Undo and change** puts the numbers back and opens the Age step for 65. A draft with characteristics typed by hand gets **Numbers include age: skip**, and Review then shows the skip as a note; a Pulp hero never sees the step.

## Milestone 2 UX polish — point forms, skill picker, language

### Point forms (atomic)
- [ ] Give Spot Hidden 25 occupation points on an Archaeologist. Open **Type interest points** and check for `Spot Hidden: 0  # total 50`. Change only 0 to 40. The preview shows 50 → 90. On a phone, check **Save**, **Edit again** and **Cancel** together.
- [ ] Submit each available box unchanged, including the archetype, package and quick-fire boxes. The preview shows no changes, unread lines or refusals. From the same 50, try `侦查：０ ＃合计 ７０`. The preview adds 20 interest points. Changing ０ to １０ as well blocks Save.
- [ ] Spend the occupation budget to exactly 0 left. In one box, lower one skill by 30 and raise another by 30: the preview lists both changes (`Accounting 75 → 45 (-30 occupation)`) and the balance; **Save** saves them.
- [ ] In one box, make one line valid and another over the limit (e.g. 200): the preview names the refusal, **Save** is off, and nothing is saved; **Edit again** shows what was typed.
- [ ] Lines it cannot read (`Lisen 10`, `Spot Hidden +5`, a skill twice, `abc`) are listed with their line numbers and reasons; spellings such as `listen=40`, `Listen 40`, `图书馆使用：40` and `Art/Craft (Pottery) 20` are read.
- [ ] Over-budget box: the preview says exactly how many points it exceeds the budget by.
- [ ] **Other skill** opens the skill picker for personal interest; choosing a skill opens a one-field form titled with the skill's present value (`Archaeology = 51`) and showing its current interest points and the interest points left.

### Skill picker
- [ ] For a choice with a short list (Soldier: Climb or Swim) the skills are shown directly.
- [ ] For "any N skills" choices, a **category** menu appears first (Social, Perception & research, Knowledge, Physical & outdoors, Technical & vehicles, Art & Craft, Science, Fighting, Firearms) with counts; picking one shows its skills with base values.
- [ ] **Search** finds skills by English (`spot`) or Chinese (`侦查`) name in any display language; skills used by another group are not offered; **All categories** clears the filter.
- [ ] (Superseded by grouped choices — see "Creation UX follow-up" below.)

### Language
- [ ] `/language` without an option shows the current language; `English`, `简体中文`, `English + 简体中文` change it, and the choice survives a bot restart.
- [ ] A user who never chose and whose Discord client is Chinese sees Chinese by default.
- [ ] In 简体中文: the creation steps, buttons, picker, point forms, and validation errors (e.g. occupation points on a non-occupation skill) are Chinese; skill and occupation names are Chinese.
- [ ] In Bilingual: titles and messages show both languages; short labels that would not fit fall back to English.
- [ ] Another user's language is unaffected.

## Milestone 3A — campaigns and Keeper Console

Use three accounts: **K** (Keeper), **P** (player with a finished investigator), **A** (assistant), plus **X** (unrelated member). Two text channels: **#table** and **#lounge**.

### Setup and membership
- [ ] K: `/campaign create name:Masks` in #table → private confirmation; `/campaign info` there shows K as Keeper and "rules v1".
- [ ] K: `/campaign create name:Second` in #table → refused (channel already linked). With `link_channel:False` it succeeds.
- [ ] K: `/keeper invite user:@P`; P: `/campaign join investigator:<theirs>` in #table → "joined"; autocomplete only lists P's own finished investigators.
- [ ] X: `/campaign join` in #table without an invite → "Request sent"; K's panel shows "Join requests: 1"; review → **Deny** asks for confirmation; denying removes the request.
- [ ] P: try to join with a draft investigator → refused; try to join twice → refused.

### Keeper Console
- [ ] Prompt two active players for Listen. Roll for one. Check the public post names the other
  and the Console lists neither. Repeat with a preset SAN loss. Check **Players still to roll**
  names the remaining player and recover their button after restart.
- [ ] On a successful SAN roll, check the roster and investigator page for one loss entry.
  Enter zero and refresh. For a loss that brings two insanities, answer Mythos and the bout
  on different posts. Neither ruling should remain.
- [ ] Leave a psychic cost unpaid. Check the Keeper sees the reminder and only the player can pay.
  After 30 minutes check the old button and `/rolls` for manual payment instructions. Repeat with
  CON already due and finish the cost from `/rolls`.
- [ ] K: `/keeper panel` → private roster with P's investigator and HP/MP/SAN/Luck `x/max`.
- [ ] Pick the investigator → detail with resources, conditions (none), recent changes.
- [ ] **Adjust**: HP `+0`/blank keeps; Luck `+5` applies immediately ("Saved"); HP `-3` with a reason shows a confirmation with `old → new`; **Cancel** leaves HP unchanged; **Confirm** saves.
- [ ] Set HP `0` → the confirmation warns "reaches 0". Values over the maximum, negative results or text are refused with nothing saved.
- [ ] **Add condition** `Shaken` → shown in roster and detail; duplicate (case-insensitive) is refused; **Remove condition…** asks for confirmation.
- [ ] **History** and **Recent changes** show relative times, actor, old → new and reason. A crowded panel ends on a complete change or an ellipsis. **Revert a change…** shows the exact local time. After a restart, **Resume** keeps the explanation. Confirm restores the old value. Change HP again, then try to revert the older change → refused with an explanation, nothing overwritten. A change can be reverted only once.
- [ ] X runs `/keeper panel` in #table → refused; X never sees the roster or anyone's values.
- [ ] P runs `/keeper panel` → refused.
- [ ] Open two panels (K and A), change HP in one, then Confirm a decrease in the other → "changed while you were confirming", nothing saved.

### Assistant Keeper
- [ ] K: `/keeper assistant user:@A enabled:True`; A can open the panel, adjust and revert, but `/keeper rules critical_max:3`, `/keeper channel` and `/keeper assistant` are refused for A.
- [ ] While A has a panel open, K revokes A → A's next click is refused.

### Single source of truth
- [ ] After K sets P's HP to 5 in Masks: P's `/character view` in #table shows HP 5 and a "Campaign: Masks" note; in #lounge it shows HP 5 too, without the note.
- [ ] With Ada playing in Masks, select Zoe. Check the reply, list star, bare sheet, PDF, editor, skill and tick receipts and copy in #table (Ada) and an unlinked channel (Zoe). In #table, development points to the Keeper and leaves both sheets alone. Unselect still names Ada there. Try an explicit Zoe.
- [ ] Select a draft while playing another hero. The list shows both the star and selection. Set a different default and check the server override and `/character unselect` hint.
- [ ] In a Pulp campaign’s channel, a standard draft made for that campaign gets standard Reporter and a disabled Beat Cop preview from command and screen. In a standard campaign allowing Pulp drafts, take Beat Cop on a Pulp draft.
- [ ] Add Gloat alongside indefinite insanity. Compare the conditions on the player's sheet, `/keeper sheet` and the Console's **Sheet**.
- [ ] On a bilingual sheet with long skill names, ticks and notes, add ten long conditions. Check all ten names fit whole and the embed stays within 6,000 characters.
- [ ] Open the Console in a second channel. A failed push shows its number and channel. For a failed SAN roll, follow the command in the indicated channel. Restart and try the old button too. Enter the loss once. The reminder keeps the number and channel without the command. Rule on an opposed Dodge and refresh to check that the hit question disappears.
- [ ] Compare `/keeper party` for Luck, SAN and Listen. Only Listen offers difficulty and dice and tells you to set them.
- [ ] Edit a Dodge total before entering DEX alongside a valid change. Check the unread line and disabled Save. On a recovered History confirmation press **Resume** and check that the original change is explained.
- [ ] Enter a loss during a bout. Another Keeper can answer the same decision through `/rolls` but cannot enter a competing loss. After **Still in the bout**, a fresh entry works. Check expired and used forms after restart and try the shared button as a player first.
- [ ] Reopen an augmented shot three times. The waiting list stays put. Rule Hit and check for one end-of-fight entry. Push a failed Insane Recall successfully and check that its bout disappears.
- [ ] Check a departed target, another Keeper's damage bonus and NPC damage after Luck switches the winner. The affected entries show no command.
- [ ] On a saved adjustment with a failed post, check the private instruction. Revert in History and re-enter once to restore the follow-ups. Luck 99 +1 should report the maximum instead.
- [ ] In #table, P's sheet editor shows the HP button disabled, labelled **Use /adjust here**; in #lounge it is disabled too (**Campaign: /adjust**), and the INT-Luck button is **INT-EDU**, with no Luck field.
- [ ] P's `/check luck` in #table and in #lounge uses the same Luck; the footer names "Masks · rules vN" only in #table, and the #lounge roll offers no Luck spend.
- [ ] P tries to join a second campaign with the same investigator: refused, saying to leave Masks first.
- [ ] With Masks still active, a Keeper of a second campaign approves a request from the same investigator: refused, saying it already plays in another campaign (without naming it).
- [ ] P cannot archive or delete the investigator while it is in a campaign; after `/campaign leave` (with confirmation) they can.

### Rules
- [ ] K: `/keeper rules` (no options) shows the current rules; `critical_max:5` → "v2"; a roll of 01–05 in #table is a Critical; outside campaign channels 02–05 are not.
- [ ] `fumble:Only 100` → a 97 on a skill under 50 is a Failure in #table and a Fumble elsewhere.
- [ ] `/keeper rules` has no `roll_visibility` option, and its summary (and `/campaign info`, and the panel footer) says "rolls public".
- [ ] Setting the same rule twice does not create a new version.

### Rolls open to the Keeper; a private channel (K the Keeper and P a player, two accounts)
- [ ] P: `/check STR hidden:True` in #table → only P sees a refusal saying rolls in Masks's channels are open to the Keeper and to use a private channel with the Keeper; nothing is rolled (`/rolls` unchanged) and K's history has no new entry.
- [ ] P: `/check STR` in #table → posted in #table, K sees it. P: `/pulp heal kind:First Aid` in #table → posted in #table. This step needs Masks to be a Pulp campaign (`/keeper rules ruleset:Pulp Cthulhu`, with P's investigator a Pulp one); in a standard 7e campaign P is told it needs Pulp.
- [ ] K (who has no investigator here): `/check 50 hidden:True` in #table → only K sees the result, as before; P sees nothing. P: `/check STR hidden:True` in #lounge (no campaign) → only P sees it. P: `/roll 1d6 hidden:True` in #table → only P sees the same refusal, and nothing is rolled; K: `/roll 1d6 hidden:True` in #table → only K sees it; P: `/roll 1d6 hidden:True` in #lounge (no campaign) → only P sees it.
- [ ] K creates a channel #p-private that only P, K and the bot can see (Discord's channel permissions), and runs `/keeper channel link:True` there.
- [ ] P: `/check STR` in #p-private → posted there; K sees it, a third account that cannot see the channel does not. The footer names "Masks · rules vN", as in #table. `hidden:True` there is refused like in #table.
- [ ] K runs `/keeper channel link:False` in #p-private to undo it (or keeps it for play).

### The Keeper's sheet view and concealed checks (K the Keeper and P a player, two accounts; Masks at #table)
- [ ] K: `/keeper sheet investigator:` (pick P's investigator) → only K sees P's whole sheet: characteristics, derived values, skills with values, talents, occupation. K: `/keeper panel` → P's investigator → **Sheet** → the same sheet, privately. P runs `/keeper sheet` → refused, only P sees it.
- [ ] K in #table: `/keeper check investigator:<P's> subject:Psychology difficulty:Hard` → only K sees the result, marked concealed, with **Post it** and no Luck, Push or talent buttons. P sees nothing in #table, and P's `/rolls` does not list it.
- [ ] K: `/keeper panel` → **Campaign history** → a "concealed check" line names P's investigator, the subject and the result.
- [ ] K presses **Post it** → the result is posted in #table as rolled by K for P's investigator; the button goes away, and the history adds "concealed check posted". A second concealed check left unposted stays hidden.

### Quick adjustments: /adjust and /keeper adjust (K the Keeper and P a player, two accounts; X a third)
Start with P's investigator at full HP in Masks (#table). Note P's HP, MP, SAN and Luck from `/character view` in #table.
- [ ] P: `/adjust hp:-3 reason:Ghoul` in #table → posted in #table for everyone: P's investigator, "HP h → h−3 of max (-3)" and "_Ghoul_". Under Pulp rules a line on the hit follows (for a small hit, "Just hurt"); under 7e there is none. No confirmation was asked.
- [ ] P: `/adjust hp:-999` → "stopped at 0" with what was asked, the "reaches 0" mark; then `/adjust hp:+999` → stops at the maximum. `/adjust hp:999` (a set value over the maximum) → only P sees a refusal and HP is unchanged. `/adjust hp:abc` and `/adjust` with nothing → only P sees why; nothing changes.
- [ ] P: `/adjust san:-5` → the post adds the day's total and carries **Roll INT** for P (temporary insanity on a success, for 1D10 hours; p. 155). `/adjust san:-4` → the day's total, no INT roll. `/adjust san:+5` → neither.
- [ ] P: `/adjust mp:-1 luck:+2 reason:Spell` → one post with both lines.
- [ ] K: `/keeper panel` → P's investigator → **History**: every change above is listed under P, with its reason. **Revert a change…** on the newest one → Confirm restores it. Reverting an older HP change after a newer one → refused, nothing overwritten.
- [ ] K: `/keeper adjust investigator:` → the list shows the campaign's investigators by name; pick P's and give `hp:-4` in #table (a gain from full HP would change nothing), then `hp:+2` → posted in #table. Again `hp:+1` with `quiet:True` → only K sees it. Typing the name in another letter case works; a name nobody has is refused.
- [ ] K in #lounge: `/keeper adjust investigator:<P's> hp:+1 campaign:` (pick Masks from the list; the option takes the picked value) → only K sees it; P's `/character view` in #table shows the new HP.
- [ ] Open K's panel **Adjust** form on P's investigator and leave it open; P: `/adjust hp:-1` in #table; K submits `hp:-2` → "changed while you were confirming", nothing saved. Reopen the form: `-2` now works from the new value.
- [ ] Refusals, each shown only to whoever ran it, nothing changed: K runs `/adjust` in #table (points to `/keeper adjust`); X runs `/adjust` in #table (no investigator in this campaign; how to join); P runs `/adjust` in #lounge and in a direct message with the bot (no campaign here; use the sheet editor); P runs `/keeper adjust` (Keepers only).
- [ ] With `/language` 简体中文 and Bilingual, P's `/adjust hp:-1` post and the refusals read in that language (both languages once each in Bilingual).

### A Sanity roll's loss (K the Keeper and P a player, two accounts; Masks a Pulp campaign at #table)
- [ ] P: `/check SAN` in #table → the result carries **Sanity loss**. P presses it → only P sees that it is for the Keepers.
- [ ] K presses it and types `0/1D6` → one post: the die, the loss, "SAN s → s−loss of max", no repeated involuntary-action line (the failed roll itself carries it, even before a loss is entered); the roll's message keeps its button. K presses again → only K sees "already been entered" with the result and how to enter it again (revert first); after K reverts the loss's SAN line in the history, the button takes a new loss.
- [ ] P: a new `/check SAN`; K types `1/1D6` on a fumble (96-100 under 50) → no die rolled, 6 lost, **Roll INT** for P. Typing `lots` is refused with an example.
- [ ] K: `/keeper panel` → P's investigator → **History** lists the SAN change under K; **Revert** restores it.
- [ ] In Masks: after a loss of 8, the post carries **Reduce with Luck**; K pressing it is refused; P presses → the prompt shows 16 Luck and SAN rising by 4 → **Confirm** → the post is edited (loss 4, SAN, no reminder); a second press says it was already reduced. A hero with Resilient is first asked for the extra points.
- [ ] After 30 minutes, try the loss button and submit an old form after restart. Both point to `/keeper adjust` and leave SAN alone. A participant who left the campaign is refused.
- [ ] Submit the loss before the deadline, then answer **The bout is over** after it. Verify one loss. Recover a preset loss and an award after 30 minutes and claim each once.

### Sanity over a day (K the Keeper, P and Q two players; Masks a Pulp campaign at #table; P's investigator at SAN 45)
- [ ] K: `/keeper day` in #table → posted there: "Day N begins", each investigator with SAN and the total that reaches a fifth (P: 9). P: `/adjust san:-6` → the post shows "Sanity lost today 6 · indefinite insanity at 9" and **Roll INT: <P's>**; Q pressing it is told it is not theirs; P presses → an INT check is posted, then its reading (a failure: "holds together"; a success: temporarily insane for N hours, the condition on the panel, and K's bout buttons and **The Mythos caused it**). Pressing again → "used already". K's panel → P's investigator shows "Sanity lost today 6".
- [ ] K: `/keeper adjust investigator:<P's> san:-3` → "indefinitely insane" (9 lost today, a fifth of 45), the condition *Indefinitely insane* on the panel and on P's `/character view` in #table; `san:-1` after it → no second notice. K: **History** → **Revert** the -1 → the panel's day line goes back to 9. K presses **The Mythos caused it** → Cthulhu Mythos +5 and Maximum Sanity 5 lower on P's sheet; a second press → "used already"; a later insanity's button → +1.
- [ ] K: `/keeper day` → P's total is 0 again; the temporary marks and hours appear here and on `/keeper rest`. K presses **End insanity** after a safe night. Check that losing 1 SAN no longer triggers another bout and that History can restore the mark. K: `/keeper adjust investigator:<Q's> san:0` → "permanently insane" and its condition. A successful post-loss INT roll offers the campaign’s bout tables in either ruleset. With `/language` 简体中文 the posts read in Chinese. Q: `/keeper day` → "Only this campaign's Keepers".

### Another bout, and getting used to a horror (K the Keeper, P a player; Masks a Pulp campaign at #table, Lamp a standard 7e one at #lamp; P's investigator at SAN 45)
- [ ] P: `/adjust san:-6`, **Roll INT** succeeds (temporarily insane). P: `/adjust san:-1` → the post says P's investigator is already insane and this loss brings another bout of madness, with K's two bout buttons; K presses one → the bout is posted; pressing again → "used already". Remove the condition on the panel, `san:-1` again → no such line. In Lamp, an indefinitely insane investigator's `/keeper adjust san:-1` → the line alone (pp. 156-158), no buttons.
- [ ] P: `/check SAN` fails; K: **Sanity loss**, `1/1D8`, **Creature** `Deep ones` → the post says how much of 8 is lost to them. Again with ` deep ONES ` → the loss is cut ("has lost 6 of 8 to *Deep ones*: this loss of 5 becomes 2") or, at the cap, "used to" them and no Sanity lost. The next form's Creature box shows "Deep ones" as its placeholder; `Deep one` → the post names "Deep ones" as a close match. Blank → the post is as before, no 🧟 line.
- [ ] K: `/keeper sheet` and the panel's investigator detail → "Used to horrors: Deep ones 8/8". K: **Revert** the latest tagged loss → the tally drops by it. K: `/keeper development` → the post says each tally fell by 1 ("Deep ones 8 → 7/8"); run it again → "counted in the last 12 hours", the tally unchanged. With `/language` 简体中文 the posts read in Chinese.

### Sanity, insanity and bouts, sweep S (K the Keeper, P a player; Masks a Pulp campaign at #table, Lamp a standard 7e one at #lamp; P's investigators at SAN 45, Luck 50)
- [ ] Masks: P `/check SAN` succeeds; K **Sanity loss** `1/1D6` → the post has no **Reduce with Luck**. With Resilient on P's hero, the same post carries it and its form asks only for the points (no halving).
- [ ] Masks: P fails `/check SAN`, K enters `0/1D10` (say 8: 45 → 37); K `/keeper adjust san:+3` (40); P **Reduce with Luck** → **Confirm** → SAN 44, Luck 34. A second failed roll's loss halved gives back half of it, not 0.
- [ ] Masks: P `/adjust san:-9` → indefinitely insane, the post says a bout begins and carries **Roll the bout (real time)** / **(summary)** beside **The Mythos caused it** and **Roll INT**. P **Roll INT** succeeds → the INT post has no **Spend Luck** or **Push** and a line saying why, says the bout is the one on the loss's post, and has its own **The Mythos caused it**. K presses one Mythos button (+5), then the other → refused in words, Cthulhu Mythos unchanged.
- [ ] In Lamp, P uses `/adjust san:-5` and succeeds on **Roll INT**. K rolls a 7e bout. On a Phobia or Mania result use **Roll a phobia** or **Roll a mania**, then **Add as condition**. Check the name and meaning on the post, in conditions and History, and on Climb. The condition has no duration. Attacks and Dodge omit phobias. SAN and Luck omit both. Remove the insanity mark and check that Climb now omits the reminder too. Check the meanings in Chinese too.
- [ ] Masks: right after K rolled a bout for P's hero, P fails `/check SAN` and K enters `0/1` → no loss post: K alone sees "no Sanity is lost during a bout" with **The bout is over** / **Still in the bout: no loss**, and SAN is unchanged. K **Still in the bout** → one line in the channel, SAN unchanged, the roll's **Sanity loss** button still there. K enters it again, then **The bout is over** → the loss post as usual, with all its buttons live; the next loss asks nothing.
- [ ] `/check SAN difficulty:Hard` and `/check Luck difficulty:Extreme` → rolled at Regular, with a line saying so; `/check SAN bonus_penalty:1` → the line names the key-connection exception.
- [ ] Masks: P with Insane recall declared fails a Library Use roll → the roll's line says **Roll the bout** does all of it; K presses it → the bout, SAN −1 once, and "temporarily insane for N hours" with the condition set (P held no insanity before). Open a Luck menu before K rolls the bout and try to spend afterward. The bot refuses and explains why. On a fresh failure, buy success first and check that the bout buttons disappear.
- [ ] `/check SAN difficulty:Hard` and `/check Luck difficulty:Extreme` roll at Regular. Typed dice on SAN are refused before rolling, with the key-connection exception explained. Typed dice on Luck are refused (Investigator Handbook p. 220). Try +3 and −3 on STR and check that neither rolls (Keeper Rulebook p. 91).
- [ ] Masks: P with Insane recall declared fails a Library Use roll → the roll's line says **Roll the bout** does all of it; K presses it → the bout, SAN −1 once, and "temporarily insane for N hours" with the condition set (P held no insanity before).
- [ ] Lamp: a successful Psychoanalysis **Treat** on a temporarily insane investigator gives 1D3 SAN and does not halve the hours; on one marked *Permanently insane* it is refused in words.
- [ ] Before the first `/keeper day`, record a failed Psychoanalysis for a patient. Check the note about when month counting starts. Spend Luck for success. **Treat** gives that patient the gain once without a picker or another month check.
- [ ] Masks (batch 14 S-1): K `/keeper adjust san:0` on P's hero → *Permanently insane*. K `san:+5`, P `/adjust san:+5`, the Console's Adjust `+5` and a Pulp **Treat** → each refused in words naming the Console, SAN stays 0. A development phase where a skill reaches 90 → the 2D6 is shown, "not written". K removes *Permanently insane* on the Console → `san:+5` works.
- [ ] Masks (batch 14 S-2): right after K rolled a bout for P's hero, K `/keeper adjust san:-3` → K alone sees the bout question, SAN unchanged; **The bout is over** → the loss post. Again with P `/adjust san:-3` → the question is in the channel; P pressing it is refused; K **Still in the bout** → nothing written. The Console's Adjust `-2` → the same private question.
- [ ] Masks (batch 14 S-3): P `/adjust san:-6`; K presses **Roll INT: <P's>** → an INT check posted naming K as the presser, read for P's hero as usual.
- [ ] Masks, finished hero with Psychic Power for Divination. P cannot add Telekinesis. K sets it with `/keeper change` and the post names Divination. `/check Telekinesis` carries no **Pay the cost** and says the talent gives Divination.

### Language and persistence
- [ ] With `/language` 简体中文, the console, confirmations and errors are Chinese; Bilingual shows both.
- [ ] Restart the bot: campaigns, members, assistants, investigators' values, conditions, history and rule versions are unchanged.
- [ ] Existing personal `/check`, `/character` and creation flows outside campaign channels behave as before.

### Marks that travel (batch 14, lane M; K and K2 two Keepers, P a player; Masks a standard 7e campaign at #table, Pulp a Pulp campaign at #pulp)

- [ ] In Masks, K hits P's investigator for half its hit points or more (Major Wound), adds the condition "Fear of birds", and a Sanity loss makes it indefinitely insane. P runs `/campaign leave`: the reply and the post name the three marks it carries; Masks' Console shows no marks and History has one "marks taken out" line.
- [ ] Away from any campaign channel, P's `/character view` shows **Carried marks** (read only); `/character pdf` ticks the Major Wound and indefinite insanity boxes and starts the story box with "Fear of birds" (fix run FX14M).
- [ ] P asks to join Pulp: K2's request screen says what will arrive and that Major Wound is not set there. After approval the reply, approval and post name the two marks set; Pulp's Console shows them, each a condition line in History.
- [ ] P leaves Pulp and rejoins it: each mark is held once.
- [ ] A Pulp hero marked Dying in Pulp leaves and joins Masks: Dying, Unconscious and a Major Wound arrive, and the post says why the Major Wound was added. K ends Masks: the end post names what the hero carries; a hero who was Dead arrives Dead in the next campaign, said plainly.
- [ ] Fix run FX14M: in Masks, Bob at 12 takes 6 and passes **Roll CON**; Bob leaves and rejoins Masks: the Major Wound is still held, and a later 1-point hit carries no **Roll CON**. The Major Wound stays carried through Pulp (the join post says so) and is set again when Bob next joins Masks.
- [ ] Fix run FX14M: P carries Indefinitely insane into Masks; a 1-point loss reverted from History leaves it. P carrying Permanently insane, in no campaign: the resources form refuses a higher SAN and the personal development phase's Sanity for reaching 90 is not written, both saying a Keeper lifts the mark in a campaign. P carrying Dying, in no campaign: **Heal** on their own First Aid success refuses.

## Milestone 3B1 — roll records and Luck spending

- [ ] Lower CON until the new maximum cuts HP. Try reverting the HP loss in History. Check the refusal, restore CON with `/keeper change` and retry. Undo a shock that raised Mythos at maximum SAN and check the current SAN refund.
- [ ] Revert First Aid on a dying patient. Try both dying buttons in the same round. Only the replacement rolls. After a failed CON above zero, try **Wakes up (Keeper)** on the rest post.
- [ ] Replace a pending request before confirming Deny. Leave and rejoin before confirming an earlier Leave. Both old confirmations must refuse.
- [ ] From #table run `/keeper channel link:True target:#scenes` for a forum in the same server. Check the reply names #scenes. Try a media channel, an announcement channel and a single post. Voice and category channels should be absent. An assistant cannot change links.
- [ ] Give the player, Keeper and bot access to a public and a private thread under #table. Try a forum post before and after a test bot restart. With another hero selected, check bare `/character view`, autocomplete, `/roll`, `/adjust` and `/keeper adjust` use the hero in play. Check public replies and announcements stay in the scene and both changes appear in History.
- [ ] Target one post with another campaign. Unlink it and check the reply names the post, forum and inherited campaign. Repeat the unlink and check the forum stays linked. Unlink the forum itself and check a fresh roll in the post is personal.
- [ ] Link only a forum. Reveal a concealed check inside a post and check the player’s `/report` includes the posted roll. From an outside prep thread try an invite and **Post it**. Check private delivery warnings, the saved invitation and the still-usable reveal button. Link #table, press again and use the result’s controls there. Check no new forum post appeared.
- [ ] Open two Bio forms in the scene. Save one and submit the older one. Check the refreshed sheet still shows the campaign conditions, today’s SAN loss and **Use /adjust here**.
- [ ] In the scene, fail SAN and check the Keeper can enter loss. Succeed at First Aid and a weapon attack and check Heal and Apply. Try Luck with spending off and on. Check there is no outside-channel notice.
- [ ] Leave a SAN roll and a party prompt open. Restart the test bot. Open the Console in #table first. Follow the thread mention and the link to the prompt. Open the Console in the thread and check it omits the redundant mention. Press the old buttons and recover controls with `/rolls` there. Check the parent cannot reopen the thread’s controls or vice versa.
- [ ] Link the thread itself to a second campaign and check `/campaign info`. Remove that link and check the first campaign returns. Unlink the parent and check the scene immediately behaves like a thread under an unlinked channel.
- [ ] Deny the bot permission to send in the thread or archive and lock it. Where Discord allows the interaction, check for a private failure reply and no post in the parent. Restore access and check `/rolls` for a saved check.
- [ ] Roll SAN for a campaign hero in a thread under an unlinked channel. The post names the campaign and omits the Keeper action. Check an eligible personal failure still offers Push.

### Single account, no Keeper (any channel not linked to a campaign)
Needs one finished investigator with Luck ≥ 40 selected in the server (e.g. STR 60).

- [ ] `/check STR` → result as before, footer ends with `Roll #N`; no "Required" line for a Regular check.
- [ ] `/check STR difficulty:Hard` and `difficulty:Extreme` → the title shows the rolled level, a line shows "Required: Hard — ✅ met / ❌ not met". A Critical meets Extreme; a Fumble meets nothing.
- [ ] Roll until a check misses (or use a low skill): a **🍀 Spend Luck…** button appears. Click → private prompt listing each reachable level with its cost and Luck after.
- [ ] **Cancel** → nothing spent; `/character view` shows the same Luck.
- [ ] Pick a level → private "Spent N Luck"; the public result now shows `natural → effective`, the new level, "the original roll is kept"; the button is gone. `/character view` shows Luck reduced by exactly N.
- [ ] Press the old prompt's button again → refused ("already spent" / "changed"); Luck unchanged.
- [ ] Roll again, then press **Spend Luck…** on the *previous* result → refused ("latest roll").
- [ ] `/check luck`, `/check SAN`, `/check 45`, and a roll of 100 (or 96–99 on a skill under 50) → no Luck button.
- [ ] A Regular success (e.g. 45 vs STR 60) shows **Spend Luck…** offering Hard (15) and Extreme (33), not Regular; a Hard success offers only Extreme; an Extreme success or a Critical shows no button. Upgrading keeps "the original roll is kept" and shows the new level.
- [ ] `/rolls roll:N` on a skill roll shows "Improvement check: earned" for a natural success with no Luck spent, "not earned — Luck was spent on this roll" once any Luck was spent on it (a failure bought up or a success raised; batch 16), and nothing for STR/Luck/SAN rolls.
- [ ] For the first move to the journal, rehearse [the copy](code/release.md) and compare roll numbers and results in `/rolls` with the original.
- [ ] Set a skill to 0 (e.g. Cthulhu Mythos) and to 150 with `/character skill`, then `/check` each: both post normally; 01 is still a Critical, 100 still a Fumble; the 0 skill never offers Luck.
- [ ] Lower Luck to 1 in the sheet editor, fail a check → no button (not enough Luck).
- [ ] Wait 30 minutes after a failed check, then press its button → refused ("too old").
- [ ] `/rolls` → private list with your rolls (number, relative time, subject, difficulty, natural → effective, 🍀, ✅/❌). `/rolls roll:N` → exact local time, dice (bonus/penalty candidates), context, rules version, changes, Luck status.
- [ ] `/check STR bonus_penalty:2` then `/rolls roll:N` → all three candidates and the units die are listed.
- [ ] `/language 简体中文` → difficulty line, Luck prompt, confirmation and `/rolls` are Chinese.
- [ ] Restart the bot → `/rolls` still lists earlier rolls with the same results and Luck changes.

### Pushing a failed check (A the player, B a second account; a channel not linked to a campaign, then a campaign channel)
- [ ] A: `/check STR` until it fails without a fumble: the result has **💪 Push** beside **🍀 Spend Luck…**. B presses Push: a private "Only the player who rolled it…".
- [ ] A presses Push: a form with one line. Sending it empty is not possible; write a line and send. A new public message shows A's line and the second roll, marked as pushed after roll #N, with no Luck and no Push button. The first message loses Push and Luck and says which roll is the second attempt.
- [ ] Press Push on the first message again (if the client still shows it) or `/rolls`: "already been pushed" naming the result; `/rolls` tags the two rolls "pushed from #N" and "pushed as #M".
- [ ] A failed pushed roll carries the Keeper's line (the consequence is the Keeper's to make worse); a succeeding one does not. A fumble, `/check SAN`, `/check luck`, a success, and a failure after spending Luck show no Push.
- [ ] After First Aid leaves a standard 7e patient at 1 temporary HP, fail Medicine and its push. Name the patient. Only the Keeper can rule death. The other ruling leaves the patient Stabilised.
- [ ] In a campaign channel (A playing there): the same, with the roll posted for the Keeper; `/language 简体中文` shows the button, form and lines in Chinese.

### Opposed rolls (A and B two players with investigators, K a Keeper with none; a channel not linked to a campaign, then a campaign channel)
- [ ] A: `/check spot hidden opposed:True` → the result with **⚔️ Roll against** and the line about Luck and talents; no Push button, a Luck button when Luck can raise it (batch 15, lane L). A presses it: a private "You started this opposed roll". `/check STR opposed:True difficulty:Hard` → refused, nothing rolled.
- [ ] B presses Roll against, types `DEX` and `1` dice: one public message with both names, subjects, values, dice (B's two candidates) and levels, and who wins and why; A's message loses its button and says "Answered by roll #N".
- [ ] K presses the same button: privately "already been answered" with the same result. `/rolls` (A, then B): "opposed, answered by #N" and "opposes #M".
- [ ] In the campaign channel (A and B playing there): A starts one; B answers with `60` → refused (only a Keeper types a number there); K answers with `60` → the side is "K (non-player character)", Value 60.
- [ ] `/language 简体中文` → the button, the form and the comparison are Chinese.

### Improvement ticks and the development phase (A the player, K the Keeper; Masks at #table C, and a channel not linked to one)
1. A, in the channel not linked to a campaign: `/check spot hidden` until it succeeds.
   - [ ] The result carries **Tick Spot Hidden**; K pressing it is told privately only the roller can. A's press redraws the message with "📈 Spot Hidden is ticked for improvement" and no Tick button; a second success on Spot Hidden says the same and offers no Tick. `/check credit rating` and a success with a bonus die offer none.
2. A: `/character view`.
   - [ ] Spot Hidden carries 📈 in the trained list and a "📈 Improvement ticks" field lists it with its value. `/character tick skill:Dodge` adds Dodge to that field only (Dodge stays untrained, at DEX/2); `ticked:False` clears it; `skill:Credit Rating` and, on a standard 7e hero, `skill:Telekinesis` are refused.
3. A: `/character development`.
   - [ ] Each ticked skill shows its 1D100 and gain (or "no improvement"). At 195 a roll of 10 gives +5 and reports the limit of 200. A roll of 5 gives +5 without the limit note. After "All ticks are cleared", run again: "no ticked skills". With A's hero in Masks, the command is refused, pointing to `/keeper development`.
4. K in C: `/keeper rules improvement:Failed skill rolls (house rule)`, then A in C: `/check listen` once failing, once succeeding.
   - [ ] The rules reply names the house rule; the failure carries **Tick Listen** next to **Push**, the success no Tick, and `/rolls roll:N` on the success says the campaign ticks failed rolls. K sets `improvement:Successful skill rolls (the book)` again.
5. A ticks a skill in C; A changes a skill with `/character skill` and STR in the sheet editor; K runs `/keeper development` in C.
   - [ ] K's `/keeper development` in the channel not linked is refused privately, nothing posted. In C: one public message with **Roll my improvements: <A's hero>**; a third account's press is refused privately; A's press posts the list and disables the button. The Keeper Console's History lists "sheet edit: <skill> old → new", "sheet edit: STR old → new", "development: <skill> old → new" (and SAN old → new when a skill reached 90); nothing about the sheet edits was posted in C.

### Multiplayer (later; needs a Keeper K, players P and Q, observer X)
- [ ] K: `/keeper rules luck_spending:True` → rules v(N+1) and the summary says "Luck spending on"; an assistant Keeper cannot change it.
- [ ] Before K enables it, P's failed check in the campaign channel shows no Luck button.
- [ ] After enabling: P spends Luck → P's Luck drops (K's panel and P's sheet anywhere show it at once), and K's campaign history shows "spent Luck old → new" by P with the roll. That entry has no Revert option.
- [ ] Q or X presses P's **Spend Luck…** button → "Only the player who rolled…"; nothing changes.
- [ ] P opens the prompt; K then lowers P's Luck with **Adjust**; P confirms → the spend uses the *current* Luck (Luck after = new value − cost), or is refused if that is no longer enough.
- [ ] K turns `luck_spending` off while P has a prompt open → P's confirm is refused.
- [ ] P leaves the campaign with a prompt open → confirm refused.
- [ ] P tries to join a second campaign with the same investigator: refused (one campaign at a time), so its Luck has one value.
- [ ] In a channel only P and K can see, linked to the campaign (`/keeper channel link:True`): P's result and updated result are seen by P and K there, and the prompt only by P; Q and X, who cannot see the channel, see nothing; K's history shows the Luck spend.
- [ ] Two clients (P on phone and desktop) press Confirm at the same moment → Luck deducted once.
- [ ] K (not a participant) rolls in the campaign channel with a personal investigator → no Luck option.

## Creation UX follow-up — grouped choices and interest skills

Written for a **new player who has never seen the bot**. Give them only: "Type `/character create`, then follow the buttons." Watch without helping; note where they hesitate.

### Scenario 1 — an occupation with two choice groups (≈5 min)
1. `/character create` → name the investigator → **Roll** → **Occupation & skills**.
2. Search `film` and choose **Film Actor**.
   - [ ] **One group at a time** opens the panel, which says "Group 1/2: choose 2 of Charm, Fast Talk, Intimidate, Persuade" and shows those four in one menu that allows ticking two.
3. Tick two skills in the menu.
   - [ ] They fill the group, so they are saved at once: "✅ Saved: …"; the step lists every group again, and **Choose: any 2 other skills** opens "Group 2/2: any 2 skills" with a category menu. The footer explains when to press **Save choices**.
4. Pick the **Physical & outdoors** category and tick one skill.
   - [ ] "Selected (1/2): …" and "Not saved yet"; **Save choices** is enabled (it would save the partial group).
5. Switch to **Knowledge** and try ticking two more.
   - [ ] A private message says the group allows 2; the selection is unchanged.
6. Tick one skill in **Knowledge**.
   - [ ] The group is full, so it is saved at once and the skill-points step opens with "All occupation skills chosen".
7. Go back with **Choices** (bottom row), open group 1 and swap one skill.
   - [ ] If that skill had no occupation points the swap saves at once. If it had some, the panel warns that they will be returned and waits for **Save choices**; the budget line shows them back afterwards.
8. On **Review**: with notes (unspent points, the age note) the line above them is amber ("🟠 Passes … Notes for the Keeper: N"), never the green ✅. Finish: the sheet shows **Keeper notes (from creation)** with the notes other than unspent points, also after `/character view` and in a campaign channel.

### Scenario 2 — managing personal-interest skills (≈5 min)
1. On the skill-points step press **🎯 Interest skills**.
   - [ ] "No personal interest points yet. Use **Add skill**…"
2. **Add skill** → pick a category → pick **Climb** → enter `20`.
   - [ ] You land back on the interest screen with Climb selected (not on the first points page).
3. **Add skill** again → **Occult** → `15`.
4. Choose **Climb** in the menu → **Edit** → `25`.
   - [ ] "Climb: Personal interest 20 → 25"; still on the interest screen.
5. Choose **Occult**.
   - [ ] An **Edit Climb again** button appears; it opens Climb's form directly.
6. Choose **Occult** → **Remove** → the button turns into **Confirm remove** with a warning → press it.
   - [ ] Occult disappears and its 15 points are back in the budget.
7. Edit Climb with `abc` once → "Nothing was saved".
8. **Overview** returns to the skill-points overview.

### Scenario 3 — one quick edit without paging (≈2 min)
1. On the skill-points overview, use **Edit one skill…** and choose an occupation skill.
   - [ ] One form with occupation points and personal interest for that skill; saving returns to the overview.
2. Choose an interest-only skill there.
   - [ ] The form has only the personal-interest field.
3. Enter more points than the budget allows.
   - [ ] "Nothing was saved"; neither field changed.

### Languages and resuming
- [ ] With `/language 简体中文` the group panel ("第 1/2 组", **保存选择**), interest screen (**兴趣技能**, **移除**, **确认移除**) and the edit menu are Chinese; Bilingual shows both and nothing is cut off badly.
- [ ] Close Discord mid-creation, reopen with `/character edit` → **Occupation & skills**: saved groups are still ticked; unsaved ticks are gone (they were never saved).

## Specializations (Language, Pilot, Survival, Lore)

Account A with a standard 7e draft whose characteristics are filled in; account B the same. Rules
basis: docs/PULP.md, "Specializations".

1. A: **Occupation & skills** → choose **Antiquarian** → on the Choices step go to the group "Language(Foreign) (name one)".
   - [ ] One menu is empty (nobody has named a language yet) and **Type another…** opens a form whose hint is "e.g. French, Arabic, Mandarin".
2. Type `french` and submit.
   - [ ] "✅ Saved: Language (french)" (the spelling as typed); the group is ticked and the step lists every group again. Changing it later to German on a skill that holds occupation points warns that they will be returned and waits for **Save choices**.
3. In the "any one skill" group search `pilot` and tick **Pilot**.
   - [ ] The naming screen opens with Aircraft, Boat, Dirigible, Balloon ("Suggested in the rules"); choosing **Aircraft** saves "Pilot (Aircraft)" as the pick.
4. Skill points: give Language (french) occupation points; then **Other skill** → search `language` → tick **Language(Foreign)** → **Type another…** → name `Arabic` with `20` interest points in the same form.
   - [ ] Language (french) (lower case, as typed in step 2) and Language (Arabic) are two rows with their own values; occupation points on Arabic are refused (it is not an occupation skill).
5. Try to give points to the bare family: **Other skill** → **Survival** is a naming screen, never a points form; `/character allocate skill:survival` is refused with "name the specialization first (the rules suggest Desert, Sea, Arctic …)".
6. B: Antiquarian → the Language group.
   - [ ] The menu lists french and Arabic ("Named already"); choosing one works.
7. A: give a Lore specialization interest points (**Other skill** → Lore → Dream) → **Review**.
   - [ ] The amber line lists "Lore (Dream): Lore is an uncommon skill in standard Call of Cthulhu; it needs the Keeper's agreement."
8. A: finish; select the investigator; `/check` and type `fren`.
   - [ ] The autocomplete shows "Language (french) <value> (name)", in the spelling saved in step 2; `/check Language (French)` rolls that value and its title says "Language (french)"; `/check Language(Foreign)` still rolls the base 1.
9. A Pulp hero with the Adventurer archetype: **Archetype points**.
   - [ ] Language, Pilot and Survival are not point rows; **Add Language(Foreign)…**, **Add Pilot…**, **Add Survival…** name one, which is then listed until points are saved on it. With **Linguist**, `/check Language (French)` gets its bonus die; Lore (Dream) points without the Lore talent are a Review warning.
10. `/language 简体中文` and bilingual: the naming screen, its form and the archetype buttons are in that language and nothing is cut off; in English no Chinese appears except a name a player typed in Chinese.
11. Nothing is kept until it is used. A: **Other skill** → **Survival** → **Type another…** → name `Raft`, points `abc`.
    - [ ] "Nothing was saved"; opening the Survival naming screen again shows no Raft. On the Archetype points screen, **Add…** → type `Greek` → **Back**: Greek is gone from every naming menu (for B too).
12. Same specialization, any spelling. A names a language `Français` on the Choices step; B types `FRANCAIS` in the same group.
    - [ ] B's menu shows "Français" and B's typed name gives the same skill; `/check language (francais)` and `/check 外语 (Français)` roll it.
13. Refused names: `Own`, `Ówn` and `Own.` (Language(Own) is Own Language), `Ｆｏｒｅｉｇｎ` (full-width), `!!!`, a name pasted with a zero-width space, a name made only of the Hangul filler "ㅤ" (U+3164), 25 letters.
    - [ ] Each is refused with its reason; nothing is saved.
14. Ticking two families at once: a Doctor's "any two" group → category Knowledge → tick **Language(Foreign)** and **Lore** together.
    - [ ] The Language naming screen comes first, then the Lore one; **Save choices** is greyed out on both naming screens; after both, the group holds both specializations. Do it again and press **Back** on the Lore screen (after naming the language): nothing is saved, the group shows nothing selected from that tick (not the language just named), and **Save choices** is greyed out.
15. Two panels: give the named Language 10 occupation points. Open the Choices step in two panels. In the first, type another language (the screen shows 10 points to be returned) and leave it. In the second, change the language, save, and give the new one 33 occupation points. Back in the first, press **Save choices**.
    - [ ] "This screen was out of date … Nothing was saved", and the screen now shows the second panel's language, saved, and nothing typed in the first. Type the language again: it shows 33 points to be returned, and **Save choices** saves it.
16. The family's own skill takes no value: on a basic sheet (no occupation) use the sheet's **Skill** form with `Pilot` and `75`, and `/character skill skill:Survival value:65` on a finished investigator.
    - [ ] Both are refused with "name the specialization first"; `/character skill skill:Survival (Desert) value:65` works, and the autocomplete then offers "Survival (Desert)".
17. Changing archetype keeps what it still allows: a Pulp Adventurer with 30 archetype points on Pilot (Aircraft) presses **Take** again on Adventurer, then changes core.
    - [ ] Pilot (Aircraft) keeps its 30; changing to an archetype that does not list Pilot removes them and says so.
18. **Finish unchecked** on a standard 7e basic sheet.
    - [ ] It asks first (**Confirm unchecked**), as for a Pulp hero; the second press finishes.
19. Keeper: a finished investigator with Keeper notes from creation joins a campaign; the Keeper opens it from the Keeper console.
    - [ ] The detail screen shows "Keeper notes (from creation)" in the Keeper's language.
20. Two panels on a confirmation: give Survival (Raft) 10 interest points; open **🎯 Interest skills** in two panels with Raft selected. In the first press **Remove** (it shows 10) and leave it; in the second **Edit** Raft to 33. Back in the first press **Confirm remove**.
    - [ ] "This screen was out of date … Nothing was saved"; the screen shows Raft with 33 and no confirmation; **Remove** asks again with 33 and **Confirm remove** removes the 33. The same on **Review**: with unspent points press **Finish** (it shows the number), spend 10 more in another panel, then press the confirmation: nothing is finished, the confirmation is gone and **Finish** asks again with the new number.
21. Edit again: **Other skill** → **Survival** → **Type another…** → `Raft` with points `abc` (and again with `0`), then the **Edit Survival (Raft) again** button with `12`; then **Remove** Raft and use **Edit … again** once more.
    - [ ] Each time Raft is saved with the points given; never "Unknown skill". Again with `0`, then **Add skill** → **Back** before **Edit Survival (Raft) again**: the button and the form still say "Survival (Raft)" and `12` is saved.
22. The reader's language: on a finished investigator `/character skill skill:外语(Arabic) value:45` with English set, then `/check Language (Arabic)` and the sheet with 简体中文 set.
    - [ ] The reply says "Language (Arabic)" in English; in Chinese the sheet and the check title say "外语 (Arabic)", whatever language was typed. After an archetype change that removes Pilot (Aircraft), the "points removed" line names "Pilot (Aircraft) 30", not a key.
23. Accepted limits (docs/PULP.md section 7), seen as described there:
    - [ ] With more than 25 skills holding interest points, the interest screen's selector lists 25; **Other skill** reaches the rest.
    - [ ] A language named `example.com` is accepted (Discord may show it as a link).
    - [ ] In the English skills table, a language with a Chinese name takes more width, so that row's numbers may not line up.
    - [ ] The 200-per-family limit is not tried by hand (it needs two saves at the same moment); the docs say it is counted without a shared lock.
24. Art/Craft, Science, Fighting, Firearms: an Antiquarian's "any Art/Craft" group lists **Art/Craft**; tick it → **Type another…** → `Pottery`. Then do it again with `photography`; then a Bounty Hunter's fighting-or-firearms group → **Fighting** → `Bayonet` with no base, then with base `20`.
    - [ ] "Saved: Art/Craft (Pottery)"; `photography` saves the catalogue's Photography (no "Art/Craft (photography)" anywhere); Bayonet without a base is refused, with `20` the panel shows Fighting (Bayonet) at 20. `/check Art/Craft (Pottery)` rolls it.
25. A skill of your own: **Other skill** → **Custom skill** → `Etiquette`, base blank, 20 interest points; then `spot hidden` the same way. On a basic sheet, the **Skill** form with `Custom skill (Radio Operator)`, value `40`, base `5`.
    - [ ] Etiquette is listed under its own name at 1 + 20; `spot hidden` gives Spot Hidden its points; Radio Operator is on the sheet at 40 and `/check Radio Operator` rolls it. A bare unknown name in `/character skill` is refused with the hint to write `Custom skill (…)`.
26. Own language: `/character skill skill:Language (Own) (English)` with no value, then `/check English`.
    - [ ] The reply names "Language(Own): English"; the value is unchanged; the sheet and the check title say "Language(Own): English" (母语：English in Chinese).

## Two panels: out-of-date screens

Rules basis: docs/PULP.md, "Out-of-date screens". One account; open the same investigator in two panels
(`/character edit` twice, or the sheet and `/character creation`). In every step the expected message is
"⚠️ This screen was out of date … Nothing was saved …", the same screen (or the sheet) is drawn again as it
is now, and a second press there saves.

1. Finish after a ruleset switch: a standard 7e draft with an occupation and unspent points. Panel A:
   **Review** → **Finish** (it asks to confirm and lose the points). Panel B: **Rules** → switch to Pulp,
   then enter the characteristics again. Panel A: press the confirmation.
   - [ ] Out of date; the investigator is still a draft and `/character creation` opens it.
2. A filled-in form after a Luck spend: on a finished investigator open **INT-Luck** (Luck shows 50) and
   leave it open. Make a `/check` that fails and spend Luck on it with the button. Submit the form unchanged.
   - [ ] Out of date; the Luck spent stays spent (the form did not write 50 back).
   - [ ] The same with a Pulp hero holding Master of Disguise, paying its 10 Luck with `/check disguise declare:`
     in place of the Luck button.
3. A removal: Survival (Raft) with 10 interest points, **🎯 Interest skills** in both panels with Raft
   selected. A: **Remove** (shows 10). B: **Edit** Raft to 33. A: **Confirm remove**.
   - [ ] Out of date; Raft keeps 33; A's screen shows 33 with no confirmation, and **Remove** asks again with 33.
4. **Save choices**: the Choices step in both panels on the same group; tick a different skill in each
   (one that waits for **Save choices**). Save in B, then in A.
   - [ ] Out of date; the group keeps B's choice.
5. Any other change counts: with the **Pulp options** panel open in A, edit the biography in B, then toggle
   the low hit points option in A.
   - [ ] Out of date; nothing changed; A's panel is drawn again and its button works.
6. A form whose specialization was removed: Lore (Dream) with 10 interest points; A: **Skill points** → edit
   Lore (Dream) and leave the form open; B: set Lore (Dream) to 0. Submit A's form.
   - [ ] Out of date; nothing saved, no "Unknown skill".
7. Homebrew: on a draft with occupation picks, **Occupation** → **Custom occupation** → fill the form.
   - [ ] The custom occupation's card appears, saying what would be returned; nothing is cleared until
     **Take … and clear N choice(s)**. **Back to the list** (and asking again and going back again) leaves no
     custom occupation in the occupation list; **Take** makes it once and sets it.
8. Commands are not screens: with a panel open, `/character skill` and `/character select` still work;
   only the panel is out of date afterwards.
9. Navigate, then save: an Accountant draft. A: the Choices step, tick History in the two-skill group and
   press **Save choices** (one of two saved). B: the same group, replace History with Medicine and save.
   A: choose the Physical category (the screen still shows History ticked), then tick Climb.
   - [ ] Out of date; the group keeps Medicine; A's screen now shows Medicine and no History. Tick Climb
     again: Medicine and Climb are saved.
10. Rearrange: a draft just rolled. Open **Rearrange** in A and in B. B: swap STR and APP, **Save**. A: swap
    CON and DEX, **Save**.
    - [ ] Out of date; the sheet keeps B's swap and not A's; A's screen shows B's arrangement. Swap CON and
      DEX again and save: both swaps are kept.
11. Edit again after a change elsewhere: an Antiquarian draft. A: **Other skill** → **Survival** → **Type
    another…** → `Raft` with points `0`, and leave the interest screen. B: edit the biography. A: **Add
    skill** → **Back** → **Edit Survival (Raft) again** → `12`.
    - [ ] Out of date; nothing saved; A's screen has no **Edit Survival (Raft) again** button (Raft has no
      points, so it is not defined now). Any **Edit** button the screen does show saves, never "Unknown skill".
    - [ ] The same with Raft at 10: A opens **Edit** on Raft and leaves the form; B sets Raft to 0; A submits
      `12`: out of date, and no **Edit … again** button for Raft.
12. A form with bad input after a change elsewhere: an Antiquarian draft. A: **Skill points** → the
    occupation points box, and leave it. B: give Appraise 15 occupation points. A: type `Appraise: abc` and
    submit.
    - [ ] Out of date (not a preview); nothing saved; A's screen is drawn again as it is now.
      The same for the one-skill **Edit** form, the interest forms (screen, picker, naming with points `abc`),
      the archetype points form, a specialization name of only spaces, and the sheet's **Bio** (age `abc`),
      **STR-APP**, **Skill** and **HP·MP·SAN** forms.
13. The campaign controls of an old editor: a finished investigator; open the editor in the campaign's channel
    (A), then join that campaign. A: press **HP·MP·SAN**.
    - [ ] Out of date; no form opens; the editor is drawn again with **Use /adjust here** in place of the button,
      and the Luck is unchanged. **Archive** on an old editor likewise shows **Use /adjust here**.

## Making a character for a campaign

Needs a Keeper K and a player A, one server with two campaign channels C1 and C2, a channel L linked to no
campaign and, for the last part, a third channel C3. K: `/campaign create name:Alpha` in C1 and `/campaign create name:Beta` in C2 (Beta: `/keeper rules
ruleset:Pulp Cthulhu`). Every step below that views or edits an investigator names it (`investigator:`), so a
tester with another active investigator gets the stated result.

### Before any campaign exists (A)

1. Before K creates Alpha and Beta: `/character create` in L makes "Plain"; the reply says nothing about campaigns.
   `/character edit investigator:Plain`: the third row of the editor reads Make active, Rules, Archive, Finish unchecked (no
   **Campaign**). After K creates the campaigns, the same command shows **Campaign** before Archive, Finish last.

### Which campaign (A)

1. In L, `/character create campaign:` shows "No campaign", Alpha and Beta. Pick Beta, name it "Bea": the reply says
   "Made for campaign **Beta**: starting skills capped at 80" and Bea is Pulp (no `ruleset` given).
2. In C1, `/character create` with no options, name "Cal": made for Alpha.
3. In L, `/character create` with no options, name "Dee": made for no campaign, and the reply says there are 2
   campaigns to choose from and points to **Campaign**.
4. In C1 (Alpha plays Call of Cthulhu 7e), `/character create ruleset:Pulp Cthulhu`, name "Gil": the form opens and
   Gil is made for Alpha as a 7e investigator (the reply's rules line reads "Rules: **Call of Cthulhu 7e**", and the
   editor shows **Rules**, not Pulp options). The reply has one more line: Alpha plays Call of Cthulhu 7e, so Gil uses
   it, not Pulp Cthulhu as asked, and a Pulp investigator is made with `campaign:` No campaign or for a campaign that
   takes Pulp Cthulhu. Then in C1, `/character create ruleset:Pulp Cthulhu campaign:` No campaign, name "Hap": the
   reply says "Rules: **Pulp Cthulhu**", Hap is made for no campaign, and there is no such line. K turns on
   `/keeper rules other_rulesets:True` in C1; `/character create ruleset:Pulp Cthulhu` in C1 now opens the form for
   a Pulp investigator made for Alpha, with no such line (close it). Archive Gil and Hap.
5. In L, type `/character create campaign:alpha` without picking from the list, name "Eve": made for Alpha.
6. In a direct message to the bot, after K invited A to Alpha only: `/character create`, name "Fay": made for Alpha.
   (A campaign closed while its form is open cannot be arranged from Discord, which has no command to archive or
   delete a campaign; the suite covers it.)

### The cap (A, on Cal: occupation Elected Official, picked from the list)

1. `/character creation investigator:Cal`: the skill-point step's footer reads "Made for campaign Alpha · starting
   skills capped at 80" and the help says "Max 80 per skill with points". The Choices step's footer ends with the same
   line.
2. Put 60 occupation points on Listen (80): saved. Put 61: refused, naming Listen, 81, the cap 80 and Alpha.
3. Put 90 on Credit Rating: saved. Put 1 interest point on Language(Own) (picked from the list) with EDU 85: refused.
4. K: `/keeper rules skill_cap:0` in C1. A: Listen to 70 (90) is saved. K: `/keeper rules skill_cap:80`. A: the
   next screen's footer says 80, Review shows one cap error naming Listen 90, and Finish is refused; Listen to 65 (85)
   is saved, to 71 is refused; down to 60 clears the error.
5. K: `/keeper rules skill_cap:0` in C1. A raises eight more of Cal's skills over 30 with personal interest points
   (Brawl and Spot Hidden 6 each; Climb, Drive Auto, Jump, Library Use, Stealth and Swim 11 each: 78 points), so with
   Listen at 80 nine skills are over 30. Open Review and press **Finish** once: with points unspent it asks for a
   confirmation. K: `/keeper rules skill_cap:30` in C1. A presses the confirmation on that same Review: Finish is
   refused in one message, "Over 30, the cap on starting skills of campaign **Alpha**: Listen 80, …", naming eight
   skills and "and 1 more". Review drawn again shows the same error and its Finish is disabled. K: `/keeper rules
   skill_cap:80` in C1: the error is gone.
6. `/character view investigator:Cal` in L names Alpha under "Made for".

### The Campaign screen (A, on Cal)

1. `/character edit investigator:Cal`, **Campaign** shows the list with Alpha selected. Pick Beta (Pulp): saved, and
   the screen says Beta plays Pulp Cthulhu and names **Rules**; Cal's ruleset is unchanged. Pick Alpha again.
2. Open a second `/character edit investigator:Cal`, change the biography there, then pick a campaign on the first
   screen: "This screen was out of date", nothing saved.
3. **Back** returns to the sheet editor.
4. On Bea: Pulp options, **Campaign**; in another `/character edit investigator:Bea` switch Bea to 7e; on the first
   screen pick a campaign (out of date, redrawn), then **Back**: the sheet editor of Bea opens, not an error.

### Talents (A, on Bea; K: `/keeper rules talents:3` in C2)

1. `/character create campaign:Beta`, name "Hal": the reply says "3) **Talents**, three special knacks"; the
   Archetype step's preview of any archetype says "Choose 3 talents."
2. On Hal: Pulp options says "Talents at creation: 3, set by campaign Beta" and its talents list cannot be changed.
3. On Hal: the Talents step lets three talents be chosen (one from each of three lists); with two, Review reports too
   few.
4. K: `/keeper rules talents:1` in C2. On Hal's Talents step, clear one list, then another: each removal is saved;
   with two held, the lists holding none are greyed ("To pick from an empty list, untick 2 first."); Review's line about too many
   talents (it stops Finish and names the talents held and how many to drop) goes once one is left.
   K: `/keeper rules talents:0`; Hal's last talent's list can still be cleared.
5. K: `/keeper rules talents:3` again; Hal takes three talents, finishes, and `/campaign join` Beta after K's
   invite: no note about talents. K: `/keeper rules talents:1`; with Hal active, `/pulp table table:random talents`
   rolls three.

### Joining with skills over the cap (A, K)

1. K: `/campaign create name:Gamma` in C3 (its cap is 80, and A is not invited to it). On a finished investigator
   "Ian" (`/character skill investigator:Ian`), set nine skills to 85 and Cthulhu Mythos to 85. In C3, `/campaign join
   investigator:Ian`: a request is sent, and the reply lists eight skills and "and 1 more", not Cthulhu Mythos. K opens
   the request in `/keeper panel` (**Review a join request…**): the same note; approve: the note again. The campaign
   history's join line names as many skills as fit in its 200 characters (eight when their names are short, fewer
   otherwise) and ends with the count of the rest.

## Pulp Cthulhu: one full session

Accounts: player A, a Keeper K, and player B with a finished standard 7e investigator. Rules basis:
docs/PULP.md (item numbers in brackets). Do the steps in order; each ends with what you should see.
Every Luck command shows a private confirmation with the arithmetic first; nothing changes until
**Confirm**, and **Cancel** changes nothing.

### 1. Create a Pulp hero (A, a channel not linked to a campaign)
1. `/character create ruleset:Pulp Cthulhu`, name "Ada", age 30.
   - [ ] The reply opens on the Archetype step itself (not the sheet) and says "Rules: **Pulp Cthulhu**"; the step menu's **Sheet** opens the editor, whose first row reads **Archetype**, **Roll**, **Talents**, **Occupation & skills**. (An age of 12 is refused with "between 15 and 90" [1.4].)
2. Choose **Adventurer** → **Adventurer, core DEX**.
   - [ ] "Adventurer (DEX)" is saved; the next button is **Roll characteristics now**.
   - [ ] Before rolling, the footer's `/character edit` opens this hero's characteristic controls. After rolling, the footer's `/character creation` opens Talents.
3. **Roll characteristics now**.
   - [ ] Each value is shown with its dice; DEX says "(1D6+13)×5 (core)" and is 70-95 [1.3]; Luck uses (2D6+6)×5 [1.5].
4. Back to **Archetype** and choose **Adventurer, core APP**.
   - [ ] The step says APP was not rolled as the core and that DEX was your core before; the button reads **Re-roll APP and DEX**.
5. Press it.
   - [ ] "APP re-rolled with (1D6+13)×5: x → **y**" and "DEX re-rolled with 3D6×5: …"; nothing else changes.
6. Sheet → **Pulp options**: set "Talents at creation" to 3, then back to 2.
   - [ ] "Talents at creation: 2 → **3**", then "3 → **2**" [1.20]. The low-pulp switch is there too [1.19].
7. **Talents**: pick one talent from Physical, then **Roll randomly (1 left)**.
   - [ ] "Chosen: **2 of 2**"; the rolled talent is never the one already chosen [1.8]; the button now reads "(0 left)" and is disabled.

### 2. Finish the hero (A)
1. **Next: occupation** → choose a Pulp occupation (e.g. Pulp Archaeologist); make its choices; spend occupation, interest and archetype points (Skill points → Archetype points).
   - [ ] Three budgets are shown; archetype points go only to the archetype's skills [1.13].
   - [ ] With no Survival specialization, the archetype box lists Survival in one comment with any other families needing a kind. Add `Survival (Arctic): 20` on a new line, preview and save. Reopen the box and check that Survival has its own line and has left the hint.
   - [ ] **Review** works while points remain and turns blue at zero in every pool. After a restart, pressing it restores Skill points. Press the restored **Review** to continue.
2. **Review** → **Finish**.
   - [ ] The hero is ready. (Optional: a second hero finished with **Finish unchecked** first asks for a second click and says archetype, talents and skill points are not checked [FX15].)

### 3. Create a Pulp campaign (K, a new channel)
1. `/campaign create name:Masks`, then `/keeper rules ruleset:Pulp Cthulhu`.
   - [ ] The reply shows the Pulp settings and "Other rulesets: **not allowed**"; when the campaign started as standard 7e with Luck spending off, also "Luck spending on rolls is now **on**" [2.1].
2. `/campaign info`.
   - [ ] "Ruleset: Pulp Cthulhu"; no "Other rulesets allowed" line.

### 4. Join (A, then B)
1. A: `/campaign join investigator:Ada` in the campaign channel.
   - [ ] A request is made (or A joins at once if invited). No note when Ada took 2 talents.
2. B: `/campaign join` with the standard 7e investigator.
   - [ ] Refused: "… plays standard Call of Cthulhu 7e and this campaign plays Pulp Cthulhu", with what to do next.
3. K: `/keeper panel` → **Requests** → A's request → **Approve**.
   - [ ] Approved; A's hero is on the roster. (With `other_rulesets:True` and B joining, the request screen and the approval both show "plays standard Call of Cthulhu 7e in a Pulp Cthulhu campaign".)

### 5. /check with a talent die (A, campaign channel)
1. Add **Keen Vision**: `/pulp talent_add talent:Keen Vision kind:Pulp talent` (outside the campaign channel), then `/check spot_hidden` in the campaign channel.
   - [ ] Two tens dice and "🤖 Auto · **Keen Vision**: +1 bonus die, added by the bot."; `talents:False` rolls one die and says, under ✋ Manual, that the die was not added [1.8].
2. On a roll that can take Luck, press **Spend Luck**.
   - [ ] The prompt says spending Luck forfeits the improvement check [2.8].

### 6. Each /pulp spend (A, campaign channel)
- [ ] `/pulp scratch` at full HP is refused ("maximum hit points"); after K lowers HP, it shows "Luck L − 20 = …" and "HP h + 1D6 (at most max)", and **Confirm** posts the result publicly [2.2].
- [ ] `/pulp cheat_death` spends **every** Luck point; under 30 Luck it is refused [2.3].
- [ ] `/pulp shrug_fumble`: 10 Luck; the roll still fails [2.4].
- [ ] `/pulp sanity loss:8`: 16 Luck, the loss becomes 4; SAN drops by 4 (the post says old → new), and K can revert the SAN line from the Keeper Console history [2.5].
- [ ] `/pulp conscious round:1` → **Confirm** → the private message offers **Next round (2): 2 Luck** → press it → confirm → **Next round (3): 4 Luck** [2.6].
- [ ] `/pulp talent_luck` offers only talents with a Luck cost (e.g. Tough Guy 10).
- [ ] `/check brawl` until it fumbles: the result carries **Ignore the fumble (10 Luck)**; press it, **Confirm**: Luck −10, the outcome is posted, the roll's message says the fumble was ignored and the button is gone [2.4].
- [ ] `/check first aid` until it succeeds, with A's HP below the maximum: **Heal** posts the healing (4 on an Extreme success, else 1D4) and the button is gone; K's history lists it [2.15].
- [ ] `/pulp wound` for half A's maximum HP or more, staying above 0: the post carries **Roll CON**; **Roll CON** posts an ordinary CON check and the button then stops working [2.16].
- [ ] `/pulp cheat_death` → **Confirm**: the post says a Sanity roll follows and carries **Roll Sanity**; it posts a SAN check, which carries K's **Sanity loss** button [2.3].
- [ ] Give A **Psychic Power**, choose Divination and give it points; `/check divination` (success or failure): the result carries **Pay the cost (1D6 MP)**; press it: the dice and MP old → new are posted, the roll's message says the cost was paid, the button is gone, and K's history lists the MP change [4.4].
- [ ] With A's MP at 2 and HP 24, pay a Divination cost that rolls more than 2: nothing is taken, the post gives the cost, the 2 left and the part from HP, and carries **Roll CON (psychic cost)**; a passed CON roll posts MP 2 → 0 and HP down by the rest, K's history lists both with the roll's reason, Revert on the HP line restores it, and a second press says the cost was settled. With a Telekinesis amount of 15 the post also carries the wound's lines and **Roll CON** [4.4, p. 83].
- [ ] Declare Insane Skill Augmentation on a power and miss both targets despite passing the ordinary skill check. **Pay the cost** reports failure. If the cost needs CON, turning a failed CON into a pass with Luck or a push changes how the cost is paid. The power still fails.
- [ ] Roll a Divination cost of 6 with 2 MP. Restore 5 MP before **Roll CON**. The button leaves 1 MP, keeps HP unchanged and posts no CON roll. Repeat with MP lowered to 0 instead. A passed CON costs 6 HP.
- [ ] Again with MP 2, fail the CON roll: A is marked Unconscious, MP goes to 0, HP stay; `/rolls roll:<the Divination roll>` shows a Psychic cost line saying A passed out. A failed Divination check still carries **Pay the cost**, and its message says the power did not work and the cost is still owed [4.4, p. 83].
- [ ] `/check telekinesis` (with Telekinesis instead): **Pay the cost (enter MP)** opens a one-line form; `abc` is refused, `3` lowers MP by 3. A failed Clairvoyance check pushed: the pushed roll carries **Pay the cost (5 MP)** [4.4].
- [ ] Spend Luck on a check, delete the check's message before pressing the level: a correction naming the roll and its new result is posted in the channel.
- [ ] Every spend changes A's values (the same on A's sheet anywhere); the Keeper Console history lists it. The same spend in a channel outside C is refused, saying to use C's channel.
- [ ] Spent for nothing (lane Wn), each still allowed: with no roll for 30 minutes, `/pulp shrug_fumble` opens with "The bot finds no roll by …"; `/check brawl` until it succeeds, then `/pulp shrug_fumble`: "… was not a fumble"; until it fumbles: no warning. `/pulp conscious round:1` with no recent wound: "The bot holds no hit …"; after a `/pulp wound` of half the maximum, round 1 has no warning, and round 1 typed again after paying it says the bot believes round 2. `/pulp sanity loss:4` with no SAN roll warns, after a failed `/check SAN` it does not, a second time it says the loss was already reduced. `/pulp talent_luck talent:Master of Disguise` says the die goes on `/check declare:`. Each warning is the first line of the one confirmation; no second prompt. Repeat one with `/language` 简体中文 and once in a channel not linked to a campaign (no wound warning there; the round one after a round paid).
- [ ] `/pulp heal kind:First Aid` with no First Aid roll: A is healed and the post adds "The bot found no successful First Aid roll …"; after a successful `/check first aid` the post names that roll's **Heal** button instead. `/pulp heal kind:Natural healing` twice in C on one game day: the second post says it is the day's second; after K's **A day's rest** on `/keeper day`'s post, a natural heal says the rest already gave it. A `/check clairvoyance` without Psychic Power: the roll says the talent is missing, and K's history has "psychic skill rolled without the Psychic Power talent"; `/pulp talent_add` in C: the receipt says it is in the campaign's history.

### 7. Keeper Luck recovery (K)
1. A: `/pulp recover` in the campaign channel.
   - [ ] It points to `/keeper luck_recovery`.
2. K and an assistant open `/keeper luck_recovery` before K presses **Confirm**.
   - [ ] The assistant’s confirmation offers **Run it again** without changing Luck.
   - [ ] A hero marked Dead gets a reason and no roll. One public table, one row per living hero: the 1D100 against Luck, 2D10+10 or 1D10+5, and Luck never above 99 [2.9]. Pressing **Confirm** again changes nothing.
3. K: `/keeper luck_recovery` again at once.
   - [ ] The prompt first says when (in your own time zone) and by whom the last recovery was made, and the button reads **Run it again**; pressing it rolls again. In the history screen a recovery line can be reverted, and Luck goes back.
4. K: a standard 7e campaign with B playing: `/keeper rules luck_spending:False`, then `/keeper luck_recovery`; then `luck_spending:True` and `/keeper luck_recovery` → **Confirm**.
   - [ ] Off: refused, naming the Luck spending rule (KRB p. 99). On: `/keeper rules` names the recovery; the table says standard 7e, each row 1D100 against Luck and either +1D10 or "no gain", never above 99.

### Other checks
- [ ] `/pulp wound damage:<n>` names dead / dying / unconscious / CON roll / just hurt and lowers HP (never below 0); by A in the campaign channel it is posted and K's history lists it; with `apply:False` it changes nothing and is private; used by K in the campaign channel it says it shows your own hero and changes nothing [2.16].
- [ ] `/pulp heal kind:First Aid` saves the new HP (never above the maximum), in the campaign channel too (posted, in the history); at the maximum it says nothing changed [2.15].
- [ ] `/pulp table` posts each table publicly; "Random talents" rolls the active hero's number of talents and never one it holds.
- [ ] `/pulp reference` shows each topic in English, 简体中文 and bilingual without being cut off.
- [ ] Account B gets a polite "standard Call of Cthulhu 7e investigator" refusal for every `/pulp` command except `table`, `reference` and `recover` (which rolls the standard 7e Luck recovery: +1D10 or no gain).
- [ ] Set `COC_DEFAULT_RULESET=nonsense` and start the bot: it exits at once naming `coc7e` and `pulp`.

### Talents: the two tags (A, a channel not linked to a campaign)
Every line that shows a talent's effect starts with 🤖 Auto (the bot did it) or ✋ Manual (yours to apply).
1. Add **Night Vision**, **Hardened**, **Resilient** and **Tough Guy** (`/pulp talent_add`), and an insane talent: `/pulp talent_add talent:Insane strength kind:Insane talent`.
2. `/check spot_hidden` and `/check handgun`.
   - [ ] One ✋ Manual line per Night Vision part, each saying the bot did not apply it.
3. `/check STR` until one fails.
   - [ ] ✋ Manual lines for Insane strength: the bonus die (declare it with `/check declare:`) and the failure consequence; after a failure the consequence is in bold with ⚠️. No die was added.
4. `/check SAN`.
   - [ ] ✋ Manual lines for Hardened and for Resilient (pointing to `/pulp sanity`).
5. `/pulp sanity loss:6 resilient:2` → **Confirm**.
   - [ ] 🤖 Auto line for Resilient's points; 🤖 Auto line "The bot subtracts the remaining loss from SAN: old → new".
6. `/pulp talent_luck talent:Tough Guy`.
   - [ ] The prompt: 🤖 Auto "the bot takes the Luck", then "Then yours to apply:" and a ✋ Manual line (take up to 5 off the damage before `/pulp wound`). The public post has both lines.
   - [ ] `/pulp talent_luck talent:resilient` is refused and names `/pulp sanity`.
7. `/pulp wound damage:8`.
   - [ ] With Insane constitution, HP waits for the choice. **Take it as it is** takes 8. On a fresh hit, **Roll CON** takes 4 on success or 8 on failure and reports the 1D3 rounds on failure. Try a Keeper press too.
   - [ ] With `apply:False`, **Roll CON** leaves HP alone. **Apply** takes 4 on success or 8 on failure, once. In a campaign only the Keeper can apply the 8.
8. `/pulp talents` and `/character view`.
   - [ ] Each talent listed part by part, each part with its tag (or "Creation") and its command; on the sheet each talent shows 🤖 and/or ✋.
9. Repeat 2 and 6 with `/language` set to 简体中文 and to bilingual.
   - [ ] Every talent line still starts with a tag (Chinese: 🤖 自动 / ✋ 手动; talent texts stay in English).

### Talents: declare before the roll, apply after it (A, a channel not linked to a campaign)
1. Add **Power Lifter**, **Scary**, **Master of Disguise**, **Sharp Witted** and the insane talent **Insane strength**. Note A's Luck.
2. `/check STR` until one fails.
   - [ ] Under the result: the 🍀 Luck button and a ✋ **Power Lifter: a bonus die** button; the Power Lifter line says to press its button if it applies; the Insane strength line names `/check declare:`.
   - [ ] Press **Power Lifter**: the message now shows a new roll number with one more tens die, a 🤖 Auto line "applied after the roll by @A … replaces roll #N", and no Power Lifter button.
   - [ ] `/rolls`: the first roll is marked "replaced by #…"; `/rolls roll:<new>` has a Talents field naming the roll it replaces.
   - [ ] B presses a talent button on A's roll: "Only the player who rolled…", nothing changes.
3. `/check STR declare:` and pick **Insane strength: a bonus die (before the roll)**.
   - [ ] The roll has a bonus die. Failure shows rolled 1D3 plus damage bonus and the breakage option. In a campaign only K can apply the injury. Rescuing the failure with Luck clears the line and button.
4. `/check disguise declare:` and pick **Master of Disguise: a bonus die (10 Luck, before the roll)**.
   - [ ] A's Luck is 10 lower; the line says "10 Luck paid"; `/rolls roll:<id>` says no improvement check, naming Master of Disguise.
   - [ ] With less than 10 Luck: refused, nothing rolled, Luck unchanged.
5. `/check intimidate difficulty:Hard` and `/check intimidate` (Regular): no Scary button under either result, and Scary's line says it works only when named before the roll in `/check declare:`. `/check STR` until one fails, then spend Luck on it first: the updated result has no Power Lifter button left (Luck spent ends applying talents).
   - [ ] `/check intimidate declare:scary` (Regular): rolled with a bonus die, a 🤖 Auto "declared before the roll" line, nobody asked. `/check intimidate difficulty:Hard declare:scary`: refused, listing `scary:intimidate:easier` and `scary:intimidate:bonus_die` (no campaign: the player names it); with `declare:scary:intimidate:easier` it rolls at Regular.
6. `/check INT` adds Sharp Witted's die (🤖 Auto); `/check idea` shows no Sharp Witted line and adds no die.
7. Wait 30 minutes after a roll (or restart the bot) and press a talent button: the bot says privately that the buttons no longer work (their time is up, or the bot restarted) and takes them off the post (or, if a button under the roll was pressed meanwhile, the bot refuses: within 30 minutes of the roll only); nothing changes.

### Talents: costs, who applies, more surfaces (A and K; a campaign channel C and a channel not linked to one)
1. Away from C: add **Tough Guy**, **Hardened**, **Resilient**, **Resourceful**, **Psychic Power** and the insane talents **Insane recall**, **Insane language**, **Insane sense of direction** and **Insane strength**.
2. `/pulp wound damage:8` and `/pulp talents`.
   - [ ] Tough Guy's damage line says "Costs 10 Luck: `/pulp talent_luck`"; after `/pulp talent_luck talent:Tough Guy` the public receipt's line does not repeat the cost.
   - [ ] `/pulp talents` with every talent held: each message after the first starts with a talent's heading (• …), never with a part line.
3. `/check history` (a skill) until one fails, then spend Luck on a failed Insane strength roll that Luck can rescue.
   - [ ] Insane recall's ✋ line is under the History roll; Insane recall's failure line is in bold after the failure.
   - [ ] After the Luck spend turns the STR roll into a success, the updated message has no bold ⚠️ failure line.
4. `/check Luck declare:` and pick **Insane sense of direction: no change to the dice (before the roll)**.
   - [ ] The dice are unchanged; a ✋ "declared before the roll and recorded" line; on a failure a ✋ ⚠️ line for the Keeper.
   - [ ] `/check` on a language with Insane language held: its line says the bot does not change the target, to compare with 75 and to declare it.
5. `/pulp sanity loss:4 resilient:2`: the prompt and the post show a ✋ line for Hardened.
6. `/pulp talent_luck talent:Insane strength`: "Insane strength has no fixed Luck cost." (not "does not have").
7. `/pulp table table:Insane talent` and `/pulp table table:Random talents`: each talent shown part by part, each part with 🤖 / ✋ (or "Creation"), no untagged summary.
8. In C (A joined, Pulp rules): `/check SAN` shows Resilient's line ending "In a campaign the Keeper changes SAN"; away from C it ends "Change SAN on your sheet yourself."
9. In C, with A's SAN 95 (K sets it), POW 95 and Mythos 0: `/pulp talent_add talent:Mythos Knowledge kind:Pulp talent`.
   - [ ] The receipt says "current SAN 95 → 89"; `/check SAN` in C rolls against 89.
   - [ ] If the day began at 95, losing 18 after the award leaves the day's threshold at 19.
10. K opens A's detail in the Keeper Console after a Tough Guy spend and a Resilient Sanity spend: each history line names the talent after 🤖 Auto.

### Talents: one button per part, the consequences, names (A and K; a campaign channel C, and a channel not linked to one)
1. Away from C: add **Beady Eye**, **Night Vision**, **Master of Disguise**, **Power Lifter** and the insane talents **Insane language**, **Insane strength** and **Insane vision**; set Spot Hidden 60.
2. `/check handgun bonus_penalty:-2`: three buttons, **Beady Eye (small target): one penalty die fewer**, **Beady Eye (into a melee): …** and **Night Vision (shooting in the dark): …**; `/check handgun declare:` lists the three by the same names; after pressing a Beady Eye one, `/rolls roll:<new>` names the part, each row starting with 🤖 / ✋.
3. Use `/check language_foreign declare:` and pick **Insane language**. The target is 75. A Regular failure rolls 1D6 days. Spend Luck to reach 75 and check that the duration disappears.
4. `/pulp talent_luck talent:Insane strength` and `/pulp talent_luck talent:insane_strength` both say it has no fixed Luck cost; `/pulp talent_remove talent:Power Lifter` (by its name) removes it.
5. `/language` 简体中文, then `/check disguise declare:power_lifter` (removed in step 4, so not held): the refusal says, in Chinese, that the talent is not held. A 200-character made-up `declare:` value is repeated cut short. `/language` English again.
6. Private `/check spot_hidden difficulty:Hard hidden:true`, then Spend Luck → Cancel, then press **Night Vision (spotting in the dark)**: the message shows the new roll with no "Cancelled" text left above it.
7. In C (A joined, Pulp rules): `/check STR declare:` Insane strength until one fails and leave it; then again until one fails that Luck can turn, and spend the Luck; then `/check spot_hidden difficulty:Hard declare:insane_vision` until one fails at Hard but would meet Regular, and press **Night Vision (spotting in the dark)**. Every message is posted in C, where K sees it:
   - [ ] the STR failure shows the rolled injury, the alternative and the Keeper's Apply button.
   - [ ] the STR roll turned by Luck names Insane strength and gives no consequence;
   - [ ] the Spot Hidden roll's message becomes the new roll, naming Night Vision after 🤖, with no consequence.
   (The Keeper's history line for a private roll is now made only from rolls stored private before, so it is checked by the automated tests, not here.)
8. In C, K with a personal Pulp hero holding Master of Disguise and Resilient: `/check disguise declare:` does not list Master of Disguise; `/check SAN` says "Change SAN on your sheet yourself." A Pulp hero in a campaign under standard rules gets an empty `declare:` list.

### Talents: the Keeper picks the effect of Scary, Shadow and Handy (A the player and K the Keeper, two accounts; a campaign channel C and a channel not linked to one)
Follow the steps in order: each leaves things as the next one expects.
1. Away from C: A adds **Scary** and **Handy** (`/pulp talent_add kind:Pulp talent`); set Intimidate 50 and Mechanical Repair 40. A joins C (Pulp rules, public rolls, `talent_pick` left at the Keeper); K is C's Keeper.
2. In C, A types `/check intimidate difficulty:Hard declare:` and opens the list.
   - [ ] One Scary entry, "Scary: the Keeper picks the effect (before the roll)". With `difficulty` left at Regular the list shows only **Scary: a bonus die**.
3. A picks the Hard entry and sends. Nothing is rolled.
   - [ ] A public message in C (not "only you can see this"): A's hero and name, Scary, Intimidate, Hard, and that a Keeper picks; buttons **Keeper: the roll one difficulty level easier**, **Keeper: a bonus die**, **Roll without the talent**, **Cancel the request**. No **Roll with it** yet.
   - [ ] A presses a Keeper button: a private "Only a Keeper of this campaign can pick the effect"; the message is unchanged. K presses **Roll without the talent**: a private "Only the player who asked…".
4. K presses **Keeper: a bonus die**.
   - [ ] The message now says K picked a bonus die and A can roll with it; **Roll with it** appears. K presses **Keeper: the roll one difficulty level easier**: the pick changes.
5. A presses **Roll with it**.
   - [ ] The request becomes the roll's result, judged at Regular, with a 🤖 Auto "declared before the roll" line naming Scary and the roll one difficulty level easier; the Luck button is there when Luck can be spent on that roll (not, for one, on a critical success). Pressing anything left of the request gets "This request is closed"; `/rolls` shows one roll.
6. `/check intimidate difficulty:Hard bonus_penalty:1 declare:scary:intimidate:bonus_die` in C: a request again, saying one bonus die was asked for and that the effect named in `declare:` is not used. A presses **Cancel the request**: the message says it was withdrawn; `/rolls` still shows one roll.
7. In C, A sends `/check intimidate difficulty:Hard hidden:true declare:scary`.
   - [ ] Refused, seen only by A: rolls in C are open to the Keeper (use a private channel with the Keeper); no request, nothing rolled.
8. A request; then, away from C, A removes Scary (`/pulp talent_remove talent:Scary`); K picks; A presses **Roll with it**: refused privately (the hero does not have Scary), the request stays open. A presses **Roll without the talent**: the roll is made at Hard with no Scary line. Away from C, A adds Scary again (`/pulp talent_add talent:Scary kind:Pulp talent`).
9. Away from C, `/check intimidate difficulty:Hard hidden:true declare:scary`: refused, listing both effects (outside a campaign the player names it); with `declare:scary:intimidate:easier` it rolls privately at Regular, no request.
10. A request; K runs `/keeper channel link:False` in C; A presses **Roll without the talent**.
   - [ ] Nothing is rolled; A is told privately that the channel is no longer the table of the request's campaign; the request becomes a line saying it no longer applies, with no buttons. K runs `/keeper channel link:True` in C.
11. Restart after a request. K picks on the private copy. Check that the channel gets the player’s name, choice and **Roll with it**. Use it before the original 30 minutes are up. On another request wait past 30 minutes and verify that the press rolls nothing.
12. A and K set `/language` 简体中文, then bilingual: in each, a request, its buttons and its answers (a Keeper button pressed by A) are in that language, each language once per line. A cancels each request. Both set `/language` English again.
13. K sets `/keeper rules talent_pick:The player picks`: the reply shows "the player picks the effect"; `/check intimidate difficulty:Hard declare:scary` is refused listing both effects; the `declare:` list shows both. K sets `/keeper rules talent_pick:The Keeper picks` again.
14. K's own Pulp hero holding Scary, rolling in C: `declare:scary` at Hard is refused listing both effects (K names it), and `declare:scary:intimidate:easier` rolls with no request. Away from C, A's `declare:scary` at Hard: refused listing both.

### Table results carried through (A the player and K the Keeper, two accounts; Masks a Pulp campaign at #table C, and a channel not linked to one)
1. K in C: `/pulp table table:Failed casting investigator:` (the list shows C's participants) until Power surge comes up.
   - [ ] The post names A's hero, shows both 1D10, the possible radius in yards, the Sanity reminder and "Changes: POW +n, SAN -m". A pressing **Apply to <name>** is refused; K's press posts SAN old → new and POW old → new, and C's history lists both. A second press says it was used.
   - [ ] Repeat Power surge during a bout. Both numbers wait for K. **Still in the bout** gives only POW. On another result, **The bout is over** applies both changes.
2. K in C: `/pulp table table:Bout of madness (real time) investigator:<A's hero>`.
   - [ ] The rolled 1D10 rounds appear on the bout. **Add as condition** includes the duration except for Phobia or Mania, where the form asks for a name and the condition keeps that name alone.
3. A in the channel not linked to a campaign (a hero in no campaign): `/pulp table table:Bout of madness (summary)` until Battered.
   - [ ] The post names A's hero without the option; **Apply** (A only) halves the HP held at the bout roll and explains the fallback, shown privately; there is no condition button outside a campaign.
4. A: `/pulp table table:Insane talent`, then `table:Random talents`.
   - [ ] Each talent carries **Add <talent> to <name>**; A's press adds it as `/pulp talent_add` would (posted in C), K's press is refused.
5. A in C, holding Insane recall: `/check EDU declare:` Insane recall, failing.
   - [ ] The roll carries **Roll the bout (real time)** and **(summary)**; A's press is refused; K's press posts the bout about A's hero, takes 1 SAN (in the history) and removes the bout buttons from the roll.
### Talents suspended and Psychoanalysis (A and B players, K the Keeper; Masks a Pulp campaign at #table C; A's hero holding Tough Guy and Keen Vision, B's at SAN 40)
1. K in C: `/pulp table table:Bout of madness (real time) investigator:<A's hero>` until Amnesia.
   - [ ] The post says the talents are suspended for n rounds; the Console shows "Talents suspended (n rounds)". A's `/pulp talent_luck talent:tough_guy` is refused naming Amnesia; A's `/check Spot Hidden` adds no talent die and says why. B pressing **Talents return** is refused; A's press brings the talents back and the same two work again.
2. K in C: `/pulp table table:Bout of madness (summary) investigator:<A's hero>` until Amnesia.
   - [ ] The post carries **Crisis: Luck roll**; K's press is refused; A's press posts a Luck check: a failure says to try again after a rolled number of rounds and the button stays; a success brings the talents back.
3. A in C with Psychoanalysis: `/check Psychoanalysis` until a success, **Treat**, pick B's hero (with "Temporarily insane (n hours)" from an INT roll).
   - [ ] B's SAN rises by 1D3 in the post and in C's history, the condition now reads half the hours rounded up, and a second press says the roll was used. Then until a fumble: A's **Apply the fumble** is refused; K picks B's hero. If a bout may be running, K answers first. A running bout prevents the 1D6 SAN loss. Both answers count the treatment. A's next successful **Treat** of B's hero is refused in words.
### States a wound leaves (A and B players, K the Keeper; Masks a Pulp campaign at #table C; A's hero at 10 of 24 HP, 30+ Luck)
1. A in C: `/pulp wound damage:12`.
   - [ ] The post says the bot marks A's hero **Dying, Unconscious** and carries **Roll CON (dying)** and **Avoid death (all Luck)**; B pressing either is refused. A's `/character view` and K's Console show "🩸 **Dying, Unconscious**" beside HP, and an A `/check Spot Hidden` carries a line saying the hero is marked so (the roll stands). A presses **Roll CON (dying)**: on a success a post says the hero holds on, with the button again; on a failure it says the hero dies and the Console shows **Dead** in place of Dying.
2. Set A's hero back to dying (K reverts the Dead line, or `/keeper adjust` HP to 10 and A wounds again for 12). B in C rolls `/check First Aid` to a success and presses **Heal**.
   - [ ] The chooser lists A's hero first as "🩸 DYING · …"; picking it posts the healing with "is stabilised: no longer dying" and that Dying and Unconscious are no longer marked; the Console and A's sheet no longer show them.
   - [ ] Batch 14 S-4: A's own First Aid success while A's hero is marked Dying → **Heal** does not list A's hero (with nobody else hurt it says why); B's success still lists it.
3. K in C: `/keeper adjust investigator:<A's hero> hp:-30` from any HP, then `/adjust hp:+5` by A, then K reverts the +5 and the hit in History; finally A (not dying) runs `/pulp cheat_death`.
   - [ ] The first post marks **Dead**; the +5 post says Dead is still marked; after the hit is reverted the post says Dead is no longer marked (the hit was reverted). The Avoiding Certain Death confirmation starts by saying the hero is not dying and not dead and that confirming spends all their Luck for no effect on their state; Confirm still works.
### Standard 7e wounds and healing (A and B players, K the Keeper; Lamp a standard 7e campaign at #lamp; A's investigator at 12 of 12 HP, B's with First Aid and Medicine)

1. K: `/keeper adjust investigator:A hp:-3`: one line, no state (regular damage). K sets HP 12 again; `hp:-6` (half of 12): the post marks **Major Wound**, says prone and "6 or more", and carries **Roll CON** for A only; A presses it: a failure marks **Unconscious**; the sheets and the Console show the states beside HP, and A's next `/check` says A is marked.
2. K: `/keeper adjust investigator:A hp:-6` (to 0 with the Major Wound marked): **Dying, Unconscious** and **Roll CON (dying)** for A (no Avoid death). A presses it until it fails: **Dead** in place of Dying. K removes Dead and sets HP 12 again (and removes the other states); `hp:-13` marks Dead at once; `hp:-12` from 12 marks Major Wound and Dying.
3. From dying: B rolls `/check Medicine`, presses **Heal**, picks A: refused, First Aid first. B rolls `/check First Aid`, **Heal**, A (listed first, marked): HP 1, **Stabilised**, **Roll CON (hourly)** for A, and the post states the once and within-an-hour rules. K starts the next game day. A fails the hourly roll, returns to 0 HP and needs First Aid again. After stabilisation, a Regular Medicine success leaves A at 1 HP. Hard Medicine removes Stabilised and Unconscious and adds 1D3 HP.
4. K: `/keeper day`: the post carries **A day's rest** (B presses: Keepers only); K presses: each participant without a Major Wound below the maximum gets 1 HP, the others are listed with the reason; a second press is refused; the History shows each gain, and K reverts one.
5. K: `/keeper recovery` with A holding a Major Wound: **Roll recovery: A**; A presses, picks one bonus die: the CON roll and its result (1D3, or 2D3 and the Major Wound gone; a fumble asks the Keeper for a lasting injury); a second press is refused. Adjust A to half the maximum: the Major Wound goes and the post says so. A hit that also loses 5 Sanity carries both sets of buttons on one post.

### Talents that ask for a choice (A, a channel not linked to a campaign, then a campaign channel C)
1. `/pulp talent_add talent:Psychic Power kind:Pulp talent`.
   - [ ] A private prompt follows the receipt with a menu of the five psychic skills; picking Telekinesis answers "**<name>**: Psychic Power: Telekinesis." `/pulp talents`, `/character view` and a `/check telekinesis` all show "Psychic Power: Telekinesis"; a `/check medium` shows no Psychic Power line.
2. `/pulp talent_add talent:Fast Load`, ignore the prompt, then `/pulp talents`.
   - [ ] Fast Load reads "(choice not made yet)" on the list and the sheet, and its line shows on every firearm `/check`. The menu under `/pulp talents` offers it first ("Not chosen yet"); choosing Handgun leaves its line on `/check handgun` only, not on `/check rifle_shotgun`.
3. In C: `/pulp talent_add talent:Gadget` and type "a pocket ray gun" in the form; then change it from the `/pulp talents` menu; add **Lore** and pick Dream, or type a name.
   - [ ] Each choice is posted in C, and the Keeper Console history shows "talent choice: Gadget → Gadget: a pocket ray gun" and the change after it. On a new Pulp draft's Talents step, picking Fast Load asks for the firearm at once and a **Talent choices…** button appears.

### The rest of the sheet: backstory, story, gear, weapons, money (A the player and K the Keeper, two accounts; Masks a campaign at #table C with A's finished investigator Ada and another player's investigator)
1. A, `/character edit investigator:Ada` → **Story & gear** (fourth row): the Backstory page with the ten boxes and **Who they are**, **Places & things**, **Scars & fears**, **The Mythos**. Fill a box in each form, one with two paragraphs.
   - [ ] Each form shows two or three boxes; after saving, the page shows the text with its line breaks and "n of 10 boxes filled".
2. **Story & gear** page: **My story**, **Gear**, **Portrait & pronouns** (an https image link and "she/her"), **Money** (the boxes are blank, their hints show the amounts from Credit Rating; type `$45` as cash).
   - [ ] The page shows the story, gear and pronouns; the portrait appears as the picture of every page and of the sheet. A link starting `ftp://` is refused and nothing is saved.
   - [ ] **Sheet**: the Money field shows "Cash: $45" and assets "(from Credit Rating)"; after `/character skill skill:Credit Rating value:60` the spending level and assets change, the cash stays $45; clearing the cash box brings "(from Credit Rating)" back.
3. **Weapons** → **Add weapon**: ".38 revolver", skill "Handgun", damage 1D10, range 15 yards, `1(3) / 6 / 100`; add three more (one with skill "Brawl", one with skill "Basket weaving", refused).
   - [ ] Each weapon shows Handgun's value with half and fifth; pick one → **Edit** opens it filled in, **Remove** takes it off. The sheet's first page shows the first three and "… and 1 more on the Story & gear page".
4. In C, A presses the same editor buttons and saves a form: it is saved there too (no "use the campaign channel"), and K's `/keeper panel` history for Ada shows nothing new. Ada's sheet lists "Fellow investigators: **Masks**: <the other investigator>".
5. K: `/keeper sheet investigator:Ada` in C: the private sheet has **Sheet**, **Backstory** and **Story & gear** buttons showing the same pages, with no editing buttons. On A's `/character view public:True`, K pressing a page button is told the panel is someone else's. `/character copy investigator:Ada`: the copy has the backstory, story, gear, portrait, money and weapons. Repeat 1-2 with `/language` 简体中文: labels and money lines are in Chinese.

### Experience packages (A the player and K the Keeper, two accounts; a campaign C, and no campaign)
1. A, a draft made for no campaign with age 22, occupation chosen → **Points** → **Experience package**: the six choices with ages, Sanity and points, and "A package needs the Keeper's agreement". Pick **Police experience**.
   - [ ] Refused: it needs age 25 or over and says to change the age in Edit basics. Set age 30, pick it again: "Taken", the Sanity line shows the 1D10 roll; going back and opening the screen shows the same roll; drop it (**No package**) and take Police again: the same roll, and SAN on the sheet is back up in between.
2. On the package screen, **Spend on this page**: 10 on Law; on the talking skills give points to Charm, Persuade and Fast Talk.
   - [ ] Nothing is saved for the third talking skill ("only 2 of these skills"); Accounting is not listed. Review shows "Package: n/60 used", an unspent note, the package field with the note and the backstory reminder, and **Scars & fears** opens the backstory form and comes back to Review. Finish asks to confirm the unspent points; the sheet (A's and K's `/keeper sheet`) shows "Experience package" with its note; `/character copy` keeps it.
3. K: `/keeper rules packages:False` in C (the summary says packages are not allowed). A joins C with the finished hero: refused with the reason. K sets `packages:True`; A joins: K's join line names the package. A new draft made for C while packages are off: the screen says C does not allow them and taking one is refused. Mythos: blank value, believer "yes" → Cthulhu Mythos 6-15 is set, SAN falls by it and the maximum by it; with `/language` 简体中文 the screen reads in Chinese.
### The sheet as a PDF (A the player and K the Keeper, two accounts; Masks a campaign at #table C with A's investigator Ada, finished, with weapons, story and ticks; a Pulp hero for A too)
- [ ] Overflow notes list headings in sheet order. Two shortened weapon names containing commas remain distinct, separated by **·** under one heading.
1. With `data/sheets/` empty: A, `/character pdf investigator:Ada`; then put Chaosium's two free form-fillable sheets there as `standard.pdf` and `pulp.pdf` and repeat (no restart needed).
   - [ ] First: a private message naming the missing file, its name and the folder, and nothing else. Then: a private reply with `Ada_Call-of-Cthulhu-7e.pdf` attached (the Pulp hero's ends `_Pulp-Cthulhu.pdf`); opened in a desktop PDF viewer it shows Ada's values, half and fifth, the named skills in their slots, ticks, the first three weapons, story, gear and money; the reply lists the skills with no line left (with their values), the fourth weapon and the portrait. In C, HP and Sanity are the campaign's.
2. K in C: `/keeper pdf investigator:Ada`; the other player tries the same; A runs `/character pdf` on the Pulp hero after setting `/language` 简体中文 and typing a Chinese residence.
   - [ ] K gets the same file privately; the other player is told only Keepers can. The Pulp file has the archetype and talents with their choices ("Psychic Power: Telekinesis"), the residence under the printed Residence label, and the reply (in Chinese) names the fields the font cannot draw; with a TrueType Chinese font saved as `data/sheets/cjk.ttf` the residence shows in that font and the reply no longer names it.
3. A finishes a new standard investigator and a new Pulp hero with no pronouns or birthplace, spends Luck on a roll with each, then runs `/character pdf` on each (once with `/language` 简体中文); then `/character edit`, Story & gear, Portrait & pronouns: sets starting Luck to 70.
   - [ ] The sheet shows "Luck 45 (started at 50)" after the spend (nothing extra before it); the PDF's Starting Luck box holds the Luck at Finish; the reply says "Left blank: Birthplace (…) · Pronouns (…)" with where each is set (in Chinese the second time), and `/keeper pdf` says the player sets them; after the correction the sheet and the PDF show 70, and a blank answer removes it.

### Batch 16, lane I: importing a filled-in sheet (A the player and K the Keeper, two accounts; Masks a Pulp campaign at #table C; the two blank sheets in `data/sheets/`; A's finished investigator Ada with weapons, a starred key connection, ticks and named skills, and a finished Pulp hero Bea with an archetype and talents)
1. A round trip: A, `/character pdf investigator:Ada`; save the file; `/character import` with it attached. Then the same with Bea's PDF, and once with `/language` 简体中文.
   - [ ] A private reply: "Ada (imported)" made as a new draft from the standard 7e sheet, saying A already has an Ada and nothing was overwritten, with the editor under it. Compare the two sheets (`/character view` on each, and the Backstory and Story & gear pages): characteristics, Luck, current HP/MP/SAN, every skill (the named ones too, and the own language's name), the weapons, the backstory with the same box starred, My story (without the marks or package line), gear, cash and assets. Bea's import has the archetype, its core and the talents with their choices. Review says "Imported from a … sheet" and lists its warnings (the points against the budgets once an occupation is set; the occupation's own notes).
   - [ ] Export a Pulp hero with standard Occultist. Import keeps the 9–65 range. A hand-filled Pulp sheet with Occultist takes the 10–80 entry and explains how to switch.
2. Open the saved PDF in a desktop viewer, change things, save, and import it: type 99 in Maximum HP; type "Basket weaving" with 33 on a custom line; tick Dying; type "Nonsense" in Talents (Pulp); type an occupation the bot does not know; raise Credit Rating out of the occupation's range on a copy with a known occupation; type a weapon "Zap gun".
   - [ ] The reply says Dying was saved and will apply on joining. It lists the skill, talent, occupation and weapon issues. Review lists those issues with the budget line, the Credit Rating line and "Maximum hit points: the sheet says 99, the bot works out …", each with a button that opens its screen. **Finish (N warnings)** is enabled.
3. Press **Finish (N warnings)**, then **Finish anyway**; join C with the finished investigator.
   - [ ] The first press only asks, naming how many and listing them (fix run FX15I); the second finishes ("finished as imported; N warnings stay with it"). `/keeper sheet` shows them as Keeper notes. The join reply and channel post name Dying and give the import warning count. K can remove Dying once on the Console. The skills ticked on the sheet are ticked now.
4. Refusals: attach a photo, a printed-to-PDF copy of the sheet, a password-protected copy, and a PDF over 8 MB.
   - [ ] Each is refused privately in words saying what is accepted; nothing is made.
5. A copy whose CON is 0: import, then Finish.
   - [ ] Review shows CON 0 as what stops Finish (❌), with no Finish button enabled.
6. Fix run FX15I: on a copy, type "Xenology" with 30 on a Science line; type 2 in current HP and 500 in CON; type 0 in STR; on a standard copy with Accountant, type 5 in Credit Rating. Import it; then, as B, `/check Science (Xenology)`.
   - [ ] The reply lists Xenology as not imported (a new skill); B's check is refused as unknown. Review lists STR 0 and "Current HP: the sheet had 2; Finish keeps it as typed"; after CON is entered as 55 and Finish, current HP is 2. The Credit Rating button opens Skill points showing Credit Rating 5 as points, and Edit one skill sets it to 40.
7. Fix run FX15I: export an investigator marked Dead with a Bow and arrows on its sheet; import it, Finish, join, and fire the bow twice.
   - [ ] The reply lists the story box's "Marks: Dead" line for the Keeper; the bow keeps a magazine of 1 (no count kept, no reload asked for).
### Combat: damage, armour, range and automatic fire (A and B players and K the Keeper, three accounts; Masks a Pulp campaign at #table C with both heroes, Lamp a standard 7e one; A's hero Ada with Handgun, Brawl and Submachine Gun skills)
1. A: in **Story & gear → Weapons** add ".38 revolver" (Handgun, 1D10, 15 yards, `1 / 6 / 100`), "Kitchen knife" (Brawl, 1D4+DB), "Club" (Brawl, 1D6+DB), "Tommy gun" (Submachine Gun, 1D10+2, `1 or burst / 30 / 96`); **Armour**: 1. In C, `/check Handgun` until a success.
   - [ ] The sheet and the Weapons page show "Armour: 1"; the roll carries **Roll damage: .38 revolver**; K pressing it is refused; A's press posts "1D10 [n] = **n**" and "Damage bonus: none"; a second press shows the same result privately.
2. A: `/check Brawl` to an Extreme success (or a Regular one), press both damage buttons; B (no weapon) `/check Brawl` to a success.
   - [ ] The knife shows the maximum, the maximum damage bonus and another 1D4 and says fighting back does not bring this; the club's button then answers privately that the damage for this attack was rolled with the Kitchen knife (sweep C: one attack, one damage); on a second roll the club shows the maxima only. B's roll offers **Roll damage: Unarmed** (1D3 + damage bonus). A weapon whose damage is "lots" shows it as typed with "roll it by hand".
3. K on A's handgun damage: **Armour** 2, then **Apply to…** Ada.
   - [ ] The post reads "· armour 2: **n** gets through"; the applied post takes 2 and Ada's own 1 off and shows the HP change and its states (a hit of half Ada's maximum or more offers **Roll CON**); a second **Apply** is refused. `/keeper adjust investigator:Ada hp:-2`, `/pulp wound damage:1` and the Console's Adjust each say "Ada wears armour 1".
4. A: `/check Handgun range:Long`, `range:Point-blank`, `range:Very long` (to an Extreme success that is not 01), and `/check Spot Hidden range:Long`.
   - [ ] Long requires Hard, point-blank adds a bonus die, very long requires Extreme and its damage is an ordinary 1D10 saying so; each post names the revolver's base range; Spot Hidden is refused.
5. A: `/check Submachine Gun bullets:12` (skill 47), `bullets:3`, then `bullets:40`; K: **Armour** 1 and **Apply to…** another participant. Repeat one with `/language` 简体中文.
   - [ ] Three volleys of 4 with 0, 1 and 2 penalty dice, each a roll in `/rolls`; hits and impales per volley, every bullet's damage, the total, "Ammo 30 → 18" and the Luck line (batch 15, lane L); the burst is one volley; 40 is refused. With armour each bullet shows what gets through; Apply writes one HP line per bullet in the History. A long post comes as several messages with nothing cut.
   - [ ] At skill 60 with 20 rounds, try `/check Submachine Gun bullets:12 targets:3 yards:6`. With no jam, expect three groups of four, penalties of 0, 1 and 2, and 2 rounds left. Apply two targets' hits to different heroes and leave a third on the post.
   - [ ] `/check Throw weapon:Shuriken shots:2` rolls twice without a rate penalty and spends two uses.

### Wounds, dying and healing: sweep W (A and B players and K the Keeper, three accounts; Masks a Pulp campaign at #table C with A's Ada at 24 HP, CON 55, Luck 50, and B's Erin; Lamp a standard 7e campaign with Luck spending on and A's Bob at 12 HP)

- [ ] K: `/keeper adjust` Ada `hp:5`, then `hp:-12`: Ada is dying. A alternates **Roll CON (dying)** and `/check CON` until one fails (Dead in place of Dying; the death post names **Blaze of Glory**, p. 69). On the roll's message A spends Luck to make it a success: a public line says the dying roll is now a success, Dead is lifted and Dying is back, with **Roll CON (dying)** again; the roll's own message says the same; K's history shows the reverts. Before Luck is spent the failed roll also offers **Push** if eligible. Repeat, but before the Luck, K hits Ada again (`hp:-30`): the Luck is refused in words and nothing is spent [Rolls the bot judges].
- [ ] In Lamp (first K: `/keeper rules luck_spending:True`, so Lamp's rolls offer Luck), the same with Bob (`hp:-12` from 12): Luck on a failed dying roll brings Dying back. Then First Aid stabilises Bob, **Roll CON (hourly)** fails (HP 1 → 0, dying again), and Luck on that roll brings the hit point and Stabilised back, with **Roll CON (hourly)** [Rolls the bot judges].
- [ ] K presses Ada's **Roll CON (dying)** for her (and, in Lamp, Bob's Major Wound **Roll CON**): the CON check is rolled at once, posted with a line saying K pressed it and that it is still the player's roll, with **Spend Luck…** and **Push**, and its outcome is applied; K pressing Spend Luck or Push is told only the roller can; A spends Luck on it and the outcome follows (B14 L-4). B pressing the same button is told only the player or a Keeper can [Rolls the bot judges].
- [ ] `/keeper check` Ada CON while she is dying: the concealed result says it is not counted as the dying roll and how to make it; a concealed skill success says no improvement tick was offered [Rolls the bot judges].
- [ ] Ada at 20 HP, K `hp:-12`: **Roll CON** fails; the failure's post carries **Stay conscious (Luck)**: confirm round 1 (1 Luck): Unconscious is lifted; the public post offers **Next round (2): 2 Luck** and **Falls unconscious**; A opens Next round and presses Cancel: the post's buttons still work; K presses **Falls unconscious**: Unconscious is back; pressed again it says the mark is already back. With Ada's Luck set below the next round's cost, **Next round** says she cannot pay and puts Unconscious back. `/pulp conscious 1` while Ada is awake and unmarked warns first that it buys nothing; while she is marked Unconscious (or Dying at 0) it lifts the mark. Pay round 1 again after a new failed roll, then K reverts the hit (its later lines first): **Next round** refuses and spends nothing [2.6].
- [ ] Ada at 3 HP, K `hp:-3`: Unconscious at 0, and the post carries **Stay conscious (Luck)** [2.6].
- [ ] Ada dying: B rolls Medicine to a success and picks Ada under **Heal**: refused (First Aid first). `/pulp heal natural` for Ada: refused. `/pulp scratch` for Ada: the confirmation says to ask the Keeper first. Mark Ada Dead: `/pulp heal natural` and `/pulp scratch` are refused, and Ada is not offered under **Heal** [2.15].
- [ ] Ada dying: B's First Aid fumbles (or fails when pushed): the roll says the dying patient cannot be saved (p. 66) and carries **Patient dies (Keeper)**; B pressing it is refused; K presses it, picks Ada: she is marked Dead, posted with **Avoid death** [2.17].
- [ ] Ada dying: B's First Aid succeeds and heals Ada: the post says she is stabilised and that a Sanity roll follows (0/1), with **Roll Sanity** for A. Then a second First Aid success on Ada with no hit since: **Heal** asks first (**Heal anyway** / Cancel). Luck on a First Aid roll whose **Heal** was given is refused [2.17, 2.15].
- [ ] In Lamp, Bob at 12: K `hp:-6` (Major Wound, **Roll CON**), then `hp:-1`: that post carries **Roll CON** too; rolling it on either post, the other then says the roll was made [Rolls the bot judges].
- [ ] Start insanity at 16 HP, then reduce HP to 12. Roll Battered on the summary table. **Apply to Ada** gives 8 HP without a wound check. Repeat with HP already at 7 and check that it stays at 7 [3.2, p. 76].
- [ ] K `/keeper rules ruleset:coc7e other_rulesets:True` while Ada is dying: the reply names Ada (Dying with no Major Wound) [7e marks].
- [ ] Batch 14 S-5: then the old Pulp dying post's **Roll CON (dying)** → the 7e dying roll (a success posts the 7e dying button; a failure marks Dead), as `/check CON` is read; its **Avoid death** refuses.
- [ ] `/adjust mp:-13` with 9 MP asks first. Paying takes 9 MP and deals 4 damage. Revert the one History line to restore both, then repeat and stop at 0 MP to leave HP unchanged.
6. Sweep C, opposed attacks. A: `/check Brawl opposed:True`; B answers **Roll against** with `Dodge`, then (new rolls) with `Brawl`; K answers one with a number (`40`).
   - [ ] Dodge: a tie of levels says B dodges, a tie goes to the one dodging, no damage buttons. Brawl: a tie says A hits (a tie goes to the attacker) and A gets **Roll damage**; B with the better level fights back and hits, and B's Extreme damage is an ordinary roll saying fighting back brings no extra damage. Two failures: no one is hit, no buttons. The number: the comparison asks **Dodged** / **Fought back**; B pressing is refused; K's press posts the judged outcome below. Brawl against Brawl, and Brawl against K's number, say "Assumed: A attacks (started the roll)"; K's **The other side attacked** removes the old buttons and posts the outcome again with B (or the number) attacking, the damage buttons moving to the new winner; a second press says it was already done. A `/check Handgun opposed:True` answered with Dodge names no winner, offers no damage, says the shot is the shooter's own `/check` and what B's Dodge gives as diving for cover. A rifle's Extreme damage post has no fighting-back note. Once more in 简体中文.
7. Sweep C, weapons. A adds "12-gauge shotgun" (Rifle/Shotgun, 4D6/2D6/1D6), "Crossbow" (Bow, 1D8+2), "Bullwhip" (Brawl, 1D3+½DB), "Garrote" (Brawl, 1D6+DB) and rolls each to an Extreme success.
   - [ ] Shotgun: 24, no extra roll, "impales: no (shotgun, from its name)". Crossbow: no damage bonus, the extra roll includes the +2. Whip: half the damage bonus. Garrote: impales. Each post has its "Assumed: …" line. Set the shotgun's impales to yes on its form: it then impales, saying "the weapon's setting on the sheet".
8. Sweep C, malfunction and ammo. A's revolver only for Handgun, set to `1 / 2 / 96`; `/check Handgun weapon:.38 revolver` until a natural 96 or higher, then until two hits.
   - [ ] The 96 says it is a malfunction for the .38 revolver: no Luck button, no Tick, no damage button (a Pulp hero's post carries only **Ignore the fumble (10 Luck)**: batch 15, lane L). Batch 15, lane A: the 96 takes no round; each later roll's own post, hit or miss, says "Ammo 2 → 1" then "1 → 0", and the next is refused with **Reload** (see the lane A section). `/check Submachine Gun bullets:24` at 47: volley 6 is "Critical (01)" (with `/keeper rules critical_max:5`, "Critical (01–05)"), not "cannot hit"; a 02 there misses and `/rolls` lists it as "Miss: a Critical was needed", never ✅. Batch 15: two Handgun weapons with malfunction 90 and 96: a 93 with the 90 one picked is its malfunction (no Luck, no Tick, no damage); with the 96 one picked it is an ordinary roll. A 96 at skill 98 with one revolver at 96: its post is headed FAILURE and `/rolls` says "Malfunction". A weapon with damage `special`, then Beady Eye applied, then its damage button again: "Ammo 3 → 2" once, on the first roll's post only, and the damage posts say nothing of ammo. A thrown weapon named "Throwing knives" impales.
9. Sweep C, pushes and talents. A: `/check Throw range:Long` to a failure; a Pulp hero with Keen Vision: `/check Spot Hidden opposed:True talents:False`.
   - [ ] No **Push** on the Throw. The opposed Spot Hidden is rolled without the talent die (its line says talent dice are off).
10. Sweep C, Tough Guy. B (a hero with Tough Guy) is hit by A's `/check Brawl` and its damage; B pays `/pulp talent_luck` Tough Guy; K **Apply to…** B. Then a second attack, applied the same way.
   - [ ] The chooser does not list Ada. The first applied post says Tough Guy took up to 5 off; the second hit goes in whole. Repeat with B using the receipt's **Enter the damage** first (5 off): K's Apply takes nothing more off (batch 15, lane T: the payment is used).
### Sweep O: occupation data and creation rules (A the player and K the Keeper, two accounts; Masks a Pulp campaign at #table C, and a channel not linked to one)
1. A, a standard 7e draft: on the Occupation step search `Dilettante`, then `Author`, `Big Game Hunter`, `Laborer` and `Private Investigator`.
   - [ ] Each finds its entry (Dilettante, Author, Big Game Hunter, `Laborer, Unskilled`) under the Handbook heading. The card shows "Also known as". `Unskilled Laborer` and `Unskilled` find `Laborer, Unskilled`. The entries' former names (`Amateur Art/Craft Enthusiast`, `Writer`, `Seafarers-Warship Seafarers`) still find them, and `/character occupation Criminal` lists all eleven criminal entries. A hero made earlier as the entry then named Private Investigator (key `private_investigator`) shows Agency Detective on the sheet and the PDF after a restart, unless the player had typed their own occupation. `Private Investigator` lists Private Investigator (Credit Rating 9–30) first and Agency Detective (20–45) second.
2. A: take Cult Leader (EDU 75, APP 55), then Sailor, Naval (DEX 65, STR 55).
   - [ ] Points show EDU×2 + APP×2 = 260; for the sailor EDU×2 + (DEX or STR)×2, 280 with DEX. Union Activist's card shows Credit Rating 5–30.
3. A: search Photographer and Pilot. Each asks which entry, including Photojournalist or Aviator (Classic). Pick Pilot, name **Boat** on its Pilot slot, finish the other choices and open Review.
   - [ ] The card's slot says "the occupation names: Aircraft"; Review shows "Pilot asks for Pilot (Aircraft); this hero has Pilot (Boat). A note for the Keeper." and Finish is not stopped; after Finish the sheet's Keeper notes keep that line.
4. A: take Occultist; in its "any one skill" group pick **Cthulhu Mythos**; give it 12 occupation points, then 10.
   - [ ] 12 is refused ("the most it may start at is 10"); 10 is saved; Review says it needs the Keeper's agreement; after Finish the sheet shows Cthulhu Mythos 10 and maximum Sanity 89.
5. A, a Pulp draft: archetype **Scholar**; on the experience package screen choose **Mythos experience**.
   - [ ] The form has no believer question ("Scholar: never a believer"); after it, current Sanity equals POW and maximum Sanity is 99 minus the Mythos. A Pulp Occultist with Cthulhu Mythos 10 on the elective and the Mythos package at 15 shows Mythos 25 at Review; with the package at 90, Review stops Finish saying 100 is above 99 and maximum Sanity would be -1. The Scholar's archetype preview lists its suggested traits.
6. A: preview **Cold Blooded**, **Mystic** and **Dreamer** with the hero's talents set to 0, 1 and 4 (Pulp options).
   - [ ] At 0 it says no talents and names no required or recommended talent; at 1 and 4 Cold Blooded says "Must include: Hardened" and no other talent line.
   - [ ] At 1 and 4 a Mystic requires Psychic Power. Review disables Finish until the Mystic has it, including on an imported draft with no psychic skills.
7. K: `/keeper rules talents:4` in C. A: `/character create campaign:Masks`, a Pulp draft, two talents, then Review.
   - [ ] Review says "2 of 4 pulp talents chosen." and Finish is stopped (the number is exact). K: `/keeper rules talents:0`: Review now stops Finish naming both talents and "drop 2".
8. A finishes a hero with two talents and joins Masks; K: `/keeper rules talents:1`.
   - [ ] The rules reply lists that hero with "(2)"; the hero keeps both talents.
9. A, a Pulp hero with Night Vision and Beady Eye and a Firearms (Air Rifle) skill: `/check Firearms (Air Rifle)` with one penalty die; with Outmaneuver, `/check Fighting (Bayonet)` for a hero holding it.
   - [ ] The air rifle roll offers Night Vision's shooting and both Beady Eye buttons, as a Handgun roll does; the bayonet roll shows the Outmaneuver reminder.
10. A (no points in it) and B: `/check Survival (Sea)`; then B sets Survival (Sea) 50 on their sheet and clears it; A rolls again each time.
   - [ ] A rolls at base 10 every time ("base"), whatever B's sheet holds; `/check Firearms (Bow Gun)` is still an unknown skill.
### Sweep K: the Keeper changes a sheet, self-help, rules announced, ending and renaming a campaign, the PDF (A the player and K the Keeper, two accounts; Masks a Pulp campaign at #table C with A's finished hero Ada; Lamp a standard 7e one)
1. K in C: `/keeper change investigator:Ada what:Cthulhu Mythos value:+10 reason:read the tome`; then `what:CON value:-20`, `what:Occult value:250`, `what:Luck value:+5`; then `quiet:True` once; then the Console: **Ada → Change sheet**, POW `+5`.
   - [ ] Each change is posted in C with what moved (Max SAN 99 → 89, and SAN lowered with a line saying why when it was above; Max HP and HP for CON; Max MP for POW) and "not reverted from History: run /keeper change again (it was n)"; Occult 250 and Luck are refused privately, nothing written; the quiet one is shown only to K; History shows "Keeper change: …" with the reason, with no Revert offered. Repeat one with `/language` 简体中文.
2. K in C: `/keeper development`; A presses Ada's button; then **Self-help with the key connection** (with Ada marked *Indefinitely insane* first, from a big Sanity loss), and on another hero **Self-help**; then A presses again; in Lamp the same with a standard investigator.
   - [ ] The opening post has the self-help line and the one-line Credit Rating and cash reminder (pp. 95-97). Each self-help post shows the roll (two results with the usual bonus die, three when K awards the second die for recovery in Masks), +1D10 in Masks and +1D6 in Lamp, or −1 with the revise line; a key-connection success removes *Indefinitely insane*; a second press is refused ("already had self-help"); **Skip self-help** is posted and removes the offer; another player pressing is told only that player or a Keeper can. History shows the SAN line (revertible) and the self-help line.
3. K: `/keeper rules critical_max:5 luck_spending:False`; then `/keeper rules` with no options.
   - [ ] K gets the whole profile privately; C gets one line "changed the rules of Masks: critical range 01-01 → 01-05; Luck spending on → off"; the second command posts nothing.
4. K: `/campaign create name:Pulpy ruleset:Pulp Cthulhu` in a new channel; `/keeper rename name:Masks of Nyarlathotep` in C; `/keeper end` in Pulpy (Cancel), then in C (Confirm); then `/keeper panel campaign:<Masks' number>`; then A joins Ada to a new campaign made in C.
   - [ ] Pulpy's reply says Pulp Cthulhu and `/keeper rules` there shows Luck spending on. The rename is posted. The end prompt names how many investigators it releases and who; after Confirm C gets "ended the campaign" and the panel by number still shows the roster and History; the new campaign can link C and Ada can join it.
5. A standard investigator with the Police package, POW 75: finish, then change POW to 85; `/character pdf`; in C, K presses **Sanity loss** on a SAN roll of that investigator; Ada with ticks on Anthropology and Listen at their base values and 6 Sanity lost today: `/keeper pdf investigator:Ada`.
   - [ ] The PDF's starting Sanity stays the value at Finish; My Story begins "Experience package: Police experience. Seeing a corpse costs no Sanity."; the Sanity-loss form shows that line above the boxes; Ada's PDF ticks both skills (Anthropology on a custom line) and its Insane box holds the day's number the Console shows (rounded up), not a fifth of current Sanity rounded down.
11. Sweep D, the weapons list. A: **Story & gear → Weapons → Pick from list**; browse **Handguns**, **Next** and **Previous**, pick ".38 or 9mm revolver", **Add to sheet**; **Search** `thomp`, then `zzz`, then **Clear search**; add a "Crossbow"; on a standard 7e investigator pick ".38 automatic". Then pick the crossbow and **Edit** it, change nothing, save. Repeat the browsing with `/language` 简体中文.
   - [ ] The card shows the skill, damage, range, attacks, ammo, malfunction, impales and damage bonus, the books' pages and era; after adding, the weapons page shows the revolver with every field and selected, and **Edit** opens it filled in. "thomp" finds the Thompson; "zzz" says nothing matches and points to Add weapon. The 7e investigator's card says the Keeper Rulebook's values apply (ammo 8). Saving the crossbow's form keeps attacks "1/2", ammo 1, malfunction 96. In Chinese the names, kinds and card are Chinese and adding writes the Chinese name.
12. Sweep D, several shots. A (revolver from the list, ammo 6): `/check Handgun shots:3`, then `shots:4`; `shots:2 bullets:3`; with the revolver's malfunction set to 96, `shots:3` until a 96 comes up; with the 12-gauge (2 barrels) from the list `/check Rifle/Shotgun shots:2`, answered **One target**; a hero with Rapid Fire `/check Handgun shots:2`.
   - [ ] One post: three shots, each a roll in `/rolls` with one penalty die, each hit's own damage, "Ammo 6 → 3", the Luck line, a Tick when one earns it, Armour and Apply for K. 4 is refused naming "at most 3" and nothing is rolled; shots with bullets is refused. The 96 says malfunction and the shots after it are not fired. The shotgun's two shots have no penalty die. Rapid Fire's post says no penalty die.
13. Sweep D, Heavy Hitter and Insane brutality. A hero with both: `/check Brawl` to a success, `/pulp talent_luck` Heavy Hitter, then **Roll damage**; a second success without paying.
   - [ ] The roll's Insane brutality line no longer says to roll by hand. The first damage shows "Heavy Hitter 1D4 [n]" in the sum and its own line, and the Insane brutality line with both rolls and the higher kept; Apply uses the kept total. The second shows no Heavy Hitter die (the payment was used).
14. Sweep D, Luck on a tied Extreme. A (Pulp): `/check Brawl opposed:True`; B answers with `Dodge`, both to an Extreme success (retry until it happens); then the same with B answering `Brawl`.
   - [ ] Below the dodge's comparison: "Both sides hold an Extreme success…" offering A the Luck to 01, with a button; B pressing it is refused; A's press posts the comparison again saying A broke the tie and hits, with damage buttons. Against Brawl the offer goes to B; after B's spend, A's old damage button says that side no longer wins.
15. Sweep D, Tough Guy's receipt after Apply. B pays Tough Guy; K **Apply to…** B for A's hit; then B presses the receipt's **Enter the damage** and types the hit.
   - [ ] When the Apply took all 5, the receipt says nothing is left of the payment and enters nothing; after a hit of 2 its form offers at most 3 (batch 15, lane T).

### Sweep P: the rest of character creation (A the player and K the Keeper, two accounts; Masks a Pulp campaign at #table C, Lamp a standard 7e one at #lamp, and a channel not linked to one)
1. A, a standard 7e draft with POW 15 and occupation Accountant: take **Mythos experience** at 15 as a believer, then open Review; then a basic draft with CON 0 and **Finish**.
   - [ ] Review's first stop is "Starting Sanity is 0 …" with **Fix Sanity** (to the package screen); Finish refuses with the same words; the basic draft refuses "CON is 0 …".
2. A: give an already finished investigator Sanity 0 on the personal sheet, then join Lamp.
   - [ ] The join reply and the channel's join post say it has Sanity 0 and the bot marks *Permanently insane*; the Console shows the condition.
3. A, a draft: type Cthulhu Mythos 5 with **Skill**, choose Accountant, take Mythos experience at 12, then choose **No package**.
   - [ ] The reply says Cthulhu Mythos is back to the 5 entered by hand; the sheet shows 5.
4. A, Police Detective: take Police experience, spend 60 on Law, then choose Medical experience.
   - [ ] The screen says it discards "the 60 package points already spent: Law 60" with **Discard them and go on** and **Keep the package**; Keep leaves Law 60, Discard takes Medical.
5. A, Mythos experience as a believer (POW 45, Mythos 12): type SAN 40 on **HP·MP·SAN**, switch to Police, then drop the package.
   - [ ] Sanity is POW less the Police roll after the switch and 45 after the drop, never 52.
6. A: choose Author [Pulp] on a Pulp draft, then change the occupation in **Bio** to Sky pirate; open Review, the sheet and `/character pdf`. Then a draft whose Bio says "Private eye (ex-army)": choose Antiquarian.
   - [ ] Review, the sheet and the PDF read "Sky pirate (rules: Author [Pulp])"; the second keeps "Private eye (ex-army)" and the reply says the title stays and the rules are Antiquarian's. With `/language` 简体中文 a draft with no title of its own shows the occupation's Chinese name.
7. A: `/character skill skill:Language (Own) (English)`, then `/character skill skill:Language (English) value:55`; then `/check Language (Own)` and `/check Language(Own)`.
   - [ ] The second is refused, pointing to Language (Own); both checks roll the same skill and value.
8. A: add a Crossbow with the last box `1/2 ; 1 ; 00`, then a Thompson with `1 or Full auto ; 20/30 ; 96`; open each one's edit form; try `1/6/100`.
   - [ ] The crossbow shows attacks 1/2, ammo 1, malfunction 100; the Thompson keeps its attacks and magazine as typed; each edit form shows the box as saved; `1/6/100` is refused saying to use `;`. A weapon saved before this change shows its parts as before.
9. A: fill two backstory boxes, mark **Significant people** as the key connection in the Backstory page's menu; open Review before and after; get the PDF.
   - [ ] Before marking, Review notes "No key connection marked yet" (Finish not stopped); after, the page stars the box and names it, the note is gone, and the PDF's box starts with "* ".
10. K: `/keeper rules low_hp:true` in C. A: `/character create campaign:Masks`, a Pulp hero, Review, Finish.
   - [ ] The rules reply lists finished heroes in Masks that keep their own hit points; Review says Finish sets maximum HP to (CON+SIZ)/10; the finished hero has it. K: `/keeper low_hp investigator:<a finished hero> on:true` in #table: the post shows maximum and current HP before and after, the History has the line, and a second run is refused as already set.
11. A, a standard 7e draft: **Point buy**, then **Quick fire**; a Pulp draft with an archetype: **Quick fire**.
   - [ ] Point buy prefills 460 shared out; a total of 490 or a value of 95 is refused in words with Save disabled; 455 saves and says 5 were not used; SIZ 30 is a note. Quick fire refuses a second 80; the Pulp form needs the core at 90; a Pulp draft offers no Point buy.
12. Batch fifteen C. A, the Pulp draft of step 11 with its quick-fire characteristics saved: occupation Athlete, then the Skill points step.
   - [ ] The first button is **Quick-fire values** (no **Type occupation points**, no formula menu); the balance says which of 80, 70, 70, 60, 60, 50, 50, 50, 40 are still to give and "Five other skills at +20".
   - [ ] **Quick-fire values**: Climb 80, a second skill 80 → refused in words, Save off. The eight skills and Credit Rating with the nine values → saved, the sheet shows those values; **Type occupation points** is gone and **Edit one skill** with occupation points is refused, naming the form.
   - [ ] **Type interest points**: Dodge 30 refused; Dodge, Stealth, Listen, Psychology, Spot Hidden 20 each saved; Review has no line about either; Finish works.
   - [ ] A second draft the same way, occupation Hobo: Credit Rating 5 and the eight values plain → Review says 35 are still to share; one skill +35 above its value → the line goes.
   - [ ] The occupation list's card for another occupation says "Quick-fire values cleared: …" and its button "… clear the quick-fire values"; taking it clears them.
   - [ ] A Pulp draft with rolled characteristics shows **Type occupation points** as before.
   - [ ] Fix FX15C. Occupation Professor with EDU 80: the seven other values and Credit Rating 40 placed, Language (Own) left as it is → one value stays unused. Language (Own) 70 or 80 → Save disabled, with the base and value shown. On an older draft with that placement, Review suggests moving it and Finish still works. Gangster Boss: Credit Rating 40 → refused at the step in Review's words (60-95). A draft on the array that already holds formula occupation points shows **Type occupation points** and **Use the quick-fire values: clears the points placed**; pressing it clears those points and shows **Quick-fire values**.
   - [ ] Fix FX15X. That draft before the switch: **Type occupation points** Credit Rating 35 → 40 → still **Type occupation points** and the switch (no quick-fire step). `/character import` of the sheet PDF of a finished quick-fire Athlete and of a standard Accountant: the reply, the editor, Review and Finish all work; the Athlete has one line saying its values were not checked and no "too many"/"not given" or +20 line; a ticked custom skill line says it was ticked, and after adding a skill of that name in Skill points Finish leaves it ticked.
12. A, a Pulp draft: on the Archetype step preview each of the 22 archetypes (also with `/language` 简体中文).
   - [ ] Every preview has a **Suggested traits** field listing that archetype's traits (Adventurer: easily bored, tenacious, glory hunter, egotistical), and nothing is cut off.

### Batch 14, lane D: weapon prices, Telekinesis armour, a new key connection, the Farmer's wagon (A the player; Masks a Pulp campaign at #table C, Lamp a standard 7e one at #lamp)

- [ ] A's Pulp hero, weapons page, **Pick from list**, the Thompson: the card says $225, 1930s, Pulp Cthulhu p. 260. A's standard 7e investigator, the same weapon: $200+, 1920s, Keeper Rulebook p. 404; the chainsaw: no 1920s price.
- [ ] A's Pulp hero with Psychic Power and Telekinesis: a failed `/check Telekinesis` carries **Push** and one line that the armour use is not pushed; a success has no such line.
- [ ] A's finished standard 7e investigator in Lamp, Backstory page, no key connection marked: marking one adds the line on how a lost one is replaced (Keeper Rulebook p. 169); a Pulp hero in Masks gets no line.
- [ ] Creation, occupation Farmer: the card's notes have the wagon line (Drive Auto stands for it).
### Batch fourteen, lane L: Luck outside combat (A the player and K the Keeper, two accounts; Masks a Pulp campaign at #table C with A's Ada (Psychic Power, Divination 50, Language (French) 70 and the insane talent Insane language); Lamp a standard 7e campaign at #lamp with A's Bob at 12 HP, CON 55, Luck 50)
1. K: `/keeper rules luck_spending:False` in Lamp; K `/keeper adjust investigator:Bob hp:-6`; A presses **Roll CON** until it fails; A: `/pulp conscious round:1` in #lamp.
   - [ ] The failure's post has no **Stay conscious (Luck)**; the command says staying conscious comes with Luck spending (Keeper Rulebook p. 125) and names `/keeper rules luck_spending:True`; nothing is spent.
2. K turns Luck spending on; Bob at 12 HP again, K `hp:-6`, A's **Roll CON** fails.
   - [ ] The post carries **Stay conscious (Luck)** and the either/or line; round 1 costs 1 and lifts Unconscious; **Next round (2)** and **Falls unconscious** work as in Pulp. Bob at 3 HP, `hp:-3`: the knock-out post carries **Stay conscious (Luck)**.
3. Bob with a Major Wound above 0: K `/keeper recovery`; K presses **Roll recovery: Bob**, no extra dice; make it fail.
   - [ ] The CON roll is posted with **Spend Luck…** for A; K cannot spend it; A buys a Regular success: a public line says the healing follows (1D3, HP old → new) and History has the recovery and the Luck line. Again on a new post, then K `hp:-1` before A presses Spend Luck: refused in words, nothing spent.
4. Ada: `/check Divination`, **Pay the cost** with MP 2 (a cost over 2), **Roll CON** fails.
   - [ ] Unconscious is marked; the CON roll carries **Spend Luck…** and **Push** (batch 15 J-1); A buys a success: Unconscious goes, the rest of the cost comes off HP with the wound's lines, and `/rolls roll:<the Divination roll>` says passed.
5. Ada: `/check Language (French) declare:` Insane language, rolled 78 with 5 Luck.
   - [ ] Spend Luck offers Regular for 3 (to 75); after it, the talent's line says 75 meets Regular.
   - [ ] (fix run FX14L, FL-7) The Luck prompt says "rolled 78 vs 75" and names the sheet's 70 as not the price basis.
8. (fix run FX14L) Bob's week's recovery roll fails: its post has no **Push** and one line saying so.
   - [ ] Right after K rolled a bout for Ada, K `/keeper adjust hp:-3 san:-2 quiet:True` in another channel: the question and **Still in the bout** stay private to K; HP 24 → 21, SAN unchanged, the post names SAN -2 as not entered.
6. Ada: `/check Library Use` until it rolls 100, then `/pulp shrug_fumble`; `/check SAN` until it succeeds, then `/pulp sanity loss:4`.
   - [ ] Both are refused in words with the page and nothing is spent; after `/check Brawl` fumbles, `/pulp shrug_fumble` opens its confirmation; `/pulp sanity loss:4 halve:False` with Resilient still opens.
7. After a **Roll INT** for a Sanity loss of 5 or more: `/rolls roll:<that INT roll>`.
   - [ ] The Luck line says Luck is not spent on it (a success would make the investigator insane), as its post offers none.
### Batch fifteen, lane W: the weapon picked before the roll (A the player and K the Keeper, two accounts; Masks a Pulp campaign at #table C with A's Ada (Brawl 60, Handgun 60, a .38 revolver and a Kitchen knife on the sheet) and Erin)
1. A: `/check Handgun` (no `weapon:`).
   - [ ] Only A sees the question: .38 revolver, From the full list…, No weapon; nothing is in `/rolls` yet. Leaving it 10 minutes rolls nothing. With only the revolver on the sheet it still asks.
2. A answers **From the full list…**, searches `tommy`, picks the Thompson; then searches `.45` and picks the .45 revolver.
   - [ ] The Thompson is refused, saying it is a Submachine Gun weapon and to roll Submachine Gun; nothing rolled. The .45: the question closes ("Weapon picked"), the roll is posted in the channel naming "Weapon: .45 revolver (from the weapons list)" with one **Roll damage: .45 revolver** on a hit; then only A is asked whether to add it to Ada's sheet: **Add to the sheet** puts it on the weapons page with every field; on the next roll with it from the list nothing is asked.
3. A: `/check Brawl`, **No weapon**; then `/check Brawl`, **Unarmed**; then `/check Dodge`; then `/check Brawl weapon:` (the suggestions: the knife first, Unarmed, then the list) Kitchen knife.
   - [ ] No weapon shows the warning and rolls only after **Roll without a weapon**: the post says "No weapon: no damage button" and has none. Unarmed: "Unarmed" and **Roll damage: Unarmed** (1D3 + DB). Dodge asks nothing. `weapon:` asks nothing and names the knife.
4. A: `/check Brawl opposed:True weapon:Kitchen knife`; B answers **Roll against** with `Brawl`, then (a new roll) with `Dodge`.
   - [ ] Brawl: B is asked the weapon before the comparison is posted; the winner's one damage button is for the weapon that side picked. Dodge: nothing asked.
5. A: `/check Handgun shots:2` and `/check Submachine Gun bullets:6` (a Thompson on the sheet); then a talent applied after a Handgun hit (Beady Eye), then Luck on another.
   - [ ] Both ask the weapon first and use it (the post names it); No weapon on shots is refused in words. The replacement roll and the Luck spend keep the weapon (the same post line, the same one damage button).
6. K, in #table C: `/check 50 weapon:Blackjack` until a success; **Roll damage: Blackjack (cosh)**, type `+1D4`; **Apply to…** Erin. Then `/check 50` with no `weapon:`; then `/check 50 weapon:Blackjack` in a channel linked to no campaign.
   - [ ] The form asks the damage bonus (blank: none; `abc` refused in words); the post says "A non-player character" and the bonus typed, and carries Armour and **Apply to…** (Erin's HP goes down). Without `weapon:` nothing is asked and no damage button. Outside a campaign the post has no Apply.
7. Once more in 简体中文 for steps 1-3.
8. K starts `/check 45 opposed:True` against Dodge, then answers a Brawl with 45 and chooses **Fought back**.
   - [ ] On an NPC hit, recover **Roll NPC damage** with the winning roll's number in `/rolls`. Enter `d6+d4` and tick both boxes. An Extreme attack adds another d6 to 10. Fighting back rolls both dice normally. **Apply to…** uses the hero's armour.
9. Throw a list hand grenade and roll damage once.
   - [ ] Check the three amounts at 3, 6 and 9 yards. Apply half to the thrower and a quarter to Erin. A second hit on Erin is refused. Revert Erin's hit in History and apply it again. The thrower's share stays taken.

### Batch fifteen, lane A: ammunition and a shotgun's two shots (A the player and K the Keeper, two accounts; Masks a Pulp campaign at #table C with A's Ada (Handgun 60, Rifle/Shotgun 60, a .38 revolver on the sheet with ammo 1 and no magazine size) and Erin)
1. A: `/check Handgun weapon:.38 revolver` until a miss, then once more; then `/check Handgun weapon:.38 revolver` again.
   - [ ] The miss shows "Ammo 1 → 0 on the sheet". Damage posts say nothing about ammo. The next attempt offers **Reload .38 revolver** privately and makes no entry in `/rolls`. **Reload** asks the capacity. Try `0` and `abc` (both refused), then `6`. Choose **Full**. The weapons page shows Ammo 6 and Magazine 6. `/check Handgun weapon:.38 revolver` shows "Ammo 6 → 5". Try **Reload** then **+2** at 5. Only one round goes in, for 6/6.
2. A: Luck on a hit, then a talent applied after the roll (Beady Eye), then **Roll damage**.
   - [ ] The sheet's count went down once, at the roll; neither the Luck spend, the replacement roll nor the damage takes another.
3. A: the weapons page, pick the revolver, set ammo 0 with **Edit** (`1 (3) ; 0 ; 100 ;  ; 6`), then **Reload** on the weapons page; `/check Handgun shots:3` with ammo 2; `/check Handgun opposed:True` with ammo 0.
   - [ ] Name a hand-entered Handgun “Webley Mk VI” and check that **Full**, **+1** and **+2** are offered. A magazine-fed handgun offers only **Full**.
   - [ ] **Reload** then **+2** shows 2/6. The refusal for three shots names the two left. Choose **Reload** then **+1** there. Check for a same-round penalty die in that reply. Fire another gun, then fire the revolver twice. Only the first revolver shot shows the reminder. Neither shot gets an automatic penalty. Empty the gun and check that the opposed start offers **Reload** too.
   - [ ] Try the list's .45 automatic and Thompson. Both offer only **Full**. Mace spray still replenishes uses directly.
4. A: from the weapons list add the 12-gauge (semi-auto) and the .25 derringer (1 barrel); `/check Rifle/Shotgun shots:2` with the 12-gauge, answered **Two targets**, then again answered **One target**; `/check Handgun` with the derringer three times; `/check Handgun` with the .45 revolver picked from the full list.
   - [ ] The 12-gauge shows "Magazine 5". Nothing is rolled before the question is answered. Two targets: shot 1 has no penalty die, shot 2 one, and Apply lets K give each hit to a different participant. One target: neither has a penalty die and Apply gives both hits to one participant. "Ammo 5 → 3" then "3 → 1". Each shot empties the derringer and the next shot is allowed without pressing Reload. The .45 from the list says no count is kept (not on the sheet).
5. Once more in 简体中文 for step 1.

### Batch fifteen, lane L: Luck on opposed rolls, several shots and automatic fire (A and B players, K the Keeper; Masks a Pulp campaign at #table C with A's Ada (Brawl 60, Handgun 60, Submachine Gun 47, a .38 revolver with attacks `1 (3)` and malfunction 96, a Tommy gun) and B's Erin; Lamp a standard 7e campaign at #lamp with Luck spending on)

1. A: `/check Brawl opposed:True weapon:Kitchen knife` until it is a Regular success.
   - [ ] The post has **Roll against** and **Spend Luck…**; A buys Hard: the post is redrawn with the Luck shown and only **Roll against**. B answers with Dodge: the comparison uses A's bought level.
2. Again; B answers with Dodge and fails with Luck enough to reach Regular.
   - [ ] The comparison has **Spend Luck: Erin** (and Ada's when hers can rise). B presses Ada's: refused. B buys Regular: a new comparison below starts "🍀 **Erin** spent N Luck on roll #…", the dodge now wins (tie of Regular levels), the old comparison's buttons are gone, Ada's old damage button says she no longer wins, and a Brawl tick Ada had set is taken back.
   - [ ] Again, but A rolls damage first: B's **Spend Luck** says the damage was already rolled.
3. B answers with Brawl and rolls 100.
   - [ ] The comparison carries **Ignore the fumble (10 Luck)** for B; confirming takes 10 Luck and the button goes. In #lamp (7e) there is no such button.
4. A: `/check Handgun shots:3 weapon:.38 revolver` with a miss among them.
   - [ ] The post ends with the Luck line and has **Spend Luck on a roll…**; it asks which shot when more than one can take Luck; A buys the miss up: the post is redrawn with that shot's roll shown as natural → bought 🍀, its damage rolled now, the other shots' damage unchanged, the total updated. Apply from K, then A's button again: refused in words.
   - [ ] A shot at 96: the post has **Ignore the jam of shot N (10 Luck)**; confirming redraws the post saying the jam was ignored, the shot still misses and the shots after it were not fired and took no rounds.
5. A: `/check Submachine Gun bullets:12 weapon:Tommy gun` with a failed volley.
   - [ ] **Spend Luck on a roll…** offers the volleys that can take it; buying the failed one up gives it half its bullets as hits with their damage, the other volleys unchanged. A volley that needed a critical is not offered. In #lamp the same works while Luck spending is on, and is refused in words when the Keeper turns it off.

### Batch fifteen, lane R: the party readout and roll prompts (K the Keeper, P and Q players, X a third account; Masks a Pulp campaign at #table C with P's Ada and Q's Erin)
1. K in C: `/keeper party what:` type "spot" and pick Spot Hidden. P runs the same; K runs it in a channel of no campaign.
   - [ ] Only K sees the readout: Ada and Erin with their Spot Hidden (base where untrained), high to low. P is refused as a non-Keeper; outside C it is refused in words.
2. K: `/keeper adjust investigator:Erin hp:-24` (Erin Dying), `/keeper party what:Spot Hidden` again; Hard, 1 bonus die, **Prompt everyone**.
   - [ ] One public post in C pings P only, says Hard and 1 bonus die, and names Erin as left out (Dying). Q and X pressing **Roll** are each refused in words. (Batch 15 J-4: K pressing **Roll** rolls for the one player not yet rolled, below.)
   - [ ] P presses **Roll**: P's own `/check` result (Hard, the bonus die, Luck/Push buttons as `/check` gives them); the post now says P rolled (#roll) and loses its button. P pressing again is impossible (button gone).
3. K picks Erin, **Prompt picked**.
   - [ ] K is asked to confirm (Erin is Dying); Confirm posts the prompt for Erin; Cancel posts nothing.
4. K picks Ada, **Roll it hidden**.
   - [ ] Only K sees a concealed check for Ada at Hard with the bonus die, with **Post it**; P sees nothing.
5. K: `/keeper party what:SAN`, **Set the loss** `1/1D6` (then try `abc`: refused), pick Ada, **Prompt picked**; P presses **Roll**.
   - [ ] No difficulty or dice selects; the post states the loss; after P's roll, the loss is posted as the Sanity loss form posts it (SAN old → new, the day's total, Reduce with Luck after a failure) and the roll's **Sanity loss** button is gone.
6. K: `/keeper party what:Luck` (Erin healed: `/keeper adjust investigator:Erin hp:24`), **Group Luck roll**.
   - [ ] The readout marks the lowest Luck; the post names that one as rolling for the group (Keeper Rulebook p. 90); the roll has no Spend Luck and no Push. On 01, try **Roll POW improvement** as the roller and then as K. Only one attempt goes through. Revert a gain in History and check that the attempt stays used.
7. (Fix FX15P) K: `/keeper party what:Luck`, picks only the one with the higher Luck: the button reads **Group Luck: lowest of those picked**; press it.
   - [ ] The post prompts the picked one, saying "among those picked as present".
8. (Fix FX15P) K: `/keeper party what:Fighting (Brawl)`, **Prompt everyone**; P presses **Roll** (the weapon question opens), presses **Roll** again, then answers Unarmed.
   - [ ] The second press says the weapon question is open and opens none; after the answer the post shows Ada rolled (#roll); P's next press says already rolled; K's **Roll** does not offer Ada.

### Batch fifteen, lane T: Tough Guy on the hit's own post (A the player and K the Keeper, two accounts; Masks a Pulp campaign at #table C with A's Ada (24 HP, Luck 50, Tough Guy) and Erin)
1. K, in C: `/keeper adjust investigator:Ada hp:-3`.
   - [ ] The public post carries **Tough Guy (10 Luck)** (K's press would open the confirmation for Ada's Luck, the hit being applied to one hero). A presses it and confirms: Luck 50 → 40, a post says the hit was taken back and applied again with 3 off (2 left); Ada is at 24; the post's buttons are now **Apply Tough Guy (2 left)** and **End of Tough Guy round**; History shows the -3, its revert "Tough Guy", and no new line (nothing got through).
2. K: `/keeper adjust investigator:Ada hp:-6`; K presses **Apply Tough Guy (2 left)** (for an absent player).
   - [ ] Ada 24 → 20; the new post names 2 off, 0 left; that post then has no Tough Guy buttons (fix run FX15T: its hit drew on a payment now used up); a new hit's post offers **Tough Guy (10 Luck)**.
3. K: `/keeper adjust investigator:Ada hp:-4`, then `hp:-1`; A presses **Tough Guy (10 Luck)** on the -4 post.
   - [ ] Refused in words (a later change to Ada's hit points stands); no Luck taken. After K reverts the -1 in History, the same press works.
4. Erin attacks Ada (`/check Brawl weapon:unarmed`, **Roll damage**); A presses **Tough Guy (10 Luck)** on the damage post before K's Apply, confirms; K **Apply to…** Ada.
   - [ ] The confirmation says the points come off the hit there (no Enter the damage). The applied post says Tough Guy took the hit's damage off (up to 5); the damage post says "Tough Guy took n off the hits applied from this post". Its buttons now show what is left.
5. A second hit of 6 or more on Ada, applied by K; then A presses **Apply Tough Guy (n left)** on its damage post.
   - [ ] The applied hit is taken back and applied again with the rest off; a Dying or Unconscious mark the first application set goes if Ada is above 0 now, and the old **Stay conscious** / dying buttons answer that the hit was reverted.
6. A: `/pulp talent_luck talent:Tough Guy`, Confirm; then on any later hit's post **End of Tough Guy round**; then the receipt's **Enter the damage**.
   - [ ] The confirmation (when Ada's last HP line is a loss) points to the hit's own post. End says the points left are given up. The receipt says nothing is left of the payment.
7. A quiet `/keeper adjust investigator:Ada hp:-2 quiet:True` and a hit to Erin (no Tough Guy): no Tough Guy buttons. In a standard 7e campaign, or with Ada's talents suspended: none either.
8. Once more in 简体中文 for steps 1-2.
9. Fix run FX15T. K: `/keeper adjust investigator:Ada hp:-7`; A presses **Tough Guy (10 Luck)** and leaves the confirmation open; K: `hp:-1`; A confirms.
   - [ ] Refused in words; Luck unchanged; no new History line.
10. Two damage posts on Ada (2 and 7), neither applied: A pays on the 7's post; K applies the 2, then the 7.
   - [ ] The 2 goes in whole; 5 come off the 7. An old **End of Tough Guy round** pressed after a new payment is refused in words and the new payment keeps its points.
11. K reverts in History the line a Tough Guy press wrote.
   - [ ] The revert's post says Tough Guy's points for that hit are back in the payment; a later hit's post offers **Apply Tough Guy (n left)** with them.
### Batch fifteen, lane J: pushes on judged rolls, Battered, Insane skill augmentation, a Keeper on a prompt (K the Keeper, A and B players; Masks a Pulp campaign at #table C with A's Ada; Lamp a standard 7e campaign with B's Bob)
1. K: `/keeper adjust investigator:Ada hp:-30` (Ada at 5 HP: Dying); A presses **Roll CON (dying)** until it fails.
   - [ ] Ada is Dead in place of Dying; the roll carries **Push** and **Spend Luck…**, and no line saying it cannot be pushed. A pushes with a line: a success lifts Dead, Dying is back with **Roll CON (dying)**, and the post says the push did it; no Luck is spent. A failed push leaves Dead and carries the Keeper's line about a worse consequence. After a push, Luck is refused on either roll; after Luck, Push is gone.
   - [ ] Fail it again, then K hits Ada for 1: Push and Luck are both refused in words, nothing written [Rolls the bot judges].
2. A Divination cost above the MP left; A's CON roll fails (Unconscious); A pushes it to a success.
   - [ ] Unconscious goes, the rest of the cost comes off HP once (one hit, its lines), `/rolls roll:<the Divination roll>` says passed; pressing anything again takes nothing more.
3. K: `/keeper recovery` for Bob with a Major Wound in Lamp; the week's CON roll fails; B pushes it to a success.
   - [ ] One public line says the push raised the roll and how much it healed (HP old → new); the history has the healing.
4. In Lamp, K rolls a bout of madness (summary) for Bob until Battered.
   - [ ] After applying, revert the HP line in History. K can apply again from the new post, once.
   - [ ] The result carries **Apply to Bob** for K only; pressed: HP halved, rounded down, one line in the history K can revert, and the post says it is the bout's, not a hit (no Major Wound, no CON roll, no mark; Keeper Rulebook p. 159). A second press says it was used.
5. Ada holds Insane skill augmentation (`/pulp talent_add kind:insane`), Medicine 60, Cthulhu Mythos 10, no insanity mark. A: `/check Medicine declare:` (the augmentation offered) with an 08, then an 11, then a 70.
   - [ ] Each post compares the number with 12 (a fifth of 60) and with 10, saying met or not, and what that means (both: the goal; one: partial or flawed; neither: not reached); each takes 1 SAN off Ada (SAN old → new on the roll, a history line, the day's total below it). With a temporary insanity mark on Ada, no SAN is taken and the post says she is insane. A pushes the failed 70 to a failure: the post says the push is the same use and reminds K of at least 1D6 more SAN.
   - [ ] Fix FX15C. A 37 (a Medicine success, neither number met) carries **Push**; **Spend Luck…** offers "to a fifth of the skill: −25" and "to both numbers: −27" and says what it is priced against; a push to 38 carries the 1D6 reminder. With Ada at SAN 1, an 09 leaves SAN 0 with Indefinitely and Permanently insane set.
6. K: `/keeper party what:Spot Hidden`, picks Ada and Erin, **Prompt picked**; K presses **Roll**; then `what:Handgun` for Ada only, K presses **Roll**.
   - [ ] K is asked privately whose roll to make; picking Erin posts Erin's roll in the open, naming K and saying Luck and Push stay Erin's player's; the prompt shows Erin rolled; Erin's player pressing is told they rolled already. The Handgun prompt: K is asked the weapon privately; after the pick Ada's roll is posted.
7. Once more in 简体中文 for steps 1, 4 and 5.
### Batch sixteen, lane C1: the weapon question and ammunition (K the Keeper, A a player; Masks a Pulp campaign at #table with A's Ada, a .38 revolver with magazine 6)
1. A: type `/check Fighting (Brawl)`, then open the `weapon:` box, in English and in 简体中文.
   - [ ] The box lists Ada's Brawl weapons, Unarmed, then the list's; no error under the box.
2. A: `/check Handgun`, pick **From the full list…**, leave it open; `/character copy name:Amy`, leave Masks, join with Amy; answer the old question. Again with K ending Masks before the answer.
   - [ ] Both answers are refused in words (roll again with `/check`); nothing in `/rolls`; no round off any gun.
3. A: `/check Handgun`, leave the question open, `/check Spot Hidden`, then answer with the list's .45 revolver.
   - [ ] A is asked privately whether to add the .45; **Add to the sheet** says it holds 5 of 6 rounds; the weapons page shows Ammo 5.
4. A: set the .45's ammo to 0; `/check Handgun weapon:list:revolver_45`.
   - [ ] Refused with **Reload .45 revolver**, saying the list's .45 is the one on the sheet and a second gun goes on the sheet under its own name; nothing rolled.
5. A: set the .38 to 1 round; `/check Handgun weapon:.38 revolver shots:2`.
   - [ ] The refusal says one round remains and only one shot is possible. **Reload .38 revolver** then **Full** fills it to 6.
6. K: `/keeper party what:Handgun` for Ada, **Roll**, list .45, leave the add offer open; Ada leaves Masks and joins another campaign; K presses **Add to the sheet**. Same with an empty .38 and K's **Reload**.
   - [ ] Both refused in words; Ada's sheet unchanged.
### Batch sixteen, lane B: buttons after a restart (A a player; Masks a Pulp campaign at #table C with A's Ada, a .38 revolver with rounds)
   - [ ] Restart with a shot awaiting a ruling. A and K each open `/rolls roll:<n>` in C. Both see **Hit**, **Miss** and **End of fight**. Only K can give the ruling. Check the same lookup for fatal treatment, injury, month and bout choices.
   - [ ] Apply a hand grenade to one hero. After a restart, K opens `/rolls roll:<n>` in C or presses the old **Apply to…**. The new Apply offers only heroes still waiting for their share.
1. A: `/check Handgun weapon:.38 revolver` until it hits; do not press **Roll damage**. Restart the bot.
   - [ ] A presses **Roll damage**: a private reply says the bot has restarted since the post, says to keep the original roll, points to `/rolls roll:<number>` for damage and names `/roll`, `/keeper adjust` and `/keeper panel` for healing, treatment, Tough Guy and Wakes up, and the post's buttons are gone. No "This interaction failed".
2. A: `/rolls roll:<that roll>` in C, then in another channel.
   - [ ] In C the detail carries **Roll damage**; pressed, the damage is posted in C with **Apply to…** for K, and the round count is unchanged. Elsewhere a line says to run it in the roll's channel. After the damage, `/rolls` shows no button.
3. A fresh roll's buttons are pressed as usual right after the restart: one answer each, no restart reply.
4. Once more in 简体中文 for step 1.
### Batch sixteen, lane R: combined rolls (A a player, B a player; Masks a Pulp campaign at #table with A's Ada, Spot Hidden 60, Psychology 30, Luck 50; Lamp a standard 7e campaign with B's Bob, the same skills, Luck spending on)
1. A: `/check Spot Hidden also:Psychology` until a roll between 31 and 60.
   - [ ] The title names both, headed Failure. The post shows one set of dice, Spot Hidden 60 succeeding and Psychology 30 failing, then explains the verdict. It offers **Push**, **Spend Luck…** and **Tick Spot Hidden**.
   - [ ] **Spend Luck…** shows both readings. Regular costs Psychology's reading less 30. After it the post shows both successes, headed Success. `/rolls` shows both numbers and "+ Psychology 30 (both needed)".
2. A: the same with `need:Either is enough` and a roll between 31 and 60: headed Success, saying Spot Hidden succeeded. A roll of 20 with need Both: **Tick Spot Hidden + Psychology**, pressed, ticks both.
3. Give A Keen Vision. In either order Spot Hidden gets the extra tens die and Psychology uses the first. On a failure, **Push** repeats the comparison with fresh dice.
4. A: `also:` with `Fighting (Brawl)`, `SAN`, the same skill, `opposed:True`, a declaration of Insane skill augmentation, and `need:` alone.
   - [ ] Each is refused in words; nothing in `/rolls`.
5. A (Psychic Power, Telekinesis 50, Throw 40): `/check Throw also:Telekinesis` failing on Throw.
   - [ ] Rolled as Telekinesis + Throw, **Pay the cost** offered, no **Push**.
6. B in Lamp: steps 1 and 2 in 简体中文. After a 20, **Tick**, then **Spend Luck…** to Hard. Both ticks are withdrawn.

### Batch sixteen, lane N: Sanity awards, magic points, POW and SIZ, Mythos Hardened (K the Keeper, P and Q players; Masks a Pulp campaign at #table with P's Ada (SAN 45, POW 45, Cthulhu Mythos 0) and Q's Erin; Lamp a standard 7e campaign at #lamp)

- K: `/keeper party what:SAN`, **Set an award** `1D6`, **Prompt everyone**. One post pings P and Q with **Roll my award** and
  says no Sanity roll is made. P presses: P's line shows the roll and SAN 45 → 45+roll; P presses again: "rolled
  already". K presses: Erin's award is rolled, the line names K. History shows two "Sanity award 1D6 (party prompt)"
  lines. Set Ada's SAN to 98 and prompt `2D10`: the line says how much the maximum cut. Typing `0/1D6` as an award is
  refused. Repeat at #lamp.
- K: `/keeper adjust investigator:Ada mp:+3` at 9/9: MP 12 of 9 with the line about points above the maximum; P:
  `/adjust mp:+1` stops; `/adjust mp:-2` gives 10. The sheet and the Console show 10/9. Revert the -2 from History: 12.
- K: `/keeper change investigator:Ada what:POW value:120`: Max MP 24; `what:SIZ value:+90`: HP, damage bonus and Build
  follow; `what:STR value:120` and `what:POW value:201` are refused. Export the PDF, import it with `/character import`:
  POW and SIZ come back.
- K: `/keeper rules mythos_hardened:True`, then `/keeper change investigator:Ada what:Cthulhu Mythos value:50`: the post
  says Ada is Mythos Hardened. P: `/check SAN` failed, K enters `1/1D6`: the post shows the roll, its halving and SAN;
  no **Reduce with Luck** (Ada has no Resilient). `/keeper adjust san:-4`: written as typed, with the hardened line. On
  Erin (SAN 42, Cthulhu Mythos 40): a failed loss of 6 takes her to 36 unhalved and says she is now hardened; the next is
  halved. Switch the option off and on: the reply names who is marked. Move Ada to another campaign: the mark arrives.
  Repeat the halving at #lamp.
### Batch sixteen, lane H: psychic points need the talent; the modern-game switch (A a player; K the Keeper of Lamp, a standard 7e campaign, and Masks, a Pulp campaign)
1. A: `/character create campaign:Masks` a Pulp Mystic, no talents yet; on Archetype points give Telekinesis 20.
   - [ ] Refused in words naming the Psychic Power talent and the Talents step; nothing saved. Same from the interest box.
2. A: take Psychic Power and try Telekinesis 20 before naming the power. Choose Telekinesis, give it 20, then change the choice to Divination.
   - [ ] The first attempt asks for the power. The second saves 20. After naming Divination, Review lists under what stops Finish "Telekinesis is at 20, but the Psychic Power talent names Divination…" with **Choose Psychic Power's power**; **Finish** does not finish. Raising Telekinesis is refused; lowering it to 0 is not.
3. A: `/character import` a Pulp sheet with Telekinesis 40 and the talent box cleared.
   - [ ] The draft keeps Telekinesis 40; the editor's Imported sheet list and Review name it, with **Take Psychic Power**; Finish is refused until the talent names Telekinesis or the value is 0.
4. A: a standard 7e draft for Lamp, occupation Scientist; open the Choices step, the skills panel with Show all skills, and `/check comp`.
   - [ ] Library Use is the only choice where the book offers Computer Use or Library Use; Computer Use and Electronics are listed nowhere; interest points on Computer Use are refused naming `/keeper rules modern:`.
5. K: `/keeper rules campaign:Lamp modern:True`.
   - [ ] The reply ends "modern game: Computer Use and Electronics offered"; the table hears "modern game off → on"; A's Choices step and autocomplete now offer Computer Use, and points on it are taken. In Masks the same switch offers Electronics (Computer Use is offered in Pulp either way).
6. K: `modern:False` again.
   - [ ] A's Computer Use with points stays on the sheet and in autocomplete; raising it is refused, lowering it is not.
7. Steps 1, 4 and 5 once more in 简体中文.
8. With the switch off, try Electronics on a finished sheet in Lamp and Masks. Try Telekinesis on a finished Masks hero without Psychic Power.
   - [ ] The player gets the reason and a pointer to `/keeper change`. The Keeper can set the value and the public post gives the warning. The player can lower it or set it to 0. A successful roll on the existing positive value still offers **Tick**.
### Batch sixteen, lane D: dual wielding, throws, assault rifles, slugs, the firearms reference (A a player, B a player; Masks a Pulp campaign at #table with A's Ada, Brawl 60, Handgun 45, Throw 70, Rifle/Shotgun 80, Submachine Gun 47, STR 60, a Kitchen knife, a .38 revolver `1 (3)` with 6 rounds, an AK-47 `1 or burst 3/auto` with 30; Lamp a standard 7e campaign with B's Bob, the same)
1. A: `/check Brawl dual:True weapon:Kitchen knife`, then `difficulty:Hard`.
   - [ ] Two tens dice (one penalty die); a line says the die is the option's and the fumble band: 96-100 (needed 60), then 90-100 (needed 30); a 91 at Hard is a fumble.
2. A: `/check Handgun dual:True shots:2 weapon:.38 revolver`.
   - [ ] Each shot shows two tens dice, not three; the head says one penalty die on every shot; ammo 6 -> 4.
3. B in Lamp: `/check Brawl dual:True`; A: `dual:True` on Dodge, on Throw, and with `bullets:5`.
   - [ ] Each refused in words; nothing in `/rolls`.
4. A: `/check Throw range:Long weapon:Knife`, then `range:Very long`.
   - [ ] Long: one penalty die, Regular difficulty, the line gives 12 and 30 yards and 6 lb; very long is refused.
5. A: `/check Rifle/Shotgun bullets:8 weapon:AK-47`, then without `bullets`.
   - [ ] Automatic: Submachine Gun 47, volleys of 4, a line says why; the tick is Submachine Gun. Single: Rifle/Shotgun 80.
6. A: `/check Machine Gun weapon:Browning Auto Rifle M1918` (from the list).
   - [ ] Rolled with Rifle/Shotgun, the line saying why.
7. A: `/check Rifle/Shotgun range:Long weapon:20-gauge shotgun with slugs`, then `shots:2` with it.
   - [ ] Hard at long range, base range 50 yards; an Extreme hit impales; two shots ask one target or two.
8. B: `/pulp reference topic:Firearms circumstances` in English, then 简体中文 and both.
   - [ ] The reference explains which modifiers the bot applies. Check point-blank with a rifle and a sawn-off shotgun. Only the shotgun gets the die. The rifle roll names p. 127. Each reference message fits 2,000 characters.
9. Steps 1, 4 and 5 once more in 简体中文.
### Batch sixteen, lane T: insane talents in a fight (K the Keeper, A and E players; Masks a Pulp campaign at #table with A's Ada (Handgun 60, Dodge 50, a .38 revolver with 6 rounds, Insane accuracy and Insanely hard to hit) and E's Erin (Brawl 60); Lamp a standard 7e campaign with B's Bob)
1. A: `/check Handgun declare:Insane accuracy weapon:.38 revolver`, then `/check Handgun` twice more until one misses.
   - [ ] The first post says the run starts there; the next ones show the bonus die "on since roll #n" without a declaration; the miss says the run ends, with **🎯 Stray shot damage: .38 revolver**. Pressed, its damage is an Extreme impale with **Apply to…** for K; a second press shows it again. The next `/check Handgun` has no talent die.
2. A: `/check Handgun shots:2 declare:Insane accuracy` (a weapon with 1 (3)), then `/check Submachine Gun bullets:9 declare:Insane accuracy`.
   - [ ] Each post lists the shots or volleys that took the talent's die and where the run ended; a miss carries **Stray shot damage** on the post. On a sheet count reaching 0 the post says the gun is empty.
3. E: `/check Brawl opposed:True`; A presses **Roll against**, types Dodge and, in the third field, Insanely hard to hit.
   - [ ] The comparison says the run starts. Again with A's Dodge failing: the comparison says the run ends and Erin's **Roll damage** is rolled as an Extreme success with a line saying why.
4. A: `/check Dodge opposed:True declare:Insanely hard to hit`; `/check STR opposed:True declare:Insane strength`.
   - [ ] Give Ada Insane strength for the second check. Both declarations work. A failed STR roll shows the injury and where K can apply it.
5. B in Lamp: `/check Handgun shots:2 declare:Insane accuracy`.
   - [ ] Refused: talents are Pulp only. Steps 1 and 3 once more in 简体中文.

### Imperium Maledictum talents (isolated test application)

1. On a finished character, put two comma-separated names in Character details. On Talents,
   open Add by name and convert #2. Check the first name survives a restart.
2. Search Add from list for a talent with choices. Press Take and supply a choice. Try a
   duplicate. Check the refusal is private. Have another player try your public SL button.
3. Give the character enough matching reminders to fill two pages. Run a matching test,
   turn Next and Previous, apply one modifier twice and open the result with /rolls.
   Check one public message, the same dice and only one adjustment. Try an aimed attack too.
4. Mark one session use and one round use. Confirm /fate session. Only the session use resets.
   Remove a taking, add it again and try the old button. Check the new row is unchanged.
