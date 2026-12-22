# Player guide: the dice bot at the table

Use the campaign channel or a thread under it. Results are public unless marked "only you". Button lifetimes vary. Return to the thread to use its roll buttons.

## Before the first session
- `/character create` opens a form; the editor then walks you through archetype, rolling,
  talents, occupation and skills. Come back to it with `/character edit investigator:Ada`.
- From a filled-in PDF: `/character import sheet:` makes a draft. Read its warnings.
- Weapons: 🎒 Story, gear, weapons → 🔫 Weapons → ➕ Add weapon or 📋 Pick from list.
- Finish: ✅ Review & finish (full check), or ✅ Finish unchecked, then ✅ Confirm unchecked.
- `/campaign join investigator:Ada`, then wait for the Keeper to approve you.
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

## After a bot restart
- Ordinary party prompts end at restart. Use `/check` if you still owe the roll. For a preset
  loss or award, press the original button. `/rolls roll:23` in the same channel brings back
  available controls. Keep the original result.
- Something looks wrong: `/report text:...` in that channel. Only you see the reply.
