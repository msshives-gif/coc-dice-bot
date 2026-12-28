# Who may write what

This page is for someone whose change writes a hero's values, a roll, a stored question or a sheet
change, and who needs to know which function to go through, which test will object, and where the
transaction begins and ends.

The short rules in [`docs/ARCHITECTURE.md`](../ARCHITECTURE.md) still hold:
[roll outcomes](../ARCHITECTURE.md#roll-outcomes), [taking a hit](../ARCHITECTURE.md#taking-a-hit),
[questions awaiting an answer](../ARCHITECTURE.md#questions-awaiting-an-answer) and
[announcing finished sheet changes](../ARCHITECTURE.md#announcing-finished-sheet-changes). This page
says how far the code keeps them. One check traced end to end, with its writes, is in
[a-check](a-check.md).

## The writers

Use `cocbot/db/repo_investigators.py` for identity, sheet and selection writes.
The old names `investigators` and `active_investigators` are read views.
`cocbot/db/repo_investigators.py::write_resources` handles the guarded updates in play.
Call it from the existing rule path so the checks, History and announcements stay together.
Sheet edits and creation still use the general sheet writer.

Explicit selection from the command or editor uses `cocbot/characters/journal.py::select`.
It includes the displaced hero in the same request. Other writes keep their service transaction.
Triggers advance `characters.revision` on identity, sheet, selection and child writes.
Only `cocbot/characters/collection.py::touch` advances `coc_sheets.rev` for open screens.
A Keeper’s HP adjustment leaves that editor revision alone, so an open gear edit can still save.
Campaign balance changes alone leave those screens usable.

The collection's 25-hero limit is checked before taking the write lock. Two simultaneous
creates or copies at 24 can both pass and leave 26. The database enforces live name
uniqueness independently of that count.

For edits across both tables, `cocbot/db/repo_investigators.py::update` keeps a single
savepoint. Bio writes the name first so all notices use the new name. A rename with an
archive writes the status first and stays silent. Draft age undo and ruleset switches
also stay silent. Before allowing any other combination, check the order and values
of the notices against a single edit of the original sheet.

| What | The writer | Guard test |
|------|-----------|------------|
| Hit points (`coc_sheets.hp_current`) | `cocbot/campaigns/hits.py::apply`. `cocbot/campaigns/hits.py::change` and `cocbot/campaigns/hits.py::sheet_update` call it. Use `cocbot/campaigns/hits.py::plan` for a preview or a question. `apply` raises if it is not inside a write transaction | `tests/test_hp_writer.py` |
| Magic points (`mp_current`) | **No single writer.** In a campaign most writes go through `cocbot/campaigns/changes.py::CampaignChanges._set_value` (for example `cocbot/campaigns/quick_adjust.py::keeper_adjust`). On a personal sheet they go through `cocbot/db/repo_investigators.py::update`, either from a sheet edit (`cocbot/characters/characteristics.py::Characteristics.set_resources`, which ends in `hits.sheet_update`) or directly (a psychic power's cost in `cocbot/pulp/psychic.py`) | none |
| Sanity (`san_current`) | **No single writer.** `CampaignService._set_value` writes it in a campaign and then runs `cocbot/campaigns/hardened.py::after_change`. Others call `repo_investigators.update` directly, which skips that step: `cocbot/campaigns/belief.py::convert`, `cocbot/campaigns/keeper_talents.py::revert`, `cocbot/characters/experience.py`, `cocbot/characters/service.py::InvestigatorService._set_skill`, `cocbot/pulp/hero_creation.py::HeroCreation._finish`, `cocbot/rolls/improvement.py::develop`. `cocbot/pulp/service.py::PulpService._apply` calls `write_resources` on a personal sheet | none |
| Luck (`coc_sheets.luck`) | The following rule paths share `write_resources` for play. Payments check the quoted balance. See `cocbot/rolls/service.py::RollService.adjust` (personal sheet), `cocbot/campaigns/changes.py::CampaignChanges.spend_luck_in_tx` (a Luck spend on a campaign roll), `cocbot/campaigns/changes.py::CampaignChanges.pulp_change_in_tx` and `PulpService._apply` (Pulp spends; each records a `pulp_events` row), `cocbot/rolls/opposed.py::spend_tie_luck`, `cocbot/combat_attacks.py::give_back_heavy_hitter`, `CampaignService._set_value` (Keeper adjustments), and `repo_investigators.update` from a sheet edit | none |
| Conditions (`campaign_conditions`, `carried_marks`) | **No single writer.** `campaign_conditions` rows are added, removed or relabelled by SQL under `cocbot/`, among them `cocbot/campaigns/roster.py::CampaignRoster._insert_condition` and `cocbot/campaigns/roster.py::CampaignRoster.remove_condition`, `cocbot/pulp/states.py::_add` and `cocbot/pulp/states.py::_remove`, `cocbot/pulp/states_std.py::_add`, `cocbot/campaigns/hardened.py::add`, `cocbot/pulp/amnesia.py::suspend`, `cocbot/campaigns/sanity_day.py::_set`, `cocbot/campaigns/sanity_revert.py::_withdraw`, and `cocbot/campaigns/carried.py`; `carried_marks` (a personal sheet's marks) has writers of its own. `grep -rnE "campaign_conditions\|carried_marks" cocbot` finds them all | `tests/test_sheet_outbox.py` checks only that every change is recorded for the sheet announcer, not who makes it |
| Roll message addresses (`posts`) | `engine/table/results.py::note_post` in its own transaction after the public send. The same transaction mirrors the address to mutable legacy columns. After a rollback, `engine/storage/migrate.py::reconcile_posts` imports missing rows at startup. Permanent readings stay unchanged. | `tools/owners.py`, `tests/test_migrations.py` |
| Public copies of concealed rolls (`posts`) | `engine/table/results.py::note_reveal` records the sent message for the Call of Cthulhu waiting list. Imperium Maledictum commits the channel with an empty message ID before sending. That row makes the result public by number even if delivery fails. **Post again** sends another copy without changing the row. | `tests/test_keeper_concealed_checks.py`, `tools/proof/cases/im_campaign.py::secret_interrupted` |
| Roll verdicts (`rolls`, `roll_events` views) | `cocbot/rolls/service.py::RollService.roll_check` and `cocbot/rolls/service.py::RollService.insert_replacement` write readings. Both Luck paths use `cocbot/rolls/service.py::RollService.adjust`. Use `engine/table/test_sets.py::run_set` around a whole volley, contest or change with its settlement. The runner checks eligibility through `cocbot/rolls/service.py::may_change`, pairs the price with one version and reads back the result. Readers use `cocbot/rolls/outcome.py::outcome`. | `tools/owners.py`, `tests/test_rolls.py`, `tests/test_roll_outcome.py` |
| Sanity losses and psychic costs | `cocbot/db/roll_details.py` writes `coc_sanity_losses` and `coc_psychic_costs` inside the caller's transaction. Use `coc_roll_details` to read a roll with both fields. Closing costs returns the rolls whose questions must close in the same transaction. | `tools/owners.py` |
| Stored questions (`question_records`) | Read `questions`. `cocbot/campaigns/questions.py::ask` supplies the snapshot and `cocbot/campaigns/questions.py::answering` checks the subject and audience. Route game writes through `cocbot/db/question_records.py`, including post delivery, revisions, expiry, group answers and campaign end. Only `engine/storage/questions.py` writes the table. The runner uses its conditional `finish` on a stale refusal and `engine/storage/questions.py::successor` for a replacement in that same transaction. The shared confirmation's own kind, `confirm`, is written only through `engine/table/prompts.py`. The shared decision post (`engine/discord/decisions.py`) settles a moved kind's row with `engine/storage/questions.py::finish` in the transaction that writes its answer (the runner's, when the kind names its action). | `tools/owners.py`, `tests/test_questions.py` (Discord classes) |
| The sheet outbox (`sheet_outbox`) | Rows are written only by the SQL function `sheet_write`, which `cocbot/db/sheet_outbox.py::install` registers on every connection and the sheet triggers call. `sheet_event`, also from `install`, links a History event to its row. Delivery state is changed only by `cocbot/db/sheet_outbox.py::mark`. Old rows are removed by `engine/storage/requests.py::prune` | `tests/test_sheet_outbox.py` |

Where there is no single writer, a new write follows the writer nearest to it in kind, and in a
campaign logs a History event with `engine/table/roster.py::CampaignRoster.log_event`. A new sheet
table or column also needs a trigger: see the sheet outbox test below.

Imperium Maledictum writes every sheet change through `imbot/changes.py::make_change`, inside the journal's
transaction, and raises `characters.revision` on each. Conditions there have two writers:
`imbot/wound_changes.py::_apply_condition` and its neighbours, and `imbot/gear_changes.py::settle`, which owns
only the `im_conditions.load` flag: it adds an encumbrance condition at grade 1 with the flag at 1, sets it to 2 on
one already there, and on release removes a 1 and clears a 2. Every other writer of a condition the load alone
holds (gaining it again, raising it, editing it) turns its 1 into a 2. A condition the
load holds cannot be removed or renamed by hand (`imbot/wound_changes.py::uncondition`). An attack's own write
takes the attacker's rounds, charge or grenade (`imbot/attack_changes.py::_fire`); an Apply writes the Wounds,
Critical Wounds and conditions through `imbot/wound_changes.py::take_hit` and `_apply_condition`, the armour's wear,
a shield's loss and a field's collapse on the one record it lands on (`imbot/attack_apply.py::apply`, the same
writes the post runs in a rolled-back savepoint to show the pending result); a combatant card's values only in `imbot/combatants.py`. Weapons, armour and gear rows are written only by `imbot/gear_changes.py`.

`imbot/changes.py::_experience` handles `xp_award`, `xp_manual`, the `spend` form, a talent taken from the section's
list or its `xp_talent` form (`imbot/talent_changes.py::buy`) and the `refund` row action on the
`details` page's `xp` section. The shared confirmation checks the quoted target, row, price and balance
again under the write lock. The ordinary sheet writers apply the value and its consequences.
`imbot/experience.py::record` saves the balances, numbered log entry, revision and one journal event
(`xp_award`, `xp_manual`, `xp_spend` or `xp_refund`) in that transaction. Copies keep the original event ids.
Refunding a copy of a purchase leaves the source event alone. A talent bought in play has its taking, grants and their effects as lines of that same event
(`imbot/talent_changes.py::take` with `event=False`), which is how the log tells it from a guided-creation purchase,
and its Take back removes them through `imbot/talent_changes.py::give_back` in the refund's event. `give_back` acts
only on the taking that purchase's event added (`imbot/talent_purchases.py::takings`) and checks again under the lock,
with the same read-only check the XP log greys its row by (`imbot/talent_purchases.py::blocked`).

### Roll storage boundaries

- A concealed check loses its History marker if someone deletes the campaign by hand before conversion. It imports as private.
- Old dangling hero and campaign numbers on rolls no longer appear in `PRAGMA foreign_key_check`. Deleting a hero or campaign by hand clears the link even with foreign keys off.
- Read contests through `engine/table/results.py::position`. The game's `cocbot/rolls/opposed.py::answered` supplies the verdict and keeps each side's failure status. The locked invitation in `engine/table/test_sets.py::TestSet.invitation` grants one public answer by the respondent with the sheet or typed value selected under that lock. The offer runner checks a paid adjustment against the side it changes and includes the contest in its receipt. Both writes check the pairings before commit so they cannot change a different contest.
- `tests.created_at` and `test_versions.created_at` hold UTC text for CoC and integers for IM.
- `engine/table/test_sets.py` uses `time.time()` for journal seconds and SQLite for the timestamps shown in play. Replay sets both clocks to the same instant.

## What the guard tests enforce

These checks scan the source or the schema. None of them proves that a callback behaves correctly.

`tools/selfcheck.py` and CI run `tools/owners.py` over the checkout.
`tests/test_transaction_writers.py` keeps a small failing example. The tool checks literal SQL in
`cocbot/` and `apps/discord_bot/` for writes to the two roll detail tables outside
`cocbot/db/roll_details.py`. It also checks the writers of tests, versions, contests
and payments across the game, scripts and engine. The five campaign tables have one writer,
`engine/storage/campaigns.py`. It cannot follow table names assembled at run time.

**`tests/test_hp_writer.py`** parses every `.py` file under `apps/`, `cocbot/`, `engine/`, `scripts/` and `data/`
(migrations under `data/sql/` are skipped) and fails on anything that looks like a write of
`hp_current`. That means a SQL string that assigns it or inserts it into `coc_sheets`, a dict key, a
subscript or attribute assignment, a `hp_current=` keyword, a `setattr`, `COLUMNS["hp"]`, or
`_set_value(…, …, "hp")`. It also follows a local name bound to `"hp_current"` inside one function. It
cannot follow the key through mappings, helpers or SQL built at run time. The failure says to use
`cocbot.campaigns.hits.apply`. Its exceptions:

- whole files: `cocbot/campaigns/hits.py` (the writer), `cocbot/campaigns/creation.py`,
  `cocbot/export/sheet_import.py` (creating or importing a sheet is not
  play);
- the four methods excluded from the scan are `_switch_plan` and `_finalize` in
  `cocbot/characters/service.py`, `cocbot/characters/collection.py::Collection.copy` and
  `cocbot/characters/characteristics.py::Characteristics._set_resources`. The last builds a
  mapping. Its caller `set_resources` checks `refuse_if_playing` before writing through
  `InvestigatorService._write` and `hits.sheet_update`.
- in `cocbot/db/repo_investigators.py`, the keyword `hp_current=row["hp_current"]`, which only reads a row
  into the dataclass.

`CampaignService._set_value` also refuses `"hp"` at run time, with a `ValueError`.

**`tests/test_roll_outcome.py`** fails when any file under `apps/`, `cocbot/`, `engine/`, `scripts/` or `data/` reads
one of `met`, `effective_level`, `succeeded`, `headline` or `natural_met`. It looks for an attribute, a
literal subscript, a `getattr` with a literal name, or importing `succeeded` from a module ending in
`augment`. The failure says to use `cocbot.rolls.outcome.outcome(roll)`. The only exceptions are
`cocbot/rolls/service.py` (it stores the levels, and `Roll.met` and `Roll.headline` call `outcome`) and
`cocbot/rolls/outcome.py`. It checks reads, not writes: an `UPDATE rolls SET effective_level` in a string is
not seen. It cannot see a verdict rebuilt from the dice, the target or the natural level.

**`tests/test_questions.py`** collects every class under `apps/discord_bot/` and `engine/discord/`. A class with a discord.py
`View` or `Modal` among its bases (directly or through other classes in the folder) must also have a base
that descends from `apps/discord_bot/posts/questions.py::Question`, for example `QuestionView`, `QuestionModal`
or `Decision`, unless it is listed in `EXCEPTIONS`. The listed classes do not settle game state, or they
forward to a question on another view. `EXCEPTIONS` is keyed by the file's name without `.py`, not its
path, and lists class names separated by spaces. It holds 36 files and 82 classes, for example
`"sheet_and_check": "PostConcealedView"`, `"contests": "AnswerForm Invitation"`, `"contest": "Contest"`,
`"party_views": "ReadoutView LossModal AwardModal"`, `"question_recovery": "Offers Pages"` and
`"announcer": "View Modal"` (the bases themselves). Moving or renaming an exempt class means editing this
table. The test cannot tell whether a callback actually uses `answering`, and it does not see bases
attached at run time or under another name.

**`tests/test_sheet_outbox.py`**, first test (`test_sheet_writes_have_triggers`): on a freshly built
database, every table whose name starts with `investigator`, plus `coc_sheets`, `characters`, `campaign_conditions` and
`carried_marks`, must have triggers named `sheet_<table>_<INSERT|UPDATE|DELETE>` (only `UPDATE` for
`coc_sheets` and the name and variant of `characters`) that call `sheet_write(` and pass every column of the table outside the exception lists below: as `NEW.<column>` for an
insert, `OLD.<column>` for a delete, and both for an update.
It has three exception lists:

- tables left out: `investigator_quick_values`, `investigator_occupation_picks` and
  `investigator_skill_points`, which only drafts use;
- columns of creation input that may be missing from a trigger: `creation_step`,
  `creation_campaign_id`, `creation_validated`, `skill_point_stat`, `creation_talents`, `core_pending`,
  `char_rolls`, `creation_notes`, `experience_package`, `experience_json`, `experience_san`, `age_band`,
  `imported_sheet`, `quick_skills`, `occupation_id`;
- bookkeeping columns: `investigator_id`, `owner_user_id`, `status`, `status_before_archive`,
  `created_at`, `campaign_id`, `from_campaign_id`, `added_by`, `removed_by`, `state_source`, `carried`,
  `carried_at`, `detail`, `added_at`, `updated_at`, `archived_at`, `rev`, `source`,
  `roll_id`, `kind`.

A failure lists where the missing column appears in the code. The other two tests in the file drive
real handlers and check delivery: a skill edit inside and outside a campaign, then a slash command, a
button, a select and a form each posting their change, retry after a crash, late delivery by the
start-up sweep, private and quiet changes, and a private roll whose Luck change is still announced.

## Where transactions begin and end

Read backstory, money and weapons with `cocbot/characters/sheet_values.py::load` and
`cocbot/characters/sheet_values.py::money_for`. For skills, `cocbot/characters/sheet_values.py::skill_values`
uses `cocbot/characters/skill_bases.py::skill_bases` for any value the player has not set.
Write through `cocbot/characters/sheet_edit.py::SheetRestService`. Its backstory and key connection
edits use `cocbot/characters/sheet_log.py::log_sheet_change` in the same transaction.

Use `engine/storage/one_tx.py::one_tx` around a writer. It takes the write lock on an idle
connection. Inside any transaction, even on a plain connection, it opens a savepoint and releases
only that savepoint on success. An exception undoes the block. Use `dry=True` for a deferred preview that always rolls back, or call
`discard()` on the yielded connection to abandon a no-op. `tools/transaction_writers.py` checks
the game and Discord code and the engine's campaign writers for direct transaction control. It recognizes literal SQL and simple
bindings. Review dynamic SQL and indirect calls by hand. Never await inside a writer.

A normal exit from an owned `get_conn` block with a transaction still open raises an error.
Never catch a database error from a bare statement and continue writing. SQLite may have rolled
back the whole transaction. A raw connection or an existing cursor can silently start another
one, bypassing the checks on `Shared`. To recover from an optional write, put it in a nested
`one_tx` and catch the error outside that block so the helper can verify the undo first.
Losing a savepoint or the transaction aborts the owner. For example, a failed refund with a clean
undo leaves the Luck spend in place. Finish attempts a separate archive copy after saving the
ready sheet. Even inside a stored answer, an ordinary copy failure now removes the entire
incomplete copy and keeps the ready sheet and answer. A transaction loss undoes both.
Choosing a draft's current occupation inside an outer block no longer advances the sheet revision.
If judgement fails on a check without a supplied transaction, a new specialization now rolls back too. No caller uses that path.

A standalone sheet edit finishes before it reloads the sheet for the reply. Reads used to
calculate changes or write History stay inside. See [one check](a-check.md) for the independent
steps of a roll, including naming a skill, storing the roll and settling follow-ups.

For a journal action, `engine/table/actions.py::run` owns the transaction and checks for a
receipt before it calls the game. A confirmed request also closes the stored question it answered, in that same
transaction with its receipt (`engine/table/prompts.py::settle_in`), and a Confirm whose terms changed closes its
question as replaced there (`engine/table/prompts.py::replace_in`): if either fails, nothing of the request is saved.
Besides its own receipt, a request can write two others for a pending confirmation, each under the lock and found
by `engine/table/receipts.py::answered`: a Cancel's (`engine/table/prompts.py::cancel`, with the question's close),
and a `replaced` one for a question asked again with new terms, inside the runner (`engine/table/prompts.py::replace_in`)
or, for a roll's offer asked anew, in a transaction of its own (`engine/table/prompts.py::replace`). A game can return an `engine/table/permits.py::EventScope`
from its `event_scope` callback, including for tests and offers. Resolve the affected sheets
and prices from the callback's reader. Campaign actions require a scope. Set its `may` to
declare the audience for the acting record. The runner checks the specific offer or contest
separately. Keep game eligibility checks in the writer. Each `EventPermit` covers one event,
with any payment on the payer's own sheet. A scoped journal write needs one entry in
`versions` per new test version. A `TestPermit` covers a fresh test (optionally replacing
a particular test) or the exact next version of an existing test. Empty grants allow no
versions. The journal checks rows under the action's request ID. A scoped writer cannot
open an independent `TestSet`, which would have a separate request and receipt. A child
test is distinct from a replacement. The permanent CoC writer joins the granted set for Push
and for a paid change to the original reading. The latter needs one payment for that exact
version. A campaign payment links to the History event from the same transaction. The
journal checks the actual change against the quoted price and the payer's balances.
The optional `check_set` callback compares the saved readings with the locked parent and any
contingent resistance. When a successful Push settles a positive hit through Resist, its
linked resistance reading is mandatory. A mismatch rolls back the whole answer.
A hidden roll's Tick uses quiet
sheet delivery. A private detail for a public roll still announces a tick to the channel.

A host can call `engine/table/receipts.py::schedule` inside the enclosing transaction to save
the posts still owed. Only that temporary delivery field changes on acknowledgement. The result,
request identity and saved test numbers stay fixed. Recovery never runs the writer again.
A public Push reserves its current interaction's sheet lines as quiet inside that transaction.
The child claims the attached lines after sending. Overflow returns to the ordinary announcer.
After an interruption recovery does not repeat the child’s sheet announcement.
Keep eligibility checks in the service, including whether the investigator is still in play.

Include extra sheets in `characters` when only the game's tables change for them. Every
required or optional price protects its balance, even when the charge is skipped. List keys
in an event's `adjusts` to allow separate changes on its lines. Games must use the journal
API. Direct SQL and triggers inserting journal rows are outside the contract.

An invitation must be answered in its original channel. Other offers follow `offer_channel`.
A priced owner offer on a test needs both the original roller and current owner to be the
presser. The runner resolves a press by audience independently of the list drawn for that
viewer. A refusal can carry a current reading only when all sides are public. Ask the game
for the viewer's projection when drawing. Omit `Answer.choice` on invitations and offers
with no field. An unused or malformed choice can be refused before receipt lookup.

Supply a unique request ID, such as the Discord interaction ID.
The runner looks up receipts by that ID alone. Reuse the ID only on redelivery of
the same press. If one interaction needs two runner calls, give each a distinct,
repeatable ID. Rebuild a selection reply from the current choices and check target.

To close a stale question on refusal, name it in the scope and return a refused outcome
with `close_question` set to that number before writing anything. The runner marks the open
question stale and saves a receipt that returns the same refusal on retry. It rejects extra
changes, including trigger writes. Other refusals roll back the entire action.

- **Campaign actions.** `engine/table/campaign_actions.py::perform` runs joins, invitations,
  approvals and damage application. `engine/discord/campaign_screen.py::press` uses the character
  field from `apps/discord_bot/keeper/campaign_hooks.py::CampaignScreen`. `cocbot/campaigns/journal.py`
  supplies the scope. A stored answer uses `Game.campaign_answering` on the locked connection.
  `engine/discord/campaign_requests.py::Denial` uses that transaction directly for Confirm and Cancel.
  Leave, remove and end use `engine/discord/decisions.py` to call the same runner. The runner takes
  the lock before resolving the affected characters and the actor's role. It
  commits the receipt with the game writes and the stored answer. A failed
  premise asks the runner to mark only the stale question. Other refusals roll
  back. Use `engine/storage/campaigns.py` for all writes to the five campaign
  records, including when a service owns the outer transaction.
  - Equal times use user ID for requests and members within a role, and first talent spend event ID for payment reminders.
  - If an old join race left a hero active in two open campaigns, a sheet edit goes to the latest membership. A tie sends History to the lowest campaign number.
  - Direct SQL can report different constraint names and a trigger can abort even with `OR IGNORE`. No campaign writer relies on either.
  - The lock serializes joins and invites. Redelivery checks the saved receipt before calling a writer.
  - `engine/table/roster.py::CampaignRoster` owns the service transaction. Its game subclass
    `cocbot/campaigns/roster.py::CampaignRoster` supplies the sheet and profile steps. Creation saves
    the initial profile before `created` and records the first game day before any channel link.
    Changing rules updates the creation log setting before saving a profile, then applies condition
    changes after the rules event.
  - Join and approval check eligibility before changing the sheet revision. Activation advances the
    revision, writes the person and cast, then reads the previous stay and builds the History reason.
    After `join`, the game handles zero Sanity, reconciles existing states, applies carried marks,
    checks Mythos Hardened and prepares rejoin offers, in that order. The previous stay and offers
    each have their own savepoint. A failure in either step rolls back that step alone.
  - Leaving or removing takes carried marks before advancing the sheet revision and releasing
    the cast. Then the service closes membership and logs the departure. `engine/table/lifecycle.py::end`
    processes players by membership update time and user ID, unlinks each channel in link order,
    logs the end, archives the record and retires other open questions.
- **Answering a stored question.** `cocbot/campaigns/questions.py::answering` is `one_tx` plus the
  question's checks before the yield and `finish` after it. `apps/discord_bot/posts/questions.py::Question.answering`
  wraps it and also installs `engine/storage/connection.py::using_connection`, so any helper in the block that
  calls `get_conn` for the same database gets the transaction's connection instead of a new one. Send
  to Discord only after the block has closed.
  - Premise checks read only. A check that writes before refusing turns the refusal into an error and rolls back the press.
  - If someone disabled the old `CHECK` and stored an invalid question status, migration 104 stops and leaves the database unchanged.
  - Direct SQL constraint errors can name `question_records` where they named `questions`. No game writer reaches those errors.
- **Writers that join the caller's transaction.** Some functions write without opening or committing:
  `RollService.roll_check(commit=False)`, `CampaignService.record_roll(commit=False)`,
  `CampaignService.spend_luck_in_tx`, `CampaignService.pulp_change_in_tx`, `CampaignService._set_value`,
  `CampaignService.log_event`, `cocbot/campaigns/questions.py::ask`, and `hits.apply`, which raises
  `RuntimeError` when no write transaction is open.
- **Reports.** `engine/discord/report.py::file` uses two blocks so that a failure to make the
  shareable file (the game's `snapshot`) can leave the private report (its `save`) intact.

The sheet outbox rows are written by triggers on whatever connection makes the change, so they commit or
roll back with it. Every connection must come from `engine/storage/connection.py::connect` (through `get_conn`),
which registers `sheet_write` and `sheet_event`. A plain `sqlite3` connection fails on a sheet write.

### History and delivery limits

- In hand-edited CoC data, a line claimed by two reversals with no back-link reads as reverted after migration 103. The lower reversal number wins.
- In the second game, a manual `INSERT OR REPLACE` of a reversed event drops its reversal row.
- Deleting a campaign by hand now removes its quiet lines too. A separate quiet mark used to block deletion.
- The upgrade drops a quiet mark whose line is missing. Enforced foreign keys prevent such marks.
- Direct writes face stricter guards. Duplicate reversal membership (also possible in a race outside the press lock) reports `event_reversals is append-only`, and reusing a line number reports `campaign events are append-only`.
- If Discord accepts a delivery but saving its acknowledgement fails, a retry can send the same message twice.
- The migration check precedes ledger inserts and does not cover triggers added by hand to `schema_migrations`.
