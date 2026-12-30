# Player guide: the dice bot at the table

Use the campaign channel or a thread under it. Results are public unless marked "only you". Button lifetimes vary. Return to the thread to use its roll buttons.

## Archiving and giving a character

Ask the host to move a character, including if you lose access to the old account.
Giving a sheet in Discord is optional and off unless the host switches it on.
For a campaign seat, the receiver must also belong to a server linked to the campaign if it has one.
If a deleted channel prevents someone from settling a task or roll, ask the host for help.

Open `/character list` and select an investigator. **Archive** clears selections
and cancels an outstanding offer. Use **Restore** under **Archived** to bring the
sheet back. Only archived investigators can be deleted. To restore or receive an
investigator you need a free name and fewer than 25 live investigators.
Leave the campaign or ask the Keeper to remove you before archiving.
Archive gives up personal Luck, Push, Tick, optional power costs, after-roll talents,
unrolled personal damage and solo talent runs. Check the private result for the numbers.
Restore cannot reopen those choices. Settle shared rolls and any cost already rolled first.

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
For a seat on another server, check access with the Keeper first. Server membership
does not guarantee access to individual channels.

A sheet without a seat needs no invitation. For a seat, use the sheet’s campaign
number from the giver’s private reply. Ask that campaign’s Keeper or assistant to
deny only the recipient’s pending join request there, if any, or the invitation
command will approve it. Then have them run `/keeper invite user:@player` in that
campaign’s channel or add `campaign:<number>` with the sheet’s campaign number.
Anyone returning after leaving, removal or denial needs a fresh invitation.
A Keeper, assistant or active player in that campaign cannot take the seat.

The invitation must still be open at **Confirm transfer**. If it was withdrawn,
the recipient can press **Accept** on the same open offer after a new invitation.
Taking the seat uses the invitation. The recipient keeps any existing selection
in each scope. Other selections follow the sheet. Pending joins close.
Settle open decisions before giving. Before confirmation the
private review lists questions that will move or close. Other unresolved
personal work blocks the change. Settle damage, psychic costs and fights first. Finish Luck, Push and Tick choices
or wait for their windows to close. Open personal sheet forms close.
Pending CON and INT questions follow the investigator. Personal damage blocks
transfer for 24 hours. After that, neither player can roll that damage while
someone else holds the sheet. The original roller can use it again if the sheet returns.
Check the roll numbers in the private notice before accepting.
Past events, rolls, posts and roll codes stay with their original accounts.
After a transfer the bot tries to DM the previous owner and to notify the Keeper
and previous owner in linked channels. The sheet list shows the latest settled
offer. The Keeper panel shows the five latest moves, including host moves.
Host moves appear in History without a DM or a channel post.

## Before the first session
- `/character create` opens a form; the editor then walks you through archetype, rolling,
  talents, occupation and skills. Come back to it with `/character edit investigator:Ada`.
- From a filled-in PDF: `/character import sheet:` makes a draft. Read its warnings.
- Weapons: 🎒 Story, gear, weapons → 🔫 Weapons → ➕ Add weapon or 📋 Pick from list.
- Finish: ✅ Review & finish (full check), or ✅ Finish unchecked, then ✅ Confirm unchecked.
- Use `/campaign join` with `character:Ada`, then wait for the Keeper to approve you. On a single-game server the option is `investigator:`.
- In a campaign channel, `/character view`, `pdf`, `edit`, `skill`, `tick`, `development` and `copy`
  use whoever you play there. Otherwise they use your server choice or default. Name another
  investigator to override this. For `creation`, `occupation` and `allocate`, select or name a draft.
  The star in `/character list` marks who plays here. A different selection is shown separately.
  A standard draft made for a Pulp campaign can preview Pulp-only occupations in that campaign’s
  channel. Switch the draft to Pulp to take one.

## Rolling
- `/check target_or_skill:Spot Hidden`. Add `difficulty:Hard`, and `bonus_penalty:1`
  (a bonus die) or `bonus_penalty:-1` (a penalty die). Two skills, one roll: `also:Accounting`.
- The result: ✅ or ❌ and the level reached, the dice after 🎲, your Target, Hard, Extreme.
  "Required: Extreme — ❌ not met": the dice reached a lower level only.
- A talent: pick it in `declare:` before rolling (`declare:scary`). If the Keeper picks its
  effect, press 🎲 Roll with it on the request or the new public pick.
  The original 30-minute limit still applies.
- For a psychic power, press 🔮 Pay the cost (1D6 MP) within 30 minutes. If marked Dead, you owe nothing.
  If you miss the deadline, use `/adjust` in a campaign or edit your sheet outside one. If you
  already rolled the cost and were short of MP, reopen the power with `/rolls roll:N` and
  press 🎲 Roll CON (psychic cost) to finish paying.

## Luck, pushing and the Tick
- Luck has a window: 🍀 Spend Luck · 30 min or until your next roll (or before damage, before
  healing). Decide before you roll again. Prices are shown to you only; press one.
- 💪 Push: agree what you try and what failure costs with the Keeper first. The form, "Agree
  risks with Keeper first", asks "What do you do differently?"; sending it posts your answer
  and rolls at once. That roll stands, with no Luck on it.
- 📈 Tick [skill] (yours) is yours to press; the bot never ticks for you, and a roll you spent
  Luck on earns none. Healers too: "press Tick on roll #29". Missed: `/character tick skill:`.

## In a fight
- Melee: `/check target_or_skill:Brawl opposed:True weapon:Club`; the Keeper rolls against.
- Guns: `/check target_or_skill:Handgun weapon:Service pistol`, with `range:`, `shots:2`
  for several shots, or `bullets:6` for automatic fire. Ammunition comes off ("Ammo 8 → 7").
  Reload: 🔫 Weapons on your sheet → 🔄 Reload.
- You hit: 💥 Roll damage: [weapon]. 🛡️ Armour (Keeper) and 🩸 Apply to… (Keeper) are not yours.
- 🛡️ Tough Guy (10 Luck) · Target with talent is on every damage post. Only the hero with the
  talent who takes that hit presses it (after Apply it reads "· Ada"), then ✔️ Confirm.
- A jam or fumble: 🍀 Ignore the fumble (10 Luck) if you want. The shot still misses.
- Damage from no one's roll (a fall, glass): `/pulp wound damage:13` for one hit, or
  `/adjust hp:-3 reason:Flying glass`. Both say what the hit means.

## Hurt or shaken
- The hurt hero's button: 🎲 Roll CON to stay conscious; a failure offers Stay conscious (Luck).
- Dying: at the end of each round press 🩸 Roll CON (dying). 💀 Avoid death (all Luck) needs
  30 Luck or more and asks ✔️ Confirm. Then 🧠 Roll Sanity.
- Healing: the healer's First Aid or Medicine `/check`, then 🩹 Heal → the patient.
  If the Keeper undoes a rescue, its Sanity button explains why it can no longer roll.
- If Robbed's Treasured Possession roll times out, press its button to reopen the Luck roll.
- Standard 7e: a big hit is a Major Wound; First Aid leaves 1 HP, then 🩹 Roll CON (hourly)
  until Medicine succeeds. No Avoid death, no talents.
- On a Sanity prompt, press 🎲 Roll. The bot enters a preset loss. Otherwise the Keeper enters it
  within 30 minutes of the roll. A recovered party prompt can still give you a preset loss or an award.
  If you lose 5 or more, 🍀 Reduce with Luck first if you mean to, then 🎲 Roll INT.

## Changing your own numbers
- `/adjust` changes your HP, MP, SAN or Luck. A sign changes (`hp:-3`, `luck:+2`); a bare
  number SETS (`mp:2` makes MP 2). Setting a lower number asks first ("Set MP to 2?
  Currently 17.") → ✔️ Set or Cancel. To spend 2 MP, type `mp:-2`; regained MP, `mp:+1`.
- The table sees every `/adjust`, `/pulp wound` and skill change ("Edits to this finished
  sheet are posted in this channel"); the Keeper can undo an `/adjust`.
- If the bot says your adjustment was saved but the post failed, ask the Keeper to revert it in
  History before you enter it again. Tell the Keeper if you already took a Sanity loss by hand.
- Only you: sheet views (`/character view investigator:Ada`), forms, Luck prices, `/rolls`.
- A secret roll: `hidden:True` is refused in the campaign channel. Roll in the private channel
  the Keeper links for you, without `hidden`. Outside linked channels a check is personal.
  You can still Push eligible rolls. Campaign Luck, Heal, Apply and the Keeper’s loss form
  require a campaign roll.

## End of session
- The Keeper rolls Luck recovery for living heroes. Development: 📈 Roll my improvements:
  [you], then 🕯️ Self-help, 💞 Self-help with the key connection: [entry], or Skip self-help.
  Buttons gone? Ask the Keeper for a fresh post.

## Who is pinged

| Event | Who gets an alert |
| --- | --- |
| A visible sheet or draft change, including Apply to, a ruling, a roll on a player's behalf, rest or recovery | Each investigator's owner when someone else changed a value. A disabled creation log sends nothing. |
| A new damage choice, table effect, development, talent, Luck or follow-up roll | Each named player asked to act. Optional Keeper controls and open opposed checks send no alert. |
| A draft rearrangement request or a request for a first aid ruling | The primary Keeper. |
| A party prompt or first recovery call | Each player asked to roll. |
| A concealed check | No alert until the Keeper uses **Post it** to publish the result for the first time. That post alerts the investigator's owner. |
| A join request | The primary Keeper. Invitations, membership decisions, removals and assistant changes alert the person concerned. |

Only the first live post can ping you. You never ping yourself. Two posts for the same
action give you one alert at most. Quiet changes, hidden values, unowned cards and open
challenges have no recipient. **Post it** is a new event. Edits, copies, retries and recovered
posts are silent. A new answer after a restart can still alert someone.

The first 100 distinct recipients can get a ping. The post names the rest. If Discord
confirms someone is absent or cannot see the channel, the bot tells the sender privately.
It also names anyone over the limit or whose notification it could not confirm after
a failed post. An inconclusive membership lookup still allows a ping. Discord settings
can mute it. If the bot stops before posting, a ping can be lost. Check outstanding
requests and rolls with the Keeper after a restart. A missing alert never settles a question.
Ask the Keeper to check **Waiting on you** in `/keeper panel`.

### 谁会收到提醒

| 事件 | 收到提醒的人 |
| --- | --- |
| 他人更改你能看到的角色卡或草稿数值，包括代掷、应用结果、裁定、休息和恢复 | 角色卡主人。关闭创建日志后，草稿更改不会发出提醒。 |
| 伤害选择、表格效果、成长、天赋、幸运或后续检定 | 每位需要回答或掷骰的指定玩家。守秘人可选的按钮和公开征集的对抗检定不提醒任何人。 |
| 申请重排草稿数值、请求急救裁定或申请入团 | 主守秘人。邀请、成员变动和助理任免会提醒当事人。 |
| 全队检定或首次恢复检定通知 | 每位需要掷骰的玩家。 |
| 暗中检定 | 保密时不提醒。守秘人首次按“公开结果”时提醒角色卡主人。 |

自己的操作不会提醒自己。同一事件只提醒一次。静默更改、隐藏数值和无主角色卡不触发提醒。
编辑、重发、重试和恢复旧消息不会再次提醒。重启后作出新回答仍可触发提醒。
一次最多提醒 100 人，其余人会列在消息中。若确认某人已离开服务器或看不到频道，或超出上限、
发送失败无法确认通知，机器人会私下告诉操作者。查询超时仍会尝试提醒。个人设置可能屏蔽提醒。
发帖前若机器人停止运行，提醒可能丢失。问题仍然待处理，请守秘人在守秘人面板查看。

## After a bot restart
- Ordinary party prompts end at restart. Use `/check` if you still owe the roll. For a preset
  loss or award, press the original button. `/rolls roll:23` in the same channel brings back
  available controls. Keep the original result.
- Something looks wrong: `/report text:...` in that channel. Only you see the reply.
