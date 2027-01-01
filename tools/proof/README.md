# Comparing offline games

The tools serve both games. Every command that loads a game takes `--game coc`
(the default, Call of Cthulhu) or `--game im` (Imperium Maledictum). Join and
coverage read tapes alone. A tape is for one game; its header says which
(`game` for the second game; the first game's tape predates the field).
The sections below describe the first game; [The second game](#the-second-game)
says what differs, and [Game adapters](#game-adapters) what a game supplies.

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
  `await g.live_press(posts, key, index)` presses a control, or picks entry
  `index` of a menu, the way a live press reaches the bot: the stamped ID and
  component type go through `GameBot.dispatch` (admission with `gateway=True`)
  and `recovery.dispatch_control` into discord.py's view store, which runs the
  callback after the bot has rewritten the data (`driver.py::gateway_press`).
  The message carries the rows of the edition pressed as serialized when it
  was published. The other presses call the callback directly and never take
  this route; forms are still submitted to their handler directly.
  The client model is an assumption, not a fact about Discord: a person who
  picks the same entry again on the same post, while that menu's ID has not
  changed since their last pick there, raises. This checks that the bot gives
  a menu it means to be picked again a fresh ID (`menu_reset`). It does not
  claim what every Discord client sends, nor model defaults or clients that
  clear a pick on an edit with the same ID; only a real client shows that.
  Tapes that predate it carry no `gateway` input and replay as before.
  Use `await g.again("peer")` immediately after a press or submission to
  replay the same answer as a second person in a separate step. Exercise
  the reverse order in a separate case. These actions are sequential.
* `g.at(thread_id, "public_thread", parent=forum_id)` sets the location until
  the next `g.at(...)`. For a forum target use
  `await g.keep("channel", True, target=g.channel(forum_id, "forum"))`.
  Channel IDs here are synthetic Discord IDs. `await g.restart()` replaces
  the client. `await g.restart(posts, "confirm_button", who="hero")`
  also dispatches an old control. After `g.restart()`,
  `await g.dead(posts, key, "hero", True, legacy="catalogue")` presses a control
  in an ID shape an older version drew (the adapter's `LEGACY`), as a post made
  before an update carries it.
  Use `await g.dead(posts, key, who, True, components=True)` to include the
  message's control IDs and styles when recovering an old pair of buttons.
* In `tools/proof/cases/decision_post.py` the first game's `legacy_prompt` action draws the original
  Leave, Remove and End questions with their stored data, prompt and ConfirmView or Resume. Use
  `g.age_questions()` before restart to exercise the 60-day sweep.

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
  Calling the original callback again is stricter than a live client for
  views that stop themselves. Only presses dispatched before the stop
  can race in Discord. See [the play checks](record_all.md).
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

Playback requires an exact match by default. Select the owner-approved ledger for
the recording being checked with `--intended FILE`. Copy individual scalar differences, one JSON object per line.
When a null fact becomes an object, declare `null` before and the entire object after.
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

## The second game

A change to what the second game shows or stores comes with its casebook
change in the same build: a case that pressed, expected or looked up something
that changed follows the new behaviour, and a control no longer offered is
proved absent where it was and tried where it now is. The reference is recorded
again after the change lands.

```
python -W ignore tools/proof/record_all.py . .replay/im --game im
python tools/proof/tape.py TREE .replay/im.gz --game im --only im_wounds.
python tools/proof/play.py TREE .replay/im.gz --game im
python tools/proof/renumber.py TREE .replay/im.gz --game im
python tools/proof/balances.py .replay/im.gz --game im
python tools/proof/coverage.py INVENTORY .replay/im.gz --out OUT.gz --require-four-ways
```

The shared harness is `offline_table.py`. The journal adapter in `journal_adapter.py`
also serves Mothership, whose `game_mosh.py` installs `tests/mosh_fixture.json`
and starts with empty sheets. For Imperium, `offline_im.py` installs the invented content
(`tests/im_fixture.json`, widened as `tests/im_screens.py::populate` widens
it, which it runs without running that script) in a private temporary folder,
writes a settings file there holding no real token, chooses the game and gives
each scenario a private in-memory copy of one bootstrapped database. The header
carries a fingerprint of the installed content, so a change to the fixture
stops playback at its header. The fixture `en` holds two finished sheets, Amber
for the hero and Birch for the peer: Spark 44, Fate 9/9/6. The game has one
ruleset and one language, so its cases take neither `std` nor `zh`. Only this
populated installation is taped: `tests/im_table.py`'s plain installation is
not (see the report's list of what the tape does not hold).

Each allocated table numbers its rows from its own four-digit start (1001, 1501,
2001, …). Tasks use the last range so older numbers stay stable. Keep the
shifted task numbers under five digits. A number shown anywhere, in a post, a label, a History
line or a receipt, names one stored row, and the reader finds its handle by
looking the number up. A number in two groups stops the reader. Numbers below
1001 are never rows. A stored post id the scenario never posted stops the
recording, so a reference never holds one; in playback it gets a handle of its
own kind (`?m1`, a stored text such as `m1` included), so a wrong id never
compares equal to a real post. A
request identity that is an interaction the step delivered keeps that
relationship (`i3`). The reader classifies the schema again whenever it changes
during play, so a table or column made after boot stops it at that step.

`renumber.py --game im` moves every start within four digits, so a display
whose layout depends on a number's length still lines up: it must give
0 differences. Two probes are reported, never gates on their own:
`--uniform-width` moves every number to six digits; `--cross-digits` starts each
section table five rows below a different power of ten, so a long section's
numbers cross a digit boundary inside one table. Both show only the
width-dependent layouts the report lists (follow-up messages splitting at
another row, a truncated description); neither reorders a row.

Cases are `cases/im_*.py`. Besides the shared helpers:

* `g.sheet("Hazel", wounds=0, fate=(3, 3, 0), Ti=52, …)` makes a finished
  sheet as `tests/im_wounds.py::sheet` does and returns its number. Pass the
  number to a command's `sheet=`; the tape keeps its handle. `g.number(name)`,
  `g.last(table, key, **where)`, `g.has(table, **where)` and
  `g.condition(sheet, name)` read numbers and rows the same way; a case never
  reads or writes SQL itself.
* `g.fixture(op, …)` makes one of the named changes in `game_im.py::FIXTURES`
  (rename, a score, finished, Fate, rows of Critical Wounds, a specialisation,
  rules saved earlier on named rolls, the largest row number, gear rows, a
  weapon's rounds). A stored number among its arguments is `g.stored(group, n)`.
  Each change is recorded in the next step's input and replayed before it.
* A number typed on purpose that names no row (`/rolls number:999`) is kept
  as typed; playback checks it still names none. It must be below 1001, so no
  renumbering can give a row that number and no shown text reads it as one. A
  number that named a row earlier in the scenario (a deleted sheet's) keeps that
  row's handle instead.
* `posts.private()` keeps only a step's private posts, for a control shown both
  on a public post and in a private copy.
* `g.later(seconds)` moves the clock, for windows that close.
* `g.fill(form, "44", "", …)` answers a form's fields in order.
  `g.stored("spec", n)` is a stored number a person types into a field or an
  autocomplete query.
* `g.page(sheet, "Weapons")` walks to a page; `g.section(sheet, "Conditions",
  row)` opens a section from its page and chooses a row; `g.pick(posts, value)`
  chooses an option in whichever menu offers it; `g.r.MENU` names a post's one
  menu, whatever it says.
* `g.again("hero", same=True)` delivers the last interaction a second time,
  its id unchanged. `g.restart(posts, key, fields=…)` restarts and presses an
  old control or submits an old form with its answers;
  `g.dead(posts, key, who, True, value=row)` chooses from an old menu.

`cases/im_controls.py` attempts each control it reaches five ways: by someone it was not
shown to, by its person, by its person again on the same copy, after a restart
on that copy, and after a restart on a freshly drawn copy nobody had pressed.
Forms are submitted the same five ways. The claim is checked on the tape, not
asserted. The recorder names every control as it is shown: its post, edition and
position, what it does (`driver.action_of`), its caption, and the person it is
for. An attempt is looked up by the address it pressed, so shown, attempted and
the five ways use that one identity. `coverage.py --require-four-ways` (which
`record_all.py` passes for this game) fails unless every control shown is
attempted every way, and fails when no control was recorded at all. A
disabled (greyed) copy cannot be pressed. An attempt on it stops the check.
Each live action and caption needs all five attempts. A control seen only greyed
fails unless the adapter declares its exact disabled and live keys in the
inventory's `greyed_pairs`. Both keys include the action and caption, numbers
included. Strict coverage rejects unused pairs, a disabled key also seen live,
or a missing or incomplete live partner. A full weapon's Reload and Mark recharged are proved
greyed where they are reached full, and tried every way on a spent weapon.

What a control does is the function its callback ends in (or the form's class),
followed through partials and local closures (a menu's callback), with what its
bound values say: its key, form, section, place (a private or a public copy),
a roll control's kind of custom id, and the kind of action a prompt confirms. So
a page's Previous and a section window's are two controls, and so are a public
roll button and its private copy, each picker's Search form, and each prompt's
Confirm. Its person is a private post's person; on a public post, whoever made
the post, except an opposed roll's invitation, which is for anyone but the
roller (`game_im.py::Mixin.person`). An attempt after a restart counts as
"after a restart" on a copy its person pressed before, and as "fresh after a
restart" on one nobody pressed. A later slice adds its controls there (the
check names any it misses) and its scenarios in their own module.

A question (a Confirm and its Cancel) also carries its identity
(`driver.question`: the asker, the action, the offer, the reasons the game gave,
an invitation's answer or an ordinary start, and what the asker says it is
about). The game declares every kind it asks (`game_im.py::QUESTIONS`).
`coverage.py` fails on a declared kind not attempted every way, and on a kind a
scenario shows but the game does not declare; `tests/test_proof.py` fails on a
reason the game's code gives a question (`Need((...))`, `reasons.append(...)`)
that no declared kind has. So the check catches a new reason, and a new kind any
scenario shows. It does not catch a new kind built only from existing reasons
(a removal in a new section, a new combination of reasons, a new place) that no
scenario shows: such a kind needs its scenario and its line in `QUESTIONS`.

Refusals the game answers with a text (`Outcome("refused", Msg(key))`, a
`_refuse(key)` helper, a raised `Msg(key)`, a command's private refusal) are
listed in the inventory as `refusal` entries named `text.KEY`; coverage
credits one when its text is shown. A journal reason (`"expired"`, `"closed"`)
is not listed there: the engine shows it as one of its own texts, which the
text entries already count.

A press reaches the game as a component interaction and a form as a modal
submission, as Discord delivers them (`game_im.py::Mixin.typed`), so a press
on a private screen is answered in place of that screen, as at the table. The
first game's harness does not type its presses; its tape keeps the answers it
was recorded with.

## Several games in one process

Each scenario draws its interactions and messages from one sequence. The
adapter's `ID_START` gives Call of Cthulhu 10000–39999, Imperium Maledictum
40000–69999, Mothership 70000–99999 and Edge of the Empire 100000–129999.
The loader rejects overlapping ranges. The first game's compound adjustment
keeps its separate eight-digit sequence for the extra command and its posts.

Use the same ranges for recording, playback and renumbering. A confirmation
can store its interaction ID as the answer, and an Imperium patron can store
the message ID in its published address. A tape recorded at a different
start will therefore fail the ordinary fact comparison. Renumbering shifts
database rows only.

Run the landing check from the checkout root, with the project environment
active. Supply four reference paths and a fresh private output directory.
For example, in PowerShell, with the recordings under a local proof folder,

```powershell
python tools/proof/mixed.py . --coc .replay/coc/reference.gz --im .replay/im/reference.gz --mosh .replay/mosh/reference.gz --eote .replay/eote/reference.gz --out _scratch/mixed --jobs 12 --budget 9000 --timeout 5400
```

This long offline run stays outside the test suite. Add `--plan-only` to
validate placement and estimate wall time without starting workers. Omit
`--out` for a read-only plan or supply it to save the index and manifests.
The counts show how many rounds have each number of games, how many have
no first-game scenario and how many scenarios restart or run alone.
Guest counts refer to games other than the first game.
Only a replay can give a proof verdict.

If the workers succeeded and the join found a stale ledger, review the
`delivery change` lines against the recordings and worker logs. After
correcting `undelivered.tsv`, replace `--out DIR` with `--join-only DIR`
on the same command. Keep the tree, tapes, shard count and any sample
options unchanged. For the example above,

```powershell
python tools/proof/mixed.py . --coc .replay/coc/reference.gz --im .replay/im/reference.gz --mosh .replay/mosh/reference.gz --eote .replay/eote/reference.gz --join-only _scratch/mixed
```

This repeats the gate in minutes without starting workers. It refreshes
the difference logs and uses the recorded causes unchanged. An
`unclassified` failure still blocks the join. A change to a case requires
a new recording and replay.

After all workers exit successfully, the parent writes `run.json` before
the gate. It saves the worker list, exit codes, timings and SHA-256
digests of the tapes, sample file, proof tools, game and engine sources,
fixtures and worker files. A rejoin checks these inputs, rebuilds the
index and round assignments and checks every expected part, including
the constructed and failed-start checks. Keep the whole output directory.
Missing receipts, incomplete runs and changed inputs require a fresh run.
The verdict describes the recorded replay. The reported wall time covers
the rejoin alone and the longest worker time comes from the replay.

The tree fingerprint includes CoC's bundled data and migrations under
`data/`, including both languages under `data/sql/lang/`. The other
games' schemas live inside their packages. Their offline installations
use the invented content in `tests/`. The tools fingerprint also covers
the CoC replay harness, case tables and the fixtures used by balance
readers in the tools checkout. Run `python tools/proof/mixed_check.py`
to check input changes and missing view classification offline.

Each first-game scenario starts a round. Across all other tapes the planner
places restarting scenarios first, favouring link creators within each
group. A round can hold one scenario per game and at most one that restarts
or replaces the client. An Imperium scenario using the `creation_options`
fixture cannot run beside another game's restart. It can save sheet rows
for skills that disappear when the original catalogue returns. A shared
restart starts every game, so Imperium then checks its saved rows against
the restored catalogue.
The scenario's own recorded restarts still run at their recorded steps.
A scenario that links a campaign runs apart from
other games using that channel or its threads. If no round fits, the planner
adds a fresh round without the first game. Later guests can join it.
Even a one-scenario round runs on the universal client with all the same
checks. It contributes no simultaneous pair to M4(a). The parent checks
each selected scenario occurs exactly once and rechecks restart and channel
constraints for both the main and failed-start plans, including the
content fixture restriction. On an unexpected startup failure the worker
logs the game's diagnostic and the part summary identifies the round and
its scenarios.

The estimate uses one unit per step and nine per restart or replacement,
plus nine per universal round. It schedules heavier workers first and
simulates their queue at `--jobs` concurrency. A five-job diagnostic run
gave roughly 0.10 seconds per universal unit and 0.06 per separate unit
with six seconds of setup per worker. Allow 32 seconds for cases and seven
for lineage in that queue. The estimate includes measured preparation time
and 0.15 milliseconds per unit for the join. Machine load, worker size and
the mix of steps can change these rates. The estimate sets no deadline.

Every game starts each round from its seed so an earlier round cannot hold a
link. The access audit recognizes the channel resolver, the link guard and the
recheck before a link notice is posted by their callers and checks their read-only opens. Each such handle
must set the zero busy timeout and issue just the active-link query for
the requested channel and parent. The trace records pass/fail flags only.
Steps
alternate until a restart needs the client to itself. Each worker uses one
interpreter with temporary files, invented installation data,
the installed fixtures and network access refused. It starts a fresh
client for each round or restart, retaining the retired client identities
until exit. The proof reset is unavailable after a connection attempt.
The worker deadline includes indexing and queue time from parent start.
`--budget` sets this in wall seconds. For a full run it defaults to 9000
at twelve or more jobs and scales by 12/jobs below twelve. The independent
`--timeout` caps each process at 1650 seconds by default. Allow extra time
for the join after the workers exit. The example gives the failed-start
workers extra time. On a busy host, increase `--shards` to shorten the
main workers. Work in a game's context reads that game's tape clock,
including when another game triggers a restart. Retiring a client cancels
every event-loop timer armed while it was current. A 12-job diagnostic
sample with the access audit took about 21 minutes on a busy machine.
The largest worker alone needed almost 19 minutes for that sample.

Both sides play the recorded inputs through the gateway parser. Each separate
worker imports its game's launcher, runs GameBot setup with uploads stubbed
and keeps that game selected. Mixed workers run the universal client.
The tapes share a guild and two share a channel. The mixed worker selects the
stepping game in the guild's enablement map for tape requests. Separate
probes exercise shared names in linked rooms with several games enabled.
Commands, autocomplete, controls and forms enter through the gateway
parser from an empty context. Deletions are raw events. Restart runs the
ready work. Only `inspect`, `join_posts` and `legacy_prompt` are local
fixture operations. Sends and edits register views at publication. A press
carries the saved edition into the parser and uses the client's current
bindings. The offline patron form helper gets 180 seconds because parallel
workers can spend the live four-second allowance waiting for CPU. Requests
get 420 seconds to drain, including child tasks and successive form calls.
Database access after the dispatch tasks drain fails the worker.

Keep the output private. The round manifests give the schedule. Worker logs
identify changed fields without printing the reply bodies. The compressed
`requests-*` files give route, channel delivery contexts, opens and writes.
What the access audit covers:

- Every SQLite open, by any route, including a `connect` imported earlier.
  An attached database or a statement on any schema other than the
  connection's own `main` or `temp` fails the worker.
- Opens and write authorizations per request, file, table and operation,
  including triggers and rolled-back work. These are not rows or commits.
- Work a request starts: its tasks and their descendants are drained with it,
  and their later access fails at the request's scenario and step.
- Background work between requests: outside start-up, seeding, restore and
  ready, a game file opened without its own game's context fails the worker,
  naming the last dispatched request.

What it cannot see: reads through a handle opened before the request (only
lateness is checked on reads), and work that holds no SQLite connection.

The store opens for initialization and read-only loading at startup. The `wire-*` files
locate each published control by scenario, step, post, edition and position.
The `draws-*` files track random byte requests, seeded per scenario inside
steps in both modes. The `different-*` logs show unmatched addresses,
IDs and draw sequences. Call of Cthulhu retains the legacy marker. Only
the first byte of an Imperium or Mothership ID may differ, and it must
be the assigned marker. To run just one separate baseline, supply the
matching tape option, `--out`, `--separate im` (for example), `--skip`
and `--limit`.

Each worker requires the recorded starting facts at step zero.
The join checks the delivery count and digest of every projected step in
`results-*` against the separate gateway run. The failed-game replay uses
the same baseline. A worker's `difference` lines describe departures from
the direct recording. The parent reports `residual` steps between gateway
runs. Keep using `play.py` for the separate bots' direct recording check.
Only delivered steps count as equal. The join lists local operations and
failed deliveries separately. For each mode the failures must match
[`undelivered.tsv`](undelivered.tsv) exactly within the selected scenarios.
Each row gives the game, scenario, one-based step and cause. A `control`
was changed, disabled or absent at its recorded position, an
`edition` lacks its recorded view, and a
`handle` has no earlier value to resolve. Each failure occurs before
dispatch. Review additions, removals and changed causes against the earlier
steps in both modes. A matching gap gives no evidence about how a handler
would have answered. Failed balances, isolation errors, mismatched controls
or results and incomplete constructed cases still prevent a pass.

The `cases` log covers matching controls and switched markers (M4),
successful ready callbacks and recovery (M5), linked channels (M7),
concurrent commands (M8), projected payloads (M9), routing reads (M11),
merged options (M12), private refusals (M13) and autocomplete (M14).
M24 replays three rounds to check the CoC roll deadline at an EotE
restart and checks for timers left behind at each change of client.

R9 and M7 apply the channel rule to every game command. A sole owner
no longer selects the game. A linked campaign outranks a channel choice,
including in threads. The channel's game must declare the selected path,
even for a single-owner subcommand or a packet from an old registration.
Otherwise the private reply lists the enabled games offering that path.
The channel's game can also suggest its own counterpart. A link to a
switched-off game blocks play when the bot can read the link. One
accepted limit applies while that game's database is busy or unreadable.
The channel falls back to its next choice until the bot can read the link
again. With no channel game, a manager can choose one from the
private menu. A refused completion returns no choices. The shared
`/campaign create game:` can select a game when the channel has none.
The new campaign's link then selects the game for later commands.
With `link_channel: false`, the choice applies only to creation. An
existing channel game still wins and a different `game` is refused.
`/bot` stays independent of game selection.
M11 checks the same link reads for a unique command and a shared one.

For `/campaign join`, M12 sends one required `character` option and an
optional `campaign`. Both submission and autocomplete use the selected
game's own parameter, `investigator` for CoC and `sheet` for IM, Mosh and EotE.
The shared spelling applies whenever multiple games are enabled, even
if only one offers campaigns. A single game keeps its own spelling.
After publication, an old spelling is an unknown option. Submission
gets a private correction and autocomplete returns no choices.

M15 sends commands left in the picker after a switch, including a server
with only `/bot` published. Commands and old game buttons explain when no
games are on or a game is off. Unknown commands get an availability
notice. Autocomplete returns no choices. These packets leave the confirmed
publication alone.

On the test application, Discord sent an unfocused integer as a JSON
integer during autocomplete. A focused or partly typed integer arrived
as text. The router checks option values only on submission.

M6 covers every Mothership scenario. With N Mothership scenarios it takes
the first max(210, N + 20) Call of Cthulhu scenarios, up to the whole tape.
It compares each step to its separate baseline. Like the main replay,
M6 splits whole rounds between workers so
retired clients do not accumulate across the entire slice. In
`failure-im-*`, a game with campaigns fails to start. A separate
probe checks that its unknown links prevent creation with a link and leave
the files unchanged. Rounds that create linked campaigns run in
`failure-eote-*` with an invented installation that opts out of campaign
links before failing to start. The ordinary fourth game supports campaigns.
A failed potential owner would have to refuse those recorded creations.
`lineage` checks rejection of an earlier application's controls (M10).
M4(a) reports “no recorded pair” when none occurs. To exercise it, record an
Imperium flow and a Mothership flow that each publish and press a
generation-zero control with byte-identical IDs after the marker. They
must play in the same mixed round and both receive answers. The constructed
collision in M4(b) must pass even if no such pair was recorded.

For a diagnostic sample, add `--sample PATH --extra 300 --shards 16`.
PATH is the earlier tab-separated ledger of first differences, with game,
scenario, step, field, cause and count, without a heading. The sample keeps
those scenarios except for the blocked cross-guild channel fixtures and
draws the extras without replacement with seed 89. The failed-start probe
uses the intersection with its usual slice. An empty ledger draws only the
extras. Omit `--budget` for the sample's default twelve-minute wall deadline
or use `--budget 1800` to reproduce the longer diagnostic run.
A sample cannot establish full coverage.

#### Thread and parent links

A link checks the channel and its parent. Linking a thread below a parent
linked to another game is refused. Linking the thread first and its parent
later can leave them in different games. The thread's own link wins. A
thread with only a manager's preference follows a later parent link because
the parent link outranks the thread preference.

The stored links do not identify all threads below a channel. Checking the
reverse order would need a parent ID on thread links, an index for looking
up active children, and a migration with a way to backfill older threads
and handle unknown or inaccessible parents. Protecting thread preferences
from later parent links would also need parent information for preferences
and a decision about whether the ranking or the write rule should change.

## Game adapters

`games.py` loads the adapters named in `tools/packages.py` and documents what an
adapter supplies; `tests/test_proof.py` checks each adapter against that list.
The generic part (`driver.py`, `screens.py`, `tape.py`, `play.py`,
`compare.py`, `join.py`, `coverage.py`, `record_all.py`, `casebook.py`,
`offline_game.py`, `balances.py`, `renumber.py`, `inventory.py`,
`journal_facts.py`) names no game beyond the registry's default and the older
first-game tapes `compare.py` still reads. A third game supplies a
`game_NAME.py` and its own harness, facts, inventory, balances and case modules;
the first game's are `game_coc.py`, `tools/replay/replay.py`, `facts_coc.py`
(with `schema_coc.py`, `roll_records_coc.py`, `handles_coc.py`,
`references_coc.py`), `inventory_coc.py`, `balances_coc.py`; the second game's
`game_im.py`, `offline_im.py`, `facts_im.py`, `inventory_im.py`,
`balances_im.py`. A tape names its game (`game`; a tape without it is the
first game's), and playback with another adapter stops at the header.
