# Comparing offline games

Use the same copy of these tools for both checkouts. Each invocation starts a new
interpreter. The recorder imports the reference scripts from the tools checkout
and loads the game and its test fixtures from TREE. The player uses the offline
client and fixtures, without executing any scenario function. No token, Discord
connection, deployed database or local settings are needed.

Run with the game's test dependencies and CPython 3.12 or newer (the recorder
uses sys.monitoring). The original reference uses b972a44, Python 3.12.15,
discord.py 2.7.1 and SQLite 3.53.1. Keep the reference checkout and environment,
including the fixture modules, alongside the version of the tools that produced
the tape. The header checks versions and registration, including permissions,
plus fingerprints of the original and neutral text catalogues.

```
python tools/proof/inventory.py TREE .replay/inventory.json
python tools/proof/tape.py TREE .replay/reference.gz
python tools/proof/play.py TREE .replay/reference.gz
python tools/proof/coverage.py .replay/inventory.json .replay/reference.gz --out .replay/coverage.json.gz
python tools/proof/balances.py .replay/reference.gz
```

The recorder creates the output exclusively. Keep the reference intact. Record
additional cases from the reference checkout in new files with unique scenario
names. Give coverage all the files. Use `--only A.post.,C.skill.` to select
prefixes on either side. A filtered run checks just that subset.

## Record the full reference

Run `python -W ignore tools/proof/record_all.py . .replay/reference`
from the repository root with a fresh output directory. The runner discovers
all cases, records and plays bounded parts, verifies the joined scenario
list, reports coverage, audits balances and replays with higher row numbers.
See [record_all.md](record_all.md) for exclusions, logs and independent checks.

## Adding a family

Copy [cases/language.py](cases/language.py) to a fresh lowercase filename
under `tools/proof/cases/`. Each builder owns one module. Use letters,
digits and underscores, starting with a letter. There is no central list.
The recorder loads these modules in filename order after A–R. Playback never
loads the case modules.

Write an async function taking the offline game `g`. In `register(add)`, call
`add("suffix", function, *args, std=False, zh=False)` once per independent
case. The recorder prepends the filename stem and a dot. Duplicate names
fail even on a filtered recording. Give variants distinct suffixes. The
defaults select Pulp and English. Set `std=True` for standard 7e and
`zh=True` for Chinese. Both sheets and restart recovery are available.

Use the trailing dot to record exactly one module. The following commands
assume an existing baseline tape and a fresh output name for the added cases.

```
python tools/proof/tape.py TREE .replay/language.gz --only language.
python tools/proof/play.py TREE .replay/language.gz
python tools/proof/coverage.py .replay/inventory.json .replay/reference.gz .replay/language.gz --out .replay/combined.json.gz
```

Use the same reference version for additions and its inventory. Keep each
builder's tape separate. Coverage rejects any scenario appearing twice.

* Use `g.cmd("campaign info")` for the hero. Pass `who="peer"`, `"third"`,
  `g.r.K` (Keeper), `g.r.A` (assistant) or a test user ID to act as someone
  else. Use `g.keep("panel")` for Keeper commands. Campaign roles come from
  the game. Try `await g.cmd("keeper panel", who="hero")` for a refusal.
  `g.permissions("hero", manage_channels=False)` sets the actor's Discord
  flags from an empty set. The harness runs command checks locally.
  Pass `busy=True` to hold a competing database write lock during a
  command, for example to test the retry advice from `/report`.
* Use `g.skill("Spot Hidden", 65)`, `g.talent("keen_vision")` or the existing
  fixture helpers in `g.r` before an interaction. Drive dice with
  `await g.check("Spot Hidden", 41)` or supply `feed=(1, 4)` to an action.
  Use `g.r.play.choice("zh")` for a fixed command choice.
* `hits = await g.autocomplete("character view", "investigator", "Ad")`
  records ordered suggestions, including an empty list. Pass additional
  options by keyword to model partially filled commands. Use a returned
  selection directly, e.g. `await g.cmd("character view", hits[0])`.
  Playback resolves that position from the candidate's own response.
* Save a command's result as `posts`. Use `await g.press(posts, "confirm_button")`,
  `await g.option(posts, "pick", index=0)` or `await g.submit(form, hp="-1")`.
  For a multi-select use a tuple of positions such as `index=(0, 2)`.
  In form answers use `g.form_choice(form, 2, 1)` for the second option
  of field 2. Positions start at zero.
  Use `await g.again("peer")` immediately after a press or submission to
  replay the same answer as a second person in a separate step. Exercise
  the reverse order in a separate case. These actions are sequential.
* `g.at(thread_id, "public_thread", parent=forum_id)` sets the location until
  the next `g.at(...)`. For a forum target use
  `await g.keep("channel", True, target=g.channel(forum_id, "forum"))`.
  Channel IDs here are synthetic Discord IDs. `await g.restart()` replaces
  the client. `await g.restart(posts, "confirm_button", who="hero")`
  also dispatches an old control.

Never hardcode storage row numbers, custom IDs or hidden option values.
Never share mutable state across cases, read or write SQL in a case, or
depend on another case running first. Keep registration free of side effects.
Every case must make an interaction, including after its last fixture change.

For a bounded process, run consecutive ranges one at a time with `--skip N
--limit K` on tape.py. Check each process's final counts. Play
each file separately or use `python tools/proof/join.py OUT.gz PART1.gz
PART2.gz ...` in recording order. Join checks the common headers, seeds and
scenario boundaries, rejects repeat names and recalculates cumulative counts.
A trailer detects incomplete files. For a full set also run
`record_all.py TREE --check OUT.gz` to detect an omitted part or family.

## Format and interpretation

* Each gzip line is a compact UTF-8 JSON object. The header is followed by
  shared starting states, scenario descriptions, steps, scenario ends and a
  final count. English starts with both tables. Chinese has separate seeds for
  the two sets of players. Every scenario starts from a fresh database copy.
* Steps advance one second. The input identifies the actor, guild, channel,
  preconditions and supplied dice. The draw trace includes bounds. A command
  uses registered option names. A click uses the original post edition,
  zero-based position, type and caption. A selection adds the option position
  and label. A submission uses the form title and labelled field positions.
  The live component supplies its own internal value or restart identifier.
* Messages are in delivery order. Edits carry the resulting post. Output
  includes audience, allowed mentions and tags, attachment name, byte
  count and SHA-256, embeds and Discord component descriptors stripped of internal ids.
  Report generation uses a fixed checkout revision. For report text files
  the size and hash use UTF-8 after replacing record numbers with handles.
  Posted editions remain addressable for repeated and expired actions.
* Facts are a map of replacements since the previous step. A null entry
  removes a fact. An absent entry retains the previous value. History and
  waiting lists retain order. Links to keyed facts use typed handles. The
  recorder resolves compound receipts in memory. Older tapes also included
  a number index which the reader still understands. Numbers inside free
  text are rewritten only in identified
  reference contexts. New message formats and snapshot shapes need review.
* The original adjustment flow includes a confirmation inside one recorded
  interaction. The reference's exhausted psychic prompt ends with an explicit
  inspection of the preceding post. All other missing controls fail the run.
  A missing input on playback ends that scenario and reports the exact step.
* The database adapter checks the approved schema, including
  catalogues and preferences. On each step it compares original cells and
  keys with the previous read and requires a corresponding change to the
  mapped fact. SQLite internals, the migration ledger and the legacy
  import timestamp have no game meaning here. The immutable seed supplies
  unchanged catalogue rows. A SQLite authorizer watches writes on the game
  connections. Once a catalogue is touched it is reread through the end of
  the scenario, including repeated executions of a prepared statement.
* When `question_records` is present, the reader checks its key and all columns,
  then assigns the original decision fields in place. It reads the physical
  links for character, test, object and episode as investigator, roll, damage
  and bout. The `questions` view is checked separately. This mapping composes
  with the sheet, roll and campaign layouts.
* The reader uses SQLite read-only mode on disk. Shared memory requires the
  same URI as the game, with query-only mode, an allowlist of read operations
  and a total-changes check. Stored values and derived points use direct SQL
  and separate arithmetic. Ordered lists, eligibility and several counters
  use game queries so changes to their behavior are observable. The balance
  checker reads the displayed resources, characteristics, adjustment receipts,
  natural rolls and targets. It checks an old receipt against its original
  state when the post is edited. An adjustment receipt can show the maximum
  from before or after the same step. The audit identifies which one when
  they differ and verifies both endpoints of a printed maximum change.
  The current total must match the resulting sheet. Playback still compares
  the exact wording and numbers. Other prose, dice expressions and arbitrary
  user text are compared literally after reference substitution.
* Coverage gives each entry a map from observation to scenario to step numbers,
  or NONE. A seed alone earns no hit. Supplied options exclude null defaults.
  Site names use the module, enclosing definitions and assigned name where
  available, with an ordinal for repeated sites. Factory calls and decorated
  controls count. Modal base classes are included conservatively. An offered
  control can be shown without ever being exercised. The "shown, never used"
  list marks sites whose targets remain unproven. Even at a used site,
  unselected menu choices may point at the wrong target. A separate list
  groups posted choices by menu caption, position and option label across
  scenarios, so identical captions on distinct posts can share credit.
  Recovery means that a
  retry produced controls. A warning accompanying an observed exception is
  counted separately from the exception alone.
* The inventory reads each table's event kinds from where the schema limits
  them: a CHECK list, or for roll payments the one trigger on `payments`
  that refuses any other `NEW.kind`. It checks that every listed SQL writer
  still writes its table, that the old names are views, and that History
  lines reach the engine only through the two scanned writers. A missing
  list, table or writer stops it. Every engine exception counts as a refusal.
* Some refusals return text directly. The inventory keeps the whole text
  vocabulary as a conservative second index alongside exception families.
  The guards attribute flags direct references in raises and refusal helpers.
  A render hit establishes that formatting ran, without establishing that
  every branch or translation reached a player. Missing catalogue lookups
  produce a coverage warning with the first step and the number of affected
  steps. They earn no render credit. Static references prioritize
  missing entries where available. They do not measure traffic.

## Reviewing differences

The default intended.jsonl is empty. Pass a separate owner-approved file with
`--intended FILE`. Copy individual scalar differences, one JSON object per line.
For an addition or removal, use exactly `{"missing":true}` on the absent
side and the complete value on the other, including any nested fields.
The required keys are scenario, step, actor, language, field, occurrence,
before and after. The field is a JSON Pointer with list indices moved into
occurrence as one-based positions from outermost to innermost. For instance,
`/messages/controls/style` with `[2,1]` identifies the first control of
the second message. Only message and fact fields qualify. A duplicate,
unconsumed entry, different value or additional occurrence fails the run.
Keep the cumulative list for review. Registration, inputs, dice and failed
interactions cannot be excused with this file.

The header includes registered checks and installed blank sheet filenames.
The proof never opens those blanks. Different sets of blanks stop playback.
Both spellings of the checkout path become `<source>`. Uploaded files are
compared by name, size and SHA-256. Posts include delivery flags and view
timeouts. The recorder checks common Discord size and layout limits and
requires unique component IDs within a view. Real-time expiry and timeout
callbacks are outside this test. The offline restart recreates the
client in one interpreter. Concurrent connections racing, an actual process
restart, platform delivery failures and unexercised commands need their own
cases before relying on those paths.

## Playing across storage changes

Use `play.py TREE TAPE.gz --skip N --limit COUNT` to run a bounded range
in tape order. The same options work with `renumber.py`. Both compare the
header in every process. Count identical registration differences once per
tape. A header change still makes each affected invocation exit nonzero.

The fixture database selects a closed declaration in `schema_coc.py`.
When `payments` is present, `roll_records.py` reconstructs the roll and spend
facts from tests, versions, contests and payments. It checks each set receipt
and matches each personal event to a spend, including both balances. An
unmatched event, reading, contest side, payment or receipt fails the read.
For the first journal schema, both players check all reference seeds and
step deltas for retired data, even outside the selected range. A retired
row or a value other than null or integer zero stops playback. Every seed
and step on the candidate must keep unused tables empty and metadata stable.
The offline client loads the generation on startup and restart. It checks
serialized IDs at publication and uses the posted key on retries. IDs stay
out of the visible comparison.

The physical tables select the layout. `SHEETS_WITH_DETAILS` includes the sheet
and roll splits. `CAMPAIGNS_WITH_DETAILS` adds the five shared campaign tables.
On older files, temporary aliases on the reader connection support current game
queries. The physical inventory and unused-table checks still inspect `main`.

For the layout with separate roll details, the reader reconstructs the original
roll from the three physical tables in roll number order. Each optional row
supplies its JSON cell by roll number. Missing rows give null. The reader rejects
orphan, duplicate and null detail rows. The same cell checks and handle rules
apply to `roll.sanityLoss` and `roll.psychicCost` at the seed and after each step.

For each subsequent move, supply a table and column mapping to the existing
fact names, including keys, links, ordering, conversions and any metadata.
Give the reader the queries for seeds and intermediate states. Declare
retirements with a check on the reference and map an unused table before
writing to it. Unclassified storage, unexplained cell changes, an occupied
unused table or missing controls fail the proof.
