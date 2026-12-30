# CoC Dice Bot (Discord)

A Discord bot for **Call of Cthulhu 7th Edition**, focused on rules accuracy, clarity, and extensibility.
Built as a personal passion project to support real tabletop play rather than a novelty dice roller.

For the separate Imperium Maledictum bot, see [its setup guide](docs/im-setup.md).

---

## Features

### Core Dice & Checks

* **/roll** – Roll arbitrary dice expressions (`d20`, `2d6+1`, `1d100`, etc.); sums of dice and numbers
  (`1d3+1d4`, `1D10+1D6+2`) show each term's dice, and `db` adds your active investigator's damage bonus (`1d8+db`).
  The result is public unless you use `hidden:True` where allowed. It has no sheet effect,
  history entry or roll code.
* **/check** – Call of Cthulhu 7e skill or target checks

  * Accurate d100 mechanics
  * **Bonus / Penalty dice** implemented per RAW
  * Transparent **candidate roll visualization** (shows all possible tens combinations)
  * Success tiers: Fail, Success, Hard, Extreme, Critical, Fumble

### Investigators (characters) — entirely inside Discord

* **/character create** opens a form. A standard 7e investigator then lands on the sheet editor (buttons +
  forms) for characteristics (enter them, or roll with the standard 3D6×5 / (2D6+6)×5 method), trained
  skills, current HP / MP / SAN / Luck, and finishing; a Pulp hero lands on the first creation step,
  the **Archetype** (the step menu's **Sheet** opens the editor)
* **/character creation** opens the first unfinished step or **Review**. When characteristics or Luck
  come next, use **/character edit** to enter or roll them. A full roll asks before replacing
  any entered value. After Finish, reopen the sheet with **/character edit**.
* The editor's buttons are short enough for a phone (this fork): the first row is the creation path in
  order (Pulp: Archetype, Roll, Rearrange, Talents, Occupation & skills), the second row typing values
  by hand (Bio, STR-APP, INT-Luck, Skill, HP·MP·SAN), the third Make active, Rules or Pulp options,
  Archive and **Finish unchecked**, the fourth **Story & gear**
* **Occupation & skills**: occupation skill choices are made one group at a time — tick several skills in
  one menu (with category filter and EN/中文 search). Ticks that fill the group are saved at once; a
  partly filled group, or a change that would return occupation points (shown first), waits for
  **Save choices**. A
  dedicated **Interest skills** screen lists your personal-interest skills to edit, remove or add, and
  **Edit one skill…** changes a single skill without paging through forms
* **Skill points** puts occupation skills first. **Review** lists skills alphabetically.
  Both show every occupation skill and every skill holding points, with its present
  value, its base and where the points came from, and the Credit Rating range on that row. **Show all
  skills** adds the untouched skills. The point forms label each field with the skill's value and the
  points it has from that budget. On a Pulp hero's Skill points screen, **Review** opens the last
  step and turns blue when every pool is spent.
* **Specializations** (this fork): Language (Other), Pilot, Survival and Lore are named, as on a paper
  sheet: "Language (French)", "Pilot (Aircraft)". One screen asks for the name wherever it is needed (an
  occupation's Other Language, ticking Pilot in a choice group, the Interest picker, a Pulp archetype's
  points): pick one already named, one of the book's suggestions, or type another. Each named one is its
  own skill with its own points and value, so a hero can hold several languages; the family's own skill
  takes no points. Lore is offered to standard 7e investigators too, with a note for the Keeper
  (details: `docs/PULP.md`, "Specializations")
* Choose from 114 occupations (searchable in English and Chinese) or a
  custom one, make the occupation's skill choices, then spend occupation points (from the
  occupation's formula) and personal interest points (INT×2) with both budgets tracked, each pool typed
  in one box and previewed before it is saved. It checks
  occupation spending, Credit Rating range and the 7e cap of 99. Resume from the
  last save. A standard 7e investigator's age is its own step before the occupation
  (docs/ROLLS.md, "Age at creation").
* **Rearrange** (rolls; this fork): after the bot rolls a draft's characteristics, the eight numbers can
  be traded between characteristics. One house rule limits it: a roll from stronger dice (2D6+6, or a
  Pulp hero's core dice) can come down to characteristics rolled on weaker dice only in exchange for
  a roll at least as high going up (details: `docs/PULP.md`)
* **"Finish unchecked"** (no occupation) only means every characteristic and Luck is filled in;
  the occupation rules are checked only when an occupation is chosen
* **Review** shows a green line only when nothing is left to note; with notes for the Keeper it shows an
  amber line and the notes. Finishing from Review keeps those notes (not the ones about unspent points)
  on the sheet as **Keeper notes (from creation)**, also in the campaign view, in the viewer's language
* Derived stats calculated automatically: HP, MP, SAN, Damage Bonus, Build, MOV (incl. age), Dodge
* Each Discord user has a **personal collection** of investigators (draft, basic sheet complete, archived)
* **Active investigator per user** — one player's choice never affects another's. You can choose one
  for a specific server, and set a **default** (`everywhere:True`) used wherever you haven't chosen
  one. A server-specific choice always overrides the default; `/character unselect` clears it
* **/check** uses the invoking player's active investigator: trained skill values, derived bases,
  characteristics, Luck and SAN. Numeric checks still work with no character at all
* **The rest of the sheet** (this fork): the editor's **Story & gear** button opens two more pages of the sheet,
  **Backstory** (the ten backstory boxes, edited two or three at a time) and **Story & gear** (a longer "My story",
  gear and possessions, pronouns, a portrait given as an image link and shown as the sheet's picture, and weapons:
  add, edit or remove any number up to 20, each shown with its skill's value, half and fifth). The sheet's first page
  shows money (spending level, cash and assets from Credit Rating, 1920s figures; cash and assets can be typed over),
  the first three weapons and, in a campaign, the fellow investigators. `/character view` and the Keeper's sheet
  (`/keeper sheet`, the Console's **Sheet**) turn the same pages with buttons. You can edit these details from
  any channel (see `docs/PULP.md`, "The rest of the sheet"). `/character view public:True` posts a snapshot
  dated when drawn. Turning a page reads the sheet again and refreshes the date. After 15 minutes without
  a page turn the buttons disappear and the last page stays posted.
* **The sheet as a PDF** (this fork): `/character pdf` sends the investigator as Chaosium's official form-fillable sheet
  (standard or Pulp), filled in, privately; `/keeper pdf` sends a participant's to the Keeper. The reply lists what
  the sheet has no room for (skills past its lines, with their values; weapons past the third) and the portrait, which
  is not placed. It names clipped text by the heading you see on the sheet, once per heading.
  It needs the two blank sheets beside the bot: see "Sheet PDFs" below (limits: `docs/PULP.md` section 7)
* **Importing a sheet** (this fork): `/character import` with a filled-in copy of one of those two sheets attached makes
  a new draft from it (never overwriting one); the reply and Review list what matched nothing and what breaks the
  creation rules, each with the screen that fixes it, and Finish keeps what is left as notes for the Keeper after one
  confirmation (details and limits: `docs/PULP.md`, "Importing a filled-in sheet" and section 7)
* No spreadsheets: Excel files in `data/seed/` are optional developer resources only

### Roll records and Luck

* Every `/check` is stored with its dice, target, required difficulty, rule profile and visibility;
  the footer shows its number (`Roll #12`). The original roll is never rerolled or overwritten
* `/check … difficulty:Hard|Extreme` shows the rolled level and whether the requirement was met
* **Spend Luck** (optional rule, Keeper Rulebook p. 99): after a check, the roller can lower the roll
  1 point per Luck point after a private confirmation — to turn a failure into the required level, or
  to upgrade a success (Regular → Hard → Extreme). Not for Luck or SAN rolls, fumbles, numbers without
  an investigator, or pushed rolls; a Luck-bought result is at most an Extreme success. Outside
  campaigns it spends the investigator's Luck; in a campaign too, only if the Keeper enabled it
  (`/keeper rules luck_spending:True`), and only in that campaign's channels
* Targets of 0 and above 100 (untrained Mythos, Luck 0, improved skills) are recorded normally
* **Push** (Keeper Rulebook pp. 84-85): a failed skill or characteristic check (not Luck, SAN or a fumble, and
  not one that took Luck) has a **Push** button for the roller for 30 minutes. The roller writes one line saying
  what the investigator does; the bot rolls again with the same skill, difficulty and dice and posts the pushed
  roll with that line. A pushed roll takes no Luck and cannot be pushed again; when it fails, a line tells the
  Keeper the consequence is theirs to make worse. Docs: [docs/ROLLS.md](docs/ROLLS.md) section 8
* **Opposed rolls** (Keeper Rulebook pp. 90-91): `/check <subject> opposed:True` posts the first side with a
  **Roll against** button anyone else can press for 30 minutes, answering with their own investigator's skill or
  characteristic, or (a Keeper) a number for a non-player character, with bonus or penalty dice. One message shows
  both sides and who wins: the better level, then the higher value, else an impasse. Neither side can push or set a difficulty.
  Eligible players may spend Luck on their own side and the bot judges the contest again.
  Automatic talent dice and certain declarations apply. See [docs/ROLLS.md](docs/ROLLS.md) section 9
* **Improvement ticks**: a skill roll that earns an improvement check has a **Tick** button for the roller
  (the Keeper's `/keeper rules improvement:` can give it to failed rolls instead, a house rule);
  `/character tick` sets or clears one by hand, the sheet marks them with 📈, and `/keeper development` (a campaign)
  or `/character development` (outside one) rolls them. Docs: [docs/ROLLS.md](docs/ROLLS.md), "Improvement"
* `/rolls` (private) lists your recent checks. `/rolls roll:12` shows one with its dice and changes.
  Rolls, History and Recent changes show how long ago each event happened. Hover or tap for the exact local time.

### Campaigns and the Keeper Console

* **/campaign create** makes a campaign. By default it links the channel and publicly posts
  the campaign name and number here. Use `link_channel:False` to skip both. A server can host several campaigns
* Threads under a linked channel count too. Rolls and replies stay in the thread
* Keepers invite players (**/keeper invite**) or approve their requests; players join with one of
  their own ready investigators (**/campaign join**). The investigator stays owned by the player
* An investigator has one HP / MP / SAN / Luck, the same everywhere. It plays in one campaign at a
  time, and while it does those values change only through that campaign's channels (`/adjust` there)
* **/keeper panel** (private) shows pending rulings and players still to roll. It also
  offers the roster, investigator detail, HP/MP/SAN/Luck adjustments (`7`, `+2`, `-3`,
  with an optional reason; decreases and 0 need confirmation), condition labels, history with revert
* **/adjust** (a player, their own investigator, in the campaign's channel) and **/keeper adjust** (a Keeper,
  any participant): change HP/MP/SAN/Luck in one command with the same `7` / `+2` / `-3`; posted in the
  channel (the Keeper's can be `quiet`), logged, and revertible from the panel's history
* Assistant Keepers (granted by the primary Keeper) can use the console; rules, channels and
  assistants stay with the primary Keeper
* **/keeper rules**: versioned per-campaign rules — critical range 01–05, fumble rule (RAW or 100
  only). Only rules the engine supports are offered
* The Keeper sees a participant's `/check`, `/roll` and Pulp actions in a campaign's channels (a hidden
  `/check` or `/roll` by a Keeper or by anyone not playing stays hidden). For rolls the table should not see, the Keeper
  makes each player a Discord channel only the two of them (and any assistants and the bot) can see and
  links it with `/keeper channel link:True`; the bot cannot tell whether a channel is private, that is
  Discord's permissions (docs/CAMPAIGNS.md, "Rolls are open to the Keeper; private channels")
* **/keeper sheet** (or **Sheet** in the panel): a participant's whole sheet, privately. **/keeper check**: a check
  the Keeper rolls for a participant with their value (Psychology, say; Keeper Rulebook pp. 70, 72, 97), shown only
  to the Keeper, with no Luck or Push; the player is not told, and **Post it** shows it in the campaign's channel once
* Every change records who did it, when, the old and new value and the reason; a player's edits to a finished
  investigator's skills or characteristics while it plays are listed in the campaign's history too

Use **/report** where something went wrong, even in a DM on the separate bot. On the
universal bot, use a server channel set to the game. Allow 20 seconds between reports
per person per game database. Type up to 1,000 characters and optionally
add a `roll:` number from `/rolls`. Keepers and assistants can name a player's roll in that channel.
The bot saves your words and recent game activity for its operator
(`python scripts/reports.py --game coc --db PATH list` on the universal host, using its
configured CoC database path, or `python scripts/reports.py list` on the separate bot)
before making the optional file. A private “saved” reply means the report is on file even if
the attachment failed. **Check your text for private details before opening the
optional issue form.** Opening it sends your text, bot version, ruleset, language, channel
type and the requested filename to the form host. Read the private attachment (`report-12.txt`
for report #12) before attaching it yourself. It uses stand-ins for names and Discord IDs.
Roll numbers match the chat. Players see questions and changes numbered within the file.
**Keepers and assistants** get the original numbers and a warning in the reply and file.
Their files include results and changes players haven't seen, such as concealed checks and quiet edits.
You decide what to share. Operators can retrieve that same file with `python scripts/reports.py share 12`.
Set `COC_ISSUES_URL` to an HTTPS issue form URL, including template or label parameters, or leave
it empty to disable both the link and the Discord attachment.

### Skill System

* Normalized **SQL / SQLite schema** for skills and categories
* Canonical skill keys (language-independent)
* **Multilingual support (EN / ZH)** via i18n tables and alias resolution
* Derived skills (e.g. **Dodge = DEX / 2**) computed from the active investigator
* Case-insensitive lookup across languages, aliases and canonical keys

### UI & Readability

* Restored **classic tabletop-style /check embed**
* Large, clear roll display
* Visible Hard / Extreme thresholds
* Bonus/Penalty candidate rolls marked explicitly

### Pulp Cthulhu (this fork)

A second ruleset beside standard 7e. Each investigator and each campaign uses one or the other;
standard 7e behaviour is unchanged. Every rule, with its book page and whether the bot applies it,
rolls it on request, or only shows a reminder, is listed in [docs/PULP.md](docs/PULP.md).

* **Pulp heroes**: 22 archetypes with their core characteristic (rolled (1D6+13)×5) and 100 bonus
  skill points as a third budget, 40 pulp talents (chosen or rolled), 68 pulp occupations, doubled
  hit points (or the low-pulp option), Luck rolled (2D6+6)×5, no age modifiers, the psychic skills,
  Computer Use starting at 0; Lore by specialization, which the Lore talent unlocks and Linguist's
  bonus die reaches every named language
* **Talents on rolls**: a talent that always gives a bonus die adds it to `/check` and says so;
  conditional talents are shown as a reminder under the result
* **Luck the Pulp way**: spending Luck on a roll is on by default and forfeits that roll's
  experience check; `/pulp` commands for the other spends (shrug off a wound, cheat death, ignore
  a fumble, halve a Sanity loss, stay conscious, talents that cost Luck), each confirmed first with
  its arithmetic and logged
* **Session tools**: Luck recovery (the Keeper rolls for living participants), healing and
  wound outcomes, and rolls on the bout-of-madness, insane-talent and failed-casting tables
* **Keeper options per campaign**: ruleset, a per-roll Luck cap, number of talents, and switches for
  the optional spends (low, mid or high pulp)

Two changes outside Pulp. `/check` and `/roll` take `hidden:True`, which shows the result only to the person
rolling; a campaign player's `/check` or `/roll` in the campaign's channels cannot be hidden (it is refused: the Keeper
sees a participant's rolls there). Command and option descriptions and fixed choices stay English.
The investigator list and most editor buttons stay English too.
`/language` selects text from the text catalogue (`cocbot/catalogue.py`) for creation, skills, many `/check` lines and
sheet details such as Pulp, belief, specialisations and the campaign note.
Searching by a Chinese name still works.

Set `COC_DEFAULT_RULESET=pulp` to make new investigators and campaigns start as Pulp;
`/character create ruleset:` and `/keeper rules ruleset:` choose per investigator and per campaign.

### Design Goals

* Rules correctness over shortcuts
* Transparent mechanics (no hidden rerolls)
* Clean separation between mechanics, UI, and app layer
* Designed to support future extensions:

  * Keeper-configurable house rules (critical/fumble ranges)
  * Luck spending
  * Additional languages

---

## Where things are

The rules and storage are in `cocbot/`, the Discord commands, posts and buttons in
`apps/discord_bot/`, the migrations in `data/sql/`, the game data in `data/` and `data/pulp/`,
the tests in `tests/`. To change the code, start with [CONTRIBUTING.md](CONTRIBUTING.md): where
each moment of play lives, how to run the tests, and the conventions for new code.

## Documentation

* **Players:** [docs/PLAYER_GUIDE.md](docs/PLAYER_GUIDE.md)
* **Keepers:** [docs/KEEPER_GUIDE.md](docs/KEEPER_GUIDE.md), [docs/CAMPAIGNS.md](docs/CAMPAIGNS.md)
* **Which readings of the rules the bot takes:** [docs/PULP.md](docs/PULP.md),
  [docs/ROLLS.md](docs/ROLLS.md), [docs/OCCUPATIONS.md](docs/OCCUPATIONS.md)
* **Running the bot:** [Setup & Installation](#setup--installation) below, and
  [docs/TEST_BOT.md](docs/TEST_BOT.md) for a private test copy
* **Changing the code:** [CONTRIBUTING.md](CONTRIBUTING.md)
* **How it was built and checked** (a summary of the reviews and fix rounds): [docs/audit/README.md](docs/audit/README.md)

---

## Invite the Bot

You can invite **CoC Dice Bot** to your own Discord server using the official OAuth2 link below:

👉 [https://discord.com/oauth2/authorize?client_id=1429217082297548812&permissions=2147502080&integration_type=0&scope=bot+applications.commands](https://discord.com/oauth2/authorize?client_id=1429217082297548812&permissions=2147502080&integration_type=0&scope=bot+applications.commands)

> That link adds the original author's hosted bot, which does not include this fork's Pulp rules.
> To run your own copy, create an application in the Discord Developer Portal, follow the setup
> below, and invite it with
> `https://discord.com/oauth2/authorize?client_id=YOUR_APPLICATION_ID&permissions=2147502080&integration_type=0&scope=bot+applications.commands`
> (send messages, embed links, use slash commands; no privileged intents are needed).

> You must have **Manage Server** permission to add the bot.
> The bot requests only the minimum permissions required for slash commands and embeds.

---

## Setup & Installation

### 1. Prerequisites

* Python **3.10+**
* A Discord application + bot token
* SQLite (bundled with Python)

---

### 2. Clone the Repository

```bash
git clone https://github.com/msshives-gif/coc-dice-bot.git   # this fork (the original, without Pulp: Asurazpr/coc-dice-bot)
cd coc-dice-bot
```

---

### 3. Create Virtual Environment

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt        # bot
pip install -r requirements-dev.txt    # + test tools
```

---

### 4. Configure the live bot

Run this from the checkout root as the service account. Paste the live bot token from
the Discord Developer Portal at the hidden prompt. Keep it out of commands and chat.

```bash
python scripts/set_token.py coc
```

The first game's private `.env` has no active application ID line unless you add one.
Set `COC_APPLICATION_ID` from the live application's **General Information** page
in the Discord Developer Portal to let the setter check later rotations. If the setter
creates the file, it leaves a blank commented line for you to fill in and uncomment.
The setter also rejects tokens matching a test bot ID set in the environment.
Clear any inherited `DISCORD_TOKEN` and use the checkout's default settings path.
Restart an existing service after rotation. For a new installation continue below.

Optional settings in `.env` (never commit it):

```env
DISCORD_GUILD_ID=          # optional: a server whose old per-server command copies are cleared at start
COC_DB_PATH=               # optional: database path (default data/coc_journal.sqlite3)
COC_DEFAULT_RULESET=       # optional: coc7e (default) or pulp, for new investigators and campaigns
```

* **DISCORD_GUILD_ID**: optional. Commands are always registered globally, so they appear in every server the bot is invited to. A server named here once held its own copies: they are cleared at start so that server does not list every command twice
* **COC_SHEETS_DIR**: optional, the folder of the blank sheets for `/character pdf` (default `data/sheets/`)

#### Sheet PDFs

`/character pdf` and `/keeper pdf` fill in Chaosium's free form-fillable investigator sheets. Those sheets are
Chaosium's and are **not included** in this repository: download them from Chaosium and save them in `data/sheets/`
(git-ignored; or the folder named by `COC_SHEETS_DIR`) as `standard.pdf` (the Call of Cthulhu 7th edition
investigator sheet) and `pulp.pdf` (the Pulp Cthulhu one). Optionally add a TrueType font with Chinese characters
as `cjk.ttf` in the same folder, for names and text in Chinese. Filling needs the `pypdf` and `fontTools` packages
(in `requirements.txt`). Without the files or the packages the bot runs as usual, and the two commands say what is
missing.

---

### 5. Database

The bot normally creates and upgrades its SQLite database at startup. If an original
database is in the destination folder or the checkout's data folder, startup and
`apply_sql.py` stop before creating a second game or using an unconfirmed new one.
Follow the [switch procedure](docs/code/release.md#moving-from-the-original-database).
For an intentionally separate new installation, set `COC_NEW_DATABASE` to the
absolute path of its own database. The test launcher sets it for the verified test file.
To do it by hand (for example before a deploy):

```bash
python scripts/apply_sql.py              # or: --db path/to/file.sqlite3
```

The game and engine record applied migrations together in `schema_migrations`.

**Upgrading from the original database**

1. Stop the bot, prevent automatic restarts and back up the original database at migration 195.
2. For the first switch run `python scripts/copy_coc.py BACKUP data/coc_journal.sqlite3` on that final backup. A repeat switch requires `--served LAST_JOURNAL`.
3. Check `COC_DB_PATH` before starting. Use fresh controls. Open questions close and pending announcements stay offline. See [release instructions](docs/code/release.md).

---

### 6. Run the Bot

For a private Discord test, use a second application, token and database. Follow
[Test bot setup and 20-minute walkthrough](docs/TEST_BOT.md) and start it only through
`scripts/run_test_bot.py`. Never start a second copy with the live token.

The regular launcher selects Call of Cthulhu before the shared bot loads settings and commands.

```bash
python -m apps.discord_bot.main
```

On Windows you can double-click `run-bot.cmd` instead: it creates the Python environment on first
run (using [uv](https://docs.astral.sh/uv/)) and starts the bot.

You should see the bot log in and sync slash commands.

---

### 7. Run the Tests

```bash
python -m pytest            # or, with no extra packages: python -m unittest discover -s tests -t .
```

Core tests need only Python. Discord-layer tests run when `discord.py` is installed
and are skipped otherwise. Manual checks: [docs/MANUAL_TESTING.md](docs/MANUAL_TESTING.md).

---

## Usage Examples

At the table, one page each: [for the Keeper](docs/KEEPER_GUIDE.md) and [for the players](docs/PLAYER_GUIDE.md).
They are written for Pulp Cthulhu and say where standard 7e differs.

```
/character create                   form → editor with buttons for each part of the sheet
/character list                     your collection (⭐ = active here)
/character select Ada               use Ada for your rolls in this server
/character select Ada everywhere:True   make Ada your default (servers with their own choice keep it)
/character unselect                 clear this server's choice so your default applies here
/character skill skill:Spot Hidden value:70   set a trained skill (active investigator)
/character tick skill:Spot Hidden   tick a skill for improvement by hand (ticked:False clears it)
/character development              roll your ticked skills (outside a campaign; in one: /keeper development)
/character view public:True         show your sheet to the table
/character pdf                      your sheet as the official form-fillable PDF, filled in (only you get it)
/character import sheet:<file>      a new draft from a filled-in form-fillable sheet PDF (standard 7e or Pulp)
/character creation                 characteristics → age (if on) → occupation → choices → skill points → review (resumable)
/character occupation occupation:医生   choose an occupation (autocomplete, EN/中文)
/character allocate skill:Law occupation_points:40   spend creation points on one skill (previewed before saving)
/language language:简体中文          text catalogue, including parts of the sheet (English / 简体中文 / English + 简体中文)
/character copy Ada name:Ada two      a separate copy (default name "Ada (copy)"); Finish also keeps "Ada (as created)" archived
/character edit | archive | restore | delete
```

```
/check spot hidden        → your investigator's Spot Hidden
/check 聆听
/check dodge              → DEX/2 of your investigator
/check STR | luck | SAN
/check 60 bonus_penalty:1 → plain target, no character needed
```

```
/campaign create name:Masks         become Keeper and post the campaign name and number here
/keeper invite user:@Alice          invite a player (or approve their request)
/campaign join investigator:Ada     join this channel's campaign
/keeper panel                       private Keeper Console
/keeper assistant user:@Bob enabled:True
/keeper rules critical_max:5
/adjust hp:-3 san:-5 reason:Ghoul      change your own investigator's values (posted here)
/keeper adjust investigator:Ada hp:+2 quiet:True   change a participant's values (quiet: only you see it)
/keeper sheet investigator:Ada                     a participant's whole sheet (only you see it)
/keeper pdf investigator:Ada                       a participant's sheet as a filled PDF (only you get it)
/keeper check investigator:Ada subject:Psychology  a concealed check for Ada (only you see it; Post it shows it)
/campaign info | /campaign leave | /keeper remove | /keeper channel link:True
```

```
/check spot hidden difficulty:Hard     → shows "Required: Hard — met / not met"
/rolls                                 → your recent checks (private)
/rolls roll:12                         → one roll: dice, rules, Luck spent
```

```
/roll d20                              → d20 [14] = 14
/roll 2d6-1                            → 2d6 [3, 5] - 1 = 7
/roll 1d3+1d4                          → 1d3 [2] + 1d4 [4] = 6
/roll 1d8+db                           → 1d8 [5] + DB 1d4 [3] = 8 (your investigator's damage bonus)
```

Pulp Cthulhu:

```
/character create ruleset:Pulp Cthulhu    opens on the Archetype step, then Roll, Talents, Occupation
/character creation                       archetype → characteristics → talents → occupation → points → review
/check spot hidden                        adds a talent's bonus die automatically (talents:False to roll without)
/pulp scratch | cheat_death | shrug_fumble | conscious round:1
/pulp sanity loss:8 resilient:0           halve a Sanity loss for twice its Luck
/pulp sanity loss:8 resilient:3 halve:False   Resilient talent alone, 1 Luck per point
/pulp talent_luck talent:Tough Guy        a talent that costs Luck
/pulp recover                             Luck recovery for your own hero (outside campaigns)
/pulp wound damage:12                     lowers HP and says what the hit means (apply:False only looks it up)
/pulp heal kind:First Aid                 rolls the healing and adds it to HP (in a campaign too)
/pulp table table:Insane talent           also bouts of madness, failed casting, random talents
/pulp talents | talent_add | talent_remove | reference topic:…
/keeper rules ruleset:Pulp Cthulhu luck_cap:25 talents:2 certain_death:True halve_sanity:True fumble_cost:10
/keeper luck_recovery                     start of session: roll Luck recovery for living heroes
```

---

## Adding a New Language

The bot speaks English and Chinese. Adding a third language is a code change, not only data:
the bot's own text is in `cocbot/catalogue.py` (English and Chinese for every entry), the languages
`/language` offers are `engine/text/i18n.py::LANGS`, and skill lookup searches the languages in
`cocbot/db/repo_skill_defs.py::SUPPORTED_LANGS`. Skill names and aliases for the new language
go in a new migration numbered 100 or higher. Use the `skill_def_i18n` and `skill_def_aliases`
inserts in `data/sql/001_coc.sql` as examples ([AGENTS.md](AGENTS.md), "Migrations").

---

## Unofficial fan project

This is an unofficial, fan-made tool. It is not affiliated with, endorsed by or licensed by Chaosium Inc.
*Call of Cthulhu* and *Pulp Cthulhu* are trademarks of Chaosium Inc.

The bot carries names and numbers from the games (skills, occupations, archetypes, talents, weapons, table
results) with summaries in our own words and page references. It contains no rulebook text and is no
substitute for the books: you need them to play.

No clearance has been sought or obtained from Chaosium for the game data, and Chaosium's Fan Material
Policy does not cover software. The standard occupation list came from a community spreadsheet whose
redistribution terms are not known (see [docs/OCCUPATIONS.md §2](docs/OCCUPATIONS.md)). Both occupation
catalogues are single replaceable files: `COC_OCCUPATIONS_PATH` and `COC_PULP_OCCUPATIONS_PATH` name
another file, or `none` switches one off.

## License

The code is under the MIT License: see [LICENSE](LICENSE). The original project states the MIT License in
its README; this fork's additions are offered on the same terms. The license covers the code only and
grants no rights to Chaosium's game content, data or trademarks.

---

## Notes

This project is developed as a personal, long-term system rather than a quick demo.
The focus is correctness, clarity, and maintainability over gimmicks.
