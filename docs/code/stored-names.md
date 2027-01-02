# Stored names

For anyone about to rename a constant, a field, a key or a prefix: this page lists the names the bot writes to the
database or to Discord and reads back later, so they must not be renamed.

## Why these names are frozen

A row written today is read by tomorrow's code, and a message posted today keeps its buttons for as long as Discord
keeps the message. If the code renames a value that old rows or old posts still carry, the reader no longer finds it.
Depending on the reader, that is a crash, a wrong answer or a silent loss.

Three things make a rename expensive:

- **Append-only tables.** Triggers refuse edits to campaign rows in `events` (`trg_campaign_events_no_edit` in
  `data/sql/103_history.sql`), `pulp_events` (`trg_pulp_events_no_update` in `data/sql/001_coc.sql`) and
  `roll_events` (`trg_roll_events_no_update` in `data/sql/001_coc.sql`). A migration cannot simply `UPDATE` old
  rows to a new name: it has to drop the trigger, rewrite the rows and create the trigger again. `docs/PULP.md` says to
  keep `pulp_events` append-only, so for that table the only way is a reader that accepts both names.
- **Names compiled into the stored schema.** Triggers, views and CHECK constraints live in the database file. An
  applied migration never runs again, so editing it changes nothing in an existing database.
- **Posts already in Discord.** Their custom ids and footer text stay as they were posted.

The safe pattern is to keep the old name and, if a new one is wanted, make every reader accept both. An example in
the code: `cocbot/campaigns/sanity_bouts.py::_pick_codes` maps the old condition name `acromania` to its current
table entry, because old conditions and History rows still carry it.

What is not stored: class names and module names (no pickles; `Msg.__reduce__` in `engine/text/i18n.py` turns a message
into plain text). Two runtime checks compare class names as strings in `apps/discord_bot/play/combat/combat_views.py`.
`_button_kind` uses `MajorConView`, `StabilisedView`, `DyingView` and `StdDyingView` for the closing line.
`applied_post` also checks `MajorConView` to drop an obsolete wound and avoid offering a second CON roll.
Update both when renaming.

## Bug report attachments

Reports use `bug_reports` and `bug_report_shares`. `cocbot/bug_reports.py` writes them and
`scripts/reports.py` reads and updates their columns by name (`report_id`, `created_at`, `status`, `guild_id`, `channel_id`,
`campaign_id`, `reporter_id`, `text`, `context_json`, `closed_by`, `closed_at`, `closing_note`, `body`), so renaming
a column breaks the script. `bug_reports.status` is CHECK-bounded (`open`, `closed`) and builds `rep_<status>`.
The bot stores the reporter's shareable text in `bug_report_shares.body`, keyed by
`bug_reports.report_id` through `bug_report_shares.report_id`. The operator's `share` command
reads the text verbatim. Keep it separate from the private `bug_reports.context_json`.
Existing reports and shares keep the original event spellings in `bug_reports.context_json` and `bug_report_shares.body`.

## The families

Each family says where the name is written, where it is read, one example, and where the full list lives.

### Migration numbers

- **Written:** `schema_migrations(version, name)`, by `engine/storage/migrate.py::migrate`.
- **Read:** `engine/storage/migrate.py::applied_versions` reads only `version`; `migrate` skips a file whose number is
  in that set.
- Keep every version and its recorded filename. `001_coc.sql` identifies the Call of Cthulhu
  journal. `001_core_schema.sql` identifies the archive and stays unavailable to other games.
  `engine/storage/migrate.py::check_database` checks the first entry before applying changes.
- `weapon_pick_cutoff.started_at` holds the original installation's migration 130 timestamp.
  `cocbot/combat.py::before_picks` uses it for older rolls. Fresh files have no cutoff row.
- `scripts/copy_coc.py` closes open `questions` with `status` set to `stale` and `answer` set
  to `new database`. It changes pending `sheet_outbox.delivery` to `offline`. Preserve the
  `sqlite_sequence` entries, including those for `question_records` (previously `questions`), `sheet_outbox` and `bug_reports`.

### Database generations

`engine/schema/011_control_generation.sql` creates `control_generation`. Its only row
has `singleton` equal to 1, `lineage` (a random 128-bit name in hexadecimal),
`generation` (0 through 1295) and `started_at` (UTC start of this generation).
Games using the shared migrations install it through migration 011. Other games
install the same table separately during bootstrap.

Separately launched bots start wire IDs with `!` and two lowercase base-36 digits, initially `!00`.
The universal bot replaces the first character with the game marker from `tools/packages.py`.
Call of Cthulhu owns `%`, Imperium Maledictum `^` and Mothership `~`. These markers are
permanent and must never be reused. A marker claimed by several games has no owner,
even if only one of them is enabled. Reserve all four characters at the start of an ID.
Bare IDs have 97 characters available. The wire ID does not carry the lineage.
The [copier](release.md) keeps the destination's new lineage and calls
`engine/storage/generation.py::raise_generation` when closing open questions.
That first switch produces `!01`. A repeat switch takes the last served
journal via `--served`. A restore requires that journal and a backup of its
own lineage. Both operations advance past the last served generation.
Never wrap or reuse a number on the same application.
Ordinary restarts and schema upgrades preserve the row.

### Universal bot store

The default store is `bot-data/bot.sqlite3`, separate from every game database.
Only upgrade the store while the bot is stopped. `engine/storage/bot_store.py`
uses SQLite `PRAGMA user_version` 2. Back up the stopped store first. Startup adds
the two publication tables to version 1 in one transaction. To return to a
version 1 reader, restore the backup. All columns are non-null text except
`created`, a non-null integer.

| Table | Primary key | Other columns |
|---|---|---|
| `server_games` | `guild_id`, `game` | `set_by`, `set_at` |
| `server_default` | `guild_id` | `game`, `set_by`, `set_at` |
| `channel_games` | `channel_id` | `guild_id`, `game`, `set_by`, `set_at` |
| `legacy` | `application_id` | `game`, `lineage`, `recorded_at` |
| `published` | `application_id`, `guild_id` | `digest`, `owners`, `published_at`, `day`, `created` |
| `known_roots` | `application_id`, `game` | `payload`, `digest`, `recorded_at` |

After a successful guild upload, `owners` maps each command name to a game key,
`bot`, or a sorted JSON array of keys for a shared command. The count of new names
for the UTC `day` is `created`. Changing an existing name's layout adds no name.
Each started game's `payload` is an object containing its `title`, its own
unmerged `roots` sorted by name and its `facts` keyed by space-separated command
path. Each path may map original option names to shared ones in `published_as`
or to lists of accepted aliases in `accepts`. Older arrays of roots still load
without facts. On startup failure the stored declarations can be combined
again with those of other games. The guild digest covers the sorted upload and
the game digest covers its saved payload. Both use SHA-256 of compact UTF-8
JSON with sorted object keys.

Before sending a replacement the bot reserves its possible creates and writes
an empty `published.digest`. While the outcome is uncertain, `owners` holds
the proposed names. An empty owner marks a possible create already reserved
for that UTC day, so retries reuse its reservation. A confirmed upload sets
the actual owners. A definite rejection restores the prior receipt, including
any earlier uncertainty. On departure the digest becomes `removed` and the bot clears the
owners and timestamp. Only the day's usage carries over to a rejoin.

Switching off a game clears that server's default and channel choices naming
it in the same transaction. The private Confirm and Cancel buttons use the
`bot:disable:` prefix outside the game marker alphabet. Their previews expire
on restart and write no game data.
The private `bot:channel` select uses the same permission and write path as
`/bot channel`. Its values are game keys, checked again on each press.

The universal bot loads server enablement into memory at startup. The immutable
`legacy` row records the former game and its database lineage for one application.
That game keeps `!` on the application only if it started and its `control_generation`
lineage matches the row. With no row, a failed or disabled owner, or a mismatched
lineage, nobody owns `!`. Old controls receive the private earlier-version reply.
The router sets `Interaction.extras["routed_game"]` to the selected game key before
admission. It lasts for the interaction and is never written to a database.

### Characters and selections

`engine/schema/012_active_characters.sql` stores one `character_id` and `updated_at`
per `(user_id, scope)` in `active_characters`. The triggers `active_owner_insert` and
`active_owner_update` require ownership. Call of Cthulhu uses `global` and `guild:<id>`
and preserves the accepted `campaign:<id>` spelling.

`data/sql/100_coc_sheets.sql` keeps `investigator_id` as the primary key of `coc_sheets`
and a cascading reference to `characters.character_id`. All columns of the original
`investigators` stay there except `owner_user_id`, `name` and `ruleset`. The read view
`investigators` supplies those three from `characters.owner`, `name` and `variant`.
`active_investigators` exposes `active_characters.character_id` as `investigator_id`.

The `revision_<table>_<operation>` triggers advance `characters.revision` for the runner.
Only `coc_sheets.rev` guards an open editor. A successful explicit selection stores the
interaction ID as `receipts.request` and one `sheet:<investigator_id>` redraw hint.
The `live_name_insert`, `live_name_update` and `live_name_change` triggers enforce live
name uniqueness. `trg_active_characters_owner_ins` and `trg_active_characters_owner_upd`
check ownership and availability. `sheet_characters_UPDATE` and `sheet_coc_sheets_UPDATE`
both report changes under the original `investigators` name.
`active_scope_insert` and `active_scope_update` check scope spelling separately.
`character_name_insert` and `character_name_update` check name length.
`sheet_key_fixed` rejects a change of investigator number, including through a rowid alias.

A row in `open_builds` reserves one guild and channel for a draft. The starting interaction
ID identifies the run. The screen counter and message identify its current controls.
A null message disables both old and pending controls until a post has a confirmed address.
`build_presses` records the actual presser by interaction ID, independent of the owner used
for sheet access. Replacing or deleting the run removes its claims by cascade. The tables are defined in `engine/schema/018_open_builds.sql`. CoC removes
the reservation on leaving draft status in `data/sql/107_draft_builds.sql`. The opaque
`jbuild:` suffix is meaningful only to the live view.

### Campaigns and roles

`engine/schema/013_campaigns.sql` and `data/sql/102_coc_campaigns.sql` keep five read views.
Unlisted columns retain their names.

| Read view | Storage | Mapping |
|---|---|---|
| `campaigns` | `campaign_records` | `campaign_id` keeps its allocation counter |
| `campaign_channels` | `campaign_links` | The former rowid becomes `link_order` for equal timestamps |
| `campaign_members` | `campaign_people` | `pending_investigator_id` reads `pending_character_id` |
| `campaign_investigators` | `campaign_cast` | `investigator_id` reads `character_id` |
| `campaign_rules` | `campaign_settings` | `rules_json` reads `settings` |

The ownership triggers are `cast_owner_insert` and `cast_owner_update`. The game adds
`coc_roles_insert`, `coc_roles_update`, `coc_name_insert` and `coc_name_update`.
Indexes include `links_by_campaign`, `campaigns_by_user`, `active_cast_by_user`
and `uq_campaign_primary_keeper`.

`receipts.outcome` for `campaign.join`, `campaign.invite`, `campaign.approve`,
`campaign.leave`, `campaign.remove` and `campaign.end` also stores `action`, `actor`,
`campaign`, `role` (active role before writing, otherwise null), `characters`,
`rules_version` and `question` (null for commands without a stored question). A stale premise
stores `status` set to `refused` with `why` and `close_question`.

### Optional journal

`contests.may` is `others`, or names who answers: `named:sheet:<character_id>` (that sheet's owner when pressed),
`named:user:<id>`, or the same with `named_or_gm` (engine/table/journal.py::answerer_text). The starter's settled
"no answer" is a side with no sheet whose `typed_name` is `unanswered`. A line about another record than its event's
carries `character` in the stored line (absent otherwise, so older lines read the same).

`engine/schema/010_journal.sql` shares the game's migration ledger.
Its identifying filename at version 001 belongs to the game. The engine owns
002 through 099 and the game owns 100 and above.

- `engine/schema/002_preferences.sql` provides `user_preferences` with `user_id`,
  `language` and `updated_at`. The original SQL CHECK on `language` is gone.
  Only `engine/text/preferences.py::set_language` enforces the game's language
  list. A direct SQL write bypasses this check.
- `characters` has `character_id`, `owner`, `name`, `variant`, `revision`.
- `tests` has `test_id`, `request`, `roller`, `character_id`, `typed_name`, `subject`,
  `label`, `channel`, `rules_version`, `replaces`, `contest_id`, `post`, `last_roll_or_choice_at`,
  `created_at`, `campaign_id` and `visibility` (`public`, `private`, `concealed` or `sealed`).
  Both sides link to the same contest. Each keeps its own integer input time in
  `last_roll_or_choice_at`. CoC keeps ISO text in `created_at` on tests and versions.
  The legacy post column is frozen after migration 017.
  `tests_replaces` indexes `replaces`. `tests_roller_latest` orders each `roller`'s
  records by descending `test_id`.
- `contests` has `contest_id`, `version`, `state` (`open` or `answered`),
  `first_test_id`, `second_test_id`, `starter`, `channel`, `may` (`others` excludes the
  starter), `until`, `first_post`, `second_post`. The two test references are each
  unique and must differ. Only an answered contest has a second test. A post
  reference identifies a message in that channel and requires its side to exist.
- Migration 017 copies the three old message columns into `posts` and leaves them in place.
  `about_kind` and `about_id` name a `test` (side 0), a `contest` (side 1 or 2), or a
  `reveal` (the concealed test's ID, side 0). A reveal never supplies an edit target or
  changes the original test's visibility. `destination` is the channel ID and `part` starts at zero.
  A confirmed public send has its original `message_id` and `private` zero. A private fallback has no row.
  In Imperium Maledictum a `reveal` records publication in the original channel before delivery.
  Its `message_id` is the empty string permanently, with `part` and `private` zero. The channel and
  roll number are the public address. Sending another copy does not change it.
  For a `reveal` in a thread, `context.thread_parent` holds the destination's parent channel ID
  as text when known. Older reveals have no context. For editable posts the optional `context`
  holds the game's attribution for a redraw. In the first game this can
  include the display name, the Keeper's ID and the key for the delegation line. Older rows have none.
- `test_versions` has `test_id`, `version`, `request`, `kind` (`reading` or `adjust`),
  `record`, `source`, `rereads`, `throws`, `chosen`, `price`, `paid_by`, `created_at`. The latest
  version is the highest number for that test. The game owns the JSON in `record`.
  A reading's `source` is `thrown`, `chosen`, `same` or `derived`. A `derived` reading
  from a test set has no throws. For `thrown`, the engine
  saves a JSON array of `sides` and `faces` in `throws`. For `same`, `rereads`
  refers to a previous version of this test. Only a chosen reading stores an
  integer in `chosen`. Adjustments leave all four source fields null.
- `events` has `event_id`, `request`, `action`, `kind`, `character_id`, `actor`, `authority`
  (`owner`, `anyone` or the role supplied by the game's
  `engine/table/permits.py::EventScope`), `reason`, `lines`, `follows`, `reads`, `reverts`, `pays`,
  `paid_test_id`, `paid_version`, `created_at`. Each line stores `key`, `old`, `new`,
  `asked`, `row`. Reads store `kind`, `id`, `version`. Only the indexed payment
  columns identify the test and version. Payment JSON holds `effect`, `payer`,
  `beneficiary`, `source`, `lasting`, `also`. The game owns the event kinds and
  any additional role names. Both persist as supplied.
- `event_causes` has `event_id`, `kind`, `record_id`, `version`. The count uses
  the index on `kind` and `record_id` to find the events for a test.
- `receipts` has `request`, `outcome`, `created_at` and `confirmation`. The unique
  index `receipts_confirmation` covers non-null confirmation codes. An editor form uses its bare
  `screen:jform:` ID here, including its random suffix. This identifies one opening of the form
  across Submit retries. It carries no typed values and has no matching question. An editor that
  detected no change includes `unchanged` in the redraw tags so a retry keeps that answer.
  Receipt JSON holds `status` (`done`), `tests`,
  `contests`, `events`, `made` (`character` and `rows` by collection), `redraw`. A refusal that closes
  a question stores `status` (`refused`), `why` and `close_question` (the question number). A Cancel stores
  `status` (`cancelled`), `by` (the person) and `confirm_question` (the stored question it withdrew, or null), with the
  cancelled button's code as `confirmation` (`engine/table/prompts.py::cancel`). A question asked again with new terms
  gets `status` (`replaced`), `by` and `confirm_question` under its old code (`engine/table/prompts.py::replace_in`). A
  confirmed receipt also holds `confirm_question`, the stored question it answered (not the campaign's `question`).
- A shared screen's pending confirmation is a `question_records` row of kind `confirm`, audience `actor`, with
  `user_id` and `channel_id` (`engine/table/prompts.py::remember`). Its snapshot holds `button` (the Confirm's
  code), `until` (its deadline), `asker` (`sheet`, `section_remove` or `roll`, the names given to `engine/discord/confirm.py::asks`),
  `in_place` and `terms`. The sheet's terms are `do` (`finish`, `delete`, `change`, `start` or `copy`) and
  `character`; `page` for finish and delete; for a change `change` (its `kind`, `character`, `fields`, `reason` and
  `data`), `revision`, `screen` (the `Place`'s `page`, `section`, `window` and `row`, or null) and `command`; `name`,
  `variant` and `limit` for start, `name` and `limit` for copy. A change with a game-named revision stores its
  `token`. Removing a row with that token uses `section_remove` so an older reader that only knows `sheet`
  can refuse it before trying the change. The roll's are `start` (`subject`, `options`,
  `character`, `number`, `contest`, `expect`, `button`, `place`) or `answer` (`button`, `place`, `number`), and
  `copy` (the roll whose private copy the question replaced, or null). A stored question this version cannot read
  (a field renamed or missing: a newer version asked it) gets the newer-version answer (`control_newer`) and never
  acts. Status: `open` until answered (with the receipt), `withdrawn` (Cancel), `stale` (`replaced`, `unavailable`,
  `remove_changed` for a changed sheet, or `expired` past its deadline).

The shared decision post (`engine/discord/decisions.py`) gives each choice the id `jd:<question id>:<choice>`, a
button or the form it opens. The choice keys are stored for good: the first game's campaign confirmations use
`confirm` and `cancel`. Its decision kinds keep the stored names of the kinds that moved onto it (`campaign.leave`,
`campaign.remove`, `campaign.end`, listed by `engine/game.py::Commands.decisions`), with their snapshot and
audience as the game stored them; a choice's answer is written as the row's answer (`leave`, `remove`, `end`,
`cancel`), and a question asked again because its terms changed ends `stale` with answer `replaced`.

The same address serves `table` (choices `apply`, `robbed`, `pick`, `talent`), `table.mark` (`condition` or
`picked`), `table.hit` (`resist`, `take`, `ignore`, `kill`) and `amnesia` (`return`, `crisis`). Both Add buttons
settle one mark as `condition`. The list roll stores `roll` and the drawn name on the mark. Talent awards
store the talent key. Older `question:` controls use `apps/discord_bot/play/sanity/table_legacy.py`.

Guided drafts use `screen:jstep:<channel>:<character>:<step>.<detail>.<revision>.<fix>.<page>`
before the random suffix, optionally with an overflow window after the page. A coded flow replaces the dotted
part with `~` and bounded navigation fields or `@` and a question reference
(`engine/discord/step_place.py::address`). The revision's high bit marks a lost live preview. A picker linked
to a step uses a marked step suffix to return there. Keep step and detail keys and codes stable. The location helps redraw the
screen, and the revision guards the write. The game derives the next unfinished step from
its rows. Restarting loses unsubmitted form text. A start form has no draft yet, so
`screen:jbegin:<channel>:0:<owner>` expires and the player opens the list again.

The waiting list uses `screen:jwait:<viewer>:<channel>:<campaign>:<character>:<start>`. All five
numbers are hexadecimal. A zero character means the roster and the range starts at a zero-based offset.
`engine/discord/waiting.py::press` reads it live and after restart. Older waiting buttons share the
Console's `screen:console:` tag and reopen the same host at the beginning.
`screen:jwait:x<viewer>:…` pages through dismissed entries. The menu uses
`screen:jwhide:<place>:<snapshot><nonce>`. Place is the five unsigned 64-bit numbers in big-endian
order, encoded as unpadded URL-safe base64. Snapshot and nonce are each 12 hex digits. A fresh nonce
lets a client pick the same value after Undo. Older menus with the five hex fields still work.
Values are occurrence keys, `dismissed`, `back` or `undo:<hex dismissal id>`.
`screen:jwshow:` replaces the offset with the dismissal ID from `waiting_hidden`.

History uses `screen:jh:<action>:<viewer>:<channel>:<campaign>:<character>:<start>` with the same
five numbers as the waiting list. Back, Refresh, Older, Newer use b, r, o and n. The row menu uses
`screen:jh:m:<the same five in base 36>:<12 hex>`, the hex part new on every draw (a client sends nothing when the row it
shows picked is picked again under the same id); base 36 keeps it within the id limit. Older panels carry `p` with the
hexadecimal numbers.
`engine/discord/history.py::restore` reads the target range. Earlier `screen:history:` ids reopen
the first range. A revert keeps the `console` question with its event, range and prompt. The shared
decision answers it with `confirm` or `cancel`. A linked heal also saves its event number in `data.hp_event`.

`/help` uses `screen:jhelp:m:<12 hex>` for its topic menu (the option's value is the topic's key; the hex part is new on
every draw, because a client sends nothing when the entry it shows picked is picked again under the same id, and is
ignored on a press; older panels carry `screen:jhelp:m` alone), `screen:jhelp:p:<topic>:<page>`
for ◀ and ▶ (the page they open, from 0) and `screen:jhelp:s` for Back. Nothing is stored:
`engine/discord/help.py::restore` reads the presser's situation again and draws that page, or the starting card for a
topic the presser does not see. A topic's key is in the game's `Help.topics`; renaming one sends an older press to the
starting card.

Shared screens reserve `c:` for Confirm, `x:` for Cancel and `screen:j…`
for sheet controls (`jlist`, `jpage`, `jtab`, `jedit`, `jform`, `jrows`, `jopen`, `jsec`, `jbegin`, `jstep`, and `jpick` for the list picker). A `jopen` names a card section to enter.
`jsec` restores the card or its form with the same place as `jrows`. A positional choice also
carries `.r<revision>`. A missing or superseded revision clears the choice. A `jrows`
ID's position is `user.code.window.row` with a final `.campaign` on a GM's copy. The first game's
`story` page uses `weapons`, `gear`, `possessions` and `talents`. Its change receipts use `section:<key>`
(including `armour`, `talent` and `choice` for separate forms), `row:<number>` and an optional `cleared` or `lost`
for the key connection. Row removal uses a shared `change` question of kind `remove`. Its terms
keep the section, row, revision and token for Confirm and the return screen. A new positional target ends with `revision:<number>` so replay checks it against
the saved revision. A `jlist` menu or card uses `user.category.page.character` (zero for none,
category by `engine/discord/pick_listing.py::code` modulo 9999 plus one). Direct list buttons and other pages use `user.index`; on a GM's read-only page a `jpage` or `jtab` ID
adds the campaign it was opened for, `user.index.campaign` (left out only when the ID would not fit, and then a
restart answers "no longer available"); a `jtab` ID's index is the page its tab opens, so
reordering a game's pages (`Page.pages`) moves its old tabs to other pages. The code comes from the game's page and
section keys (`engine/discord/sheet_viewer.py::Place`), so renaming either loses open screens. A `jpick` ID's position
is `user.code.category.page.entry`, with 10000 added to the code while a search is held
(`engine/discord/pick_listing.py::code`: the category and entry keys as short numbers), so renaming a list's category or entry keys loses open pickers. The code names what opened
the picker: a section's code below 20000, a host's (`engine/discord/pick_sources.py::Host.code` from its key, plus 20000) from
20000 to 39999 (`engine/discord/picker.py::HOST_CODES`; a code from 40000 is refused, never read by its remainder), so
renaming a host's key (the first game's `weapons`,
`apps/discord_bot/sheet/weapon_list_views.py::HOST`) loses its open pickers. On a list ticked several at a time
a marked random suffix records whether there were unsaved ticks when drawn. A section's Take is the change
kind `take` with `section`, `list` and `entry` in its data; a card's other buttons send their own kinds the same way. The confirmation format
in `engine/table/confirmation.py` carries the kind, offer and encoded fields.
The kind and offer together can use 28 characters. The payload and separators
take 69 even for a small row number.
The Base85 payload includes a prompt number derived from the original request
so equal terms shown in the same second can be answered separately.
Keep the binary field order and
the JSON field names used by `fingerprint` stable for outstanding confirmations.

`OfferButton` encodes `kind:id:version:key:digest`. The two numbers are positive
decimal SQLite integers. Keys use 1 to 20 ASCII letters, digits, underscores or
hyphens. The final 16 URL-safe Base64 characters encode the first 12 bytes of
SHA-256 over the compact sorted-key JSON pair of the target and displayed offer.
The digest keeps the original `number` flag for no field or the standard number field.
That field still travels as `number` on confirmations and is stored in `test_versions.chosen`
on a chosen reading. Other declarations bind the field key, type and allowed values in the digest. Journal controls reserve
every ID starting with `jr:` or `jrf:`. On game-hosted roll cards, the shared action group
uses `jg:c:` or `jg:p:` and the same encoded offer for its button and one-line form.
The interaction type distinguishes opening from submitting. The test creation time sets the deadline. Channel choices use `jr:c:` and private
choices use `jr:p:` before an encoded `OfferButton`. When a roll has more choices than one
message holds, its arrows carry `jr:n:c:<number>:<page>` on the post and `jr:n:p:<number>:<page>` on a
private copy (`engine/discord/roll_posts.py::TURN`). In Imperium Maledictum,
`jr:reveal:<campaign>:<test>` publishes a secret result once and `jr:repost:<campaign>:<test>`
posts another copy of an already public result. Both check the original campaign, current GM
and original linked channel on a live or recovered press. A `jrf:` modal has a
random 32-digit hexadecimal suffix. Confirmation kinds `answer`, `answer_p`
and `start_test` identify public choices, private choices and new rolls respectively.

### Imperium Maledictum

`imbot/schema/001_im_sheet.sql` shares the journal's `characters.character_id`. The
sheet tables use `character_id` for ownership and follow
deletion of that identity.
Journal references survive deletion.

| Table | Remaining columns and meaning |
| --- | --- |
| `im_sheets` | `finished` distinguishes an accepted sheet from a draft even with missing scores. `dominant_hand`, `talents` and `notes` hold entered text. `fate_total` is refill capacity, `fate_now` the remaining ordinary balance and `fate_extra` a separate balance. |
| `im_characteristics` | `short_name` is the content abbreviation. `score` is the entered value. A missing row means blank. |
| `im_skills` | `name` is the content name. `advances` counts steps, defaulting to zero for a missing row. |
| `im_specialisations` | `specialisation_id` is never reused. `skill` identifies the parent. `name` and `subject` distinguish entries under it, with an empty subject for an unqualified name. `advances` counts only this row's steps. |
| `im_sheets.xp_earned`, `im_sheets.xp_spent` | Totals in `imbot/schema/104_im_advancement.sql`. Available XP is their difference. |
| `im_xp_log` | Permanent `entry` within a sheet, journal `event_id`, `target` (empty for awards, `manual` for a manual expense, otherwise `stat:code`, `steps:skill` or `spec:skill:name:subject`), display `label`, signed change in available XP (`amount`), `previous` and `current` values (null for an absent row), `note` and the original entry a reversal cancels (`refund_of`). |
| `im_xp_active` | Original entries on this sheet with no reversal. |
| `im_advances` | View of active purchases by sheet and target. `bought` counts paid advances only. `latest` is the entry the player can undo. |
| `im_sheets.wounds` | Wounds suffered, from migration `imbot/schema/100_im_wounds.sql`. |
| `im_critical_wounds` | `critical_id` is never reused. `location` is a content hit location name, `severity` the roll with any excess, `entry` the content Critical Wound `id`, `treated` 0 or 1, `event_id` the event that made it (a copy keeps its source's), `note` entered text. |
| `im_sheets.solars`, `im_sheets.sundries` | Money, and the typed Encumbrance of small items, from `imbot/schema/101_im_gear.sql`. |
| `im_weapons` | `weapon_id` is never reused. `entry` is the content weapon `id`, or empty when typed. `type` is a content weapon type name, `skill` and `specialisation` content names, `bonus` comma-separated characteristic short codes, `range` a content range name. `ammunition` is a content ammunition `id`, or a content explosive weapon `id` loaded in a launcher (empty for standard), `qualities` comma-separated quality names, `modifications` comma-separated modification `id`s, `traits` comma-separated trait texts. The numbers are copied from the list when taken. `powered` is 1 while switched on. `rolled` is the item table roll kept for it (`table face: row name`), empty until rolled or after Unroll. |
| `im_armour` | `armour_id` is never reused. `entry` is a content armour or force field `id`, or empty. `type` a content armour type name, `areas` comma-separated area names, `traits` and `qualities` as for weapons. `rend` is `Location n` parts joined by `; `, with content hit location names. A row with `protection` is a force field. `worn`, `outer` (worn over the rest) and `powered` are 0 or 1. The index `im_one_field` allows one powered force field per sheet. |
| `im_gear` | `gear_id` is never reused. `entry` is a content gear `id`, or empty. `adds` is what the row adds to the encumbrance limit while worn. |
| `im_patrons` | One `campaign_id`, advancing `revision`, and phase `party`, `private` or `finished`. The `choices` JSON holds steps, authors, progress, the `post` channel and message IDs, the `alternative` route flag and the frozen `starting` pairs with `contact_scores` indices. The first successful **Done with Boons** sets `handed` permanently, even when a correction clears `locked`. Treat it as private during a private draft. The separate `gm_data` JSON holds choices or explicit null skips, authors, notes and live rows in faction, score, contacts, intel order. The GM’s `proposal`, `adjustments` and `pending` row indices track the changes due for review. See `imbot/patrons.py`. |
| `patron:` | Public controls carry the campaign, revision, step, page and action; a menu or a Confirm adds 12 hex digits new on every draw. Private controls carry the campaign after `patron:private:` so a current GM can reopen GM view. Form submissions use `patron:input:` to return unsaved text. Expired confirmations never replay. |
| `im_patron_reveals` | One snapshot per finished revision, linked to the signed history. `party` holds the disclosed scores by row ID with dates, contact markers and follow switches, revealed entries and pay order. The private `positions` JSON holds `live` (each occupied slot’s row ID, kind and four cells), `next_id`, the pending GM `warning` and the `pause` line kept in GM History. See `imbot/patron_reveals.py`. |
| `im_patron_history` | One signed entry per campaign and revision. Only current GMs in private can read `gm_line`. The table reads `public_line`. |
| `im_influence_requests` | One `attempt` on a particular test and version. The campaign, sheet, asker, status, deciding actor and optional public decline reason are separate from `answer`, the private row and adjusted result snapshot. Only `revealed` permits public projection of that snapshot. See `imbot/influence.py`. |
| `im_combatants` | A combatant card, from `imbot/schema/102_im_combatants.sql`: its `characters.variant` is `combatant`. `maximum`, `toughness` (the Toughness Bonus), `melee`, `dodge` and `damage` are typed numbers, `armour` one number or `Location n` parts joined by `; ` (content hit location names), `role` a content `npc_roles` name, `allowance` NULL for the role's, `weapon` typed text, `channel` the channel it was made in. |
| `im_conditions` | One row per condition: `name` is the content condition name, `grade` its step from 1, `source` and `until` entered or written text, several joined by `; `. A source names a Critical Wound as `Critical Wound #<critical_id>`, which treatment and copying read back, so that wording (`critical_source`) is a stored name. `load` is 0 when the load does not hold the condition, 1 when the load alone added it and nothing else has gained, raised or edited it since, and 2 when the load holds it beside another cause (it was there first, or another writer touched a 1). The bot reads only this flag, never the source, to decide what the load may take away: on release a 1 goes and a 2 becomes 0. `gear_source` is no longer written. |

Changing a content abbreviation or skill name requires migrating its references.
The game enforces case-insensitive row identity on trimmed input. Copies get new
row numbers. Journal edits use `stat:` and `steps:` prefixes and the row fields
`skill`, `specialisation`, `subject`, `advances`. Test keys use `stat:`, `skill:`,
`spec:`, `row:` or `typed`. The variant and game key are both `im`. A GM test has `tests.visibility`
`concealed` permanently. Its `secret_test` event has no lines. The request connects that notice to
the test. Current campaign GMs may read it privately in its channel. Everyone there may read it
once its `reveal` row exists. End confirmations include `terms.unrevealed` when nonzero.
Gear events have the kind `gear`; their
lines are the row form keys (`w_*`, `a_*`, `g_*`), `solars`, `sundries`, and `added`, `removed`, `typed`,
`reloaded`, `recharged`, `power`, `worn`, `outer`, `rolled`, `unrolled`, `about`, `load`, `condition`, `load_held`,
`load_released`, `load_unknown`, `clamped` and `field_waits`. A `load` line with no limit keeps the blank scores in
`old`. Section changes use the kinds
`take`, `reload` (a recharging weapon's Mark recharged too), `power`, `wear`, `outer`, `roll`, `unroll` and `remove`, with the sections `weapons`, `armour`, `gear` and
`special`.

Rules version 1 records `typed`, `profile` (ruling keys), `character` (the displayed
name on a sheet roll), `session_event` (latest session event ID at the start of a
sheet roll, zero if absent) and `inputs` (the fields of `imbot/rules.py::Inputs`).
Older rows without a profile use the initial version 1 defaults.
Subsequent records use `keep` for digit order, `typed` for replacement and `buy`
for a paid increment. New throws and selections have an empty payload and use
the shared reading columns. Event kinds include `finish`, `correct`, `session` and
`payment`, and for wounds `damage`, `critical`, `heal`, `treated`, `removed`, `condition`,
`row_edit` and `fumble`. Their line keys are `wounds`, `maximum`, `excess`, `location_roll`,
`severity_roll`, `critical`, `location`, `typed`, `treated`, `condition` (with the name in
`asked`), `durations`, `ending`, `about`, `remains`, `also_from`, `further`, `further_here`, `further_if`, `cause`, `settled`,
`unknown_maximum`, `over_maximum`, `at_maximum`, `unknown_allowance`, `dying`, `fumble` and the form fields `cw_location`,
`cw_severity`, `cw_treated`, `cw_note`, `cn_name`, `cn_grade`, `cn_source`, `cn_until`.
Change kinds are `damage`, `critical`, `heal`, `treat`, `untreat`, `remove`, `gain`,
`condition` and `uncondition`; the section keys are `critical` and `conditions`. Sources are `now`, `extra` and `burn`. Effects are `advantage`, `add`,
`reroll`, `choose` or the recorded external use, whose reminder travels in `also`.
Offer keys are `answer`, `correct`, `keep`, `reverse`, `burn`, `add_now`, `add_extra`,
`reroll_now` and `reroll_extra`, `fumble` on an attack's side, an attack result's named follow-ups `apply`,
`apply_w<armour_id>` (the piece worn down), `decline`, `apply_back` and `decline_back`, and the attack's kinds of
answer `answer_m<weapon_id>` (`answer_m0` a card's own), `answer_m<weapon_id>s<shield_id>`, `answer_unarmed`,
`answer_us<shield_id>`, `answer_dodge`, `answer_db<shield_id>`, `answer_b<shield_id>`, `answer_none` and the
engine's `answer_unanswered`.

An attack test's first reading also records `attack`: `weapon` (its `row`, `entry`, `name`, `group`, `damage`,
`written`, `traits`, `range`, `magazine`, `skill`, `specialisation`, `sl`, `explosive`, `uses`, `volley`,
`overcharge`, `thrown`), `target`, `target_name`, `situation` (`distance`, `cover`, `location`, `volley`, `aim`,
`charge`, `burst`, `overcharge`, `unaware`, `pull`, `exposed`), `fields` (`target` and `attacker`: `row`,
`protection`, `overload`, `name`, or null) and `auto_sl` (SL the weapon or a burst gives by itself, kept when SL is
set by hand); its throws after the first are the dice its result uses, in
`imbot/attack_changes.py::after_reading`'s order. The attack's own write records `attack_fired` on the attacker
(`loaded`, `thrown` and the load's lines). An answering side records `answer` (`kind`, and for a test `weapon`,
`shield` as row, name and rating, and `auto_sl`); one that made no test has no `inputs`. The applied result is the
kind `attack` on the target, a blow struck back `attack_back` on the attacker, a declined part `attack_declined`
(its first line's `asked` "target" or "back"); each first line is `attack` (the attack test, the kind, the answer),
then `outcome`, `read`, `struck`, `damage`, `spread`, `flak`, `cover_bypassed`, `strike`, `field`, `field_unrolled`,
`field_collapsed`, `armour`, `shield_broken`, `rend`, `card_armour`, `armour_destroyed`, `wear_pick`,
`critical_ignored`, `inflict_manual`, `pulled`, `pulled_pain`, `dodged_critical`, `retaliation`, `gone`, `blank`,
`blast`, the wound keys above and `defeated`. None of these events causes a test. A follow-up Fumble is the kind
`attack_fumble` with `fumble_of` (its first line), `reliable`, `fumble`, `unstable`, `destroyed` and `removed`. A card's own event is `card`, its lines
`card_` and the field. The command change kind is `card`.

### SQL functions that triggers call

- **Written:** migration `data/sql/001_coc.sql` creates triggers `sheet_<table>_<INSERT|UPDATE|DELETE>`
  that call `sheet_write(...)`, and trigger `sheet_history` on `events` that calls `sheet_event(...)`.
- **Registered:** `cocbot/db/sheet_outbox.py::install` registers both with `create_function`;
  `engine/storage/connection.py::connect` calls it on every connection the project opens.
- **Rule:** renaming either Python-side name makes every write that fires one of these triggers fail with "no such
  function": updates to a ready investigator, and inserts, updates and deletes of its skills, ticks, talents,
  weapons, conditions and carried marks, and every History row that names an investigator and a field (other than `roll` rows). A plain `sqlite3.connect` lacks the
  functions for the same reason (`docs/ARCHITECTURE.md`, "Hand repairs").
- **Example:** `SELECT sheet_write('investigators', NEW.investigator_id, ...)`.

### Column names and kinds inside stored triggers and views

- The sheet triggers name their columns twice, in `UPDATE OF <columns>` and as quoted `json_object` keys. Those
  keys become `sheet_outbox.field` (see `cocbot/db/sheet_outbox.py::_changes`) and then the text key
  `con1d_<field>` when the change is posted (`cocbot/ui/sheet_changes.py::_part`). A renamed column needs the
  triggers created again, and `con1d_<old name>` must stay as long as rows with the old field exist: pending rows
  never age out (`engine/storage/requests.py::prune`).
- `sheet_history` compares event kinds: `NEW.kind <> 'roll'` and `NEW.kind IN ('sanity_insanity',
  'sanity_withdrawn', 'psy_halved')`.
- `data/sql/001_coc.sql` has a trigger on `kind = 'development_phase'`.
- `data/sql/001_coc.sql` creates the view `campaign_score_history`, which reads `field='talent'` and
  the JSON keys `SAN` and `cthulhu_mythos` of `keeper_talent_changes.effects`.
- **Full list:** the migrations under `data/sql/`.

### History storage

`engine/storage/history.py::append_change` stamps the actor's role and quiet flag for campaign
and sheet changes. `cocbot/db/history.py` also supplies game-specific notes and reversals. The `campaign_events` view projects
`events` with a `campaign_id`. Each `event_id` identifies one line in `lines`. Its `key`, `old` and
`new` hold the field and the two text values, including nulls. `actor` and `character_id` name
the actor and subject. `created_at` preserves the timestamp text. `reason_given` distinguishes
an absent reason from an empty one. `ref` retains every meaning of `ref_id`, including markers.
`quiet` supplies `sheet_quiet_events`. The delivery queue keeps its `sheet_outbox` names and numbers.

`origin` is `import` for earlier History whose request, action, authority and reads were never recorded.
New rows have `origin` set to `action`. A `history:` request groups writes in the outer transaction,
separate from the action runner's receipt. `action` points at the first event in that group.
The connection function `history_request()` limits notes to the writing or reversing action.

`events.reverts` names the primary line. Each `event_reversals(event_id, reversed_by)` row
marks one member of the group. Each `event_notes(event_id, key, value)` row supplies one of
`belief_source`, `mp_before`, `magic_after` or `magic_damage`. Zero is a value. A missing row means null.
The `history_keep_magic_target` trigger protects a surviving campaign's `magic_after` reference.
The `history_character_field` index uses the same field expression as the History view.
See `engine/schema/014_history.sql` and `data/sql/103_history.sql`.

### Campaign event kinds (`campaign_events.kind`)

- **Written:** `engine/table/roster.py::CampaignRoster.log_event` and
  `cocbot/characters/sheet_log.py::log_sheet_change`. Pulp
  Luck spends are logged as `pulp_<pulp_events kind>` (`cocbot/campaigns/changes.py::CampaignChanges.pulp_change_in_tx`).
- **Read:** SQL filters on `kind` across `cocbot/` and `apps/`, Python comparisons of `ev.kind` (for example the
  revert code in `cocbot/campaigns/service.py`), the triggers above, and the History renderer
  `cocbot/ui/keeper_text.py::event_line`.
- Use the constants in `engine/table/campaign_events.py` for shared campaign and membership events.
  `cocbot/event_kinds.py` re-exports them alongside the game's own kinds for writes and reads, including SQL.
  The original migration 195 changed the following names in History only. The score view
  reads the same rows. All other event kinds keep their spelling.
- **History text:** the default lookup is `ev_<kind>` with `ev_other` as fallback. The seven direct keys below
  are rendered as the kind itself. Keeper talent changes reuse the talent add and remove lines.
  Compare releases across 195 with `python tools/catalogue_same.py BEFORE AFTER tools/event_kinds_195.txt`.

| Kind | Before migration 195 | History lookup |
|---|---|---|
| `sheet_skill` | `b3_sheet_skill` | `ev_<kind>` |
| `sheet_characteristic` | `b3_sheet_char` | `ev_<kind>` |
| `development_skill` | `b3_develop` | `ev_<kind>` |
| `keeper_skill` | `sw_k_keeper_skill` | `ev_<kind>` |
| `keeper_characteristic` | `sw_k_keeper_char` | `ev_<kind>` |
| `marks_carried` | `b14m_carried` | `ev_<kind>` |
| `membership_closed_by_end` | `fx13k_closed` | `ev_<kind>` |
| `san_outside_day` | `fx13k_san` | `ev_<kind>` |
| `keeper_talent` | `fx18z_talent` | talent add or remove |
| `sheet_story` | `fx18z_story` | direct |
| `sheet_key_connection` | `fx18z_key` | direct |
| `understanding_used` | `fx18w_understanding` | direct |
| `luck_pow_gain` | `fx18v_pow` | direct |
| `psychoanalysis_luck` | `fx18q_treated` | direct |
| `first_aid_died` | `fx17c2_died` | direct |
| `first_aid_spared` | `fx17c2_spared` | direct |
| `campaign_renamed` | `sw_k_rename` | `ev_<kind>` |
| `campaign_ended` | `sw_k_end` | `ev_<kind>` |
| `self_help_succeeded` | `sw_k_self_help` | `ev_<kind>` |
| `self_help_failed` | `sw_k_self_help_fail` | `ev_<kind>` |
| `self_help_skipped` | `sw_k_self_help_skip` | `ev_<kind>` |
| `low_hp_changed` | `sw_p_low_hp` | `ev_<kind>` |

### Values inside campaign events that are parsed back

`campaign_events.field`, `old_value` and `new_value` are not only shown: some readers test or parse them.

- `field` is a closed vocabulary that readers compare: resources `hp`, `mp`, `san`, `luck`; `condition`, `talent`,
  `believer`, `pow`, `hit`, `absorbed`, `insane_understanding`; story box keys on `sheet_story`; judged kinds
  (`dying`, `con`, `major_con`, `hourly`, `psychic`, from `cocbot/pulp/judged.py`) on `judged_roll` and
  `judged_undone`.
- `hp_hit.old_value` `kill` or `ignore` selects `fx18w_kill` / `fx18w_ignore` in `event_line`.
- `dying_roll.new_value` `held`, `died` or `stale` selects the History line in `event_line`.
- `judged_roll.new_value` `failed` or `held`; `judged_undone.old_value` is how it was undone (for example `luck`, `push`, `talent`):
  `apps/discord_bot/play/rolls/after_roll.py::judged_lines` builds `sw_w_how_<how>`, `sw_w_undone_<kind>` and
  `sw_w_failed_<kind>` / `sw_w_held_<kind>` from them.
- `sanity_int.new_value` is `#<roll id> success|failure` (written by
  `cocbot/campaigns/sanity_int.py::int_result`); `cocbot/campaigns/sanity_int.py::int_record` finds it again with
  `new_value LIKE '#<roll id> %'`.
- `sanity_bout` / `pulp_bout` `new_value` is `<table key or title>: <entry name>`
  (`cocbot/campaigns/sanity_bouts.py::log_bout`); `cocbot/campaigns/sanity_bouts.py::bout_result` splits it at the
  last `": "` and looks both halves up in `data/pulp/tables.json`. Renaming a table key or an entry name in that file
  orphans old rows.
- `concealed_roll.new_value` is stored message JSON (see "Text keys in stored rows" below).
- `rules` events carry `CampaignRules.to_json()` in `old_value` and `new_value`.
- `log_sheet_change` writes `—` for "none".

### Pulp event kinds, details and request ids (`pulp_events`)

- **Kinds:** the CHECK in `data/sql/001_coc.sql` (`scratch`, `avoid_death`, `ignore_fumble`, `halve_sanity`,
  `stay_conscious`, `talent_spend`, `recover_luck`, `recover_luck_campaign`, `heal`). No later migration rebuilds the
  table. Written by `cocbot/pulp/service.py::PulpService._apply`,
  `cocbot/pulp/service.py::PulpService.recover_luck_campaign` and `cocbot/combat_attacks.py::give_back_heavy_hitter`.
- **`detail_json`:** the field names of `cocbot/pulp/service.py::PulpActionResult` except `event_id`, `replayed` and
  `states` (`_DETAIL_FIELDS`). `cocbot/pulp/service.py::_result_from_row` rebuilds the dataclass from the keys it
  still knows, so a renamed field does not crash: old rows lose that value without a word. SQL also reads
  `$.heal_kind` (`cocbot/pulp/spend_warnings.py::heal_notes`), and `cocbot/ui/wound_text.py::heal_text` builds
  `pp_heal_<heal_kind>`.
- **`request_id` (idempotency keys):** UNIQUE, and matched again to make a repeated press do nothing. The formats are
  frozen, because a changed format lets a retried request act twice:
  - the request id itself for one action (`cocbot/pulp/service.py::PulpService._replay`);
  - `<request>#<investigator id>` for each row of a campaign Luck recovery (`CAMPAIGN_REQUEST_SEP` in
    `cocbot/pulp/service.py`);
  - `hh_back:<event id>` for giving back a Heavy Hitter payment (`HH_BACK_KEY` in `cocbot/combat_attacks.py`);
  - `nb_fumble:<roll id>` and `nb_heal:<roll id>` (`apps/discord_bot/play/combat/fumbles.py::fumble_key`,
    `cocbot/pulp/roll_actions.py::heal_key`); `cocbot/combat.py::_ignored` parses the roll id back out of
    `nb_fumble:`.
- **Example:** kind `heal`, detail `{"heal_kind": "first_aid", ...}`.

### Roll event kinds and success-level names

- **`roll_events.kind`:** CHECK `IN ('luck_spent')` (`data/sql/001_coc.sql`). Written by
  `cocbot/rolls/service.py::RollService.spend_luck` and `cocbot/rolls/opposed.py::spend_tie_luck`; read by
  `apps/discord_bot/play/rolls/luck_offers.py::settled_already`. `request_id` is UNIQUE here too.
- **Success levels:** `rolls.natural_level`, `rolls.effective_level`, `roll_events.old_level` and `new_level` hold
  **member names** of `cocbot/mechanics/checks.py::SuccessLevel` (`FUMBLE`, `FAIL`, `SUCCESS`, `HARD`, `EXTREME`,
  `CRITICAL`), written as `.name`. `cocbot/rolls/rules.py::level_from_name` accepts a member name or a value, so the
  values (`"Hard Success"`) may change but the member names may not: every old roll would fail to load. The names
  also build the text keys `lvl_<NAME>` (for example in `cocbot/ui/roll_text.py`), which nothing guards.
- **`rolls.difficulty`:** CHECK-bounded (`regular`, `hard`, `extreme`), builds `diff_<difficulty>`.
- **Example:** a Luck spend writes `old_level='FAIL'`, `new_level='SUCCESS'`; `/rolls` shows `lvl_SUCCESS`.

### Question kinds and their snapshots (`questions`)

`engine/schema/015_questions.sql` stores decisions in `question_records`. The read-only
`questions` view in `data/sql/104_coc_questions.sql` exposes `character_id`, `test_id`,
`object_id` and `episode_id` as `investigator_id`, `roll_id`, `damage_id` and `bout_id`.
All other column names stay the same. The indexes are `questions_test`, `questions_object`
and `questions_channel`. Keep the `question_id` counter even when the last row has gone.
Links can outlive their subjects. An answered `damage.post` can matter after an undo,
`san.add` records a draw permanently and a table result may exist only in its snapshot.

A stored question is a decision posted with buttons that must still work after a restart (see
[restart](restart.md)).

For a `sheet.finish` question with step `review`, `snapshot.data.digest` identifies the **opening**
quote. A refresh can show new terms on the same question. Settlement leaves that snapshot intact,
so even an answered row cannot establish the accepted terms. Each copy checks its own displayed
quote under the answer lock. The digest includes localized notes and totals. Changing language
alone can therefore produce one “Values changed” notice when the question reopens.

The `damage.post` choices are `armour` and `apply`. The former opens `damage.armour` with one
`points` field, where blank clears the post's protection. The latter opens a target picker.
The final distribution answers the post with `applied`. The game keeps earlier `question:` controls
readable in `apps/discord_bot/play/combat/damage_offers.py`. Only an unambiguous old button identifies
a choice. Armour and target receipts use `damage.armour` and `campaign.damage` respectively.

The `rejoin` question holds the join event and the condition the prompt is for. Its data names the action, the
original question and its source event (a week's recovery post); a question answered `rejoin` was closed by a return.

- **Kinds.** `apps/discord_bot/posts/questions.py::Question.ask` calls `cocbot/campaigns/questions.py::ask`.
  Campaign decisions and join reviews use `engine/storage/questions.py::ask` directly. A review saves
  `join` and its denial saves `console` with `data.deny`. Find the full list in the `kind` arguments to `.ask(`
  calls, plus three built prefixes: `"campaign." + kind` (`engine/discord/campaign_confirmations.py`), `"damage." + kind`
  (`apps/discord_bot/play/combat/combat_views.py`) and `"run." + kind` (`apps/discord_bot/play/combat/talent_run_controls.py`).
  The private `draft.pick` prompt keeps the command, its options and the server. Its restored menu
  lists live drafts again. Choosing is single-use. The command still checks the selected investigator.
  The creation screens declare theirs through `apps/discord_bot/creation/creation_views.py::declare`: `sheet.step`,
  and a screen's own `waiting_kind` (`sheet.age` and `sheet.package`). Package data keeps `rev`, refused entries
  in `points_by_actor` keyed by the presser's Discord user ID, and the allocation `state` with
  `named`, `named_specs`, `focus`, `page`, `apage`, `mode` and prompt
  `target`. Both package kinds read `spent`, `unchanged`, `left`, `cancel` and `next:<question id>` for receipts.
- **Read:** `apps/discord_bot/recovery/question_recovery.py::recover`, `apps/discord_bot/recovery/question_recovery.py::rebuild` and
  `apps/discord_bot/recovery/roll_question_recovery.py::rebuild_roll` dispatch on the
  kind, often with `startswith("con.")`, `"sheet."`, `"keeper."`, `"damage."`, `"fatal"`, `"heal"`, so a renamed
  prefix silently changes the routing. `cocbot/ui/keeper_text.py::waiting_feed` builds `"wl_" + kind` with dots
  turned into underscores. The shared list uses a generic label for a missing key.
  Open questions expire after 60 days (`cocbot/db/question_records.py::expire`).
- **Other columns:** `audience` (`opener`, `opener_keeper`, `keeper`, `either`, `member`, `rollers`; read by
  `cocbot/campaigns/questions.py::allowed`, where an unknown value falls to the owner-only branch); `status` CHECK
  (`open`, `answered`, `stale`, `withdrawn`); `answer` values read back: `applied`, `expired`, `next:<question id>`
  (written for a forwarded form, followed by `recover`).
- **Snapshot JSON:** `{"data", "prompt", "premises", "sets", "amounts"}` (built in `Question.ask`), plus `roster`
  (`cocbot/campaigns/questions.py::ask`). Keys read back include `data.group` (SQL
  `json_extract(snapshot,'$.data.group')` in `cocbot/campaigns/questions.py::party_group`), `data.users`,
  `data.version`, `data.seen`, `data.difficulty` (builds `diff_<difficulty>`), `data.key` and `data.result` of a
  `san.add` (its row is also the record of the one insane-talent draw per insanity:
  `cocbot/campaigns/insanity_offers.py::talent_receipt`) and `premises.hp`. `prompt` is the
  posted text, stored as sent and never re-rendered.
- **Dataclass fields:** `rebuild` and `rebuild_roll` re-create these classes with `Cls(**data[...])`, so their field names are stored:
  `cocbot/campaigns/party.py::Row` and `cocbot/campaigns/party.py::Readout`;
  `cocbot/campaigns/sanity_day.py::DayState`, `cocbot/campaigns/sanity_day.py::Insanity` and
  `cocbot/campaigns/sanity_day.py::News` (in `apps/discord_bot/play/sanity/sanity_day_views.py::restore_sanity_news`);
  `cocbot/campaigns/belief.py::Price`; `apps/discord_bot/play/combat/pulp_tough_guy.py::About`;
  `cocbot/pulp/amnesia.py::Suspension`; `cocbot/campaigns/roster.py::Condition`;
  `cocbot/rolls/check_run.py::CheckArgs` with its nested `cocbot/combat_pick.py::Pick`;
  `cocbot/pulp/states.py::Held`; `cocbot/pulp/roll_talents.py::Choice`. A renamed field makes recovery raise
  `TypeError`; a removed one drops data.
- **Example:** kind `talent`, asked in `apps/discord_bot/play/rolls/keeper_pick_views.py::KeeperPickView.__init__` with
  `asdict(args)` of a `CheckArgs`; its Console line is `wl_talent`.

### Condition keys

- **`campaign_conditions.state_key`, `carried_marks.state_key`:** `dying`, `dead`, `unconscious_zero`,
  `unconscious_con`, `major_wound`, `stabilised` (`cocbot/pulp/states.py::KEYS`).
- **`bot_key`:** `indefinite`, `temporary`, `permanent` (`cocbot/campaigns/sanity_day.py`), `mythos_hardened`
  (`cocbot/campaigns/hardened.py::HARDENED`), `talents_suspended` (`cocbot/pulp/amnesia.py::KEY`).
- **`carried` / `carried_marks.detail`:** `{}` or `{"con_made": 1}` (`cocbot/campaigns/carried.py::CON_MADE`).
- **Read:** `cocbot/pulp/states.py::held`, `cocbot/pulp/condition_text.py::condition_name` (builds `s1_state_*`,
  `s3_state_*`, `s2_cond_<bot_key>`, `fx18k_temporary`, `tr2_temporary_hour`, `b16n_cond_hardened`, `am_cond_*`
  after a membership test, so an unknown key falls back to the label), SQL `bot_key IN (...)` in several views, and
  the sheet outbox, whose `detail` for a condition is the JSON `[state_key, bot_key]`.
- **Labels parsed back:** `campaign_conditions.label` is English text written by the bot, and some readers parse it:
  `cocbot/pulp/amnesia.py::rounds_of` takes the number out of `Talents suspended (<n> rounds)`
  (`LABEL_ROUNDS`); `condition_name` takes the hours of a temporary insanity from the first number in the label;
  `cocbot/campaigns/sanity_bouts.py::explained_condition` matches `phobia` / `mania` heads (and their Chinese
  forms) and the entry names of the bout tables. Changing those label formats breaks the reading of old rows.
- **Example:** a Pulp hero at 0 HP gets `state_key='dying'`, label `Dying`, shown as `s1_state_dying`.
- These tables have no append-only trigger, so a data migration can rewrite them; it must also rewrite pending
  `sheet_outbox.detail` rows, and it cannot touch the labels already in `campaign_events`.

### Dataclass fields stored as JSON

- **`campaign_rules.rules_json`, `rolls.rules_json`, the `rules` event:** `cocbot/campaigns/rules.py::CampaignRules`
  field names plus `"schema": 1`. Read by `cocbot/campaigns/rules.py::from_json`, which calls `validate`: an
  unknown key raises `RulesError` (`rules_unknown`), so a renamed field crashes the loading of every old roll and
  rule set that stored it (`cocbot/rolls/service.py` loads each roll's rules).
  **Omitted fields have a meaning:** `CampaignRules.to_json` leaves out every fork field that holds its default
  (only the four upstream fields are always written), and a missing field reads as the default of the code that
  reads it. Changing a default therefore changes the rules of every stored campaign and roll that relied on it.
- `engine/schema/016_tests.sql` and `data/sql/105_rolls.sql` keep `rolls.roll_id` as
  `tests.test_id`, `roll_events.event_id` as `payments.payment_id` and the opener's
  number as `contests.contest_id`. Preserve `parent_test_id` for a push and `replaces`
  for a talent. Both can be present. `visibility` is `public`, `private` or `concealed`.
  `was_character` distinguishes a deleted sheet from a typed name. `permanent` protects
  the reading. `origin` is `import` or `action`. Imported unknowns stay NULL.
  `local_channel` and `local_rules` restore an absent channel and rules version
  from the local defaults (empty channel and version zero).
- `test_versions.record` uses the old column names for the frozen values,
  including the original `dice_json` and `rules_json` strings. A `reading` can
  have source `thrown` or `derived`. An `adjust` record stores `luck_spent`,
  `effective` and `effective_level`. `payments.record` keeps `old_effective`,
  `new_effective`, `old_level`, `new_level`, `luck_before` and `luck_after`.
  Preserve `luck_spent` and the unique `external_key` for replay. Personal
  payer events use numbers below -1 to leave public allocation alone.
  `tests:` identifies a set receipt. Its `throws` list contains unclaimed dice
  with `sides` and `faces`. The old state version is the journal version minus one.
- `data/sql/101_roll_details.py` keeps one optional row per `rolls.roll_id` in each of
  `coc_sanity_losses` and `coc_psychic_costs`. Each uses `roll_id` as its primary and foreign key.
  The read-only view `coc_roll_details` shows the original roll columns in order, including
  `sanity_loss_json` before `opposed_of` and `psychic_cost_json` after it. A missing row reads as SQL NULL.
  The view names each column explicitly. When adding a column to `rolls`, recreate the view in
  the same migration to include that column.
- **`coc_sanity_losses.sanity_loss_json`:** fields of `cocbot/campaigns/sanity_loss.py::SanityLoss`, rebuilt with
  `SanityLoss(**d)` in `cocbot/campaigns/sanity_loss.py::stored`. SQL reads `$.event_id` and `$.creature`.
- **`coc_psychic_costs.psychic_cost_json`:** fields of `cocbot/pulp/psychic.py::Payment` minus `replayed`, rebuilt with
  `Payment(**d)` in `cocbot/pulp/psychic.py::stored`. SQL reads and sets `$.con`, `$.hp_part` and `$.con_roll`.
- **`pulp_events.detail_json`:** `PulpActionResult`, above (silent loss rather than a crash).
- **`questions.snapshot`:** the classes listed under question kinds.
- A renamed or removed field of `SanityLoss` or `Payment` raises `TypeError` on read.

### Request keys

- **`combat_damage.request_key`:** `dmg:<roll id>:<key>` (`cocbot/combat_damage.py::roll_damage`),
  `auto:<request>` (`cocbot/combat_sets.py::auto_fire_roll`), `shots:<request>` (`cocbot/combat_sets.py::shots_roll`). `cocbot/combat.py` and
  `cocbot/combat_ammo.py` find rows again with `LIKE 'dmg:%'`, `'auto:%'`, `'shots:%'`; a renamed prefix hides old
  rows from those queries.
- **`sheet_outbox.attack`:** `damage:<damage id>`, passed to `engine/discord/announcer.py::post` and looked up by
  `cocbot/ui/sheet_changes.py::earlier_ammo` to keep the first ammunition line when an attack is edited.

### Custom-id prefixes on posted buttons

After a restart `engine/discord/recovery.py::catch` routes admitted dead controls, with the
generation removed: a claim first (`engine/discord/recovery.py::CLAIMS`: a `question:` button whose stored kind
moved onto the shared decision post, `apps/discord_bot/posts/questions.py::owns_decision`), the engine's own prefixes
(`engine/discord/recovery.py::ROUTES`) next, then Call of Cthulhu's `apps/discord_bot/recovery/dead_buttons.py::reply`. Keep these bare formats readable
throughout the generation, and never give a new one the engine's shape
(`engine/discord/recovery.py::ENGINE_SHAPE`: one lowercase ASCII letter, `j` and lowercase ASCII letters, or
`screen:j` and lowercase ASCII letters, each followed by a colon). A new row here is checked against the
engine's prefixes by `tests/test_control_generation.py`.

| Prefix | Made in | Parsed in |
|---|---|---|
| `question:<question id>:<suffix>` | `engine/discord/screen_tags.py::StoredQuestion.tag` | `apps/discord_bot/recovery/question_recovery.py::recover`; for the kinds on the shared decision post, `engine/discord/decisions.py::restore_old` |
| `roll:<roll id>:<suffix>` | `apps/discord_bot/play/rolls/luck_offers.py::tell_luck_unseen` | `apps/discord_bot/recovery/dead_buttons.py::reply` |
| `against:<roll id>:<suffix>`, `opposed_luck:<roll id>:<suffix>` | `apps/discord_bot/play/rolls/contest.py::Contest`, `apps/discord_bot/play/rolls/contest.py::Response.form`, `apps/discord_bot/play/rolls/comparisons.py::side_luck` | `apps/discord_bot/recovery/contest_ids.py::restore` |
| `opposed_damage:<roll id>:<suffix>` | `apps/discord_bot/play/combat/damage_views.py::OpposedDamageView.__init__` | `apps/discord_bot/recovery/contest_ids.py::restore` |
| `fight_back:<contest>:<suffix>` | old private menu or search | `apps/discord_bot/recovery/contest_ids.py::restore` (a hint only) |
| `weapon_search:<suffix>` | old private search | `apps/discord_bot/recovery/contest_ids.py::search_retry` (ask to search again) |
| `concealed:<roll id>` | `apps/discord_bot/keeper/sheet_and_check.py::PostConcealedView.__init__` | `apps/discord_bot/recovery/dead_buttons.py::reply` |
| `set.luck:<roll id>` | `apps/discord_bot/play/combat/combat_luck_views.py::_add_set_luck` | `apps/discord_bot/recovery/play_control_recovery.py::recover_table_control` |
| `san.reduce:<roll id>:<event id>` | `apps/discord_bot/play/sanity/sanity_reduce_views.py::ReduceView.__init__` | `apps/discord_bot/recovery/question_recovery.py::recover` |
| `san.resilient:<roll id>:<event id>:<suffix>` | `apps/discord_bot/play/sanity/sanity_reduce_views.py::ResilientModal.__init__` | `apps/discord_bot/recovery/play_control_recovery.py::recover_table_control` |
| `san.talent:<event id>:<roll id or 0>` | `apps/discord_bot/play/sanity/sanity_day_views.py::SanityButtons.__init__` | `apps/discord_bot/recovery/question_recovery.py::recover` |
| `screen:<screen>:<channel id>:<investigator id>:<detail>:<suffix>` | `engine/discord/screen_tags.py::tag`, `engine/discord/screen_tags.py::tag_form`, `apps/discord_bot/creation/places.py::tag_step` | `apps/discord_bot/recovery/screen_recovery.py::recover` |
| `screen:list:<channel id>:0:<filter>:<suffix>`, `screen:delete:<channel id>:<investigator id>::<suffix>` | earlier private list (empty filter for live, `archived` for all) and deletion question | `apps/discord_bot/recovery/sheet_ids.py::answer` |
| `screen:view:<channel id>:<investigator id>:<page>:<suffix>`, `screen:keeper_sheet:0:<investigator id>:<campaign id>:<suffix>` | no longer made: a sheet page posted before the sheet moved onto the shared sheet | `apps/discord_bot/recovery/sheet_ids.py::answer` |
| `tr3_adjust:<interaction id>:set` or `:cancel` | `apps/discord_bot/keeper/adjust_commands.py::player_command` | `apps/discord_bot/recovery/dead_buttons.py::reply` (an expiry reply only) |

In a `screen:` id the screen names (`list`, `view`, `edit`, `create`, `delete`, the creation steps, `console`,
`history`, `keeper_sheet`, `party`, `prompt` and the others passed to `tag`) and the form of `<detail>` are
stored too: `recover` dispatches on them. `catalogue` (the old list) and `weapons` (the old page) are still read
([older controls](restart.md#screens)). Every other component has the random id discord.py gives it.
`questions.message_id` identifies a post for updates. For a waiting link, the optional `delivery` in
`questions.snapshot` must record public `visibility` and match both `channel` and `message`.
Private delivery can record the `recipient`. Older snapshots without this field prove no delivery.

### Posted text read back

`apps/discord_bot/play/rolls/roll_actions.py::roll_number` reads the roll number from an embed footer that ends with the
English or Chinese text of `b16p1_w_roll_no` (`Roll #<id>` / `检定 #<id>`). Old posts use this text for a hint and to
identify the public original on an authorized retry when its stored address is missing.
It never grants permission.

`apps/discord_bot/recovery/sheet_ids.py::answer` reads which tab of an older sheet page was pressed from the
button's label: `b1_btn_sheet`, `b1_btn_backstory` or `b1_btn_story` in English, Chinese or both, cut to 20
characters. Rewording one makes those old tabs open the page that was shown instead; it never grants a view.

A current Sanity roll can still carry a plain loss button. Recovery matches its id on
the post and checks the label (`rs3_btn_loss`, `tr2_loss_receipt` or `san_loss_check`) and roll footer.
Private weapon and Reload choices use `ja:<question>:<version>.<action>` in the engine. The action names
a control on the saved stage of `attack.option` or `attack.action`.
The live shotgun buttons use `weapon:<same|two>:<request>:<opener>` and the live Add offer uses
`weapon:<add|skip>:<roll>:<opener>`. After restart those IDs give private guidance only.
The shared `attack.slot` has no button of its own. The choice sent with a menu is a row
key. A submitted form carries one named field, `words` or `size`. An older ordinary weapon menu uses a
random id. Its placeholder
(`b15w_pick_ph` or `b15w_list_ph`) can prompt a list of contests the player could answer.
For a free insane-talent draw, recovery matches the clicked public ✨ button by its random id
and requires a label. It reads the result from `pp_table_head` and the participant from `nt_about`.

### Text keys in stored rows

- **Stored message JSON.** `engine/text/i18n.py::encode_msgs` stores a list of messages as
  `[{"msg": key, "params": {...}, "text": English}]`, with nested messages stored the same way and dicts as
  `{"dict": {...}}`; `engine/text/i18n.py::decode_msgs` turns them back into messages. Columns that hold it:
  `investigators.creation_notes` (written at Finish by `cocbot/characters/service.py::InvestigatorService._finalize`
  and by the sheet import, read by `apps/discord_bot/sheet/sheet_view.py::creation_notes_field`), the `notes` of
  `investigators.imported_sheet` (`cocbot/export/sheet_import.py::stored_notes`), and `campaign_events.new_value`
  of `concealed_roll` (`cocbot/campaigns/concealed.py::concealed_check`, read in `event_line`). A key that is gone,
  or a parameter that no longer fits, does not crash: that message falls back to its stored English text, and loses
  its Chinese and bilingual rendering for good. A nested message falls back on its own; the outer one still renders.
- **Keys built from stored values.** Many screens build a key from a stored value (`wl_<question kind>`,
  `con1d_<field>`, `lvl_<level>`, `b1_box_<box>` and more). A literal search does not find these uses. The list,
  with which ones are guarded, is in [text keys](text-keys.md#keys-built-from-stored-values).

### Enum-like columns with a CHECK

Many TEXT columns are bounded by a CHECK in their table definition, for example `investigators.status` (`draft`,
`ready`, `archived`), `campaign_members.role` (`keeper`,
`assistant`, `player`, which builds `kp_role_<role>`), `rolls.luck_scope`, `subject_kind`, `difficulty`,
`sheet_outbox.delivery`. Changing a checked value needs a table rebuild. **Full list:** `CHECK` in `data/sql/`.

### Keys from data files stored in rows

Skill keys (`investigator_skills`, `investigator_ticks`, `rolls.subject_key`, weapons), talent keys
(`investigator_talents`, `roll_talents`, `keeper_talent_changes`, `pulp_events.detail_json`), occupation and
archetype keys, story box keys (`investigators.backstory`, `cocbot/characters/sheet_values.py::BACKSTORY_KEYS`) and
bout table keys and entry names come from `data/` files or seed migrations and are stored as they are. Renaming one
in a data file orphans the rows that hold it.

## What was not traced

The keys inside `investigators.experience_json`, `investigators.char_rolls`, `rolls.dice_json` and most of the
keys of `combat_damage.detail_json` were not listed field by field. Treat them as frozen too: they
are read back with `.get` or by name, and some feed built text keys (`fx13c_off_*`, `sw_c_*`, `cb_share_*`).
