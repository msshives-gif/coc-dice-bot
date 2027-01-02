# Keeper guide: running Pulp with the dice bot

Use the campaign channel or a thread under it. Give the bot and everyone playing access to the thread. A thread linked separately uses its own campaign. “Only you” means a private reply. Button lifetimes vary. Press an expired button to recover a saved question.
A button marked (Keeper) is yours; the bot refuses it to players.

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
- `/campaign create name:Blackwater ruleset:Pulp Cthulhu` in the channel you play in.
  By default the bot links this channel and publicly posts the campaign name and number here.
  Set `link_channel:False` to skip both.
- To use a whole forum, run `/keeper channel link:True target:#scenes` from the campaign channel in the same server. Use `link:False` to unlink it. Pick an individual post instead to give it a separate campaign. Without `target`, you link or unlink the place you are in.
- Run commands inside a forum post. Keep a text channel or individual post linked for announcements from elsewhere. The bot cannot post to a forum or media channel directly.
- Open **Rules** on the Keeper Console. Review your changes together and save once.
  The campaign receives a post showing what changed. Players can check `/campaign info`.
- `/keeper invite user:@Ada`; players `/campaign join`; in `/keeper panel`,
  Review a join request (Keeper)… → Approve (Keeper).
- Secret player rolls: one private channel per player (that player, you, the bot), then
  `/keeper channel link:True` in it. `hidden:True` is refused in your campaign's channels.

## What the table sees
- Everyone sees every player roll, the values you type in ⚔️ Roll against and 💥 Roll NPC
  damage (Keeper), `/keeper change`, and the Console's Adjust, Add condition, Change sheet.
- Quiet: `quiet:True` on `/keeper change` or `/keeper adjust`; History still keeps it.
- A roll the player must not see: `/keeper check investigator:Cy subject:Listen`; 📢 Post it.
- Players change their own sheet and resources (`/adjust`, `/pulp wound`, the editor's
  📚 Skill). You see only the public line ("Ada · Pilot (Boat) — → 65"); `/adjust` is in History.

## The Console: `/keeper panel`
- **Waiting on you** includes successful SAN rolls awaiting a loss. Enter zero if none was lost.
  A failed push or failed SAN reminder stays for 30 minutes even after you rule. Only the player
  can settle a listed psychic cost. Follow a post link or use `/rolls roll:N` where shown.
- **Players still to roll** names active players you can roll for. For ordinary party prompts,
  check the public post. The Console includes party prompts with a preset loss or an award
  while the channel or thread where you posted them belongs to the campaign.
- Inspect an investigator… → ❤️ Adjust HP·MP·SAN·Luck (Keeper), 🏷️ Add condition (Keeper),
  Remove condition (Keeper)…, 📝 Change sheet (Keeper), 📜 History.
- Undo: 📜 History → Revert a change (Keeper)… → ✔️ Confirm (Keeper); the table sees
  "Reverted #20". Hit points revert newest first. A `/keeper change` to a skill does not
  revert. Put the skill or characteristic back first, then revert the points it lowered.

## A fight, press by press
1. The player: `/check target_or_skill:Brawl opposed:True weapon:Club`.
2. You: ⚔️ Roll against, and type the NPC's value (`45`).
3. The NPC attacked? 🔁 The other side attacked (Keeper). Else 🌀 Dodged or ⚔️ Fought back.
4. Damage: the player's 💥 Roll damage: [weapon], or your 💥 Roll NPC damage (Keeper) (`d6+3`).
5. 🛡️ Armour (Keeper) for cover or a hide, then 🩸 Apply to… (Keeper) → the hero. A blast:
   each hero, then Full, Half or Quarter. The bot refuses a second Apply on the same hit.
6. Enemies' hit points are not tracked: damage to them is shown, never applied ("Keeper,
   track NPC hit points separately"). Guns: ammunition is counted, a jam is not.
- Any other hit: `/roll` the dice, then `/keeper adjust investigator:Ada hp:-7 reason:Rifle`.

## When a hero drops
- The bot marks Dying and Unconscious; the player gets 🩸 Roll CON (dying) and 💀 Avoid death
  (all Luck). You call the end of each round. After undoing First Aid, use the dying roll on the reversal.
  The patient's Sanity button checks that the rescue still stands.
- A failed pushed First Aid asks "Ada dies (Keeper)" or "Ada · Other ruling" (the sheet stays
  as it is). If you pick the patient under 💀 Choose dying patient…, Ada is marked Dead.
- Standard 7e: damage at 0 HP asks Ignore damage (usual) or Killing blow; `/keeper recovery`
  posts 🩹 Roll recovery for each Major Wound.

## Sanity, time and the end of a session
- `/keeper party what:SAN` (only you) → 🧠 Set the loss (`0/1D10`, a Creature if any) →
  📢 Prompt everyone. The bot enters each loss, asks for INT and marks insanity.
  If you include a dying hero, **Posted** replaces the private warning as sending starts.
  A failure changes that reply. If delivery is uncertain, check the channel before sending another.
- Submit **Sanity loss** within 30 minutes of the roll. After that, use `/keeper adjust` for
  a missed loss. If the bout question is already open, answer it instead. An award or preset
  loss can still be claimed on a recovered prompt. Check before sending another.
- The loss post: 🌀 Roll the bout in real time (Keeper) or in summary (Keeper), 🐙 The Mythos
  caused it (Keeper), ✨ Roll an insane talent (Keeper); a summary's 📝 Apply to Ada (Keeper).
  End insanity #6 (Keeper) · Ada comes after `/keeper day` or `/keeper development`.
- Undoing today's Luck reduction in History puts any outstanding INT roll and unused
  insanity choices on the reversal. If a rolled phobia's Add button reopens a form,
  enter the name on the roll.
- `/keeper day` posts 🛏️ A day's rest (Keeper): press it once, or use `/keeper rest`.
  Use **Wakes up (Keeper)** if a hero knocked out by a failed CON roll comes round.
- `/keeper luck_recovery` skips Dead heroes. If another Keeper already ran it, check the
  warning before pressing **Run it again**. A ruleset switch asks you to confirm the new rule.
- `/keeper development` gives each player 📈 Roll my improvements (you may press for them).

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
Keep an eye on **Waiting on you** in `/keeper panel`.
**Dismiss an item…** hides it only for you and leaves the post unchanged. Use **Undo** now or **Show dismissed…** later to bring it back.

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
**移除一项…**只会隐藏你自己列表中的该项，原帖不变。可立即按**撤销**，也可稍后选**查看已移除项…**恢复。

## After a bot restart
- Unless you press a dead button, the bot says nothing: open `/keeper panel`, read Waiting on
  you. Recover a preset loss or award from its button. For a roll's available controls, use
  `/rolls roll:22` in its original channel. Keep the original result.
- Private and concealed checks keep their code after posting. Use `/rolls code:a3f91c` with the code shown. Only public checks advance the number.
- Something looks wrong: `/report text:...` in that channel. Only you see the reply.

## What the bot does not do
- NPCs: no sheets, hit points, Luck or Luck spends; no Look Out Master. No chases.
- Spells (take MP or SAN with `/keeper adjust`), weird science, burn and stun, firing arcs,
  suppressing fire, clocks (rounds, hours, a jam), Credit Rating and cash between adventures.
