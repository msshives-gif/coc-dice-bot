# Architecture

Start with the [table of moments of play](../CONTRIBUTING.md#where-each-moment-of-play-lives)
to find a feature on both sides of the bot. For a slash command, look up its handler in the
[command index](code/commands.md). To follow one from the dice to the buttons, read
[a check](code/a-check.md).

## Shared engine

`engine/` sits below the game and its Discord app in the import order. It can use the
standard library and earlier or same-rank engine modules. Only `engine/config.py` can use
the optional dotenv reader. Only `engine/discord/` can use
discord.py. `tools/layers.py` rejects imports of any game or app from the engine, including
local and type-only imports. Engine imports have no exceptions in `tools/layers_allowed.txt`.

`engine/game.py` defines the description a launcher supplies. `engine/launch.py` holds the
interpreter's game selection and checks paths and bot IDs. `engine/config.py` reads
the selected game's settings. Keep it directly under `engine/` because
`engine/config.py::repo_root` finds the project root from the file's parent directory.

`engine/text/` renders the selected catalogue, reads language preferences, names variants
and splits posts. `engine/errors.py` defines shared refusals and stale screens.
`engine/rolling/` supplies raw throws, dice expressions and the adjustment parser.
`engine/storage/` opens connections, runs migrations, nests writes with savepoints and
finds a channel's campaign. `engine/bootstrap.py` runs migrations from the game's folders
before loading its content. `engine/storage/requests.py` owns the request and copy contexts.
`engine/table/console_text.py::mention` formats a user ID for a post.
`engine/discord/response_watch.py` times the first reply. `engine/discord/screen_tags.py`
adds navigation to control IDs. The creation details come from
`apps/discord_bot/creation/places.py::tag_step`. Both wizards use `engine/discord/step_layout.py` for headings and jumps.

`engine/text/limits.py` is where Discord's numbers are named (rows, options, label and field lengths),
with `fit` (text cut at a whole line, else a list entry, else a whole word, when that keeps at least half the
room, else at the limit, never inside a number or a timestamp, mention or custom emoji, and only the mark when
nothing fits; a caller passes the separators its text uses, none for names and prose, and `lines_only` for a
text whose lines must stay whole), `distinct` and `apart` (a column or menu of names that stay different once fitted; `apart` when each name has its own room) and `pages` (every item on
some page, by count and length). It has no Discord objects, so a game's rules side uses it too; every text cut
in both games goes through `fit`. `engine/discord/limits.py::preflight` checks a serialized message or form
against every limit; the tests' `tests/fakes.py::check_controls` runs it on every reply, edit and form the fakes
see.
`engine/discord/bot.py::GameBot` handles startup and dispatch. In the same package,
`engine/discord/channels.py` selects a channel and `engine/discord/replies.py` sends
private replies. `engine/discord/announcer.py` wraps commands, views and forms in a
request and delivers sheet changes. `engine/discord/post_views.py` holds messages
and manages controls that share a post.

## Which game runs

The engine has no default game. A launcher calls `engine/launch.py::choose` with its
description before importing texts, settings or commands. Importing either
`cocbot/` or `apps/discord_bot/` offers
`cocbot/coc.py::GAME` so the service, scripts and tools can start directly. An offer
leaves room for an explicit choice until the first call to `engine/launch.py::current`.
That call accepts the offer if needed, or stops if there is no game. Once chosen,
only the same description can be chosen again. Settings cannot switch games.
Only the first installation may call `offer(game)`, so every other launcher must call `choose(game)`.

Keep only the choice and call in a launcher. Running it with `python -m` loads it as
`__main__`. A later import by package name would create another copy of any classes
or registries defined there. `apps/discord_bot/main.py` chooses Call of Cthulhu.
A second game's launcher has the same shape.

```python
from engine.launch import choose
from othergame.description import GAME

choose(GAME)

from engine.discord.bot import main  # noqa: E402

if __name__ == "__main__":
    main()
```

The first installation is the existing Call of Cthulhu service. Its package registers
the one description allowed to set `Game.first_install`. The field defaults to false.
`engine/launch.py::RESERVED` keeps its settings filename `.env`, data directory `data`,
settings prefix `COC_` and first filenames `001_coc.sql` and `001_core_schema.sql` reserved even when
another launcher starts first. The first migration must be a plain filename and the
reservation ignores letter case. The ledger still requires the exact filename.
It also reserves the packages `cocbot` and `apps.discord_bot`: another game's
description may not name a target inside them.

Run first imports on one thread and never reload `engine.launch` or `cocbot`.
Registration checks the reserved names and trusts the first caller. Then `choose` and
`offer` reject copies by identity. A copy registered first blocks the real package.

`engine/game.py::Game` describes identity, settings and paths, variants, roles,
schema, connection functions, content, commands, restart work and texts. Texts load before
settings and command labels. The bot resolves every `module:thing` before login.

In `engine/discord/bot.py::GameBot.setup_hook`, the expected application ID is checked
before opening the database. Bootstrap precedes the command groups, free commands
and global sync. Only a successful upload allows cleanup of the first installation's
old server commands. The ready callbacks run in description order.

The description supplies the following inputs to shared tools.

- A game with sheet delivery supplies both `Game.sheet_lines` and `Game.mark_changes`.
  The first produces text and row IDs. The second acknowledges delivered rows.
  Call of Cthulhu keeps owner attribution and ammunition handling in
  `cocbot/ui/sheet_changes.py` and `cocbot/db/sheet_outbox.py::mark`.
  Omit both to disable delivery. The journal schema supplies `sheet_outbox`.
  Games that enable delivery record their own changes in that queue.
- The shared schema includes `user_preferences`. Without that schema a separate
  installation uses the Discord locale and can't save language choices.
- Set `Game.campaign_gm_role` to enable campaign links and role lookup. The engine
  reads `campaign_links`, `campaign_records` and `campaign_people`. `Game.gm_roles` names the stored roles
  that count as the audience `gm` of `engine/table/audience.py` (Call of Cthulhu: Keeper and assistant). Start-up
  checks every entry of `gm_roles` against `roles`. When both fields are set, the primary must be in the GM roles.
  Without a primary, GM audiences can still use the declared roles, but links and locked role lookup are off.
  Campaign writers use `campaign_player_role` for players and `campaign_assistant_role` for promotions.
  With a primary GM, start-up requires a declared player role distinct from every GM role.
  Declaring an assistant requires a primary and a distinct assistant in `gm_roles` at startup. In a scoped
  campaign action the runner supplies the actor's active role through `Call.authority`
  (otherwise `anyone`). The game checks rights in its own refusal order.
- With `Commands.cast_actions`, the shared sheet and roll commands ask
  `engine/table/authority.py::at_table` to resolve the place under the write lock.
  An active link and a cast row for the acting player and character give an ordinary
  owner action its campaign and saved profile. This grants no GM powers. Each side
  of a public contest and each named target answers for its own sheet. A roller's
  follow-ups retain that side's recorded campaign or lack of one. A public invitation
  originating in a campaign still needs the original place to link to it.
- `engine/text/neutral.py` supplies the shared messages in English and Chinese. Rendering
  looks in the game's catalogue first. Override an entry only for the game's own
  vocabulary, and keep its format parameters. A game row has one column per language;
  a column left `None` uses the engine's wording, so a game adding a language writes only
  that column. Start-up (`engine/text/i18n.py::_check_shared`) stops on a shared key whose
  row is not one tuple per language, or that would read blank in a language: a language
  the engine lacks needs the game's text for every shared key. A game with two or more
  languages gets `/language` (`engine/discord/language.py`), its choices named as
  `Texts.languages` names them, and must list `engine/schema`, where the choice is saved.
  A game's `lang_note` follows the shared `lang_set` confirmation. Supply the game's variant labels, names for its dice terms,
  game-specific refusals and command text.
- `Game.help` names the game's `/help` (`engine/discord/help.py::Help`): a function that reads, for one asker in one
  place, which starting card fits (`engine/discord/help.py::Start`: a text key, at most one line pointing at another of
  the asker's situations, and flags), and the topics in menu order (`engine/discord/help.py::Topic`), each one or more
  pages of text keys with a rule naming the flag it needs or lacks. The engine draws the card or a page as one private
  embed with the topic menu, ◀ ▶ on a topic of several pages and Back. Nothing is stored: a press on an expired panel or
  after a restart (route `screen:jhelp:`, screen `help` in `Game.operations`) reads the presser's situation again and
  draws the page its id names, or the starting card for a topic the presser does not see. A busy database gives
  Discord's language, the game's `help_busy` line as the card and only topics with no rule, even for a saved id.
  Before login, `engine/discord/bot.py::GameBot` checks that the screen and target go together, that at least one
  topic is open to everyone, and that topic keys, rules, page addresses and catalogue entries work. The engine
  checks page sizes in every language mode, including the combined mode. It checks pages that need loaded content
  at registration before syncing commands. `Game.reports`
  (`engine/game.py::Reports`) switches on `/report`: the game stores the ticket in its own tables (`save`), tells the
  engine how long ago the person last reported (`last`) and may keep a file the person can share (`snapshot`).
- `Commands.posted` records a control's message before the private-message check.
  `Commands.has_open_question` can keep its buttons on timeout. Both are optional.
  The game supplies any longer timeout on the view itself.
- `Game.loggers` can name a mapping from engine modules to established logger names.
  Without a mapping each module logs under its own name.

- `Game.dice_terms` names a function that returns a mapping from lowercase words to
  `engine/rolling/expression.py::NamedTerm`. Each entry gives a label key and one signed
  number or dice expression, or a refusal. Pass `None` to learn the words before reading
  a sheet. Only a valid expression using a word needs the character lookup.
  `cocbot/campaigns/checks.py::dice_terms` gets `db` from
  `cocbot/characters/sheet_values.py::damage_bonus_of`. Typed NPC damage uses the same
  parser and refuses named terms. `Game.adjust_digits` limits each number read by
  `engine/rolling/adjust.py::parse_adjust`, excluding its sign.
- `Texts.locale_prefixes` maps Discord locales to catalogue columns. The first column is
  the fallback and only a pair offers `both`. `Texts.names` supplies names for
  `name_params` and `variant_params` identifies message fields that use `Game.variants`.
  Call of Cthulhu supplies skill names from `cocbot/db/repo_skill_defs.py` and formats
  occupations in `cocbot/occupations/catalogue.py::occupation_name`.

Run each game from its own folder as its own service, ideally under a separate OS user.
Give a new game its own settings file with a literal token, its prefixed `APPLICATION_ID`
from Discord’s developer portal and a database path under its own data directory. An inherited
token stops startup. The authenticated account must match before opening storage or adding
commands. Call of Cthulhu keeps its optional file, `COC_ENV_FILE` override and environment precedence.

Before migration, `engine/storage/migrate.py::check_database` checks the first version and filename.
All games require an empty database, the runner's empty ledger or their own initialized
ledger. A refusal leaves data intact, though SQLite may fold a write-ahead log into the file
on open. After migration the bot loads content, adds groups and free commands, syncs globally
and runs restart work on ready. Only Call of Cthulhu clears old per-server copies.

These checks catch mistakes. They cannot detect a matching copied token and ID, another
service’s private paths, shared or linked migration files or folders, or missing data behind
a plausible ledger. Keep files separate. A failed first start may leave directories and a
database. Retry an empty ledger directly. If cleanup is needed, an operator must inspect and
remove the leftovers manually.

## Optional action journal

List the game's migration folder first. Its identifying
migration is 001. The game owns versions 100 and up. Versions 002 through 099
belong to `engine/schema/`, even when the game omits that folder. All the folders
share one ledger. An upgrade can apply a newly added engine migration after a
game migration that would follow it on a fresh install. Engine migrations must
touch only engine tables. Keep the engine's table definitions
identical across games. Use `Schema.apply_with` to defer a shared version to the step
of a later game version. Both keep their own ledger numbers. CoC applies 013 just
before 102 so the two share a transaction after the separate roll upgrade in 101.
A game can attach its own triggers and indexes. Migration
102 temporarily renames the new parent and restores its name in the same
transaction so SQLite updates existing references without rebuilding the children.

Listing `engine/schema/` enables journal storage. Each game lists the operations it calls
in `Game.operations`. Startup checks the corresponding callbacks in `engine/game.py`
before login. A shared screen's opt-in lists the callbacks a press on it can reach.
Call of Cthulhu declares `run`, `character`, `copy_sheet`, `forget_sheet`,
`write_test`, `change_test`, `sheet_view`, `picker` and `decisions`.
Explicit selection runs under the journal lock with both the chosen and displaced sheets.
Campaign joins and departures run there too. Ending a campaign includes every
participating character in one call. The shared records store role names and
versioned settings. The game interprets them and writes History.
Creation, copying and deletion use the shared identity operations inside the game's transaction.
Both bots get a single control generation through migration 011. For a game that omits
`engine/schema/`, bootstrap installs that table alone outside the migration ledger.
The journal provides
character identities, a history of test readings and adjustments, events and request receipts.
The game owns the sheet values and increments `characters.revision` on every change.
The engine reads this column under lock and checks that `read_values` agrees.

`engine/table/actions.py::run` takes the write lock and looks for a completed request.
A retry returns its saved IDs for a fresh display. For a new request the runner checks
the acting record's audience and channel, then the expected values and versions or the confirmation.
The game's `offer_channel` can allow other channels for ordinary offers. Invitations stay in their original channel. By default only the original channel
qualifies. The audience for each offer is checked again under the lock. Neither check grants visibility.
Deadlines use whole UTC epoch seconds. The entire deadline second counts.
The writer gets one time, one dice source and the open transaction. SQLite denies
transaction control during the call but allows savepoints. A refusal or a request
for confirmation discards the transaction.
For success the runner checks the journal, saves the receipt and commits before returning.

1. Every reservation must acquire a reading before any adjustment.
2. A request can advance each test only once.
3. Each test payment belongs to exactly one version created in this request.
4. Each payment ID on a version must point back to it within the request.
5. Each payment's changes must match its individual share of the price.
6. All payments together must match the agreed price and pay the resulting version when one is written.
7. Follow all changes to paid fields from the opening values to the final sheet balances.

Changing a previous test requires an offer. A replacement closes the original
to further offers. The runner checks the versions behind
the quote and its deadline. A confirmation lasts at most thirty minutes and ends
with the offer if sooner. Rebuild its terms from current data on a press. All
payments together must match what the person confirmed, even without an offer.

An event lists the results it depends on in `event_causes`. The test stays closed while
any such consequence stands, excluding its own payments. Eligibility checks in
`reads` leave the test open. A closed test can have further consequences.
Removing a sheet preserves its historical numbers.

### Readings and contests

For game-directed checks, `engine/table/test_sets.py::run_set` joins the command's
transaction. A set can contain several tests. Each reading takes the dice thrown
between `begin` and `new_test`. The receipt keeps the remaining dice, including
damage and recovery. A derived reading can reuse a previous roll without a throw.
The game checks eligibility in `may_change` before paying and settles consequences
before the runner reads back the result. One changed test gets one adjustment or
one successor. Existing effects can stand. Each numbered payment identifies its
version and the event that paid for it when available.

The shared offer flow uses a single test and its own closure checks.

The runner takes a copy of each dice call before handing the values to the game.
A `thrown` reading requires dice and retains the action's complete sequence of
throws. A `chosen` reading uses a supplied value. A `same` reading refers to
earlier dice on that test. Chosen numbers, rereadings and adjustments forbid dice.
An offer can declare a keyed `ChoiceSpec` for a number or a selection of specific dice.
Pass the `Choice` through `Answer` to the reading. For selected dice, save the selection
in the game's record and use a `thrown` reading for the new dice. Only new
dice or a choice advance the test's clock. The game sets offer deadlines using
the later clock when two tests are compared.

Use `engine/table/actions.py::start_test` to start a test or answer an invitation
by number. `engine/table/actions.py::answer` takes a displayed offer and routes
invitations through the same writer. After receipt lookup the runner checks
the invitation, channel and authority before returning an existing answer.
For an open invitation it checks the responder, deadline and versions before
the game starts the second test. A direct answer assumes the opening version.
The runner checks that the invitation is readable before calling the writer.
Each changed history and comparison must also evaluate successfully before
the receipt is saved. A side can acquire readings but cannot be replaced.
The conditional update, test, payments and receipt commit together.

`engine/table/results.py::position` reads both histories in one snapshot.
The game evaluates each test independently and compares the results. The engine
keeps the game's failure flags and adds losses. A `waiting` result is displayable. No verdict or expiry is written. A tie
requires no follow-up. Deleted sheets leave their tests and invitations intact.
An unreadable history has no offers. A change uses a fresh quote under the lock
and must include both test versions and the contest version after an answer.
The game formats a position with its histories and evaluation time. Build
`OfferButton` from the displayed offer. Pass the decoded button and the
caller's sheet expectations to `answer`. The digest covers the target, key,
label, price, deadline, permission, form and confirmation flags, and the
identities and versions of all dependencies. For an immediate press the
sheet IDs remain bound but their revisions can advance. Both test versions
and the contest version stay bound. Under the write lock the runner checks
the current quote and records the current revisions. Explicit expectations,
forms, confirmations and invitations retain their full version checks.
Invitation checks take precedence.

A game can supply an otherwise identical quote with `unavailable` set to
a refusal message when the payer runs short. The engine hides it and uses
the message only for a matching immediate press. The message is excluded
from the digest.

Give each offer a distinct key, including payment alternatives. If keys clash,
report `DuplicateOfferKey` to the developer. Show the result with the choices
in the exception's `available` field and indicate that some choices are
unavailable. Only the ambiguous choices are withheld for this error.

`engine/table/results.py::note_post` saves a successful public send separately
in `posts` without advancing the contest version. The address is read through
`engine/table/results.py::post_id`. The three delivery paths use `engine/discord/replies.py::committed`
after a write. A refusal before saving, a missing delivery and a partial delivery are distinct outcomes.
A failed edit gives the presser a private way back to the roll.

A contest may name who answers it (`engine/table/journal.py::Journal.open_contest` with a sheet or a user).
The named owner or user can answer. With `gm=True` a campaign GM can also answer if the game authorizes
the acting sheet. Check with `engine/table/audience.py` under the lock (`engine/table/authority.py`) and before anything opens, in words that
name who can act (`engine/discord/roll_access.py::answerer`). The game offers the kinds of answer as offers keyed
`answer_<kind>`; a press answers at once through the game's `answer_with`, which writes the answering side (a test,
or a reading without dice for a plain choice). Once a named contest expires, its starter may settle it as
unanswered (`answer_unanswered`). A request with the contest `named` may open such a contest or settle without
one. A game's `touches` names the other records an action may change: one event's lines may then name them
(`engine/table/journal.py::Line`), and the runner checks that each touched record's revision changed exactly when
an event or a line names it (it compares revisions only, not the rows a writer changed). A test may also carry a
named follow-up (`Offer.may` "named", `Offer.sheet`): shown to everyone on the post, pressed only by the person
the record belongs to (`engine/table/authority.py::follow_up`, under the lock) and bound to that record's revision
as shown, so it writes only on the presser's own record. The attack flow (`engine/discord/attacks.py`) is these
together.

### Discord commands using the journal

The game's command modules choose the command names and options. They call
`engine/discord/sheets.py` for private sheets. Pass a collection limit to
`start` and `copy`. Use `collection` or `show` for navigation. The first page
uses an empty page key and heads the ordered list of pages. A draft has a
next creation step. A form can specify that step, `draft`, `ready` or `always`
in `when`. Use `edit` to open a form by key. Plain fields show their stored
values. Signed fields open empty with the current value in the placeholder.
Use `=-8` to set a value to negative eight and `-8` to subtract eight.
An empty signed field leaves the value alone. Submitting no changes reopens
the sheet without a write. The game interprets plain blanks and validates the edits
together. `name_of` supplies form and value captions. `sheet_storage` describes
the tables for tools and does no work on a press.

A page may carry sections (`engine/table/contracts.py::Section`): lists of rows the game
supplies, each a stable row number, a label, one summary line, and the actions and detail
lines shown while it is selected. The page lists every section and has a button for each. A
section screen shows a select of 25 rows at a time, an Add button when the section names a
form and an Add label, and for the selected row Edit, a Remove button when the section names
one, and the row's actions. A form with `when="section"` opens only there: Add opens it
unbound, Edit binds every field to the selected row, so the game reads `(key, row)` values
and gets edits carrying that row. Remove and the actions send
`Change(kind, character, (), "", {"section": key, "row": id})` with the sheet revision the
screen showed. If the sheet has changed since, nothing is written and the section is drawn
again. The game may ask first through `needs`. A row's `greyed` names those of its actions (or
Remove) shown greyed out right now, and a section's `greyed` those of its own buttons; this is
display only, so a press that still arrives reaches the game and its own check answers it. The game words Add and Remove; Edit, the
arrows and View sheet are the shared sheet words. After a write the section is drawn again,
with the row a `row:<n>` redraw target names selected. Call of Cthulhu's weapons page has this shape: its select, Add,
Edit and Remove are a section, and its list, armour and reload buttons are row or page
actions.

Who sees a page is the viewer policy (`engine/table/audience.py::sheet_access`), read again at every press,
live or after a restart: the owner reads and edits; a GM reads it, read-only, for the campaign the page was opened
for, while that campaign is active and the character still plays in it (the page says so, and draws no writer).
The page, its tabs and their IDs keep that campaign: a copy never follows the character into another campaign. A
GM who held the page and lost it is told why (`engine/table/audience.py::sheet_lost`: the campaign ended, the
role ended, the character left), in the game's words where it gives them (`Texts.refusals`); anyone else gets
"This is no longer available.", the same for a sheet that is gone as for one they never had. The game receives
the viewer as `engine/table/contracts.py::Viewing`, with the language, channel, server, access (read-only unless
said), for a GM the campaign, and the place ("channel" for a post everyone sees), and returns the page that viewer
may see there. A page with `tabs` turns by named buttons in place of Previous and Next, each carrying the page it
opens in its own ID (`screen:jtab:`), so after a restart a tab opens its page as it did before. A post in the
channel is turned only for its owner, and only by one of its own buttons; anything else, and a page that cannot be
drawn, is answered privately and the post is left as it was (`engine/discord/sheet_open.py::turn`). The view
pressed stops when its page is replaced, so its time running out never takes the buttons now shown. A page with a `tone` (the sheet's state: draft, ready,
archived) or an `image` is drawn as a card (`engine/discord/sheet_page.py::card`): its lines are the card's
text and its fields are fitted to Discord's sizes, and when something had to be left out the page's `more`
note takes the last place. A card page can be posted in the channel (`engine/discord/sheet_open.py::open_page`
with `public`): it says when it was read, only its viewer turns it, and its buttons go when their time is up.
Call of Cthulhu's sheet (Sheet, Backstory, Story & gear) is such a page.

`engine/discord/interactions.py::perform` passes the interaction ID, user and
channel to the runner. After it returns, `tell` renders the outcome for the
audience. The private screen a press or a form came from is replaced by its new state, also when the
change is posted to the table first (`engine/discord/replies.py::on_private_screen`). A refused public send gets a new private rendering. A sheet redraw
can name `sheet:<id>`, `edit:<id>` or `list`. A retry reads the current page.

`engine/discord/recovery.py` lets live views handle their own controls and routes every
other press after the generation check. It registers each shared screen's ID prefix with the
opt-in that switches the screen on (`engine/game.py::SCREENS`: `sheet_list`, `sheet_view`,
`sheet_edit`, `pick_screens`, `picker`, `roll_post`, `roll_form`, `confirm`, `decisions`) and the interactions the route
takes. A game declares the screens it uses in `Game.operations`, one by one or by family:
`sheet_screens` and `roll_screens` name a family's screens together with the commands that open
them. A game supplying `pick_list` must declare `picker` for a hosted list or `pick_screens` for the
sheet picker family, which includes `picker`. A screen's controls open other screens (`engine/game.py::LEADS`), and start-up stops, naming the
screen, when a game switches one on without them. A sheet page needs none: it draws a control only when the
game uses the screen the control opens and supplies its writer, so `sheet_view` alone reads sheets with
`sheet_view` and `restore_screen` and nothing else. A confirmation is answered by the screen that asked for it, named in its
stored question (`engine/discord/confirm.py`), so `confirm` needs `sheet_view` or `roll_post`; its Cancel needs
neither ([restart](code/restart.md#confirmations)). A press on a screen
the game uses reaches that screen. An ID in the engine's namespace
(`engine/discord/recovery.py::ENGINE_SHAPE`) that the game does not route may come from a newer
version, after a roll-back, and is answered with `control_newer`. A route's ID on an interaction
the route does not take, and every other ID, goes to the game's `Commands.dead_press`, last, or
gets `action_gone`. Call of Cthulhu enables `sheet_view` for pages, `sheet_edit` for its section forms,
`sheet_list` for lists, `confirm` for deletion and row removal, `picker` for the weapon list
and `decisions` for campaign confirmations. The decision post also claims older buttons for those
confirmations before normal routing ([restart](code/restart.md#the-decision-post)).

Campaign groups inherit `engine/discord/campaign_commands.py::CampaignCogBase`. Each game owns the
command declarations and delegates to the functions in that module. `Commands.campaign_screen` names
a factory for `engine/discord/campaign_screen.py::Screen`. It supplies catalogue keys, character lookup,
profile text, private and public notes, extra terms and lines, and the GM panel to redraw.
Call of Cthulhu binds `apps/discord_bot/keeper/campaign_hooks.py::CampaignScreen`.
Register `engine/discord/campaign_confirmations.py::decision_kinds` in `Commands.decisions` for
leave, remove and end. Join review uses `engine/discord/campaign_requests.py::render_request`.
Route its stored question back through `engine/discord/campaign_requests.py::restore_request` after
checking audience, channel and subject. See [restart](code/restart.md#rebuilding-a-stored-question).

Imperium Maledictum and Mothership bind their own campaign screens and roster hooks in
`imbot/game.py` and `moshbot/game.py`. Both use `engine/table/campaign_actions.py::membership_scope`
to bind the affected sheets and original question. The same module’s `review` checks an
application and `answering` rechecks the GM, place and request revision under the lock.
A replaced request can retire its old question without admitting the replacement.
The games map closed and replaced applications through `Texts.refusals`.

Both panels are drawn by `engine/discord/campaign_requests.py::request_panel`, which attaches
`add_menu`. Every game lists pending requests with that module’s `request_list`: numbered lines
that mention each applicant, over a menu of the same numbers (the Keeper Console keeps its own
menu control). The same module’s `reopen`
restores the private panel, review or Resume through `apps/im_bot/campaigns.py::dead_press`
or `apps/mosh_bot/crew.py::dead_press`. Mothership also enables `Commands.recent_cast_rolls`
to include public rolls of active campaigns in a member’s list. Concealed results still
follow the separate visibility checks.

The private sheet list (`engine/discord/sheet_list.py`) reads only the viewer's sheets. The picker
pages them as direct buttons by default. A game's `sheet_entries` can return a `Picks` of
`SheetEntry` with marks, categories and cards. A card can also offer Archive or Restore. The engine
checks the owner of each entry and opens the same editor from a card and a command. A game can
supply `delete_sheet` for a deletion with conditions.

`engine/discord/sheet_editor.py` draws the pages, forms and questions of a game that declares
`sheet_editor`. The game supplies buttons, fields, eligibility and revision checks. The simple
list of forms and the page editor both use `engine/discord/sheet_fields.py`. A signed field displays
the old value as a hint and leaves room for the player to enter a change. An editor link can open
a game's creation step. A shared confirmation checks the original terms again under the write lock.

The investigator’s four private sections use the shared controls in `engine/discord/sections.py`.
A game can supply section forms without a creation editor. A GM's copy carries the campaign and offers
only reading and navigation.

A form or section can name a revision value. `engine/table/contracts.py::read_values` still checks the
character revision and returns the requested integer token to that screen. `engine/table/records.py::Expect.sheet`
checks it against the value read under the journal lock. The investigator's sections use `editor_revision`
from `investigators.rev`. Sheets with no token use `characters.revision`.

For shared sheets after a restart, `restore_screen` receives `list`, `page` (also for a tab, whose index is the page
it opens), `edit`, `form` or `rows` and a decimal
position starting at zero. It returns a screen with an optional `index` or
reports that the screen is gone. A lost form reopens the editor for fresh input.
A section screen's ID carries four digits worked out from the page and section keys, the
window and the selected row. A restart finds the section by those keys even if the sheet has
gained or lost a page. A select pressed after a restart selects the chosen row. The ID cannot
say which button was pressed, so any button there answers that nothing was done and draws the
section again, as does a lost form. When the longest IDs leave no room, the selection is
dropped first, then the window.
Finishing and deletion can be confirmed using the button alone. For a change
that takes only a character, call `register_change` when registering commands
so its confirmation can also survive restart. A typed change lasts only as
long as its view. The runner checks for a receipt even when that input is gone.
To check fresh terms for a form, the writer runs without dice inside a savepoint
whose changes are discarded. Keep side effects inside the supplied transaction.

### Showing a roll and finding it again

Game commands use `engine/discord/rolls.py` for `suggestions`, `options`,
`start` and `history`. The writer resolves the subject under the lock. The
invitation form accepts a sheet number or a typed value. Additional options
use `label=value` entries with the displayed labels. Put each on its own line
or separate entries with a comma before the next label. The form matches
the longest complete label or choice first, including punctuation. The game validates
the selections. Set `Offer.number` to request a number before acting.

A roll's card is the game's `engine/table/records.py::Display`: a title and tone, the description's lines,
full-width fields, then ordered sections (a heading over lines, then fields side by side, one section per axis of a
result), a footer of the game's parts (who acted, the context) to which the engine adds the roll's number in the
shared wording (`roll_footer`), an optional content line and an optional receipt (what the action changed on a
sheet, put under the first `receipt_at` lines when the card has room). `engine/discord/cards.py::draw` is the one
renderer: the second game's `show_result` and the first game's ordinary check
(`apps/discord_bot/play/rolls/check_post.py::roll_card`) both go through it, and
`engine/discord/sheet_receipts.py::Receipt.attach` uses its receipt rule. It fits each text and then the description to
the card's 6,000 characters, never drops the roll's number or a field, and refuses (in `cards.check`, so a game's
tests fail) a card of more than 25 fields; a card is one embed and is never paged.

`engine/discord/roll_posts.py` passes an anonymous viewer to the public
formatter. Each public message has its own roller's channel-safe labels. An
open invitation also has a button for other people. More choices than one
message holds go a page at a time, with Previous and Next redrawing that message under the message's
redraw lock; nothing is written by turning a page. A later redraw keeps the page a post was turned to while
the process runs, and a private copy keeps its text. The runner checks who
pressed each button. Private history lists the viewer's latest ten rolls. Both games use
`engine/discord/rolls.py::register_history`. The game supplies the number option, channel scope and
the projection. CoC lists across channels and limits actions to the original channel.
Imperium Maledictum lists and opens rolls only in this channel.
Either side's number opens the comparison. Only a participant gets full
detail, limited by the game to that viewer's side. Other viewers get the
public rendering. The channel check applies even after a restart.

The engine records a public message ID after delivery and refreshes reachable
messages from storage. A failed send gets a private rendering with the roll
number. A lost reply can be recovered through history. Button IDs route
directly to the runner without stored questions. A number on an existing
roll survives in Confirm. The runner compares the reconstructed terms with
the original fingerprint. A new roll's typed inputs expire with its prompt.

### Journal limits

A redraw uses the language of the person whose action prompted it.

The journal protects against mistakes in game callbacks. It trusts game code
to leave the SQLite authorizer in place, keep triggers off journal tables and
use the journal for all writes to its records. The game owns the interpretation
of a reading. The engine checks the source and records the dice without
interpreting the game's numbers.
During `copy_sheet` the journal is bound to the source sheet, so the game cannot record an event on the new sheet.

The receipt records a completed confirmation. Pressing Confirm again replays
that answer. Cancel removes the controls and blocks further presses in memory.
Cancellation leaves no database entry. After a restart it relies on Discord
having removed the buttons. The shared controls reserve every ID that starts with one
lowercase ASCII letter and a colon (`c:`, `x:`), `j` and lowercase ASCII letters and a colon
(`jr:`, `jrf:`), or `screen:j` and lowercase ASCII letters and a colon.

For an installation without questions or an outbox, routine startup, play
and successful private fallback produce no engine warnings or errors.
Informational startup messages remain enabled.

## Imperium Maledictum

`imbot/game.py` describes a separate installation. The public package contains the
arithmetic in `imbot/rules.py`, sheet access and edits, the journal callbacks and English
messages. The operator supplies the lists as private JSON in `im-data/im-content.json`.
`IM_CONTENT_FILE` in `im.settings` accepts an absolute path or one relative to the data
directory. Startup validates the lists in `imbot/content.py`. The tests illustrate the
format with fictional entries in `tests/im_fixture.json`.

Scores are calculated from the sheet at roll time. The journal captures the inputs
and subsequent choices. `imbot/history.py` can therefore reconstruct an old result even
after the character has gone. The persistent keys are in [Stored names](code/stored-names.md).

The first reading saves the character name and the switches for that test. Each side
retains its own settings. The opener supplies the comparison policy. Change the rules
version only for arithmetic that switches cannot express, and retain readers for all
earlier versions. An unknown version can display inputs without offering actions.
Startup checks saved skills and characteristic keys. A renamed listed specialisation
can look like a custom entry and lose its former requirement.

Wounds, Critical Wounds and conditions follow the same split. `imbot/wounds.py` holds the
arithmetic (Maximum Wounds, the excess, the severity, Dying, the next step of a condition),
`imbot/wound_changes.py` the writers and their History lines, and the private file the hit
locations, the Critical Wound tables, the conditions and the Fumble table. A damage event
saves the dice, the table row and whether the sheet was at its maximum or Dying, so a
replay reads the same. The Wounds page follows the earlier pages, and the gear pages follow it.

An attack (`imbot/attacks.py` the arithmetic, `imbot/attack_changes.py` the writes, `imbot/attack_text.py` the
result, `imbot/attack_apply.py` the pending result and its Apply, `imbot/attack_records.py` the reads) is a test
of the weapon's skill whose own write takes what it fires from the attacker's record and opens a contest naming the
target's sheet (none for an unaware target). The target answers with the kinds
`imbot/attack_changes.py::target_kinds` offers, writing its own test only. The result is then pending: computed as
its Apply would write it, it is applied (or declined) by the player of the record each part lands on, through named
follow-ups on the newest side's test, so a press writes only on the presser's own records. The attack's dice for
the result are rolled with the attack, so an answer or an Apply throws none. Combatant cards (`imbot/combatants.py`) are `characters` rows of the variant `combatant` with typed values.

Weapons, armour and gear follow it too. `imbot/gear.py` holds the arithmetic (a weapon's profile with its
qualities, modifications and ammunition, armour by hit location, the load against the limit),
`imbot/gear_content.py` the checks of the private lists, `imbot/gear_sheet.py` the three pages and the lists the
picker offers, `imbot/gear_forms.py` the reading of each typed gear field, and `imbot/gear_changes.py` the
writers. A row copies its list entry's numbers when taken, so the table can change them; the entry's id stays
for its notes and its type. The shared list picker
(`engine/discord/picker.py`) searches, filters and pages a list the game returns whole; the game only orders it,
draws a card and applies Take. It opens from a sheet section, or from a screen of the game's own that registers a
`Host` (the first game's weapons section, `apps/discord_bot/sheet/weapon_list_views.py`): the host names the list, its
own revision, its writer (told the revision the card was drawn at), the screens to return to, its own typed form and
the label of its way back, and the picker reads the card and that revision again under the write before the host's
Take. A list may name characters that also separate words when searching (`Picks.split`) and entries it does not
offer now, with the reason a search that would have found only those shows (`Picks.hidden`, `hidden_note`). A page
of the list holds what one message has room for once every other line is drawn, or the `space` a host gives
(`engine/discord/pick_layout.py::rows`). A screen of the game's own can draw the list with `listing` on its own view
and a `Layout` (`engine/discord/pick_layout.py::Layout`): the rows of the controls, their captions, the page said in
the title, and entries the host chose itself with its own search (the first game's occupation step,
`apps/discord_bot/creation/occupation_views.py`). A private attack option
(`engine/discord/attacks.py::OptionView`) draws its list with `listing`. The engine stores the current
stage and reads the character's options through `check_options`. The game supplies labels, validation
and the continuation. A defender can answer a named invitation directly, or a game can offer a
ruling about an answer already rolled. Both use `engine/discord/action_groups.py::answer_control`.

## Rules and storage

`tools/packages.py` gives the import order for `cocbot/`. Where a folder mixes responsibilities,
`INTENDED` assigns a rank to each file. In particular, a reader can use a character's values
without loading the sheet editor.

| In import order | What to look for |
|---|---|
| Event kinds, text, errors, configuration | `cocbot/event_kinds.py` supplies stored History names, including keys for `cocbot/catalogue.py`. `engine/text/i18n.py` renders the texts. `engine/errors.py` defines shared exceptions. Investigator-specific refusals live in `cocbot/characters/errors.py`. |
| Database, mechanics, characters | `engine/storage/connection.py` opens the database. `cocbot/characters/skill_bases.py` computes skill bases. `cocbot/characters/sheet_values.py` reads the rest of the sheet. `cocbot/characters/sheet_log.py` records edits in History. |
| Posts, campaigns, creation | `engine/text/post_text.py` splits posts. `engine/table/campaigns.py` reads membership. `engine/table/roster.py` changes membership with the game’s rules. Creation owns the occupation catalogues. |
| Bootstrap | `engine/bootstrap.py::bootstrap` applies migrations before syncing the standard and Pulp occupation catalogues. |
| Play, sheet, Keeper, reports | The five moments of play share a rank. `cocbot/characters/sheet_edit.py` holds form validation and writes. The Keeper tools and reports can use both play and sheet code. |

### Investigator and creation services

Use `cocbot/characters/service.py::InvestigatorService` for a player's collection and sheet.
It inherits the characteristic and resource edits in `cocbot/characters/characteristics.py`
and the ownership, revision and selection checks in `cocbot/characters/collection.py`.
Archive and restore use the same `_write` transaction as sheet edits.

Use `cocbot/occupations/service.py::CreationService` for a draft. Its base classes in
`cocbot/occupations/choices.py` and `cocbot/occupations/allocation.py` handle occupation
choices and point spending. Review and quick-fire use the same draft and connection.

### Forms and combat

`cocbot/export/sheet_pdf.py` maps the investigator to fields and fills the sheet.
`cocbot/export/pdf_layout.py` fits the text and draws ticks. In the other direction,
`cocbot/export/sheet_import.py` reads the PDF and checks the draft at Finish.
`cocbot/export/import_fields.py` recognizes fields and `cocbot/export/import_draft.py`
saves their values and the notes for Review.

`cocbot/combat.py` parses weapon formulas and stores damage. For one hit see
`cocbot/combat_hits.py`, for bursts and volleys see `cocbot/combat_fire.py`, and for
opposed attacks and Heavy Hitter payments see `cocbot/combat_attacks.py`.

### Pulp checks, wounds and text

`cocbot/pulp/roll_talents.py` reads the chain of rolls and offers choices.
`cocbot/pulp/roll_talent_service.py::RollTalentService` resolves those choices, records the roll
and builds the result for `cocbot/ui/roll_talent_text.py`. Shared talent names, tags and part
instructions live in `cocbot/ui/talent_text.py` so the Console and the sheet can use them too.

`cocbot/pulp/con_checks.py` identifies and judges Pulp CON rolls. The mark writers live in
`cocbot/pulp/states.py` and `cocbot/pulp/states_std.py`. Use `cocbot/pulp/condition_text.py`
for labels and changes on either ruleset and `cocbot/ui/wound_text.py` for wounds and healing.

`engine/text/variant_text.py` supplies ruleset names and join notes. The Keeper Console reads
Pulp settings and History from `cocbot/ui/pulp_text.py`, which also holds reference topics.
For spending and recovery see `cocbot/ui/luck_text.py`. For tables and random talents see
`cocbot/ui/table_text.py`.

### Campaign and Pulp services

`cocbot/campaigns/service.py::CampaignService` reads History and handles reverts.
Its bases share one connection.

- `engine/table/campaigns.py::Membership` reads campaigns, roles, channel links and the cast.
  `require_gm` uses the same roles as `engine/table/audience.py`. A read by number allows an active member
  to open an archived campaign. A write check tells former members when it ended and hides it from outsiders.
- `cocbot/campaigns/membership.py::Membership` inherits those reads, aliases `require_keeper` to `require_gm`
  and inherits `engine/table/campaigns.py::Membership.membership_revision` for stored questions. Its game registers
  `cocbot/campaigns/membership.py::participant` as `Game.campaign_participant` to add HP, MP, Sanity and Luck
  to the shared cast record. Games without the callback get the character, campaign, user and status alone.
  A single lookup can return no participant for a missing sheet. An active cast list or lookup by player
  refuses with `NotFound` in that case, so a group action cannot omit someone.
- Use `engine/table/roster.py::roster` on the caller's connection. It selects the class in
  `Game.campaign_roster`, defaulting to `engine/table/roster.py::CampaignRoster` for a game that
  uses character identities alone. The shared service changes links and membership, versions settings
  and logs History. `engine/table/lifecycle.py` uses the same service for renames and endings.
- `imbot/campaigns.py::Roster` checks for a finished playable sheet and stores the
  initial profile. `imbot/subjects.py::rules_in_force` reads that snapshot for campaign
  actions. `imbot/changes.py::forget_sheet` refuses to delete a sheet in an active cast
  before the database can cascade its membership away.
- `cocbot/campaigns/roster.py::CampaignRoster` extends that service with investigator access,
  profile validation and effects at creation, entry, departure and rules changes. CoC selects
  its subclass `cocbot/campaigns/service.py::CampaignService` so return offers can also read History.
  [Campaign writes](code/writes.md) gives the transaction order.
- `cocbot/campaigns/changes.py::CampaignChanges` handles adjustments, rolls and Luck payments.
  See `cocbot/campaigns/records.py` for events, resource limits and the values on the sheet.

For Pulp actions use `cocbot/pulp/service.py::PulpService`. It commits the action and replays
the result for a repeated request. Its bases handle the earlier decisions on the same hero.

- `cocbot/pulp/hero_creation.py::HeroCreation` sets archetypes and creation talents.
- `cocbot/pulp/talents.py::HeroTalents` handles talent choices and awards and initializes the
  investigator and campaign services.
- `cocbot/pulp/luck_preview.py::LuckPreview` finds the acting hero and computes the terms
  for both a preview and the eventual spend.

### Sanity over a game day

`cocbot/campaigns/sanity_day.py` reads the day's total and assesses each loss.
An encounter and its belief cost share one INT roll (`cocbot/campaigns/sanity_int.py`),
one bout (`cocbot/campaigns/sanity_bouts.py`) and one Mythos award
(`cocbot/campaigns/sanity_mythos.py`). After a revert or reduction,
`cocbot/campaigns/sanity_revert.py` reconciles the conditions and the award.

### Import exceptions

No top-level imports go up the order. See `tools/layers_allowed.txt` for exceptions inside functions.

## Discord

`apps/discord_bot/` handles commands, posts and interactions. It calls `cocbot/` for rules,
storage and text. The rules can run without Discord and never import the app.

The packages below are in import order. A package can use its own modules and earlier packages.
The parts of `play` share one rank and import from one another.

| Package or file under `apps/discord_bot/` | What to look for |
|---|---|
| `posts` | Panels and the Discord side of stored questions. |
| `campaigns` | Campaign command definitions and join offers, channel context and the Keeper’s choice of participant. |
| `creation` | The steps from a draft to a finished investigator, including occupations, Pulp choices, points and review. |
| `play` | `rolls` handles checks and their follow-ups, `wounds` handles injuries and healing, and `combat` handles weapons and damage. `sanity` handles losses, bouts and table results. `luck` holds Pulp commands and spending prompts. |
| `sheet` | Character commands, the investigator list, player and Keeper sheets, the editor and PDF exchange. |
| `keeper` | The Keeper Console, roster, party prompts, adjustments and History. |
| `recovery` | Replies to expired controls and reconstruction of questions and screens from saved data. |
| `main.py`, `coc_commands.py` | The launcher and Call of Cthulhu command and restart functions. |

### Following a press

The game's optional `schema.before_open` check runs before the first writable connection.
Call of Cthulhu uses `cocbot/db/startup.py::check_destination` to catch missed copies.
Startup reads the database generation. Only a switch or restore advances it.
Shared views and forms add it to their IDs before discord.py registers the controls.
`engine/discord/bot.py::GameBot.dispatch` starts watching for a response.
`engine/discord/recovery.py::admit` checks stamps and required gateway fields.
Rejected presses receive a private answer. Only accepted controls go to the live
view store. Once dispatch starts, an exception is logged without a second attempt
because a callback may already be queued. Callbacks and recovery
receive the bare ID. See [database generations](code/stored-names.md#database-generations).

The parser and view-store lookups depend on the private interfaces of discord.py
2.7.1, pinned in `requirements.txt`. `tests/test_control_generation.py` checks
the parser registration, store indexes, dispatch methods and live form delivery.
Recheck those internals before changing the pin.

On a live view, `engine/discord/announcer.py::View` wraps the button's callback.
`engine/discord/announcer.py::run` opens a request for this interaction and calls
the callback. The callback checks who pressed, calls the rules and can answer just that person
with `engine/discord/replies.py::private`. When the callback finishes, even if it
raises, `run` attempts delivery of pending sheet changes and retries older ones in the channel.

After a restart the live views are gone. On a press, `recovery` uses the control's ID and
the database to offer a fresh control or reopen a saved screen privately. A waiting creation step goes through
`apps/discord_bot/recovery/step_questions.py::present`. The general reader is
`apps/discord_bot/recovery/question_recovery.py::rebuild`. Both tie fresh controls to the same row. If the bot cannot rebuild the control, it tells the presser how to continue.
See [what survives a restart](code/restart.md).

### Guards

- `tools/layers.py` checks imports against `tools/packages.py`. The exceptions in
  `tools/layers_allowed.txt` must still be in use. [CONTRIBUTING.md](../CONTRIBUTING.md)
  explains each Discord exception.
- `tests/test_layers.py::test_discord_file_size` limits Discord and engine Python files to 700 lines, and
  `test_rules_file_size` does the same for `cocbot/` (the text catalogue aside).
  `LARGE` in `tools/packages.py` gives a larger Discord file a ceiling until it is split.
- `tools/patch_targets.py` checks that patches in tests and tools point to existing names.
  For a module global it also checks that the patched module reads that name.

## Data model

```
characters               character_id, owner (Discord snowflake as TEXT), name, variant, revision
investigators            read view joining character_id to investigator_id
coc_sheets               one game row per character, with its own editor rev
  status                 draft | ready | archived  (ready = basic sheet complete, not
                         a check of full CoC 7e creation)
  status_before_archive  restored exactly on un-archive
  bio columns            occupation, age, pronouns, residence, birthplace
  char_str … char_edu    NULL until entered (drafts may be partial)
  luck
  hp/mp/san_current      NULL = "at the rules-derived value"
  creation_step          where the creation wizard should resume
investigator_skills      (investigator_id, skill_key, specialization) -> value
  skill_key → skill_defs.key, including specializations
  specialization         reserved and always empty
investigator_ticks       improvement checks by investigator and skill
archived_characters      character_id, archived_at, archived_by (games using separate archive storage)
active_characters        (user_id, scope) -> character_id
active_investigators     read view with character_id exposed as investigator_id
  scope = 'global' | 'guild:<id>'
weapon_pick_cutoff       original date when weapon selection began
schema_migrations        applied migration versions
```

Database triggers refuse an active selection whose investigator is not owned by that user or is archived, and archiving clears all of an investigator's active slots.

### Hand repairs

Use the offline host tool for changes of owner. A direct update would miss the seat,
membership, selections, waiting questions, game-specific controls and signed History.
If a player has lost their account, the host can move one character offline.
Verify the request, the new human account ID and access to the campaign’s server
with the GM first. The tool has no Discord credentials or membership lookup.
Stop the service, prevent restarts and back up the database. Run from the installed
checkout as the service user with the same absolute `BOT_LOCK_DIR` (or the same
default home directory). Use the game’s normal data directory and default installed
content. The tool uses the launcher’s database lock, path checks and migration
identity. A running writer may still have Discord deliveries pending after commit,
so even a dry run refuses a held lock.

```text
python scripts/move_character.py --game KEY --db PATH --character N --to USER_ID --dry-run
```

Use `coc`, `im`, `mosh` or `eote`. The dry run executes the transfer and rolls it
back. It prints counts by kind. Settle the work below with the GM before proceeding.
The two flags are independent. Rehearse with the applicable flags, check the counts
and remove `--dry-run` only when ready.

Host recovery checks the current roster. A removed membership blocks recovery
until replaced, for example by a new request. Host moves need no GM invitation.

Discord Give checks the seat at the pick, at Accept and again under the write lock
at Confirm (`engine/table/transfer.py::seat_refusal`). A sheet without a seat needs
no invitation. For a seat, only the campaign’s current player invitation qualifies,
including after a voluntary departure. A GM, assistant or active player cannot take
another seat. A request gives no right to a seat. History selects the explanation
after removal or denial and identifies repeat notices. A refusal leaves an open
offer available for another Accept after an invitation. Confirmation activates
the receiver’s membership with its own inviter, as joining does, and moves the
cast entry in the same transaction.

- `--close-open-work` acknowledges routine cancellations and releases, including
  offers, replaced invitations or requests, personal prompts and waiting Influence.
- `--abandon-open-work` ends **all** eligible obligations on this character in the
  move transaction. Check the `abandoned_*` counts. Each item appears in the signed
  History reason for the GM to adjudicate. No automatic roll, award or charge occurs.
  A personal prompt associated with a payment may require both flags.

Archive lets an owner give up optional personal choices. The same transaction
logs `sheet.forfeit` with the original test reference for discarded roll controls,
ends personal runs or tasks in their own tables and closes personal confirmations.
Restore never reopens those actions. The transfer checks below still apply to host moves
and optional Discord Give.

The engine uses one UTC second for Archive, Give and host recovery. A timed decision
still counts in its last usable second. Attack prompts expire at the stored second,
confirmations just after it. Neither flag shortens a window. A decision without a
deadline must name a player or GM control and a History entry. Review the dry run
with the GM before abandoning work, especially a fight or a hit on another sheet.

| Game | Timed work and who can act | Work the host can end with `--abandon-open-work` |
| --- | --- | --- |
| All | Players can answer a contest or the opener can answer a confirmation or attack prompt. Otherwise wait for the stored deadline. | The owner can stop sharing a build. The host stops sharing and keeps the draft. |
| Call of Cthulhu | The roller has 30 minutes from the original roll for Luck, Push, Tick, a talent or a psychic cost, including a rolled amount awaiting payment or CON. An unpaid cost stays on record after expiry and needs manual settlement. The roller or campaign Keeper can roll damage for a hit. That block lasts 24 hours. Either can end a talent run, including a waiting one, before three quiet hours elapse. | The Keeper can still rule on a waiting shot or Dodge after the run expires. Abandoning closes the ruling without choosing a result. |
| Imperium Maledictum | Rollers can change a reading during the Fate window. A miss stops blocking both sheets after the later side’s last roll or choice plus that window. | The opener needs a finished, unseated sheet in the original unlinked channel for `/extended edit`. An actionable unanswered attack prevents Archive until an authorized closer settles it. The end of a timed window does not dispose of a Fumble. Each affected player or authorized GM can settle an outstanding hit. The host cancels the task and closes pending hits on either side without damage. **Abandoning a fight ends combat for the whole campaign and resets Superiority to zero**, as with the GM’s End combat action in `/gm superiority`. |
| Mothership | No extra timed blocks. | The roller can finish Panic, overflow, choice, draw or relief on the latest public test in each channel. A campaign member or Warden can check vitals in the original channel while the character is seated. Restore the link or seat if needed. Solo saves belong to the owner. Abandoned saves stay sealed. A campaign that ended has no available reveal and no block. |
| Edge of the Empire | No extra timed blocks. | The spender can use `/destiny withdraw`. The host releases reservations by the departing player or targeting this sheet, keeping the balances. |

The flags cannot override elapsed-time checks, unknown questions,
ownership or campaign eligibility. Discord Give and Archive still enforce the blocks.
The transaction signs History as a host move. Verify the seat and selections,
restart the service and check the GM panel. Tell the players directly. The tool
sends no messages and cannot edit old offer posts. Their buttons check storage.

The same transfer policy supplies the host counts and the Discord decisions.

- IM `review_unanswered` counts expired attacks involving either sheet that still
  offer **No answer**. Only the starter can settle a player attack until the
  attacking sheet moves. After a move its owner and the GM roles of the original
  active campaign still linked there can settle. Cards keep their own permissions.
- IM `review_fumble` counts available roller-only Fumbles and those a timeout
  would expose. A host move automatically signs each as abandoned, with no
  equipment change. Give requires **No answer** first where applicable. Then
  the giver must roll or sign a separate permanent choice for that test.
  The receiver cannot settle a Fumble.
- CoC `review_old_damage` counts personal hits past the 24-hour wait with unrolled
  damage. Only the original roller can use them, and only while holding the sheet.
- Mothership `review_contractor_payer` counts all the hiring player's cards
  moving with the character, including dismissed and dead hires. Open quotes
  count under `review_wage_quotes`. A separate controller keeps their role.
  Inheriting a card gives access only with a current seat in its campaign.
  Original makers and campaign Wardens retain their archive access.

`investigators` and `active_investigators` are read-only views. Change the name or
variant (ruleset) in `characters` by `character_id`, and other sheet fields in
`coc_sheets` by the same number in `investigator_id`. Selections live in
`active_characters`, keyed by `user_id` and `scope`, with `character_id` as the choice.

Open a repair connection with `engine.storage.connection.connect`. The sheet triggers call
`sheet_write` and `sheet_event`, which the factory registers on each connection. A plain SQLite
connection lacks these functions and can fail on a sheet or History write.

The shell opens the original database read-only, even under a different filename.
The quick way to edit the journal is `python scripts/db_shell.py` from the project folder (with the project's virtual
environment): a prompt on that connection where ordinary SQL works (not VACUUM or switching foreign keys), nothing is saved until `.commit`, and
a change is recorded as made outside Discord, so it is never posted to a channel. Statements given
on the command line are run and saved only if all of them succeed. While a change waits for
`.commit` the bot cannot write (its commands fail after about ten seconds): save or drop promptly,
or stop the bot first for a long repair. Reading holds nothing. Take a backup first.

The same from code, on a backup with the intended database path and investigator ID substituted:

```python
from contextlib import closing
import cocbot  # Offer Call of Cthulhu before the engine reads settings.
from engine.config import settings
from engine.storage.connection import connect

backup = settings.ROOT / "backup" / "bot.sqlite3"
with closing(connect(backup)) as db, db:
    db.execute("UPDATE coc_sheets SET notes=? WHERE investigator_id=?", ("Corrected", 42))
```

### Bug reports

`engine/discord/report.py` owns the command, the checks before saving, the wait between one person's reports and
the reply. Each game stores its own tickets. One transaction saves the description (up to
1,000 characters), reporter, location, active sheet revision, optional visible roll, version,
language, variant and private JSON. The cooldown is per reporter per game database.
Separate launches use a one-second busy timeout for this command. Universal requests use
the shared connection budget. Filing skips announcement delivery and retries.
If the database is busy or the reporter has saved a report in the last 20 seconds, the private
reply returns their text to copy and explains when to try again.

For journal games `engine/table/reports.py` resolves the current campaign, role, settings
version and owned cast sheet, or the only personal sheet outside a campaign. It saves
the sheet's numeric resources and the last ten readable tests in this channel. GMs and
assistants also get their campaign's concealed tests here and the latest 15 campaign events.
Unreleased seals are excluded for everyone. The host gets metadata for up to 30 open
channel questions and 20 pending or privately delivered sheet announcements. The JSON
limit is 20 KiB. Counts in `omitted` include rows over those limits or too large to fit.

Call of Cthulhu uses `cocbot/bug_reports.py`, with `ruleset` and `investigator_id` in place of
`variant` and `character_id`. Its 20 KiB JSON snapshot includes the campaign rules and the reporter's resources. It considers
the latest 10 channel rolls and 15 campaign History events first, then up to 30 conditions,
30 open questions and 20 pending or privately delivered announcements. Entries that don't fit
are skipped. `omitted` counts excluded entries by kind, including those beyond the limits.
Questions carry roll, event, damage and user IDs. `live` records what the bot's read-only checks
can tell about whether an answer is still possible, with `null` for unknown.
Keep the database and output private. They can include other players' and Keepers' activity
and the labels they typed.

Discord Give is optional and off by default per installation and game. Leave it off
for live play and use the host tool under Hand repairs, including for lost accounts.
To test it, set `COC_DISCORD_GIVE`, `IM_DISCORD_GIVE`, `MOSH_DISCORD_GIVE` or
`EOTE_DISCORD_GIVE` to `1` and restart. Any other value leaves it off.

At startup the log names the issue form host or explains why the link is off. Set `COC_ISSUES_URL`,
`IM_ISSUES_URL`, `MOSH_ISSUES_URL` or `EOTE_ISSUES_URL`
to an HTTPS form URL without credentials or leave it empty to disable the link. The bot keeps
the configured query, drops the fragment and adds a title and body with the reporter's text,
bot version, variant, language, channel type and a request to attach `report-12.txt` for report
#12. Opening the link sends those fields to the host. The private reply carries the file only
when it can include the link. The reporter reads it and chooses whether to upload it. If the
file cannot be built or sent, the bot still saves the report and tries a private text reply
without attachment instructions.

#### The shareable file

The report and private snapshot commit first. A second transaction rechecks the channel and
active sheet and builds a separate file of up to 12 KiB. It never exports the private JSON.
The journal desk checks `results.readable` before reading a test, uses its displayed reference
and local aliases for people. The desk asks the game for the displayed reading for both
the file and the host snapshot. A test without a safe projection retains its reference.
Reserved draws and raw symbol indexes stay out. A published seal gives its face and effect. It lists the
reporter's numeric resources, their own open actor questions and undelivered sheet posts.
Only GMs and assistants get campaign event kinds and the warning at the top. No typed labels,
notes, raw payloads or Discord IDs go into the file. Review it for spoilers before sharing.

Call of Cthulhu collects its own view with `cocbot/report_context.py::collect`. A rollback here costs only the file.
The bot acknowledges a save only after the report commits. Filtering comes before the limits, so
private rows cannot displace public ones. `cocbot/report_context.py::share_text` formats these
inputs as short English sections in UTF-8. The stored text preserves the original permissions,
ages and stand-ins even if the campaign later changes or a sheet is deleted.

The header gives the report number, version, ruleset, language, type of channel and standing.
For Keepers and assistants, the first line and the private attachment reply warn that the
file includes results and changes players haven't seen.
The campaign rules line uses only catalogue settings and numbers, as in `/campaign info`.
The reporter's active investigator contributes HP, MP, Sanity, Luck and up to 30 conditions.
Nonempty sections follow in this order. Each line starts with its age in seconds.

- **rolls** takes the last ten visible checks in the channel. Public rolls and the reporter's
  rolls qualify. The selected roll is marked if present. A concealed check counts as posted here
  if the channel was linked at the recorded post. Keepers and assistants also see their campaign's
  concealed checks and recoverable private campaign rolls. Another roller's private result is
  limited to the History summary. A personal hidden roll belongs only to its roller.
- **sheet** takes up to 20 net changes delivered publicly in this channel, including changes
  attached to other posts. Consecutive identical lines for the same actor and sheet show a count.
  Intermediate writes, quiet changes and failed deliveries stay out.
- **questions** follows `cocbot/campaigns/questions.py::allowed` for the original reporter in
  this channel. A linked roll must also be visible here. Each entry gives the kind, audience,
  roll number if any and answerability (yes, no or unknown). Only Keepers and assistants see
  database numbers for questions, events and damage. Other files number visible questions and
  changes locally and link a question to its change when both appear. **announcer** shows only
  the actor's own pending or privately delivered rows. Each reader considers up to 200 eligible entries.
- **history** takes the last 15 campaign events for active Keepers and assistants only.
  Quiet changes can appear here. A player, outsider or reporter outside a campaign gets no History.
- **omitted** counts visible entries dropped for space by section and flags readers that
  reached 200 visible entries. The 12 KiB limit removes the oldest dated entries first.
  Neither private activity nor the operator snapshot's omission counts contribute to this note.

The file uses local stand-ins, game numbers and catalogue keys. Typed specialisations retain only
their family. Custom conditions and sheet weapons get generic labels. It excludes Discord IDs,
names, timestamps, descriptions, reasons, backstory, notes, raw question data and other typed
text. It can still reveal game outcomes, including spoilers for a Keeper. Review before sharing.

On a universal installation run `python scripts/reports.py --game KEY --db PATH list`.
Use the enabled game's configured database path from the installation inventory or its
default from the game description. With an explicit path the tool reads no launcher
settings. It still checks path restrictions and migration identity. Without a path it
uses separate-launch settings, which may refer to a retired database.
For the separate bot run `python scripts/reports.py list` (or `list --all`), `show 12`, `share 12`, `close 12 --note "Fixed"`
or `reopen 12`. Put `--game im`, `--game mosh` or `--game eote` before
the command for another installation (default `coc`). An explicit `--db PATH` overrides the
selected database path within the installation's usual path restrictions. `show` is private.
`share` prints the exact file even if the issue link was disabled. It refuses reports without a
saved file, including pre-194 reports. Closing records the local account and UTC time. Reopening
clears the closure details.

## Significant decisions

1. **Investigators belong to users, not servers.** The personal library is independent of any server; servers only influence which investigator is *active*.
2. **Scoped active selection.** Lookup order is most specific first: `guild:<id>` then `global`. `global` is a *default*: `/character select … everywhere:True` sets it, but any server where the player chose someone keeps that choice. `/character unselect` removes the server choice (or the default with `everywhere:True`); `/character list` shows which layer is in effect. In DMs only the default exists. Campaign participation is tracked separately in `campaign_investigators`.
3. **Database identity.** The first filename distinguishes the journal from the archive. Use [the copier](code/release.md) to move between them.
4. **Ownership enforced in one place.** `InvestigatorService` takes the acting user's ID on every call; "not found" and "not yours" are indistinguishable. Views re-check the clicking user, and triggers back this up in the database.
5. **Characteristics as columns, skills as rows.** The eight characteristics are fixed by the rules and benefit from typed columns and CHECKs. Skills are open-ended. Each specialization has its own skill key.
6. **Resources default to derived values.** `NULL` current HP/MP/SAN follow characteristic edits, so drafts never show stale maxima.
7. **Archive before delete.** Deletion is permanent and only allowed for archived investigators, behind a confirmation button.
8. **Rules are data-driven where house rules are expected.** `CheckRules` holds critical/fumble ranges; RAW is the default instance, so Keeper configuration later means passing a different instance, not editing logic.
9. **Migrations run at bot start-up.** `scripts/apply_sql.py` remains for operators; both use the same runner. Migrations begin a transaction and leave the commit to the runner so the ledger entry and the data change together.
10. **Tests run offline.** Run the suite with pytest in the project's virtual environment. Discord tests use simulated interactions.

## Campaigns and Keepers

Implemented in M3A; the full design is in `CAMPAIGNS.md`. In short:

* `campaigns`, `campaign_channels` (one campaign per channel, many per server), `campaign_members` (keeper / assistant / player; invited / requested / active / removed), `campaign_investigators` (a player-owned investigator's participation), `campaign_conditions`, `campaign_events` (the History view over `events`, `event_reversals` and `event_notes`) and `campaign_rules` (versioned JSON rule profiles).
* Joining links a player to an investigator they own. Give moves an active seat with the sheet
  only if that campaign’s Keeper or assistant has invited the receiver.
  The receiver confirms privately within seven days. The journal keeps earlier authors, rolls and left seats.
* `engine/table/campaigns.py::resolve_campaign` selects a campaign. Each action checks access to that campaign.
  Stored questions also check who may answer at the press.
* An investigator has one set of current HP/MP/SAN/Luck, its own, so `/check`, the player's sheet and the Keeper Console read the same numbers; maxima always come from the characteristics.
* Investigators active in a campaign cannot be archived or deleted.

## Rolls

The `rolls` and `roll_events` views expose journal readings and payments under
their permanent numbers. Version one holds the check as thrown. Spending Luck
adds version two. A push or talent replacement has its own number and link.
An opposed check uses its first test number as the contest number.
`RollService.spend_luck` deducts Luck, records the payer event and adds the
adjustment in one transaction. Personal payments stay outside campaign History.

Sanity losses and psychic costs have their own rows keyed by roll number.
`cocbot/db/roll_details.py` writes them. The read-only view `coc_roll_details`
joins them to `rolls` for readers that need the original fields. A change to either
record leaves the roll version and timestamps alone.

### Roll outcomes

`engine/rolling/dice.py` owns the random source and raw throws.
`cocbot/mechanics/check_dice.py` chooses a result from bonus or penalty dice and
`cocbot/mechanics/checks.py` supplies the success levels.

Only `cocbot/rolls/outcome.py` decides whether a roll passed and at what level. After Luck,
a push, a replacement or a Keeper ruling, load the current attempt through `RollService` and use
`outcome(roll)` for both presentation and follow-ups. History evaluates each attempt separately.
Use the Regular verdict for a waiting CON or INT check and the individual subject's dice for ticks.
A settled psychic payment keeps its recorded result.

### Taking a hit

Only `cocbot/campaigns/hits.py` decides which protections, questions, wound rules and
treatment dates apply. Its `SOURCES` table also identifies changes that are not hits.
Use `plan` for a question, then plan and `apply` against current HP inside the writing
transaction. The receipt links the reductions, marks and pending rolls to the History event,
even for a hit on someone at zero. Keep live HP writes here, including reversals and
maximum changes. Use `cocbot/ui/quick_adjust_text.py` for the hit lines.

### Questions awaiting an answer

The shared waiting list (`engine/discord/waiting.py`) presents the game's visible reminders on its
private campaign screen. The game owns eligibility, public source identification and the way back
to a roll. Registered decisions supply a label for the viewer after the shared audience check.
See `docs/code/restart.md` for the Console feed and range controls.

`engine/storage/questions.py` owns the stored row, the lock, the check that the decision
is still open and the single answer. A refused press can close its own stale question
only if it made no other changes. `cocbot/campaigns/questions.py` decides who may
answer and whether the subject still stands. `cocbot/db/question_records.py` maps the
links and selects related questions. Use `QuestionView`,
`QuestionModal` or a `Decision` for independent controls on a shared post
in `apps/discord_bot/posts/questions.py`. Register the subject, audience and values
shown with `ask`. Declare `premises` for facts that must hold, `sets` for absolute
replacements and `amounts` for balances affected by a gain or loss. Pass `typed=(raw, shown)`
to distinguish sets from signed changes in a mixed adjustment. Only premises and values being
replaced must match. Recalculate derived amounts at the press and report any difference.
Use the connection yielded by `answering` for every read
and write that settles the answer. An invalid answer rolls back the write.
Send the reply after the transaction closes. Supply a data-only reconstruction
in `apps/discord_bot/recovery/question_recovery.py::rebuild` so a recovered copy answers the same row as the original.
Use the posting interaction's channel, including for every decision sharing one
button. A Console form that needs another decision uses `forwarding` to create
that question and settle the form in one transaction before sending the prompt.
Submitting a form withdraws older copies of the same kind for that user and hero.
Applying the last hit or blast share closes the stored `damage.post` question.

A kind that moved onto the shared decision post (`engine/discord/decisions.py`; Call of Cthulhu's campaign
confirmations) keeps its stored row and its game checks but has no view of its own and no rebuild: the game
declares the kind (`engine/game.py::Commands.decisions`), the engine draws it, answers each press under the lock,
live or after a restart, and routes its older `question:` ids through a claim
([restart](code/restart.md#the-decision-post)).
The two Keeper controls on a damage post use that same decision mechanism. Apply hands off to the
game's target picker. Armour opens a stored form. Their declarations live in
`apps/discord_bot/play/combat/damage_offers.py`. The final hit and its decisions settle together.
Completed controls stay visible and greyed. History can free a hit, so a redraw checks the standing
claims again. The ammunition charge belongs to the attack and is never repeated by Apply.

When fight controls share a post with shorter actions,
`apps/discord_bot/play/combat/talent_run_controls.py::controls` supplies their lifetime
from `cocbot/pulp/runs.py::QUIET_SECONDS`. At timeout
`engine/discord/post_views.py::drop_buttons` keeps those buttons for the remaining interval.

### Announcing finished sheet changes

Only `engine/discord/announcer.py` decides where a sheet change is delivered. Use
its `Tree.command` for free commands, `command` for cog methods, and its `View` and
`Modal` bases for components and forms. They run the callback inside `run`, including
the final delivery when it raises. Nested callbacks share the outer interaction.
The announcer opens `engine/storage/requests.py::request`. The recorder, roll service,
private replies and questions read the same `engine/storage/requests.py::current`.
`engine/storage/requests.py::copying` suppresses recording during a sheet copy.

Sheet triggers watch ready investigators, skills, ticks, talents, weapons, conditions
and carried marks. `cocbot/db/sheet_outbox.py` runs on the writing connection and
records the changed fields, including derived values, in the same transaction.
Register new sheet tables and fields here too. Use the project connection factory.
Only a deliberately public reason may be passed to `engine/storage/requests.py::typed`. Never infer one from
History, a roll or a private note. Offline maintenance has no Discord destination.

For a plain edit, acknowledge privately if needed and leave delivery to `run`.
For a public ruling or buttons, use `post` or attach a `Receipt` to the message
and claim it after a successful send. For an edit, pass the target as `Receipt(message=message)`.
An ephemeral edit cannot claim public delivery. Only `cocbot/ui/sheet_changes.py::lines` formats
these rows. Use the channel of the current interaction, even for a resumed question.
`on_ready` retries pending rows and each interaction except `/report` retries its own channel.
The startup sweep removes offline, unchanged, quiet and delivered rows older than 30 days.
The bot keeps quiet History event IDs
separately so a later revert stays private. Pending rows never age out.
The bot runs in one process. A crash between Discord accepting a message and SQLite
recording delivery can repeat that message with a late label.
