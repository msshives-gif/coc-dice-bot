# Keeper guide: running Pulp with the dice bot

Use the campaign channel or a thread under it. Give the bot and everyone playing access to the thread. A thread linked separately uses its own campaign. “Only you” means a private reply. Button lifetimes vary. Press an expired button to recover a saved question.
A button marked (Keeper) is yours; the bot refuses it to players.

## Before the first session
- `/campaign create name:Blackwater ruleset:Pulp Cthulhu` in the channel you play in.
- To use a whole forum, run `/keeper channel link:True target:#scenes` from the campaign channel in the same server. Use `link:False` to unlink it. Pick an individual post instead to give it a separate campaign. Without `target`, you link or unlink the place you are in.
- Run commands inside a forum post. Keep a text channel or individual post linked for announcements from elsewhere. The bot cannot post to a forum or media channel directly.
- `/keeper rules` shows the rules; an option changes one (`luck_spending:True`,
  `skill_cap:0` for no cap, `talents:`, `certain_death:`, `fumble_cost:`). Changes are posted.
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
