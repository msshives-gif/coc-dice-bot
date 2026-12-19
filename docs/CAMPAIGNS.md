# Campaigns and the Keeper Console (Milestone 3A)

Status: first vertical slice. Combat, Sanity rolls, Luck spending and progression are **not** part of it.

## 1. What exists today (inspected before designing)

* Investigators belong to a Discord user (`investigators.owner_user_id`) and hold their data: characteristics, skills, and current HP/MP/SAN/Luck (`hp_current`, `mp_current`, `san_current`, `luck`; stored as numbers from the end of character creation).
* The investigator used for `/check` comes from `active_investigators` (scopes `guild:<id>`, then `global`). `ARCHITECTURE.md` already reserved a `campaign:<id>` scope ahead of the guild.
* `/check` resolves its target in `cocbot/characters/check_target.py`. Success levels come from `mechanics.checks.success_level(roll, target, rules)`. `CheckRules` already parameterizes the critical range (`critical_max`) and the low-skill fumble range, but at the time nothing passed a non-default instance, and the check embed computed its band with the default rules (a campaign's rules now reach `/check` in its channels: §5).
* All ownership checks live in `InvestigatorService`; Discord views re-check the clicking user. This slice keeps that pattern: **every campaign operation goes through `CampaignService`, which checks the acting user's role on every call**, including every button callback. Three reads carry no member data and check no role: the rules applied to rolls in a campaign's channels, `/campaign info` in one of its channels (its name, Keeper, rules and ruleset), and what character creation reads of a campaign (its name, ruleset, whether it takes other rulesets, cap on starting skills and number of Pulp talents; docs/PULP.md, "Making a character for a campaign").

## 2. Data model (migration 013, additive)

```
campaigns                      campaign_id, name, status (active|archived), created_by, created_at
campaign_channels              channel_id PK, campaign_id, guild_id, added_by
                               (a channel belongs to at most one campaign; a server can host many)
campaign_members               (campaign_id, user_id) PK, role keeper|assistant|player,
                               status invited|requested|active|removed, invited_by, updated_at
                               (exactly one active primary keeper per campaign — partial unique index)
campaign_investigators         (campaign_id, investigator_id) PK, user_id, status active|left,
                               hp, mp, san, luck            ← no longer read or written (migration 108)
                               (one active investigator per player per campaign — partial unique index)
campaign_conditions            id, campaign_id, investigator_id, label, added_by/at, removed_by/at,
                               state_key, state_source   ← migration 117: a wound state the bot set (below)
                               bot_key                   ← migration 118: an insanity the bot set (below)
campaign_events                append-only audit log (see §6); database triggers forbid deletes and edits
campaign_rules                 (campaign_id, version) PK, rules_json, created_by, created_at
                               (the highest version is current; older versions are kept)
```

Campaigns are not bound to one server: they are linked to *channels*, which may be in different servers. The server a campaign was created in has no special rights.

## 3. Source of truth

| Data | Owner | Where it lives | Who can change it |
|---|---|---|---|
| Characteristics, skills, maximum HP/MP/SAN (derived) | player | `investigators`, `investigator_skills` | the player (as before) |
| Current HP/MP/SAN/Luck, in no campaign | player | `investigators.*_current`, `luck` | the player (the sheet editor, play) |
| The same values while the investigator plays in a campaign | player's investigator | `investigators.*_current`, `luck` | only through the campaign's channels: the player (`/adjust`, posted in the channel; Luck spends and Pulp actions there); Keeper / assistant Keepers (`/keeper adjust`, the panel); two other cases: a participant's First Aid or Medicine roll there heals another participant through **Heal**, and a participant's Psychoanalysis success there gives another participant Sanity through **Treat** (each posted, in the history, the roller as actor; docs/PULP.md "Psychoanalysis") |
| Session conditions | campaign | `campaign_conditions` | Keeper / assistant Keepers; the bot sets and removes its own (below) |
| Campaign rules | campaign | `campaign_rules` | primary Keeper |

* **Conditions the bot sets.** The bot sets three kinds of condition on a participant, each marked as its own by a key, so a Keeper's free-text condition (no key) is never taken for one or touched by the bot:
  * **Wound states** (both rulesets, each by its own rules, chosen by the campaign's ruleset): Dead, Dying and Unconscious, and in a standard 7e campaign also Major Wound and Stabilised, with a `state_key` (and `state_source`, the history line of the hit or heal). Pulp: docs/PULP.md, "States the bot holds". Standard 7e: docs/ROLLS.md section 10 and the table below. The bot sets and clears these itself; Dead goes by the Keeper, by reverting the hit, or (Pulp) by Avoiding Certain Death. Each is set or removed as a condition line in the history under whoever made the change. They show beside hit points on the Console and the sheets, and a roll by a marked participant says so without being refused.

    | Standard 7e state | Set when | Removed when |
    |---|---|---|
    | Major Wound | one hit of half the maximum or more (rounded up for an odd maximum; ours) and not more than the maximum; the post says prone and carries **Roll CON** for that player above 0 | any gain that brings hit points to half the maximum or more; an Extreme success on the week's recovery roll; the Keeper; reverting the hit |
    | Dead | one hit of more than the maximum; a dying investigator's **Roll CON (dying)** fails | the Keeper, or reverting the hit |
    | Dying, with Unconscious | 0 hit points with a Major Wound marked (from this hit or an earlier one); an hourly roll of a stabilised investigator fails (the hit point is lost) | First Aid (Stabilised in its place); any other gain above 0 (ours: a Keeper's adjust or a rest is the table's call); reverting the hit |
    | Stabilised | a First Aid heal on a dying investigator (1 hit point); the post carries **Roll CON (hourly)** for that player | a Medicine heal (Unconscious goes too); any other gain; the hourly roll failing (Dying again) |
    | Unconscious (from 0) | 0 hit points with no Major Wound (regular damage never kills) | any gain above 0 except First Aid on the dying |
    | Unconscious (CON roll) | the Major Wound's **Roll CON** fails | the Keeper, or reverting the hit |

    On the Heal chooser of a standard 7e First Aid or Medicine success, the dying and the stabilised come first, marked. Medicine on a dying investigator is refused (First Aid first); First Aid on a stabilised one is refused (Medicine next; ours). The heal's post states the once and within-an-hour rules (First Aid) or the hour and the Hard roll on a later day (Medicine); the bot keeps no clock.
  * **Insanities** (both rulesets; docs/PULP.md, "Sanity over a day"): *Indefinitely insane*, *Temporarily insane (N hours)* and *Permanently insane*, with a `bot_key`. The bot only sets these (a `sanity_insanity` line in the history); it never removes one, and a new day removes none. They are listed with the Keeper's own conditions. A Psychoanalysis **Treat** halves a temporary insanity's hours in its text (docs/PULP.md "Psychoanalysis").
  * **Talents suspended** (Pulp heroes; docs/PULP.md "Talents in play", "Talents suspended"): *Talents suspended (N rounds)* or *Talents suspended (until a crisis)*, with the `bot_key` `talents_suspended`, set when a bout of madness about a participant comes up Amnesia. The bot removes it on **Talents return** or a successful **Crisis: Luck roll**; the Keeper removes it as any other. Unlike the others it does refuse: while it is held, a talent's active use is refused in words and its automatic effects are not applied.

  A row carries one key or the other, never both; the bot's clean-up of wound states reads `state_key` only, and the insanity checks read only the insanities' `bot_key` values, so none touches another's. All are ordinary conditions otherwise: on the Console and the sheets, removable by the Keeper with **Remove condition…**; wound states and insanities inform and never refuse (a marked participant can still roll and act). One change that does both (an `/adjust`, `/keeper adjust`, the Console's Adjust or a table's **Apply** that leaves a hero dying and loses 5 or more Sanity) is one post with both sets of lines and both sets of buttons: the dying hero's for that player, **Roll INT** for that player and **The Mythos caused it** for the Keepers.
* **One set of values.** An investigator has one current HP, MP, SAN and Luck, its own, shown the same on its sheet, in `/check`, on the Keeper Console and in every channel. Joining copies nothing and leaving keeps everything: the numbers are the investigator's.
* **One campaign at a time.** An investigator playing in one active campaign cannot join or be approved into another; the player leaves the first one first.
* **While it plays, the numbers change only in the campaign.** `/adjust`, `/keeper adjust`, the panel, Luck spent on a roll and the Pulp actions in the campaign's channels change them, posted there and kept in the campaign history. Anywhere else (another channel, a direct message) its Pulp actions and Luck spends are refused, and the sheet editor's HP·MP·SAN form and the Luck field of its characteristics form are unavailable, saying to use `/adjust` in the campaign's channel. A check can still be rolled there; it just cannot take Luck. An investigator in no campaign is edited as before.
* **Maxima are never copied.** They are always derived from the characteristics, and current values are capped at the current maximum when read (same rule as M1). A later drop of a maximum lowers a value above it; a rise does not raise it.
* **One read path:** `CampaignService.context(user, channel)` decides whether a request is "in campaign C" (which rules apply, where a change is logged). `/check`, the player's sheet in that channel, and the Keeper Console read the same investigator.
* In a campaign channel, the player's sheet carries a note naming the campaign. The editor's HP button is disabled there (labelled **Use /adjust here**) and in other channels while the investigator plays (§7).
* An investigator that is active in a campaign cannot be archived or deleted until it leaves the campaign.
* **Copies.** `/character copy` saves a separate investigator with everything on the sheet and its current values, in the source's state (a draft stays a draft), in no campaign and not active; nothing links it to the source afterwards. Finishing character creation also saves "<name> (as created)" with the archived investigators (`/character restore` brings it back). To play the same character in a second campaign, play a copy there. A hero finished in a campaign's channel by someone who does not run that campaign is offered a **Join** button that does what `/campaign join` does.

## 4. Roles and permissions (enforced in `CampaignService`)

| Action | Primary Keeper | Assistant Keeper | Player (member) | Anyone else |
|---|:-:|:-:|:-:|:-:|
| See the Keeper Console, roster, history | ✔ | ✔ | — | — |
| Adjust the resources of any participant (`/keeper adjust`, the panel) | ✔ | ✔ | — | — |
| Adjust their own investigator's resources (`/adjust`, in the campaign's channel) | — | — | ✔ (a participant) | — |
| Add/remove conditions, revert an event | ✔ | ✔ | — | — |
| Invite, approve, remove players | ✔ | ✔ | — | — |
| Link/unlink channels, change rules, add/remove assistants | ✔ | — | — | — |
| Join with own investigator (if invited, or by request), leave | — | — | ✔ | request only |
| Read another player's permanent collection | ✘ | ✘ | ✘ | ✘ |

* Sharing a Discord server grants nothing beyond `/campaign info` in a campaign's channel (its Keeper and rules) and what character creation shows of the server's campaigns (name, ruleset, cap and number of Pulp talents, to make an investigator for one). A Keeper sees an investigator only while it participates in a campaign they administer, and only its campaign view.
* "Not found" and "not authorized" give the same answer, so other campaigns can't be discovered by guessing ids.
* Permissions are checked when an action runs, not when the panel was drawn. Removing an assistant takes effect on their next click, even on a panel that is already open.

## 5. Campaign rules (`campaign_rules`, versioned)

Only settings the engine actually supports are offered:

| Setting | Values | Engine hook |
|---|---|---|
| Critical range | 1 (RAW: 01 only) to 5 | `CheckRules.critical_max`; a roll ≤ N is a Critical (as the engine implements it, independent of the skill value) |
| Fumble rule | `raw` (96–100 when the number the roll must reach, by difficulty, is < 50; else 100) or `only_100` | `CheckRules.fumble_low_skill_threshold` |
| Cap on starting skills (`skill_cap`) | 30–200, or 0 for none; 80 unless the Keeper changes it | character creation for investigators made for the campaign (docs/PULP.md, "Making a character for a campaign"); a note when a hero over it joins |
| Which skill rolls offer an improvement tick (`improvement_on`) | `success` (the default, the book's rule) or `failure` (a house rule: failed skill rolls offer it, successes do not) | the roll's Tick button and its "Improvement check" line (docs/ROLLS.md, "Improvement"); the rules summary names the house rule when it is on |
| Experience packages (`experience_packages`, `/keeper rules packages:`) | allowed (the default) or not | character creation for investigators made for the campaign may take one (docs/PULP.md, "Experience packages"); joining or approval with one is refused while not allowed |
| Age modifiers (`age_modifiers`, `/keeper rules age:`) | on (the default) or off | the Age step of standard 7e drafts made for the campaign (docs/ROLLS.md, "Age at creation"); off: the step changes nothing and Review says so; a band applied before it was switched off stays applied |
| Who picks a two-effect talent's effect (`talent_pick`) | `keeper` (the default) or `player` | `/check declare:` for Scary, Shadow and Handy when both effects are possible: `keeper` posts a request a Keeper answers before the roll (docs/PULP.md, "Talents in play"); `player` has the player name it. Under `keeper` a Keeper's or outsider's own hero rolling in the channel names it too: only a participant's roll asks the Keeper |

There is no setting for private rolls any more: see "Rolls are open to the Keeper; private channels" below. A campaign whose stored rules from before still say `roll_visibility: private` reads and plays as public, and setting it to private is refused (the field stays in the stored rules, which upstream's code reads).

Every change creates a new version with author and time. Checks in a campaign channel by a participating player use the current version, and the result shows the campaign name and rules version. Checks anywhere else use RAW rules, as before. Luck spending is a setting too (`/keeper rules luck_spending:`), and Pulp adds its own (docs/PULP.md).

**Luck recovery** (lane Lk). `/keeper luck_recovery` (Keeper or assistant) rolls it for every active participant at once and posts one table in the campaign's channel. A standard 7e campaign rolls the Keeper Rulebook's recovery (p. 99): 1D100 above current Luck adds 1D10, otherwise nothing, never past 99. It belongs to the optional rule for spending Luck, so it runs only while `luck_spending` is on, and is refused, saying so, while it is off (`/keeper rules` names the recovery while it is on). A Pulp campaign rolls Pulp's (docs/PULP.md 2.9). Each gain is in the campaign history and the Keeper can revert it from the history screen like an adjustment (a "no gain" changes nothing and leaves no history line). The bot knows nothing of sessions, so a recovery made in the last twelve hours (for the campaign by the Keeper; for an investigator by `/pulp recover` outside campaigns) is not run at once: the prompt says when and by whom it was made and the button reads **Run it again**. Nothing is refused for it. No toggle is shown for pushed rolls (always offered, docs/ROLLS.md section 8) or combat options, and standard 7e has none for Sanity (Pulp has one, docs/PULP.md); those don't exist yet.

### Rolls are open to the Keeper; private channels

In a campaign's channels, a participant's `/check`, `/roll` and Pulp actions are open to the Keeper. Each of them there (a `/check`, a Keeper-picks request and its roll, a Pulp Luck spend, `/pulp table`, `/pulp heal`, an applied `/pulp wound`, a talent change) is posted in the channel; `/check hidden:true` and `/roll hidden:true` by a participant are refused there, with nothing rolled. Hiding still works where there is no Keeper to see for: a Keeper's or assistant's own hidden `/check` or `/roll`, one by someone who does not play in the campaign, and any outside a campaign's channels.

For rolls the rest of the table should not see, the Keeper gives each player a private channel:

1. In Discord, the Keeper creates a channel per player and lets only that player, the Keeper, any assistant Keepers and the bot see it (Discord's channel permissions).
2. In that channel, the Keeper runs `/keeper channel link:True` (with `campaign:` if they run more than one). A campaign takes any number of linked channels.
3. The player's `/check` and Pulp actions there are campaign rolls like any other: the player rolls with the campaign view of their hero, under the campaign's rules, and both the player and the Keeper see them as they happen (`hidden:true` on `/check` or `/roll` is refused there too, as above).

The bot cannot tell whether a linked channel is private: who can read a channel is set by Discord's permissions, not by the bot, and every linked channel behaves the same. Rolls made before this change that were stored private stay private, and their "private roll" lines stay in the campaign history.

### The Keeper's view of a sheet and concealed checks

* **The sheet.** `/keeper sheet investigator:` (the same autocomplete as `/keeper adjust`), or **Sheet** in the panel's investigator detail, shows a Keeper or assistant an active participant's whole sheet as the player's own sheet view draws it (characteristics, derived values, skills, talents, occupation, backstory, with the campaign's HP, MP, Sanity and Luck), privately and read-only. Anyone else, a Keeper of another campaign included, is refused.
* **Insanity and horrors on the Keeper's side** (lane IN; docs/PULP.md "Sanity over a day"). A Sanity loss of a participant who still holds an insanity the bot set says another bout of madness follows (in a Pulp campaign with the Keeper's bout buttons, once per loss; a `sanity_bout_again` line in the history); a Keeper's own free-text condition does not count. The Keeper's Sanity-loss form has an optional **Creature** box: a named loss counts toward that creature's tally, capped at the formula's maximum, and the Keeper's sheet and the panel's investigator detail list the tallies ("Used to horrors: Deep ones 6/8"). `/keeper development` counts a development phase (a `development_phase` line, once in 12 hours) and every tally falls by 1. The tallies are added up from the tagged losses each time (no stored counter); a loss made by a plain adjustment names no creature and counts toward none.
* **A concealed check.** Some rolls are the Keeper's to make for the player, so the player does not learn how it went: reading people with Psychology is the usual one (Keeper Rulebook pp. 70 and 72), and the book allows a pushed roll to be made this way too (p. 97). `/keeper check investigator: subject: [difficulty] [bonus] [penalty]` rolls a skill or characteristic of that participant with their value and the campaign's rules, as `/check` would, and shows the result only to the Keeper. It offers no Luck, no Push and no talent buttons (our reading: the Keeper decides what a concealed result costs or allows; for a concealed second attempt the Keeper rolls another). The player is told nothing and their `/rolls` does not list it.
* **How it is stored** (`cocbot/campaigns/concealed.py`). An ordinary roll with the Keeper as the roller, the participant's investigator, private, with no Luck scope; a `concealed_roll` event in the campaign history (the roll's number, subject, value and result) marks it concealed and is written in the same transaction. No column was added: the roll's `visibility` column only allows public or private, and changing what it allows would mean rebuilding the rolls table.
* **Post it.** The Keeper's private result carries **Post it**: it posts the result in the campaign's channel (the channel the Keeper is in when it is one of the campaign's, else the first linked) as a check the Keeper rolled for that investigator, and logs `concealed_post`. Once: a second press is refused. Without it the roll stays concealed. The button lasts as long as the private message can be edited (15 minutes).
* A player still cannot hide a roll in a campaign's channels (above): the concealed check is the Keeper's, never the player's.

## 6. Audit and corrections

`campaign_events` rows record: campaign, investigator (if any), acting user, kind, field, previous value, new value, reason, time.

* **Kinds:** resource changes, condition add/remove, joins/leaves/approvals/removals, role changes, channel links, rule changes, private rolls (stored before rolls in a campaign's channels were all opened to the Keeper), the Keeper's concealed checks and their posting, and reverts. Lane S2 (docs/PULP.md, "Sanity over a day"): `game_day` (a game day begins; its new value is the day's number), `sanity_insanity` (an insanity the bot found: indefinite, temporary or permanent; ref_id the loss), `sanity_int` (the INT roll read for a loss), `sanity_mythos` and `sanity_mythos_san` (**The Mythos caused it**: Cthulhu Mythos, and SAN brought down to the new maximum); none of them is revertible.
* **Sheet edits (lane B3).** A change to a finished investigator's skill value or characteristic while it plays in an active campaign (the sheet editor, `/character skill`, anything calling the characters service) writes one line to that campaign's history: who, which skill or characteristic, old → new (`b3_sheet_skill`, `b3_sheet_char`; "—" for a skill not trained before or cleared). Nothing is refused and nothing is posted in the channel; these lines are not revertible. The development phase's gains are logged the same way (`b3_develop`), and its Sanity as an ordinary `resource` change (revertible).
* **Append-only:** database triggers reject `DELETE`, and any `UPDATE` other than marking a row as reverted.
* **Revert:** a Keeper can revert a resource or condition event. Reverting creates a *new* event that restores the previous value, and it only works if the value is still what that event set. If someone changed it since, the revert is refused with an explanation instead of silently overwriting the later change. An event can be reverted only once.
* **Confirmation:** decreases, reaching 0, removing a player and reverts all need confirmation. Increases and adding a condition apply directly.

## 7. Discord interface

* `/campaign create`, `/campaign info`, `/campaign join`, `/campaign leave`. Joining in a channel linked to the campaign uses that campaign. A hero with skills over the campaign's cap on starting skills (and above their base; Credit Rating and Cthulhu Mythos excepted) joins with a note listing them (at most 8 by name, then how many more), which never blocks and is kept with the join in the history (as many names as its 200 characters hold, then how many more).
* `/character create campaign:` makes a draft for a campaign, picked from the list or typed: "none", else a campaign number (with or without "#"), else the exact name of one campaign in the list, in any case (docs/PULP.md, "Making a character for a campaign"); `/keeper rules skill_cap:` sets that campaign's cap on starting skills, and the rules summary shows it.
* `/keeper panel`, `/keeper invite`, `/keeper remove`, `/keeper assistant`, `/keeper channel`, `/keeper rules`, `/keeper adjust`, `/keeper sheet`, `/keeper check`, `/keeper development`, `/keeper day`, `/keeper rest`, `/keeper recovery`.
* **Healing over time** (lane S3; docs/ROLLS.md section 10). `/keeper day`'s post carries the Keepers' **A day's rest** (`/keeper rest` gives the same, for the latest day, once the button has gone), once per game day: each participant below the maximum with no Major Wound, not dying, stabilised or dead, gains 1 hit point (in a Pulp campaign the Pulp day's natural healing, 2, or 3 with Quick Healer); the post lists who got it and why the others did not. Each gain is an ordinary HP line in the history, which the Keeper reverts like any adjustment. `/keeper recovery` (a Keeper, in one of the campaign's channels) posts each participant with a Major Wound who is not dead, dying or stabilised (those are named in one line, with why; a roll pressed for one who has become so since is refused), past 25 on further messages, each with **Roll recovery** for its player (a Keeper may press it for them), once per post: the presser picks the dice in one select (none, one bonus, two bonus, one penalty, each with what earns it), and the bot makes the CON roll: failure nothing; success 1D3; Extreme 2D3 and the Major Wound removed; a fumble gains nothing and the post says the Keeper writes a lasting injury into the backstory. Posted again within twelve hours, it says when and by whom first and asks **Post it again**.
* **The game day and Sanity** (lane S2; the rules and our readings: docs/PULP.md, "Sanity over a day"). `/keeper day` (a Keeper or assistant, in one of the campaign's channels) begins the campaign's next game day and posts it there with each participant's SAN; creating a campaign begins day 1. Each participant's Sanity lost today is on every loss's post, on the panel's investigator view, on the Keeper's sheet and on the player's own sheet in the campaign. The bot sets the three insanities itself (§3, "Conditions the bot sets"): *Indefinitely insane* (the loss that takes the day's total to a fifth of the day's starting SAN; once a day), *Temporarily insane (N hours)* (the player's **Roll INT** on a loss of 5 or more succeeded; N rolled on 1D10) and *Permanently insane* (SAN reached 0). **The Mythos caused it** on such a post (Keepers) raises Cthulhu Mythos, once per insanity.
* **The development phase** (`/keeper development`, Keeper or assistant): one public message with a **Roll my improvements** button for each active participant; its player presses it (a Keeper may press it for them), and the bot rolls that investigator's ticked skills, writes the gains, clears its ticks, gives 2D6 Sanity for each skill that reached 90 (through the campaign's writer) and posts the list. The rule and the tick: docs/ROLLS.md, "Improvement".
* **Both sides are told.** An invite, a join or join request, an approval, a denial, a removal and a leave each post one short line in the campaign's channel naming the investigator (or the invited player) and mentioning the other party (the Keeper for a join, request or leave; the player otherwise). No channel is stored as the main one: the line goes to the channel the action happened in when it is one of the campaign's, else the first linked. If it cannot be posted, the action still stands and whoever acted is told privately that the other side was not notified. The panel's Adjust and condition changes post a line the same way, always (it has no quiet option); Revert does too, except for a change made with `/keeper adjust quiet:`, whose revert is told to the Keeper alone.
* A `/check` in a campaign's channel by someone who neither plays in it nor keeps it carries no campaign label and no Luck footer, and says that the investigator is not in the campaign and how to join (or that the request waits for the Keeper).
* **Quick adjustments** (`cocbot/campaigns/quick_adjust.py`, one writer for both commands). `/adjust hp: mp: san: luck: reason:` changes the caller's own investigator in the channel's campaign (exactly the participants `/check` gives the campaign view to); `/keeper adjust investigator: … quiet: campaign:` changes any active participant, for a Keeper or assistant (a typed name two participants share is refused with both listed). Each field takes the panel's grammar: `7` sets, `+2` / `-3` changes, blank leaves it; a relative change is applied to the value stored at that moment, and one that would pass 0 or the maximum stops there (the result says how much was asked; one stopped entirely is still listed, as already at the maximum or at 0). A set value outside 0..maximum, or anything else typed, is refused and nothing is written. There is no confirmation step: the control is that the change is public, logged under whoever made it, and revertible from the panel's History. A player's change is posted in the channel; a Keeper's is posted when the command is used in a channel of that campaign without `quiet`, else shown only to the Keeper. Everyone else's `/adjust` is refused privately with what to do instead (a Keeper: `/keeper adjust`; no investigator here: join the campaign; no campaign here: the sheet editor). The result lists each change (old → new of the maximum, with the difference), the panel's "reaches 0" mark, the reason, the outcome of the hit for an HP loss (relative, or a lower total typed) in a Pulp campaign (in `/pulp wound`'s words, exactly when `/pulp wound` would answer for that investigator there), and, on a Sanity loss, the day's total and, for a loss of 5 or more, **Roll INT** for the player (a post only the Keeper sees keeps the old reminder line instead; docs/PULP.md, "Sanity over a day").
* **A Sanity roll's loss** (`cocbot/campaigns/sanity_loss.py`, `cocbot/ui/sanity_loss_text.py`, `apps/discord_bot/sanity_loss_views.py`). A participant's `/check SAN` in the campaign's channel carries a **Sanity loss** button, on a success too, for the campaign's Keeper or assistants (anyone else is told privately). Its form takes the loss for this result (`3`, `1D6`, `1D4+1`) or the scenario's notation `success/failure` (`0/1D6`), of which the bot takes the left side on a success and the right side on a failure; anything else, or more than 10 dice or 100 sides on a side, is refused with an example before anything is written. The bot rolls the dice in the open, except on a fumble, which loses the most the failure side can give (Keeper Rulebook p. 154). The loss goes through the quick adjustments' writer with the Keeper as actor (logged; the panel's Revert works) and is posted with SAN old → new, the day's total and **Roll INT** on a loss of 5 or more (pp. 155-156; lane S2) and, on a failed roll, a line reminding the Keeper to choose an involuntary action (p. 154; nothing is automated). A loss of 0 is posted and changes no value. **Once:** the outcome is stored on the roll (`rolls.sanity_loss_json`, migration 109) in the transaction that writes it, and a roll with a stored loss (on it, or on a roll of its talent-replacement chain) is refused with the stored result; the button works for 30 minutes after the roll and only while the investigator plays in the campaign and the roll's channel is still one of the campaign's. A player's own `/adjust` is never blocked. In a Pulp campaign the post carries **Reduce with Luck** for that player, for 30 minutes from the post: it prices and reduces the loss exactly as `/pulp sanity` does (halving, the Resilient talent, asked for in a small form when the hero has it, with halving or without), gives back the Sanity the reduction removes, logs the Luck and the Sanity change, edits the post (this roll's loss after the reduction, SAN as it is now, the reminder decided on that loss); it is refused, with nothing spent, once the Keeper has reverted the loss, and works once (its Pulp request id is fixed per roll).
  Join requests are approved or denied from the panel (**Review a join request…**); `/keeper invite` on a user with a pending request also approves it, so no separate `/keeper approve` command is needed.
* The panel is ephemeral and shows:
  * the roster: HP/MP/SAN/Luck and conditions per investigator, plus pending requests;
  * an investigator detail view with **Adjust** (form showing current values, accepts `7`, `+2` or `-3`, optional reason), **Add/Remove condition**, **Sheet** (the whole sheet, privately), **History** (with Revert), **Refresh** and **Back**.
* All new text uses the existing `/language` preference (English / 简体中文 / bilingual), except the join note kept in the campaign history, which is stored in English.
* **Stale panels:** the Adjust form keeps the values it showed when it opened; if a field it is about to change has changed since (another Keeper, or a player's `/adjust`), submitting or confirming saves nothing and says so (`changed_while_confirming`).

### Implementation map

| Concern | Module |
|---|---|
| Schema | `data/sql/013_campaigns.sql` |
| Permissions, state, audit, rules | `cocbot/campaigns/service.py` (`CampaignService`) |
| Rule profile ↔ engine | `cocbot/campaigns/rules.py` (`CampaignRules.to_check_rules()`) |
| Campaign-aware `/check` | `cocbot/campaigns/checks.py` (`plan_check`) |
| Text (no Discord) | `cocbot/ui/keeper_text.py` |
| Sanity over a day (lane S2) | `cocbot/campaigns/sanity_day.py`, `apps/discord_bot/sanity_day_views.py`, `data/sql/118_sanity_day.sql` |
| A Sanity roll's loss (lane Rs3) | `cocbot/campaigns/sanity_loss.py`, `cocbot/ui/sanity_loss_text.py`, `apps/discord_bot/sanity_loss_views.py` |
| Quick adjustments (`/adjust`, `/keeper adjust`) | `cocbot/campaigns/quick_adjust.py`, `cocbot/ui/quick_adjust_text.py`, `apps/discord_bot/adjust_commands.py` |
| The Keeper's sheet view and concealed checks (lane Ks) | `cocbot/campaigns/concealed.py`, `apps/discord_bot/keeper_check.py` |
| Commands | `apps/discord_bot/campaign_cog.py` (`/campaign`, `/keeper`) |
| Console views | `apps/discord_bot/keeper_views.py` |

## 8. Out of scope (later milestones)

* **Rules engine:** combat, damage/Major Wound states, Sanity rolls and insanity, Luck spending, improvement checks.
* **Sharing:** sharing homebrew occupations to a campaign.
* **Interface:** a web dashboard.
