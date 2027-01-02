# Adding a game

For anyone, person or coding agent, about to add a new game system to this repository: what a
game build covers and leaves out, what to ask the owner first, how readings are settled, how a
game plugs into the shared code, and how the work is done. See `tools/packages.py` for
the installations on `engine/`. For a typed sheet with campaigns and optional guided creation
see [Mothership](mothership-setup.md). Read first:

- [AGENTS.md](../AGENTS.md): the modular vision, the rules that are easy to break, the pace of work.
  It applies to every game as written.
- [CONTRIBUTING.md](../CONTRIBUTING.md): where each moment of play lives, conventions, tests, the
  replay. Its opening paragraph (rules listed in `docs/PULP.md` and `docs/ROLLS.md`) and its
  bullet on text keys (`cocbot/catalogue.py`, English beside Chinese) are the first game's.
- [docs/ARCHITECTURE.md](ARCHITECTURE.md) ("Which game runs", "Optional action journal",
  "Imperium Maledictum") and [docs/im-setup.md](im-setup.md), the shape of a game's setup guide.

## 1. What a game build covers by default

Use this list for the survey in section 6. Section 3 distinguishes standing decisions from
defaults the owner confirms for the game. Tick each item as covered, manual step, or out.

- [ ] **Sheets.** A character sheet kept in Discord: typed entry of a finished character, and
  guided creation following the book's steps, with Review before Finish.
- [ ] **Official sheets.** For each record kind with a publisher’s fillable form, export a filled
  PDF privately and import a copy into a new draft or a previewed change. Name what could
  not be taken. The second game’s patron offers choices for unknown names. Its party overview
  exports only because membership and shared resources have separate approval flows. Name record
  kinds without fillable forms in the setup guide.
- [ ] **Sheet housekeeping.** Copy, archive and restore, delete. The host can move a character to
  another account, including after account loss. Discord Give (owner offer and private
  acceptance) is optional and off by default. Moving a seat through Give uses a current
  GM invitation to that campaign. History stays with the original accounts.
- [ ] **The core roll.** The game's roll against a sheet value, its modifiers, its result levels,
  and checks involving other characters. Distinguish a single roll against another
  sheet from a contest where another person answers with a roll of their own.
- [ ] **Fights.** Attacks from the sheet's weapons, damage, armour, wounds or the game's
  equivalent, what happens at zero or at the maximum, ammunition where the game counts it.
- [ ] **Conditions.** Conditions and injuries stored on the character and acting on the rolls the
  book says they change; healing and recovery worked out where the book gives the numbers.
- [ ] **Spendable resources.** Luck, Fate or whatever the game spends, with prices, limits and
  the window in which a roll can still be changed. **Advancement** with prices and limits.
- [ ] **The GM's tools.** Campaigns with linked channels, a cast, assistants, join requests; GM
  changes to a sheet signed in the channel; secret tests; NPC cards the GM rolls from; party-wide
  numbers kept with the campaign; a new-session command where one is needed.
- [ ] **GM waiting list.** Show outstanding decisions, their age and links to public posts. Recheck access on every page.
- [ ] **Visibility.** What the table, the GM and the player each see. A player who may not see a
  number does not see that it changed.
- [ ] **Who is pinged.** The owner when someone else changes their sheet in a way they may see,
  the person a roll, contest, attack or question waits for, and the GM on a request. Never for
  one's own action except that a group call for a required roll pings everyone it waits for,
  the caller included. Never twice for one event. List each event in the setup guide.
- [ ] **Help.** `/help` with a starting card chosen from the asker's situation and topics for
  players and for GMs (`engine/discord/help.py`; the second game's `imbot/help_situation.py`).
- [ ] **Table utilities.** A free public dice roll, with a private option where the game has
  private rolls. It is never recorded. Offer `/report` to whoever runs the bot and `/rolls` with
  permanent codes for recorded secret tests.
- [ ] **History and undo.** Every change an event through the journal (`engine/table/journal.py`),
  shown again and reversed where it can be; rolls reviewed with `/rolls` (`engine/discord/rolls.py`).
  The campaign History page with undo (`engine/discord/history.py`, the `history` operation in
  `engine/game.py`) is optional: the first game has it, the second does not; ask the owner.
- [ ] **Restart safety.** Every button, menu and form still answers truthfully after a restart:
  it works, or it says privately why not ([docs/code/restart.md](code/restart.md)).

## 2. What it leaves out by default, and how it says so

Two points here are the owner's standing decisions (no turn tracker; nothing skipped silently);
the other exclusions are proposed defaults for the survey.

- **No turn or initiative tracker** and no round clock (the owner's decision). Initiative can be a
  number on the sheet; durations in rounds stay with the table.
- **No bestiary or compendium** beyond what play needs; **no maps**, grids or positions.
- **No subsystem the owner has not asked for:** downtime or between-mission economies, buying and
  selling in play, vehicles, magic, crafting and the like, each a separate decision. The owner left
  psychic powers out of the second game; the first game has its own (`cocbot/pulp/psychic.py`).

The owner's rule: **named, not computed.** Where the bot does not work out something a player or
GM would expect it to, the post or page names the manual step in plain words ("settled by hand:
..."), never skipping it silently. The game's setup guide lists each such step and the accepted
limits (the second game's: "Attacks at the table" in [docs/im-setup.md](im-setup.md)).

For Archive and Delete, warn the owner by naming what will close, close it through its own path,
tell the people affected, and refuse only where no clean close exists.

## 3. Decisions to get from the owner before building

Rows marked **standing** are the owner's decisions for every game; rows marked **default** are what
the first two games did, proposed for the new game. Ask, wait for an explicit answer, and record it
in the game's setup guide. A question from the owner is a question, not a go-ahead.

| Decision | Kind | What |
|---|---|---|
| One universal bot | standing | Add games as plug-ins. Enable them per installation and per server, and choose the game per channel. Each game keeps its own database so its records stay with its rules. |
| Licence and legal statements | standing | Where content may live depends on them: read the publisher's third-party licence and the book's legal page, report what they allow; the owner decides. |
| Where rules content lives | standing | The second game: public code, private tables (a private content file on the owner's machines, an invented fixture for the public tests). A new game: as its licence allows. Never rulebook prose. |
| Official sheets | standing | Identify every record kind with a publisher’s fillable form. The owner installs the blanks in the game’s data folder (the first game uses `data/sheets/`). |
| Housekeeping | default | Include archive, restore and host moves. Discord Give needs explicit installation opt-in. |
| Terms | standing | Generic tabletop words in `engine/` (`gm`, `character`, `test`); the game's own words in its package and on its screens. |
| Language | standing | English only to start. |
| Readings | standing | From the book's text each time, never from earlier work (section 4). |
| Controls | standing | The same in every screen of every game: a control the thing has but cannot use now is greyed; one it never has is not shown; a two-way switch shows only the side that applies; a refusal is private and says who can act. |
| Expired controls | standing | A game that clears dead cards must use `engine/discord/recovery.py::clear_dead`. Leave shared posts intact and answer the presser privately. |
| Creation screens | standing | Follow [Guided character creation](#guided-character-creation) for steps, spending and the way back. |
| Pushes and deploys | standing | As the Pushing bullet in AGENTS.md says: reviewed work may be pushed and the live bots restarted without asking each time; a force push always asks. |
| What players see | default | Each secret number gets one switch, starting as the book has it. NPC cards' exact numbers stay with the GM. |
| Pings | default | Use the same recipients for each event in every game. Name any exception in the setup guide. |
| Automatic, offered or by hand | default | The bot applies what the book states exactly (the arithmetic of a roll, a hit, a price); a choice the player or GM makes is a control; what needs judgment is a reminder or a named manual step. |
| What belongs to whom | default | A character's states (conditions, wounds) stay with the character, also outside a campaign; party numbers stay with the campaign. |
| Rule switches | default | Keep a provisional reading as the original value (section 4). Declare switches for the shared Console (section 5). |
| Subsystems in scope | default | Section 1 in, section 2 out, each exception named by the owner. |

## 4. How readings are settled

1. **The book's text, where it is clear,** confirmed from the text itself each time, with the
   page. An earlier summary, survey, note or another agent's reading only says where to look.
2. **Where the book is silent or contradicts itself:** the publisher's errata and FAQ first. The
   second game then follows its licensed Foundry system, the book's text still winning where it is
   clear ("Where play differs from Foundry" in [docs/im-setup.md](im-setup.md)). A new game uses an
   official or licensed implementation only if the owner names one for that game: ask.
3. **Where nothing settles it** show both readings for the table to choose or use
   a campaign switch that preserves the original value. When neither works, leave
   the step to the table and name it (section 2).

Every reading the book does not settle is recorded in the game's setup guide as ours, with pages
(the second game's "How we read ..." sections). As a proposed default, a reading accepted only for
now is a switch with its original value kept (`imbot/rules.py`, its `ORIGINAL` table).

**No rulebook text in the repository** (the rulebook-text bullet in [AGENTS.md](../AGENTS.md)):
names, numbers, page references and summaries in our own words only. Where the licence calls for
private tables, codes come from the game's data, never from a typed list of the book's names;
otherwise tables and names may be public data, still without rulebook prose. Before review,
whoever holds the books compares the branch's added text with them for long word-for-word runs.

## 5. How a game plugs into the existing setup

Keep separate launches working alongside the universal service. Replay every reference
including its header. Review registration changes as in section 6.

### Shared mechanisms

- Register the `campaign_rules` operation and return `Rules` with one `Switch` per setting and a read-only check. The Console and `/campaign info` share the list. The primary GM saves through `CampaignRoster.set_rules`, which checks the version and consequences again under lock.

- For named numbers declare one `Form(key, when, (), box=keys)` per group. The editor reads labels, defaults and bounds from the sheet and saves changed lines together only when all lines read. A step with more than five prose fields offers a menu to choose up to five per form.
- The campaign Rules screen keeps refused Numbers entries in memory for correction.
  After a restart or 15 minutes of inactivity, that text is lost. Reopening the
  screen shows the saved rules and tells the GM that unsaved edits were lost.

- For guided creation, give `engine/discord/steps.py` the game's ordered `Step` values and a `Panel` per step from `engine/table/steps.py`. The frame supplies the heading, step menu, Review links, missing work and overflow controls through `engine/discord/step_layout.py`.
- Only a game drawing its own creation screens needs the layout options. In `step_layout.draw_step_menu` it can set the menu row, placeholder, neighbour icons, descriptions and exits. In `step_layout.StepItems.place_items`, `first=` prepends controls, `turn_names=` labels page turns and `prepare=` receives the visible controls and window before placement.
- For several picks use `Control.choices` with `many=ticks.Many(most, ticked=saved)`. Register the `step_ticks` operation and callback, and `take` in `step_commits`.
  Use `exact=True` on `Many` when Finish requires the full count. A partial Take can still be allowed.
  The verdict supplies live guidance in place of saved progress. Recheck it and every group under lock with `steps.checked_ticks` before saving together.
- Declare a forward button with `Control.kind="step"`, a safe save with `"commit"` and a loss with `"discard"`. The default is `"plain"`. The frame recognises `Panel.finish` and preview saves. The frame uses the menu's completion check. Blue goes to the single enabled step action while work remains. With no enabled step action or when done, blue goes to the onward control (`"next"`). An enabled commit suppresses blue while the step has pending work, including unsaved ticks or a commit awaiting confirmation. A green shortcut or an already accepted save leaves the forward action blue. Custom screens declare their onward control explicitly, including a return to Review.
- Register keys for confirmed saves in `Game.step_commits` and irreversible actions in `Game.step_discards`. A discard that asks first has a grey opener and a red confirmation. Use `Game.confirmation_kind(action, need)` for other game-specific consequences. An undeclared confirmation stays blue unless the caller already marks it dangerous. Keep presentation separate from the checks on late answers.
- Leave `Panel.jumps` empty for the ordered steps plus Review. Above 25 entries, each menu page holds up to 23 destinations and arrows. An allow-list restricts links to available steps. Bound previews keep their guarded exits. For different name prompts, use a pair of captions in `Game.sheet_starts`, guided first.
- For GM cards, set `Game.made_variants`, `made_campaign` and `made_requires_gm` in the game description (`engine/game.py`).
- For roll decisions, supply `Offer` through `engine/table/contracts.py::offers_for` and use `engine/table/pending.py::part` for named targets.
- For work that blocks archiving or transfer, return `engine/table/recovery.py::Item` entries.
- For handover, return `engine/table/housekeeping.py::Policy` from `Game.housekeeping` and apply transfers through `engine/table/transfer.py`.
- For a preview, have the writer return `Outcome("needs", need=Need(...))` and pass a `preview` callback using `engine/table/action_preview.py::preview_input` to recheck terms under the write lock.
- For stored Confirm and Cancel buttons, register the restart handler with `engine/discord/confirm.py::asks` and use `engine/discord/interactions.py::perform`.
- For installed content, load and validate with `engine/storage/content.py`.
- For a waiting list, enable `waiting`, set `Game.waiting_host` and feed `engine/table/console_text.py::Waiting` items to `engine/discord/waiting.py::panel` or `listing`. Set `Game.waiting_members` when players page their own filtered feed.
- For public receipts, save and retrieve addresses with `engine/table/results.py::note_receipt` and `receipt_address`, then use `engine/discord/post_views.py::edit_at` for a locked edit.
- For campaign end, departure or unlink, capture cleanup work in the `Screen` hooks in `engine/discord/campaign_screen.py`.
- For link notices, use `engine/discord/campaign_confirmations.py::channel_messages` and pass the notice to `engine/discord/post_views.py::publish`.
- For a sheet section’s List view, set `Section.layouts` and `Row.compact` in `engine/table/contracts.py`.
- For Discord reads, use `engine/discord/tasks.py::bounded` for a deadline or `RequestLimit` to cap concurrent requests.

### Installation and registration

- **Two packages.** One for the rules and storage (like `imbot/`), which never imports Discord, and
  one for the Discord side (like `apps/im_bot/`). Neither imports another game's packages; what two
  games share moves into `engine/` in generic words. `engine/` never imports a game.
- **Official sheets.** Supply a field map, visibility checks, validation, a writer and screens.
  Keep private names in the game’s content. Register blank filenames in `tools/packages.py`.
  Use `engine/forms/mapped.py::FormSet` and `engine/discord/form_commands.py` for games
  with private maps. Set `form_maps=True` in the package entry so an invalid optional map
  disables only that form. Check the map strictly in the offline installer. Use
  `engine/forms/` for blank checks and isolated work and `engine/discord/forms.py` for
  attachments and private replies. Run file work through `launch.blocking`. The first game
  retains its reader and layout. Draw invented forms in tests and recordings, including
  repeated rows and grouped widgets where relevant (see `tests/eote_sheet_form.py`).
  Set `Limits(nested=True)` for named terminal widgets under a name-only parent and map them as `parent.child`.
  For exclusive buttons, declare every radio state and check each choice against
  the printed position. Declare known blank presets exactly and rehearse clearing
  them. See `moshbot/form_map.py` and `tests/mosh_sheet_form.py`.
- **Housekeeping.** Keep Discord Give off unless the host sets the game’s prefixed
  `DISCORD_GIVE` to `1`. Put just the invitation command and player option in
  `give_invite_action`. The engine supplies the GM title, campaign instructions and retry advice.
  Register the shared decision and supply `Game.housekeeping` beside
  `forget_sheet`. Check game-specific blockers for archive and transfer, identify questions
  that close or explicitly follow the sheet and block unknown work. Put transfer checks in
  the shared policy returned by the game. Supply player notices as localizable messages in
  `notes` and host counts in `reviews`. Use `unfinished` for choices that need an explicit
  giver decision but are automatically abandoned by a host move. Offer `forfeit` only
  when the owner may leave that particular choice unresolved. Check the signed record
  before offering it again. Apply carry-overs in the same hook with `apply=True`.
  Use `Game.made_owner_access` for restrictions on a card owner's access.
  The GM read path uses `made_campaign` independently. Declare additional
  roll participants in `Game.roll_sheets`. Preserve valid draft stamps on revision changes.
  Use `live_characters` for play and selection. Set `Game.live_sheet_limit` for the shared
  collection and `archive_in_editor` for a custom archive writer. Document storage and deletion differences.
- **Registration.** The game describes itself in one `engine/game.py::Game` value (the second
  game's is `imbot/game.py`). For a separate launch, a few lines call `engine/launch.py::choose`
  and start the bot (`apps/im_bot/main.py`). Start-up refuses a game that misses a prerequisite: each entry
  of `Game.operations` needs the callbacks `OPERATIONS` names for it, a family's screens in
  `FAMILIES`, and the screens its controls open in `LEADS` (all in `engine/game.py`); any operation
  needs `engine/schema` in the schema folders. Editable sheets need `sheet_screens`, roll posts
  `roll_screens`. The typed editor also requires copy, delete and Finish callbacks.
  A draft needs no guided steps. For optional guidance see `moshbot/game.py` and
  `moshbot/creation.py`. Supply ordered steps, panels and an owner-checked step writer.
  Gate `step_start` and the slash option on the same installation data. Set
  `sheet_starts`, `creation_steps` and `step_view`. Keep existing drafts reachable
  when new starts are disabled. Rebuild the panel under the writer lock and pass
  it to `engine/table/steps.py::checked`. Use `roll_receipt` with the game's heading
  for public rolls. For a button that ends guidance, set `Control.confirm` and
  return a need with the draft revision and content versions. The sheet confirmation
  then survives a restart. Cancel returns to the originating step. Exercise
  Confirm and Cancel on both sides of a restart. Use `Control.kind="step"` for
  one forward action and `Control.kind="commit"` for a direct save. A Finish preview
  can supply `finished_notice` for a repeat press on a completed sheet.
  A confirmed step in `Game.step_discards` also requires the confirmation
  to remain on the original post when a late press arrives.
  Use stable codes on every step and supply `step_valid` for Review findings and
  editor subpages. Validate editor destinations against the current draft too.
  `Step.resume` includes an optional stop in the resume order without disabling
  Next. A `Section.step_return` supplies a step key and caption for a renewed
  return link after selection, save or restart. Use `sections.attach_return`
  for nested menus. Guided rows with compact text and no layout switch
  use that text alone when selected. See `eotebot/creation_later.py`.
  To offer a shared start, pass `open_build` to `guided_sheet` and supply
  `Commands.open_draft` and `build_text`. Use `replies.screen` for public card
  transitions. Keep personal choices off the card until sharing stops.
  See `tools/proof/cases/eote_open.py` for restart and concurrent presses.
  Use `engine/discord/sheet_command.py` for typed entry and owner choices. Its `guided_sheet`
  adds guided starts with the game's variant and usage key. `selected_sheet` handles the one-sheet default and
  `owned_sheet` also checks ownership, silently for suggestions. Use
  `engine/table/contracts.py::indexed_screen` for standard
  page restoration and `engine/table/contracts.py::revise` after sheet writes.
  Opt into `pick_screens` for a section picker. Give help both the operation and callback.
  Help can be checked before content loads. Use a callable for `Page.params` when a page
  needs installed labels. For review before Finish, give `Creation.need` the same terms
  that the Finish writer checks under lock. Use a section form with stable row IDs for
  repeated values. A modal holds at most five inputs.
  For a section with a selected diagram or other row detail, leave `Section.heading`
  empty. A heading selects the card layout, which omits row detail. Plain sections
  also repeat their summaries on the parent sheet. Allow space on both screens.
  Set `positional=True` when an edit can reorder the numbered choices.
  Register history with `engine/discord/rolls.py::register_history`.
- **Table utilities.** Set `Game.free_roll=FreeRoll()` for numbered dice. Supply `Game.dice_terms`
  and the `roller` lookup for named terms, and pair a `hidden` description with `refuse_hidden`
  only for personal private rolls. Set `Game.reports=Reports.journal("package.sheet:report_resources")`
  for the engine desk in `engine/table/reports.py`. Add the report tables in the game schema.
  Return only fixed keys and visible numeric resources from the sheet reader. Pass a second
  callback to `Reports.journal` for a safe `ReportReading`. Compare both exports with the
  actual player display, including an unanswered test with reserved draws. Without a safe
  projection retain only the reference. Check another player's concealed roll and rehearse
  the host commands with `--game KEY --db PATH` on the universal installation.
- **Roll visibility.** Choose `public` for an open test, `private` for its roller,
  `concealed` for a campaign secret that current GMs can see, or `sealed` for
  a standalone reading nobody can see before publication. Keep dice and verdict
  solely in its version. Receipts, events, labels, buttons and sheet changes must
  reveal nothing about them. Supply `Game.may_unseal` as a read-only callback
  taking the transaction, test number and user ID. No callback means no release.
  Call `engine/table/results.py::unseal` from the game's control. It checks the
  original channel and current authority and records one public address under
  lock. Announce only on `revealed`. On `published` point to history. Use
  `engine/table/results.py::readable` before projecting or exporting a reading.
  Reserve a seal outside the ordinary roll post path (for example in a sheet
  change), or explicitly handle its sealed branch before attempting delivery.
  A public draw of a sealed test returns nothing. Exclude unreleased seals from
  the game's own queries before limiting rows. Both `read_result` and
  `show_result` must return neutral results until publication, including during
  internal evaluation. Give `register_history` a `sealed` callback for a neutral
  numbered lookup with a working release route. Name affected seals and their
  numbers before anything that could make them unreadable. Use
  `confirmation_warning` for campaign changes so the warning is rechecked
  when confirmed. Document immediate actions without prompts.
  Ordinary GM reveal is for `concealed` only. Record the release in proof cases
  so the fixture feed can travel on that step instead of the sealed step.
- **Roll references and visibility.** A player sees a permanent code for a roll
  made in secret, even after publication. Buttons still carry internal row numbers
  in their raw payloads. A gap in the numbers on screen tells you nothing about
  secret rolls. A roll in another channel or a failed post after a save can also
  leave a gap. Give the same private answer and controls for a missing roll and
  one the caller cannot open. Response times can differ.
- **Migrations.** The game's own folder, listed first, with a unique `001_` filename such as
  `001_eote_sheet.sql` as the identifying
  file, then 100 and up; 002 through 099 belong to `engine/schema/` (the migrations bullet in
  [AGENTS.md](../AGENTS.md); [docs/code/stored-names.md](code/stored-names.md)). Add only: a
  released migration is never changed. Each runs once and is safe on old rows.
  Engine migration 019 widens the `tests` check in every installation. It waits
  for 016 and its import partner and runs at the end of a contiguous atomic
  batch when upgrading through one. Rehearse on copies of every installed game.
  Never roll back to a reader that predates a visibility value present in the data.
- **Rehearse migrations offline**, never by starting a connected bot on copied data: start-up
  registers commands and runs recovery, which can deliver pending messages. In a fresh interpreter
  that has not loaded the first game, call `engine/launch.py::choose` with the game pointed at a
  scratch settings file, data folder and database path inside it (`dataclasses.replace`, as
  `tests/im_table.py` does), then
  `engine/bootstrap.py::bootstrap` on `engine/storage/connection.py::get_conn` (it also loads the
  content file the settings name): on a fresh database for the first migration, on a copy of a
  backup ([release guide](code/release.md#on-the-host)) for later ones; inspect with `sqlite3`.
  For an installed game, `scripts/apply_sql.py` and `scripts/db_shell.py` take `--game <key>`.
  Both use the selected installation's settings. Keep its database inside its own data folder.
- **Private files.** Use `<key>.settings` and `<key>-data/` at the checkout root. The patterns in
  `.gitignore` cover both. Verify with `git check-ignore` before putting a token or private tables
  there. The settings file is a private file ("Private files stay out" in AGENTS.md).
- **The content file**, where the licence calls for private tables: a private JSON file read at
  start-up by the game's loader and checked by its validator (`imbot/content.py` and the
  `*_content.py` modules beside it). Unknown or duplicate fields stop start-up.
  For private tables report the position without echoing an unknown key or value.
  See `fields(..., indexed=True)` and the duplicate-key check in `eotebot/content.py`.
  Resolve references by key so reordering rows preserves their meaning. Where position
  itself matters, store both the position and the stable key. Surface any disagreement
  after a table correction. Recheck the table digest along with the sheet revision
  when confirming a purchase.
  A member added after the first release is optional where it can be; where not, file and code ship
  together and the setup guide says so. The invented fixture (`tests/im_fixture.json`) has the same
  shape with made-up names and numbers; the public tests and recordings use it.
  Use `engine/storage/content.py::read_json` for duplicate checks and the same module's
  `fields`, `text`, `integer`, `entries`, `unique` and `reference` for shape checks. Supply the
  game's limits, field paths and wording. Create one `engine/storage/content.py::InstalledContent`
  with the setting name, default filename and missing-content message. Use its checked path for
  both reads. Use `engine/storage/content.py::check_saved` for stored references, then install
  the result after all game-specific checks pass. Call the validator
  before login as well as at bootstrap, which runs after Discord identity verification.
- **Texts.** Player-facing words come from the game's own catalogue (`imbot/catalogue.py` and its
  `catalogue_*.py` parts, English only, named in the `texts` of `imbot/game.py`); shared wording
  from `engine/text/neutral.py`. Some command option descriptions are plain strings in the code
  (`apps/im_bot/commands.py`; [docs/code/text-keys.md](code/text-keys.md) for the first game's).
- **Shared screens first.** A sheet page, a pick list, a confirmation, a decision post, a roll post,
  History and help exist in `engine/discord/` (`picker.py`, `confirm.py`, `decisions.py` and more).
  A game supplies only what is its own; a second copy of a shared basic inside a game is a defect.
- **Public posts.** Call `engine/table/pings.py` inside the write with visible changes and named
  invitations. Pass the returned IDs in `notify` on the outcome or post. Delivery adds any missing
  `<@id>` tags to live content. Set `Texts.escape_names=True` for shared names.
  Use `engine.text.post_text.escape_typed` for the game's own typed values. Put a notification
  tag in message content, even on an embed. Pair each part with its recipients before filtering.
  Each of the first 100 distinct IDs can notify on its first tagged part. Edits, reposts and
  recovery stay silent. A Post with no targets specified uses the live campaign links.
  Outbox rows store no list. Only the first live delivery can notify. Keep sheet recipients on the
  live request. Tell the actor privately about confirmed access problems, overflow and failures.
- **Campaigns.** For finished numbered sheets, start with `engine/table/roster.py::FinishedRoster`
  and set its sheet table. Register `Campaign` and subclass `GMCommands` from
  `engine/discord/campaign_commands.py`. Give `TableScreen` the game's campaign words for the
  standard request panel and membership notices. Register `reopen_request` for old presses.
  When end or unlink retires a public screen, capture its address in `end_cleanup` or
  `unlink_cleanup` before the write. The callback runs after commit. Report failed edits privately.
  Use `campaign_start` in `engine/discord/help.py` for a role or draft based starting card.
  For a custom group or screen, follow `moshbot/game.py` for `campaign_roster`, `Commands.campaign_screen`
  and `campaign_answering`. In `engine/discord/campaign_screen.py`, use `NumberedSheetScreen`
  with `campaign_words` and roster methods `find` and `choices` for numbered joins. Use `Screen`
  for other lookups or a review without the campaign and sheet line.
  In `engine/discord/campaign_commands.py`, use `panel` for GM review and bind
  `CampaignCogBase.invited_campaigns` and `member_campaigns` for join and leave suggestions.
  For `#number` options set each group's `parse_campaign` to a static method using
  `engine/table/campaigns.py::campaign_reference`. Check a channel's effective link with
  `engine/storage/channel_links.py::linked_to_campaign`. Use `engine/table/campaign_actions.py::membership_scope`
  from the game’s event scope, `review` when opening a request and `answering` to settle it.
  Map campaign_question_closed and campaign_request_replaced in `Texts.refusals` for
  game-specific wording. Draw the GM's request panel with
  `engine/discord/campaign_requests.py::request_panel` (the screen's words `panel`, `panel_none`,
  `applicant`, `application` and `panel_more`; its menu is `add_menu`) and route expired panel and
  review controls to that module’s `reopen`.
  Enable `Commands.recent_cast_rolls` with cast actions to list other members’ public rolls.
  For records made in a campaign outside its cast, declare `Game.made_variants` and
  `Game.made_campaign`. The latter takes the transaction and character number and returns
  the original campaign number or None, even after the channel is unlinked. Use
  `engine/discord/campaign_commands.py::view_sheet` for private GM reads. Keep the game's
  private fields and any extra sheet controls appropriate for a read-only viewer.
- **Campaign counts.** Use `engine/table/counts.py` for named quantities. Quote the opening
  revision with `preview`, even when a reservation could change an otherwise free roll.
  Apply the change alongside the reading under the runner lock. A signed correction can use
  `signed_change` and the notice readers in `engine/table/signed.py`. Authorize linked writes
  through `engine/table/campaign_actions.py::linked_scope`. A GM's private view needs an
  explicit owner check before rendering notes.
- **Writes.** Sheet changes go through the journal's runner (`engine/table/actions.py::run`) and
  the game's writers; who may press is checked with `engine/table/audience.py`; a refusal's words
  come from `engine/text/refusals.py` unless the game's `texts` give their own key for that reason
  (as `imbot/game.py` does; [docs/code/writes.md](code/writes.md)).
  An override applies before the engine chooses between private and named refusals.
  Keep `not_yours` shared. For a game-specific denial, return its key at the decision.
  Use `engine/table/outcomes.py::refuse` for a catalogue refusal. Start the receipt with
  `engine/table/outcomes.py::direct_message` and keep the game's event descriptions in its writer.
  The same module supplies `sheet_done`, `finish_refusal` and `sheet_deleted`. Supply your own
  catalogue keys as the second argument to the latter two. The already-finished message takes
  no parameters. The deletion receipt gets the escaped `{name}` and any extra parameters you
  pass, such as `id` for a receipt with a sheet number.
  For names and copies use `valid_name` and `copy_name` from `engine/table/changes.py`.
  Parse edits there with `text_edit`, `counter_edit` and `edit_value` (the last reads the
  value's operations, bounds and blank). Check related fields together in the game.
- **Roll options.** Declare each input in `check_options`. Index the declarations by key and use
  `engine/table/records.py::option_values` to reject unknown inputs and invalid switches and fill
  defaults. Check each remaining option with its `accepts` and `conflict` methods in the order the
  game's refusals should appear. Keep subject eligibility and costs in the game.
  Cap subject autocomplete at 25 in the game callback after filtering. The shared
  `roll_options.suggestions` returns the entire list. For a typed pool, handle the
  text option before applying the one-sheet default. Pass the label and options to
  `engine/discord/rolls.py::start` without a character or number. A subject can have
  `value=None`. The numbered input on a contest form is a separate path.
- **Contests.** Use `rolls.start(contest=...)` and the journal's `open_contest`
  and `answer_contest`. The game chooses the window and compares both readings
  in `read_result`, returning a `Verdict`. Store any shared difficulty on the
  first roll. Recheck it and the invitation on confirmation. Reuse
  `engine/discord/contests.py` for `suggestions` and `in_channel`, and
  `roll_access.invited_sheet` for the same audience check on a numbered answer.
  With `Commands.sheet_answer`, give the form a sheet label key and a callback
  for options from the current place. Map `invitation_unlinked` for cast actions
  and supply refusals for a missing or incorrect invited sheet. Set
  `Commands.cast_invitations` when only an active player on the invited sheet
  can answer. The roster must provide `player`. Use `Outcome.notify` for the
  people named on a public post. For a concealed result, save only the public
  acknowledgement in the notice. Keep participant IDs in the reading and use
  `Commands.reveal_notify` with the transaction and position on first publication.
- **Symbol dice.** Use `engine/rolling/pool.py::Build` for the trace. The game sets
  the order, excess policies and combination rules. Bind the rules to every kind with
  `Rules(kinds, steps)` before calling `combine`. Each `throw` draws only the new slots.
  Use `keep`, `set_aside`, `reroll` or `extra` with drawn IDs, then throw again for
  any new slots. Save the complete dice history, including retired dice.
  Throw through `call.dice`, save the
  reading with its kinds and labels in the test version, and call `check_draws` on
  the restored reading and that version's throws. History needs no installed faces.
- **Add one entry in `tools/packages.py`** to `GAMES`. Give the key, top-level rules package,
  dotted Discord package under `apps`, launcher module, module exporting `GAME`, data folder,
  settings filename and proof adapter module under `tools/proof/`. Match the paths in `GAME`.
  Supply `content_paths` (readers taking settings), `data_files` (reserved names under
  the data directory) and `external_paths` (additional path settings). Choose a permanent,
  unique marker accepted by `engine/storage/generation.py::valid_marker`. Freeze it
  in `tests/test_launch_universal.py::test_game_markers`.
  Supply a nonempty `words` tuple of game terms that must stay out of engine names and strings.
  This list belongs to the tools. The engine reads the request's game through `engine/launch.py::current`.
  The import, writer, patch, unanswered-control, documentation and cold-import checks follow
  the entry. Later games have one rules layer and one Discord layer each.
  Keep the adapter's top level free of game imports.
  Journal games can use `tools/proof/journal_adapter.py::open_table` and
  `tools/proof/offline_table.py` with content and seed hooks as in `tools/proof/game_mosh.py`.
  Reuse the journal adapter's `header`, `cases`, `absent` and `build_inventory`.
  Inherit `Reader` and `Balances` from `tools/proof/journal_facts.py`. Give the reader its
  ordered `KNOWN` tables for handles, and the balance checker the game's displayed fields.
  Declare new engine tables in both journal and first-game facts and JSON columns where needed.
  For strict coverage set `FOUR_WAYS`, declare `QUESTIONS` and register any `GREYED_PAIRS`
  in the inventory. Exercise an untouched restart separately from a repeated press after restart.
  Cover both public invitations and their private lookup copies. Map stored references
  in form defaults, confirmation snapshots and autocomplete results to handles so
  shifted databases exercise the same choices. Keep the original numbers in the bot.
  See `tools/proof/game_eote.py` and `tools/proof/cases/eote_controls.py`.
- **What still takes a hand edit.**
  - Add the game's rows to the table of moments in [CONTRIBUTING.md](../CONTRIBUTING.md).
    `tests/test_layers.py` checks that it names every Discord Python file, including initializers.
  - Supply the game's own tests and, where needed, invented content. Pytest offers the first
    game in `tests/__init__.py`. The foreign-database check in `tests/test_game_startup.py`
    covers every ordered pair of registered games.
    Run other games' database and screen tests in fresh processes
    as in `tests/test_im.py::test_installations`. For a cross-version press supply
    `tests/<key>_screens.py` with the `mixed TREE FOLDER make|press` interface of `tests/im_screens.py`.
    When only one tree has the script, run it explicitly with each tree as maker
    and the other as presser. The cross-version driver skips that pair.
  - Write the adapter, offline harness, facts, inventory, balances and cases with a distinct
    `CASE_PREFIX` ([Game adapters](../tools/proof/README.md#game-adapters)). Inventory and Discord
    upload limits use the adapter's offline registration. Add the entry and adapter together
    because recording cases for any game loads every adapter to match case prefixes to games.
    Check coverage for parser exceptions translated into refusals and listeners on indirect
    bot subclasses. The inventory can miss both. Declare any missing sites in the adapter.
  - Document setup and limits in the game's own guide and add its path to `GUIDES`
    in `tests/test_command_limits.py`. Only add to `tools/owners.py` if new
    tables need designated writers. The scanner cannot infer those decisions.
  - Check an offline installation with two games enabled on different servers. Running
    `python -m apps.universal.main` connects to Discord. For offline checks exercise `UniversalBot.open_games`,
    command projection and a stamped press as in `tests/test_launch_universal.py`.
    Check the merged upload on one server too. Count each shared command's options
    and each group's children after the union, including optional inputs from other
    games. Discord permits 25 of each. The merged `/test` and `/attack` each use all 25 options
    with Imperium Maledictum, Mothership and Edge of the Empire. Count both `/gm` and
    `/cast` across Imperium Maledictum and Edge of the Empire.
    Exercise the merged options, wrong-channel
    presses and routed autocomplete in `tools/proof/mixed_cases.py`.
- **Reuse.** Follow the second game's interfaces. Move shared mechanics into the
  engine and keep game decisions in their own packages. Import nothing across games.
  A follow-up through an ordinary offer can append a thrown reading on that same
  test. Do not reserve a second independent test inside its answer. Use an adjustment
  for a choice without dice. Keep the offer terms stable and recheck the owner.
  A check started by a button also goes through `engine.discord.rolls.start`.
  Use the optional `Commands.roll_preview` hook for controls that change the preview.
  Requote through the same path and check all affected revisions under the lock.
  Use `Commands.roll_controls` for additional menus on a result. Cover public and private copies,
  the original channel and restart presses. If a choice only reads the test, reference its version
  in the journal event and preserve any pending parts on that result.
  Use `Commands.roll_saved` to refresh a related public screen after publication.
  For a pending part on a named record use `engine.table.pending.part`. Supply
  `named_campaign` only where the current GM can share that action. Check the
  campaign and record again when writing. For maker-owned records requiring a
  continuing GM role set `made_requires_gm` and register `made_campaign`.
  Classify pending test offers in the housekeeping policy too. A button on a
  reading need not have a stored question. Prove both the public button and the
  private copy in `/rolls`, including the decision maker when different from the roller.
  In `engine/table/journal.py`, an unreversed consequence with a test in its causes
  closes the test to further offers unless it pays for that test. A read of the
  same roll does not cancel the lock.

  To keep a roll open, write its consequence with `reads=` naming the test version
  in the same request that writes a version of that test. A later request that
  only reads the roll will be invisible to `standing.standing`.
  Use `standing.undoable` from `engine/table/standing.py` with the sheet and a tuple
  of event kinds. A later roll or an intervening change to the sheet blocks undo,
  even when the change is a line in another sheet's event. Undo also stops if
  an outstanding event names a selected event in `follows`, `causes` or `reads`.

  Under the write lock, authorize the actor and sheet, recompute the selection
  and apply the game's own rules. Use the same sheet and transaction for
  `standing.take_back`, with the roll in `reads=` and a callback that restores
  values and returns each event's lines. It rechecks eligibility before the
  first callback and reverses the selected events newest first.

  **Batch undo limit.** Take back related consequences together. Reversing only
  the newest leaves a reversal that blocks undo of the older ones. Raise the
  need for repeated one-at-a-time undo when designing a game that requires it.

  Supply nonempty private receipt text from tell even when the editor redraws the
  entire page. The text renderer reserves names for localization.
  In the proof adapter map the Python option name as well as any Discord rename
  that carries a record ID. For shared history these are roll and number.

### Guided character creation

The engine treats the shared sheet Finish as a commit.
The shared frame numbers step titles and gives Review its own heading. Ordinary steps
and Review have a “Go to another step…” menu with no preselected option. The default
menu includes Review. A host supplies any link to the sheet. An unavailable destination
can lead to the first available unfinished step with a short explanation. Review
disables unavailable edits. Restricted panels and bound previews follow the exceptions
under [Shared mechanisms](#shared-mechanisms).

Use these design goals for new games and when revising an existing flow.

- **Steps.** Follow the book's order and give typed answers a step too. Offer the
  completion action on Review. A game can also offer Apply on its last step and
  leave Finish to the editor. Explain what each action saves or locks.
- **A way back.** Let players revisit answers from Review and return to the same page.
  Warn before a change clears earlier work or later choices. Name what will be lost.
- **No dead ends.** Prefer letting the player proceed with a warning. When an answer
  must come first, take the player there. After a restart, reopen privately or explain
  how to resume and whether the last answer was saved.
- **Colour.** Reserve blue for one forward action at most. Equal alternatives, navigation
  and reversible edits stay grey. Use green for commits, including purchases with credits or XP. Reserve red for permanent loss,
  including discards and replacement rolls. A finished sheet needs no blue button.
- **Spending goal.** Aim for one typed box per pool of points, money or experience.
  Start with current entries, use lists to find and add lines, then preview before
  saving. Reuse the box form and the line reader in `engine/table/typed_box.py`. Keep costs in the game.
- **One way to do each thing.** Avoid duplicate routes. Cut a line only if the same
  screen already shows the fact. Keep consequences visible before the press.

## 6. How the work is done

**The survey first.** Before any code, go through the book against section 1: what exists (with
pages), what the build will apply, what it leaves to a person, what it names as a manual step,
what is out; add the questions of section 3. The owner agrees the survey before the first slice.

**Slices small enough to review.** The first slice is the sheet (typed entry), the core roll and
one screen, end to end, offline before a connected test. Each later slice takes one area of section 1.

**Each batch** (three or four pieces, [AGENTS.md](../AGENTS.md), "Pace and tests"):

1. Build, running the test files the change touched; on new files, questions or controls also
   `tests/test_layers.py`, `tests/test_docs.py`, `tests/test_proof.py`, `tests/test_unanswered.py`.
   For a registration also run `tests/test_game_startup.py`, `tests/test_command_limits.py`
   and `tests/test_test_bot_kit.py`. From the root run
   `python tools/layers.py . --check`, `python tools/unanswered.py .`,
   `python tools/owners.py .`, `python tools/transaction_writers.py .`,
   `python tools/cold_start.py .` and `python tools/docs_check.py`.
2. Review by two reviewers from two model families, asked what would go wrong at the table, and
   about what the recordings cannot show: threads and forums, two people pressing at once, a
   restart between a post and a press, a rule changed between a roll and its answer.
3. One fix run. A second review only when the first found something that stops the release.
4. Checks:
   - the whole suite once, within its time budget (`BUDGET_SECONDS` in `tests/conftest.py`);
   - `python tools/selfcheck.py` and `tests/test_docs.py`;
   - the first game's replay unchanged when `engine/` changed (CONTRIBUTING.md, "The replay");
   - every game's recording played on the new code (`tools/proof/play.py --game <key>`), with
     differences only where an owner-approved ledger declares them (`--intended`, "Reviewing
     differences" in [tools/proof/README.md](../tools/proof/README.md));
   - a changed fixture can stop playback at the header. Compare every shared
     scenario against the old tape, identify each changed step and explain its
     cause. Record the rejected header separately from a successful replay.
   - `tools/proof/renumber.py --game <key>` when the batch stores new facts (it and
     `tools/proof/record_all.py` play the first game unless given `--game`);
   - `tools/cross_version.py` both ways (the previous release then the new code, and back, as
     after a rollback) for changes to posted controls or `engine/`. It runs the first game's
     sequences and each other game's mixed screen script present in both trees (section 5).
   - each new migration rehearsed offline (section 5), and the word-for-word check (section 4).
5. Land on `main`, update the game's setup guide and record a fresh reference
   (`tools/proof/record_all.py --game <key>`, [record_all.md](../tools/proof/record_all.md)). Push
   and deploy as the Pushing bullet in [AGENTS.md](../AGENTS.md) says
   ([docs/code/release.md](code/release.md)).

**Recording ranges.** The full driver chooses its own part size. For smaller ranges,
pass `--skip` and `--limit` to `tape.py` or `play.py`. Join consecutive recordings with
`tools/proof/join.py`, then check completeness with
`tools/proof/record_all.py . --check <tape> --game <key>`. Completeness only checks coverage
of scenarios. Also run the inventory, coverage, balances and renumber checks when making
a reference. Declare event names the inventory cannot see through indirect calls.

**The first recording.** Playback and renumbering need an existing tape. Before the first slice
lands, record a candidate with `tools/proof/record_all.py . <new folder> --game <key>`, which plays
each part back on the same code and replays it with shifted numbers; it becomes the first
reference. Later, a change to registration (commands, catalogue keys, the fixture) changes the
tape's header (`tools/proof/tape.py::header`), which a ledger cannot declare: playback reports it
and fails, reviewers check each header difference against the change, and a fresh reference is
recorded after landing.

**Real-client checks** for what only Discord shows (layout, long pages, forms, threads, two
accounts, presses after a restart; [docs/MANUAL_TESTING.md](MANUAL_TESTING.md)), on a test
application. Follow [docs/TEST_BOT.md](TEST_BOT.md) and run
`python scripts/run_test_bot.py --universal` from the test checkout. Add the game key to
`GAMES` in `bot.test.settings`. Keep the existing application ID and legacy setting. Put
the new game's test content in `<key>-test-data/`. Its database is `test.sqlite3` there.
Clear inherited `DISCORD_TOKEN` and `COC_DB_PATH`. Set `BOT_TEST_BOT_ID` separately from
the Discord Developer Portal. Enable the game on the test server with `/bot enable`,
choose it with `/bot channel` and check `/bot status`. If it reports old commands,
follow the [test host steps](TEST_BOT.md#start-and-stop) for
`scripts/global_commands.py` with `--installation test` before testing new options.

The launcher uses only the token from `COC_ENV_FILE` or, by default, the checkout's
`.env.test`. Use a regular test file without links. Every test launch locks the same empty
`.test-bot.lock` in the checkout, then locks the settings files it uses. Leave the lock
file in place. The OS releases the lock when the process exits. Stop the previous copy
first, including copies in other checkouts or on other machines. Reserve `--game <key>`
for a separate test application. It uploads global commands that can duplicate server
commands. A matching universal record in the local test store blocks that start.

**For a separately launched live bot**, prepare `<key>.settings` with
`<PREFIX>APPLICATION_ID` set to the live application's numeric ID. From the live checkout
the owner runs `python scripts/set_token.py <key>` as the service account and pastes the
token once at the hidden prompt. A password manager can pipe it with `--stdin`. Never put
it in arguments or chat. The command checks the IDs and rejects tokens matching any
`<PREFIX>TEST_BOT_ID` set in the environment. If it creates the file, it leaves the
application ID blank and commented. Fill it from the live application's **General
Information** page in the Discord Developer Portal and uncomment the line before launch.
Restart that game's service separately.

**When it keeps cycling.** If a mechanism fails review twice, go around it: remove it, or land
without it as a known limit.

## 7. The first week of a new game

1. Read the pages listed at the top, then the second game's package from `imbot/game.py` outward.
2. Read the game's licence and legal statements and report them; put the questions of section 3
   to the owner and record the answers.
3. Write the survey of the book against sections 1 and 2, with pages; agree it with the owner.
4. Plan the entry in `tools/packages.py` and verify the settings and data paths are ignored (section 5).
5. Prepare the non-secret test settings for the shared application (section 6).
6. Build the first slice: game description with the operations and screens start-up asks for,
   launcher, `001` migration, content loader and validator with an invented fixture (where tables
   are private), catalogue, typed sheet entry, core roll, one screen, subprocess tests, the proof
   adapter with its first cases and the entry from step 4. Verify offline first. Run on a test
   application only when the owner has authorized that connected check.
7. Record the first candidate (section 6); review, fix, check and land the slice; start the game's
   setup guide (`docs/<game>-setup.md`) with its "How we read ..." sections and manual steps.
8. Go on slice by slice in the survey's order.
