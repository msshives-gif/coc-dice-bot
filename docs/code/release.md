# Releasing the universal service

Use the deployment checkout and its virtual environment as the service user. One systemd
user unit runs all installed games. Never start a second copy to check the installation.
The universal launcher connects to Discord.

## Before shipping

- Review and fix the batch, run the suite within budget and check every reference recording
  including its header. Explain each intended change. Follow [the landing checks](../adding-a-game.md#6-how-the-work-is-done)
  and push the reviewed revision to main without rewriting history.
- Rehearse with the new code on a working copy of each affected SQLite backup. Before
  CoC campaign migration 102 run `python scripts/check_campaigns.py COPY` and resolve
  errors. For a universal host use the [offline bootstrap procedure](../adding-a-game.md#5-how-a-game-plugs-into-the-existing-setup)
  in a fresh interpreter per game. Give `launch.choose` an isolated data directory,
  scratch settings and a copy inside that directory. Match the release's actual private
  inputs and path overrides there. Run `bootstrap` on that copy and inspect the results
  against a fresh installation. Never edit a released migration.
  For the first conversion of an original database follow [the switch procedure](#moving-from-the-original-database).
- Only for an existing separate installation with matching inputs, place the copy
  in its configured data directory. Run `python scripts/apply_sql.py --game KEY --db COPY`
  from the checkout with the full path to COPY. This reads separate launcher settings.

## On the host

1. Check the deployed commit, configured paths and comma-separated `GAMES` in
   `bot.settings`. Keep the token out of the environment. Set
   the live `BOT_APPLICATION_ID` in that file and the numeric test application ID in
   the process variable `BOT_TEST_BOT_ID` before `python scripts/set_token.py universal`
   prompts for a new or rotated token. Keep both former separate units disabled wherever installed
   (`systemctl --user disable --now OLD.service` for each). Substitute the installed unit
   name for `NAME` below.
2. Pause play. Run `systemctl --user stop NAME.service`. Back up **each enabled game's
   database** at its configured path and **the bot store** at `bot-data/bot.sqlite3`.
   Inspect the previous start's `Database ready at` lines and check each game's
   `KEY_DB_PATH` in `bot.settings` (replace KEY with its uppercase game key).
   Custom paths may be redacted in the journal. For defaults see `db_default` in each
   registered game description. Use SQLite's `.backup` or Python's
   `sqlite3.Connection.backup` for each. Verify the copies
   and keep them with the date, deployed commit and matching private inputs. Always stop
   before backing up and upgrading the store.
3. Run `git pull --ff-only` and verify the target commit. Investigate a refusal before
   continuing. Update private content for this revision. If requirements changed run
   `python -m pip install -r requirements.txt`. If installing the unit or if the pull changed
   `scripts/units/tabletop.service` or `scripts/unit.py`, run
   `python scripts/unit.py NAME CHECKOUT --install` with the absolute checkout path,
   then `systemctl --user daemon-reload`. Enable the unit on first install.
4. Run `systemctl --user restart NAME.service`. Startup applies outstanding migrations.
   Read `journalctl --user -u NAME.service --since "5 minutes ago"` from this restart.
   Check application and database locks, verified application identity, migration results
   and the **Started** and **Failed** lists. Confirm universal login. Look for publication
   of changed server commands. An unchanged server can need no upload.
5. Check `/bot status` on each affected server. Use `/bot enable`, `/bot default`,
   `/bot channel` and `/bot disable` for server and channel choices. Check a harmless
   command in the intended game. Investigate held or refused uploads before resuming play.

A game **switched off** during startup failed a check or could not open. Other games can
still run. If none passes the initial checks, startup stops before login. Read the first
error for that game. Check paths and migration state even if it never started.
Migrations can already have committed. An old private catalogue may lack
required tables. Install the matching version, retaining keys used by saved records,
validate it offline and restart the service. Changing server choices cannot fix startup.

Check a replacement catalogue from the checkout with `python -` and the following
input. Set the game key and actual file path. Repeat in a fresh process per file.
This uses the strict reader without loading a token or starting a client. For CoC,
run it for each occupation file. That reader checks the format version. Use the
offline bootstrap above to check the records against saved data.

```python
from pathlib import Path
from engine import launch
launch.universal()
from engine import config
from engine.game import resolve
from tools.packages import GAMES

key, source = "eote", Path("FILE")
config.configure_universal({})
game = GAMES[key]
with launch.using(resolve(game.description + ":GAME")):
    reader = "cocbot.occupations.catalogue:_read_file" if key == "coc" else game.rules + ".content:read_file"
    resolve(reader)(source)
print("File accepted")
```

Check installed forms with `python -m imbot.patron_form`,
`python -m moshbot.sheet_forms` or `python -m eotebot.sheet_forms --positions`.
The latter two accept `--folder` and `--content` overrides. A bad optional form
can fail this check while the rest of the game starts.

For a lock failure find the other process and stop the duplicate safely. Leave lock files
in place. Correct token or identity errors before restarting.

Only a host still running separate launchers uses each launcher's own settings, backup,
unit and journal instead. Never share a running application or database between launchers.

### Removing old commands

After moving a Discord application from a separate launcher to the universal service,
check the startup log and `/bot status`. The log names any old global commands. Everyone
can see the count in their private status reply. Even with server commands up to date,
Discord can show two entries and the older one can lack options.

Keep the separate launcher stopped. Use the host checkout and its virtual
environment. Clear any inherited `DISCORD_TOKEN`. The live commands use
`bot.settings`. For the test application follow [the test instructions](../TEST_BOT.md#start-and-stop).

```sh
python scripts/global_commands.py count --installation live
```

If the count is positive, check that this application serves only the universal
bot and publication succeeded on every server. The next command empties **all**
global commands for this application and leaves server commands in place.

```sh
python scripts/global_commands.py clear --installation live
```

Each pass reads the server list, pauses, checks every server for the `/bot`
slash command and reads the list again. If Discord rate limits a verification
read, the script repeats the checks, up to four passes in all. Only a pass
without a rate limit can authorize the overwrite. If a server lacks `/bot`,
check publication on the reported server ID before retrying.

The pause after the first list and between passes starts at five seconds.
If Discord rate limits a server list, the script adds a second to the requested
retry delay and uses the time already waited to increase the gap for later lists.
It prints a line before every wait. All pauses and retries together, including
the final global read, have a 60-second budget. If the next wait would exceed
that budget, the script stops immediately. Follow the printed delay before
retrying `clear` if nothing was cleared, or running `count` if the overwrite
was attempted and the count is unknown.

Avoid joins and command changes during cleanup. A change in the server list
stops the script, even between passes. Discord handles the
reads and overwrite separately, so a change after a check can leave a server
without commands. The script attempts one overwrite and checks the global list
again. Look for **0 left**. If the result is unknown or commands remain, run
`count` again before deciding whether to retry. Old entries can linger in a
Discord client for a while. The status line reflects the last startup and
refreshes at the next start.

### Rehearsing 022 on each live backup

Before upgrading a copy, group open `sheet.give` questions by character and check for
duplicates. No earlier release issues these offers. Investigate unexpected rows before
creating the unique index. Compare owners, seats, selections, questions and history
before and after. Check integrity and foreign keys and run the migration again.
On disposable copies exercise restore, transfer and rejoining a left seat as the new
owner. Check the three rollback counts below on the untouched upgraded copy.

## Rolling back

Stop writers and prevent automatic restarts. Keep the last served files. Prefer repairing
forward. Check [stored formats](stored-names.md) and [restart behaviour](restart.md)
before changing versions. Restoring a backup loses subsequent changes.

Check each upgraded database separately before going back across any migration.

- **Mothership 113** — Before installation check a copy for
  `mosh_enemy_ships.needs_weapon` if 112 has run. Stop if missing and
  recover a clean pre-112 backup before proceeding. Never patch released
  migrations. For rollback stop writes, keep a fresh backup and run these
  checks on a copy. **Always** pair the previous build with the previous
  content file. Its loader rejects the economy section even on an empty database.

  Check pending work first. Cancel incompatible previews or reading prompts
  using the current build and recheck. Resolve outstanding calls before
  rollback. A cancellable preview alone does not require a database restore.

  ```sql
  WITH q AS (
    SELECT kind, snapshot AS s, json_extract(snapshot,'$.terms.change.data') AS d
    FROM question_records WHERE status='open'
  )
  SELECT count(*) FROM q WHERE
    (kind='crew_check' AND json_extract(s,'$.distress_minus')=1)
    OR (kind='ship_reading' AND (
      json_extract(s,'$.move') IN ('fit','outcome','check')
      OR json_type(s,'$.impacts.shield') IS NOT NULL
      OR EXISTS (SELECT 1 FROM json_each(s,'$.readings')
                 WHERE json_extract(value,'$[0]') IN ('shield','take_hit'))))
    OR (kind='confirm' AND (
      json_type(s,'$.terms.start.options.supply_choice') IS NOT NULL
      OR (json_extract(s,'$.terms.change.kind')='ship' AND (
        json_extract(d,'$.move') IN ('fit','outcome','distress')
        OR json_extract(d,'$.operation') IN ('cores','siphon')
        OR json_extract(d,'$.field') IN ('bankruptcy','debt','resupply')
        OR json_extract(d,'$.reading') IN ('shield','take_hit')
        OR json_extract(d,'$.employer') IS NOT NULL
        OR json_extract(d,'$.output') IS NOT NULL
        OR json_extract(d,'$.covered')=1))));
  ```

  Then check saved play. The older build can open the additive schema
  but ignores terms and reversal history, cannot settle awards and can
  misreport a spent safeguard. If any count below is nonzero, stay on
  the current build or restore the pre-upgrade backup for rollback.
  Preserve later play separately and reconcile it before resuming.
  A completed single-card fuel change uses ordinary ship columns.

  ```sql
  SELECT count(*) FROM mosh_ship_terms;
  SELECT count(*) FROM mosh_ship_fittings;
  SELECT count(*) FROM mosh_ship_hits WHERE reading='shield';
  SELECT count(*) FROM events WHERE kind IN ('ship_fit','ship_distress','ship_outcome')
    OR (kind='ship_fuel' AND json_array_length(lines)>1);
  SELECT count(*) FROM test_versions WHERE json_type(record,'$.bankruptcy') IS NOT NULL
    OR json_type(record,'$.supply_choice') IS NOT NULL;
  ```

- **Mothership 112** — Stop the service and run these counts against a copy
  before reverting to an earlier release. Include closed fights, settled hits
  and archived campaigns. Deleting a card can leave combat history behind.

  ```sql
  SELECT count(*) FROM mosh_enemy_ships;
  SELECT count(*) FROM mosh_engagements;
  SELECT count(*) FROM mosh_ship_movements;
  SELECT count(*) FROM mosh_ship_hits;
  SELECT count(*) FROM characters WHERE variant='enemy';
  SELECT count(*) FROM events WHERE kind IN
    ('enemy','enemy_seal','ship_engage','ship_move','maneuver');
  SELECT count(*) FROM tests WHERE subject='enemy';
  SELECT count(*) FROM test_versions WHERE json_extract(record,'$.kind')='enemy'
    OR json_type(record,'$.battle') IS NOT NULL
    OR json_type(record,'$.outcome') IS NOT NULL AND json_extract(record,'$.kind')='ship';
  SELECT count(*) FROM question_records WHERE status='open' AND (
    (kind='confirm' AND (json_extract(snapshot,'$.terms.change.kind') IN ('enemy','enemy_new')
      OR json_extract(snapshot,'$.terms.change.data.move') IN ('engage','move')
      OR json_type(snapshot,'$.terms.change.data.hit_test') IS NOT NULL))
    OR (kind='ship_reading' AND (json_type(snapshot,'$.impacts') IS NOT NULL
      OR json_extract(snapshot,'$.move')='move')));
  ```

  **Stop on any nonzero count, failed query or other evidence of combat writes.**
  A successful startup proves too little. Earlier readers can fail to open enemy
  rolls and omit pending damage even on a readable crew roll. They cannot
  complete sealed movements or settle hits. Repair forward or reconcile all
  later writes against a compatible pre-use backup under the restoration
  rules below. Never clear records to pass these checks. Only on an unused
  upgrade with all checks clear, rehearse the previous executable and its
  matching content together on a copy before returning both to service.
- **019** — Run `SELECT count(*) FROM tests WHERE visibility='sealed'`. A nonzero
  count bars a pre-019 reader, even after opening the rolls. It can expose covered
  results to the roller. Stop and repair forward or restore a compatible backup.
- **020** — Run
  `SELECT count(*) FROM tests WHERE shown_id IS NOT NULL` on **each** upgraded game database.
  Zero clears only this check. Otherwise references can open the wrong roll.
  Repair forward or restore a compatible pre-upgrade backup using the rules below.
- **022** — All three counts must be zero before a pre-022 release serves this file.
  Older releases can offer archived sheets for play and reactivate a seat under its
  former owner even if startup succeeded.

  ```sql
  SELECT count(*) FROM archived_characters;
  SELECT count(*) FROM question_records WHERE kind='sheet.give' AND status='open';
  SELECT count(*) FROM events WHERE kind='sheet.transfer';
  ```

  Use the newer release to restore sheets and settle outstanding offers. Either
  party opening Offers from the sheet list settles expired offers. There is no
  background sweep. On a stopped copy the operator may expire just the overdue
  offers with this statement.

  ```sql
  UPDATE question_records
  SET status='stale', answer='expired', answered_by=NULL, ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
  WHERE kind='sheet.give' AND status='open'
    AND json_extract(snapshot,'$.until') <= unixepoch();
  ```

  This leaves public posts unchanged. Stop writers and check again. With transfer history
  or any count still above zero, repair forward or use a compatible backup, reconcile
  subsequent writes and observe generation and roll numbering safeguards. Preserve
  the migration ledger and 022 objects.
- **023** — An older build ignores `waiting_hidden`. Keep it.
- Before crossing EotE migration 101 backwards, stop writes and back up the database.
  Use a copy and the newer reader. Count all rows in each of `eote_weapons`,
  `eote_cards` and `eote_injuries`, including archived sheets. Count open attack
  parts across **all** campaigns, including ended ones, with the newer reader's
  `eotebot.hits.opened` at the stop time. Include hits, injury decisions and unexpired
  purchases. A single channel's pending list cannot establish that count.
  **All four counts must be zero.** With any positive or unknown count, stay stopped.
  The older reader can expose cards as ordinary characters. Repair forward or reconcile
  later writes against a compatible pre-upgrade backup. Never delete rows to clear this
  check. Roll back the executable and its matching content file together and rehearse
  startup on the copy before resuming play.
- **EotE 102 is a hard stop.** Never run the pre-102 build (including
  aad0349c) on a 102 database, even with zero counts. Its sheet copy inserts
  13 values by position into what is now a 16-column table. Startup can succeed
  while Copy fails. The executable and content go back together. Repair forward
  or restore a matching pre-102 backup after accounting for changes since backup.
  Count affected records on a copy. Never delete rows to clear the checks.

  ```sql
  SELECT count(*) FROM characters WHERE variant='minion';
  SELECT count(*) FROM eote_encounters WHERE status<>'closed';
  SELECT count(*) FROM eote_initiative WHERE withdrawn=0;
  SELECT count(*) FROM eote_recovery WHERE test_id IS NULL AND lapsed=0;
  SELECT count(*) FROM eote_treatments WHERE closed=0;
  SELECT count(*) FROM eote_sheets WHERE stims<>0 OR patches<>0;
  ```

- **EotE 103 adds advancement, inventory and combat payments.** Sheet funds and
  weapon load default to zero. No backfill. Before restarting, update the installed
  content file. This build requires `activation` on each active weapon quality and
  `condition` on each spending row. If either field is missing, startup stops and
  names the first row missing a field.

  The 102 reader can start with its
  matching old catalogue but ignores these tables and columns, loses their values
  on Copy and can offer symbols already spent. Never resume play on that pairing.
  Repair forward or reconcile later activity and restore a matched backup. Count
  affected rows on a copy, including archived sheets. Check open posts as well.

  ```sql
  SELECT count(*) FROM eote_sheets WHERE earned<>0 OR experience<>0 OR credits<>0;
  SELECT count(*) FROM eote_weapons WHERE encumbrance<>0;
  SELECT count(*) FROM eote_talents;
  SELECT count(*) FROM eote_gear;
  SELECT count(*) FROM eote_spends;
  SELECT count(*) FROM test_versions WHERE json_extract(record,'$.key')='crit_buy'
    AND json_type(record,'$.ordinary') IS NOT NULL;
  ```

- **EotE 104 adds positions to talent purchases.** The nullable code, spec and
  box columns preserve typed entries. A partial unique index reserves each placed
  box once per sheet and specialisation. Keep the matching content file. Before
  rollback count affected rows, including archives, on a backup copy.

  ```sql
  SELECT count(*) FROM eote_talents WHERE box IS NOT NULL;
  ```

  The 103 reader needs its earlier content file without trees. It displays name,
  tree and row but Copy drops all three new fields. On upgrade those copies can
  match by name, tree and row only where unambiguous. The earlier reader cannot
  check links or preserve box identity in copies. Pause writes and repair forward
  or restore a matching backup after reconciling subsequent play.

- **EotE 105 adds guided drafts and a species grant flag.** Rehearse on a
  stopped backup copy. Compare existing sheets and their children, check
  foreign keys and restart twice. Existing talents default to zero for
  `granted`. Before rollback settle open step confirmations and count
  both kinds of record including archives.

  ```sql
  SELECT count(*) FROM eote_creation;
  SELECT count(*) FROM eote_talents WHERE granted=1;
  ```

  Pair 104 with its content file without `creation`. It ignores saved
  choices and the grant flag, can flag a free rank as unpaid and drops the
  flag on Copy. Keep affected sheets out of play until upgrading again.
  Preserve the newer files together and reconcile any intervening changes.

  A 105 reader that ends guidance at Apply pauses drafts whose stage is
  `applied`. Finish them on the newer code before rollback. Switching to
  typed entry on the older reader discards the pending notes and choices.

- To return from store version 2 to a version 1 reader, restore the stopped store backup.
  Recheck server choices and publication after restart.
- Imperium Maledictum migration 011 retires earlier controls once. Reopen menus.
  There is no generation reset tool for its backups. A restore keeps the generation and
  can still accept controls posted after the backup.

Also check every affected game's rollback instructions. Retain the newer database
and private inputs together. Restore matching code, database and content wherever
the earlier release cannot preserve play.

- CoC uses the journal procedures below. Never reuse issued numbers.
- [Imperium Maledictum](../im-setup.md) requires the earlier matching set for guided
  creation. Settle open requests first. Keep writes paused and repair forward where
  campaigns or talent requests require it.
- [Mothership](../mothership-setup.md) requires the earlier database and private file
  together for covered saves, debt, downtime and contractor changes. Match ship data
  to the release that can administer it.
- [Edge of the Empire](../eote-setup.md) needs the catalogue for that version with
  stable keys for saved scores and skills. Check it against a copy before resuming.

## Moving from the original database

For the first game's original database, rehearse on a backup at migration 195 and an
unused local destination supporting hard links. Never serve that copy. Compare three
sheets, a campaign's History and Console. Verify [schema refusal](../../data/sql/README.md)
in both directions. For replay use identical form templates and omit only the retired
participation scores and skill mark on old rows.

1. Stop the service, prevent restarts and take the final backups above. Keep the original
   read-only outside backup rotation. Pull and install requirements.
2. As the service user run `python scripts/copy_coc.py BACKUP data/coc_journal.sqlite3`
   with that final backup and an unused destination. For **every later switch** use
   `python scripts/copy_coc.py --served LAST_JOURNAL BACKUP NEW_PATH` with the journal
   last served to this application and a fresh final backup. This reserves previously
   issued numbers and advances the generation. Without the last journal stay stopped.
3. Verify paths, counts and generation (first switch from `!00` to `!01`). The copier
   checks the snapshot, closes open questions and marks pending notices offline.
   Give closed-question lines privately to the Keeper. If interrupted, identify and
   remove the copier's temporary directory containing the partial `journal.db`.
4. Point both the service (`COC_DB_PATH` in `bot.settings`) and backup job at the
   verified journal. Restart, restore the restart policy and check the log. Run the
   backup job and verify `SELECT name FROM schema_migrations ORDER BY version LIMIT 1`
   returns `001_coc.sql` on that backup. Reopen menus and review unfinished choices.
   Membership requests survive.

An original file nearby can block startup or migration of an empty, missing or
generation-zero destination. Preserve both files and check for play. Never bypass
the warning on a live upgrade. Only for an independent new game, set the process environment
variable `COC_NEW_DATABASE` to its exact absolute database path.

### Returning to the original release

Only before the journal accepts play can you stop the service, prevent restarts, preserve
the last served journal and restore the old release, path and write access. Run only
the previous deployment. Discard newer controls because old code cannot check stamps.
After any play, or when uncertain, stay stopped, back up and repair forward on the
journal. The original database could reissue record numbers.

## Restoring a journal backup (CoC only)

This copier cannot reset other games’ generations. Stop the service and prevent restarts.
Preserve the last served journal as `ABANDONED`.
Keep the backup intact and use a separate working copy from this installation as
`RESTORED`. Never reopen an old journal directly. Without the last served file stay stopped.

```sh
python scripts/copy_coc.py --after-restore ABANDONED RESTORED
```

Check paths, counters and generation. This reserves numbers used since the backup and
advances the generation beyond both files. Investigate refusals about order or reserved
numbers before proceeding. Never swap arguments to force success. Once a restored file
has served, never serve another restore from the same abandoned journal. Their stamps
can match. Point the service and backup job at the verified file, restart, restore the
restart policy and tell players to reopen menus and account for lost play.
