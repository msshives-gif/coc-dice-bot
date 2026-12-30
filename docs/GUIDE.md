# Call of Cthulhu bot: quick guide

`/help` in Discord shows the same guide by topic, starting from what you need next (only you see it).

Type `/` in Discord and pick a command to see its options. `/language` switches the bot between English and Chinese for you.

---

# For players

## Things to know first

- **"Only you can see this"** means a private reply. Nobody else sees it.
- Buttons under a roll (**Spend Luck…**, **Push**, **Tick**) last up to 30 minutes. Your next roll can end them sooner. **Tick** saves the skill for an improvement check.
- A button marked **(Keeper)** is the Keeper's. The bot refuses it to players.
- In a campaign's channels you always roll the investigator you joined with.

## Making an investigator

1. `/character create` asks for name, occupation, age, residence and birthplace. In a campaign channel it defaults to that campaign and ruleset. Saved steps may be posted to the campaign.
2. Pulp starts on Archetype. Then set characteristics and Luck in `/character edit investigator:<name>`. **Roll**, use point buy or quick fire, or type them in.
3. Once characteristics and Luck are set, press **Occupation & skills** or use `/character creation investigator:<name>`.
   - **7th edition:** Characteristics → Age (if enabled) → Occupation → Choices → Points → Review
   - **Pulp:** Archetype → Characteristics → Talents → Occupation → Choices → Points → Review
4. **Review** lists what blocks finishing and links to each fix.
5. Press **Finish creation** and confirm. This doesn’t join a campaign. Use `/campaign join`.

- **Experience package:** if the campaign allows it, press **Experience package** on the Points step. Check the package preview for costs and benefits.
- Resume a draft (in its channel if shared):
  - Pulp archetype or core choice pending? Use `/character creation investigator:<name>`.
  - Missing characteristics or Luck? Use `/character edit investigator:<name>`. **Roll** or enter them, then press **Occupation & skills**.
  - Otherwise, use `/character creation investigator:<name>`.
- **Build it together:** `/character create open_build:True` lets everyone in the channel see, edit and finish the draft. Use a private channel.
- **From a filled-in sheet PDF:** `/character import sheet:<file>` makes a new draft.

## Your sheet

| To | Use |
|---|---|
| See it | `/character view` (`public:True` shows the table) |
| Edit it | `/character edit investigator:<name>` |
| Get the PDF | `/character pdf` |
| List yours | `/character list` |
| Choose who rolls (outside a campaign) | `/character select investigator:<name>` |
| Change HP, MP, SAN or Luck in a campaign | `/adjust hp:-3 reason:Fell` |

`/adjust`: `+2` or `-3` changes a value; a bare number sets it (`mp:7`). It is posted for the table, and setting a lower number asks first.

## Start, join or leave a campaign

- Start with `/campaign create name:<name>` in your play channel. You become Keeper and Keeper tools appear in the `/help` menu.
  By default the bot links this channel and publicly posts the campaign name and number here. Set `link_channel:False` to skip both.
- Join with a finished investigator who plays nowhere else. The ruleset and any experience package must be allowed.
- In the campaign channel, use `/campaign join` and fill in `character:` with your investigator’s name. An invitation lets you in at once. Otherwise the Keeper reviews your request. On a single-game server the option is `investigator:`.
- `/campaign leave`: your investigator keeps its values.
- `/campaign info`: this channel's campaign, its Keeper and its rules.

## Rolling

| To | Type |
|---|---|
| Roll a skill or characteristic | `/check target_or_skill:Spot Hidden` (or `STR`, `Luck`, `SAN`, a number) |
| Bonus or penalty dice | `bonus_penalty:1` / `bonus_penalty:-1` (up to 2) |
| Set the difficulty | `difficulty:Hard` or `difficulty:Extreme` |
| Two skills, one roll | `also:Survival (Desert)` (`need:` both or either) |
| Opposed roll | `opposed:True`; the other side presses **Roll against** |
| Plain dice | `/roll expr:2d6+1` (`1d8+db` adds your damage bonus) |
| See your recent rolls | `/rolls`; one roll: `/rolls roll:12` |

Under a roll, where they apply:

- Use **Spend Luck…** to spend Luck and lower the number you rolled. In a campaign the Keeper must allow it (on by default for Pulp). Standalone rolls can use personal Luck. Prices are shown to you only.
- **Push**: agree with the Keeper first what you try and what failure costs. The form asks what you do differently, then rolls at once. No Luck on a pushed roll.
- **Tick** saves the skill for an improvement check. Press it yourself. Missed it: `/character tick skill:<skill>`.

**Secret rolls:** `hidden:True` is refused in your campaign's channels. Ask the Keeper to link a private channel for the two of you, and roll there without it.

## Fights

- Attack: `/check target_or_skill:Brawl weapon:unarmed`. Leave out `weapon:` and the bot asks.
- Melee: add `opposed:True`; the Keeper presses **Roll against** for the foe.
- Guns: add `range:`, `shots:` (several shots) or `bullets:` (automatic fire or a burst). Only tracked sheet weapons deduct rounds. Track list-only guns yourself.
- You hit: press **Roll damage: <weapon>**. The Keeper applies damage and armour.
- Damage from no roll (a fall, glass): `/adjust hp:-3 reason:Glass`.

## Sanity

- Roll `/check target_or_skill:SAN`. In a campaign, the Keeper uses **Sanity loss (Keeper)** on a participant’s public roll.
- In a campaign the bot keeps each game day's total and asks for an INT roll or a bout when a loss calls for one.
- Pulp: once the loss is entered, use **Reduce with Luck** on its post when it is offered.
- When the Keeper prompts the party, press **Roll** on the prompt post.

## Wounds and healing

- When hurt or dying, press the **Roll CON** button the bot gives you.
- Roll First Aid or Medicine with `/check`. On success, where you rolled matters.
- In a campaign, the healer can pick an injured participant with **Heal**.
- Outside a campaign, Pulp **Heal** treats your own hero immediately. Standard 7e has no **Heal** button there.
- In a campaign the Keeper posts rest and recovery rolls.

## Improvement

- Ticks come from the **Tick** button on your successful skill rolls (or failed ones, if the Keeper set that house rule).
- End of a session: the Keeper opens the development phase. Press **Roll my improvements: <name>**.
- Outside a campaign: `/character development`.

## Pulp heroes only

`/pulp scratch`, `cheat_death`, `shrug_fumble`, `conscious` and `talent_luck` spend Luck the Pulp way (each asks first). `/pulp wound damage:<n>` takes one hit; `/pulp heal kind:<kind>` heals. `/pulp talents` lists your talents. `/pulp reference topic:<topic>` has short reminders.

---

# For the Keeper

## Set up a campaign

- In your play channel, run `/campaign create name:<name> ruleset:<Standard Call of Cthulhu 7e or Pulp Cthulhu>`. This links the channel and publicly posts the campaign name and number here. Use `link_channel:False` to skip both.
- Link more places: `/keeper channel link:True target:#channel` (a channel, forum or thread in this server; without `target:` it is the place you are in). `link:False` unlinks.
- Threads under a linked channel belong to its campaign. The bot cannot post into a forum itself, so keep a text channel linked too.
- `/help` shows you the Keeper's tools once you run a campaign.

## People

| To | Use |
|---|---|
| Invite, or approve a request | `/keeper invite user:@name` (or Keeper Console → **Review a join request (Keeper)…**) |
| Remove a player | `/keeper remove user:@name reason:<why>` |
| Assistant Keeper | `/keeper assistant user:@name enabled:True` (`False` revokes) |
| Rename | `/keeper rename name:<new name>` |
| End (archive) | `/keeper end` (asks first; investigators are released) |

- Only you, not an assistant, can use `assistant`, `channel`, `rename`, `end`, and change `rules`.
- An assistant cannot also play an investigator in the campaign, and Keepers do not join with one.

## Rules: `/keeper rules`

With no options it shows the rules. Each option changes one; the table is told what changed. Defaults in brackets.

| Option | What it sets |
|---|---|
| `ruleset` | Standard 7e or Pulp. Switching to Pulp turns Luck spending on |
| `critical_max` | Criticals at or under this, 1 to 5 [1] |
| `fumble` | Rules as written (96-100 below 50, else 100) or Only 100 [rules as written] |
| `luck_spending` | Players may spend Luck to lower a roll [off; on for Pulp] |
| `luck_cap` | Both rulesets. Most Luck on one roll: no limit, 10 or 25 [no limit] |
| `improvement` | Ticks on successful rolls (the book) or failed ones (house rule) [successes] |
| `skill_cap` | Highest starting skill, 30 to 200, 0 = no cap [80] |
| `packages` | Experience packages at creation and on joining [on] |
| `age` | 7e: the age table changes characteristics at creation [on] |
| `mythos_hardened` | Cthulhu Mythos above Sanity halves later losses [off] |
| `modern` | Offer Computer Use and Electronics [off] |
| `other_rulesets` | Investigators of the other ruleset may join [off] |
| `creation_log` | Post saved creation steps in the campaign channel [on] |

Pulp options:

| Option | What it sets |
|---|---|
| `talents` | Talents per hero at creation, 0 to 4 [2] |
| `certain_death` | Allow Avoiding Certain Death [on] |
| `halve_sanity` | Allow halving a Sanity loss with Luck [on] |
| `fumble_cost` | Luck to avoid extra trouble from a fumble or malfunction on a Fighting or Firearms roll: 10, 25 or not allowed [10] |
| `talent_pick` | Who picks the effect of Scary, Shadow and Handy: Keeper or player [Keeper] |
| `low_hp` | Low-pulp hit points for drafts made for it [off]. For a finished hero: `/keeper low_hp investigator:<name> on:True` |

## The Keeper Console: `/keeper panel`

Private. Shows the roster and what is waiting on you. **Inspect an investigator…** then:
- **Adjust HP·MP·SAN·Luck (Keeper)**, **Add condition (Keeper)**, **Remove condition (Keeper)…**, **Change sheet (Keeper)**
- **History** → **Revert a change (Keeper)…** can undo resource changes, conditions and Pulp talent changes made with `/keeper change`. For skills or characteristics, run that command again. You cannot undo a revert.

## Rolls you make or ask for

- **Concealed roll:** `/keeper check investigator:<name> subject:Listen` (`difficulty:`, `bonus:`, `penalty:`). This and **Roll it hidden** hide results from players. The primary Keeper can also see an assistant’s roll. **Post it** shares the result in the campaign channel.
- **Ask the party:** in the campaign channel, `/keeper party what:<skill, Luck or SAN>`. You get the party's values, high to low, then **Prompt picked** or **Prompt everyone** (one post pings them; each presses **Roll**). **Roll it hidden** rolls for one picked name. Luck readouts add **Group Luck roll**.
- **See a sheet:** `/keeper sheet investigator:<name>`, or `/keeper pdf investigator:<name>`. Only you see them.

## Changing an investigator

- Resources: `/keeper adjust investigator:<name> hp:-7 reason:Rifle` (also `mp:`, `san:`, `luck:`). `+2`/`-3` changes; a bare number sets.
- Skills, characteristics, talents: `/keeper change investigator:<name> what:Spot Hidden value:+5 reason:<why>`.
- Both post in the channel; `quiet:True` shows only you (History still keeps it).

## Fights, Sanity and wounds

- **Damage:** on the damage post, **Armour (Keeper)** sets armour, then **Apply to… (Keeper)** picks who takes it. NPC hit points are not tracked. Any other hit: `/roll`, then `/keeper adjust`.
- **Sanity:** use **Sanity loss (Keeper)** on a player’s public SAN roll. For the party use `/keeper party what:SAN` → **Set the loss** (e.g. `0/1D6`) → **Prompt everyone**. The bot tries to enter each loss. If a bout may still be running or entry is refused, check the notice and use **Sanity loss (Keeper)** on that roll for the missing loss.
- **Bouts:** `/pulp table table:` includes standard 7e bouts of madness and phobias.
- In the campaign channel, `/keeper day` starts a new day and resets the Sanity count. Give the current day’s rest once with **A day's rest (Keeper)** on that post or `/keeper rest`.
- **Major Wounds (7e):** `/keeper recovery` posts the week's recovery rolls.

## Awards and the end of a session

- On `/keeper party what:SAN` or `what:Luck`, press **Set an award** (e.g. `1D6` or `3`). Then press **Prompt picked** or **Prompt everyone** on that readout to send it. Players press **Roll my award**.
- In the campaign channel, use `/keeper development` once you have players on the roster. Players press **Roll my improvements** or you can press for them.
- Use `/keeper luck_recovery` at session start for Pulp. In 7e use it after a session with Luck spending enabled.

## Before session one

1. Run `/campaign create` in the play channel with your ruleset. It links the channel and publicly posts the campaign name and number unless you set `link_channel:False`.
2. `/keeper rules`: set `luck_spending`, `improvement` and anything else you house-rule.
3. `/keeper invite user:@name` for each player; they make investigators and `/campaign join`.
4. For secret rolls, make a private channel per player (them, you, the bot) and `/keeper channel link:True` in it.
5. `/keeper panel` to check the roster; try `/keeper party what:Luck` to see it work.

---

# When something looks wrong

- If a roll button expires, keep the original result; don't reroll. `/rolls roll:<number>` in the same channel brings back the buttons still open to you, also after a bot restart.
- **"This menu was just redrawn. This press saved nothing. Pick again."** Pick again on the menu now showing.
- **A screen expired or vanished:** run its command again (`/keeper panel`, `/character view`). For a draft, use the command on your `/help` card or see Making an investigator. Saved work is kept; unsaved form entries are not.
- **"Saved, but the table post failed."** The Keeper reverts it in History before anyone enters it again.
- **Development buttons expired:** the Keeper runs `/keeper development` again in the campaign channel. Unrolled ticks stay.
- **Free dice.** Use `/roll expr:2d6+1` or include `db` from your investigator. It has no sheet effect or history. Only you see `/roll expr:d20 hidden:True` when allowed. Campaign players cannot hide rolls in campaign channels.
- **A bug:** `/report text:<what looked wrong>` in that channel (`roll:<number>` to point at a roll). Only you see the reply. The host can read your text (up to 1,000 characters), location and recent activity. Wait 20 seconds between reports in this game. Check the optional file for spoilers before sharing. It replaces people's names and Discord IDs.
