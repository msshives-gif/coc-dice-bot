# The replay

About 2,500 scripted table sequences, played through an offline Discord client with seeded dice and a fixed clock. `replay.py` records what the table would see (every message, edit, control and form) and what the database holds at the end of each sequence. Record the code before a change and after it, and compare: a refactoring must leave the recording identical, and a behaviour change must explain every difference.

The driver registers the bot's commands on offline clients. It never logs in or syncs commands. It disables the optional dotenv import before importing the bot, so no configuration file is read, and it looks for blank character sheets only in the checkout's `data/sheets`.

## Run

From the root of a checkout, with the project's virtual environment:

```
python tools/replay/replay.py <source dir> .replay/<name>.jsonl
python tools/replay/diff.py .replay/before.jsonl .replay/after.jsonl
python tools/replay/cmp_tables.py .replay/before.jsonl .replay/after.jsonl
```

`<source dir>` is the checkout to record: `.` for this one, or another worktree or an exported copy of an older commit. Use the SAME driver (this one) for both recordings, and the same interpreter and discord.py. The source must include `tests/` (the driver uses the suite's fakes and prepared database) and `data/sql/`. The script strips its own directory from the import path and checks where the bot and test modules came from. Each run overwrites its output; a full run takes about 150 seconds. Recordings are large (about 70 MB): keep them in the git-ignored `.replay/` folder and never commit one.

`diff.py` pairs records by scenario and step and reports numbered messages, embeds, fields, controls and table rows that differ; it flags reordered records and byte-only changes. Exit code 0 means byte-identical, 1 a difference, 2 a read or format error. `cmp_tables.py` compares only the database state, table by table.

Keep all test imports together after the clock is installed. Importing a fixture earlier can bind the real clock in the roll service and expire old prompts.

## Reading the transcript

Each numbered step records the actor, action, inputs, consumed dice as `[minimum, maximum, result]`, and an ordered list of messages. Edits carry the resulting contents of the addressed message, including embeds and controls. Private responses, follow-ups, forms and deferrals are distinguished. A scenario exception records its type and message and ends just that scenario. A missing required control produces an `unavailable` step. In the original `A.psychic.hp-dead`, step 4 closes the cost because Ada is dead. Step 5 records the absent CON button.

A final `state` record carries the one-line description, ruleset, language and rows keyed by table and primary key. Read `campaign_events` in numeric event ID order. A non-null `reverted_by_event_id` identifies a reverted event. The dump includes the three investigators' resources, POW and revisions, active and removed conditions, changes relative to the seeded fixture, roll details and events, combat records, Pulp events, ticks and question receipts. Deleted rows carry `deleted: true`. JSON objects and arrays stored as strings in rows are decoded. Catalogues, migrations, preferences and unrelated campaign rows are excluded.

For D–G and R, the inputs include the interaction channel. The snapshot keeps every investigator column for the three players' main sheets and the main player's other sheets, including drafts, imports and archived copies. It compares related tables across both campaigns to capture transfers. A state is the end of a sequence. For intermediate changes, read the replies, sheet pages and ordered outbox or History entries. An unchanged row in a delta table is omitted.

## Coverage

| Family | Scenarios | Numbered steps | Chinese scenarios |
| --- | ---: | ---: | ---: |
| A · A hero takes a hit | 463 | 2,569 | 8 |
| B · A question waits | 327 | 1,776 | 8 |
| C · A roll is settled | 197 | 917 | 8 |
| D · Creation | 263 | 5,869 | 108 |
| E · Finished sheets | 386 | 2,942 | 125 |
| F · Joining and carrying | 88 | 1,280 | 44 |
| G · PDF exchange | 40 | 452 | 20 |
| A–G | 1,764 | 15,805 | 321 |
| R · Restart during play | 712 | 12,556 | 0 |
| Total | 2,476 | 28,361 | 321 |

Each campaign starts with a Keeper, an assistant and three players. Standard 7e has optional Luck spending enabled. The main heroes have maximum HP 24 and 12 respectively.

- **A** includes damage posts (178), damage thresholds (16), typed changes and console forms (209), table and injury effects (38), psychic costs (10), dying (4), hourly checks (2), the Tough Guy form (4) and a personal sheet at zero (2). Posts cover one shot, multiple shots, automatic fire at one or three targets, three blast rings and NPCs attacking or fighting back. The matrix samples starting HP and conditions, armour, resistance, early or late payment and History reverts. A multi-hit retry reverts the most recent eligible HP line. The Battered retry uses the new control supplied by History.
- **B** covers 26 kinds of prompt. The counts below include all language variants. Each kind exercises its available choices, repeat presses, role checks, departure, campaign end, expired controls, restart and relevant intervening changes. The first answer is the one used for these probes. Some other actors are authorised by the game.
- **C** includes skill verdicts (17), Luck upgrades (13), pushes (7), tick withdrawal (2), ignoring a fumble (1), augmentation (14), combined rolls (16), opposed comparisons (36), changed winners (2), typed pending checks (37), healing (16), consecutive treatments (8), Psychoanalysis (4), psychic payments (6), talent runs (10) and Extreme damage (8). The opposed matrix uses equal dice with lower, equal and higher opposing targets. Another pair of cases changes the winner through Luck.

| B prompt | Cases | B prompt | Cases |
| --- | ---: | --- | ---: |
| Insane Constitution | 12 | Zero HP | 13 |
| MP shortfall | 15 | Shortfall reaching zero | 12 |
| Psychic cost CON | 12 | Console confirmation | 14 |
| Bout on adjustment | 13 | Bout on table result | 11 |
| Blast ring | 14 | NPC damage form | 13 |
| Augmented shot | 13 | Injury Apply | 11 |
| Fatal First Aid | 13 | Fatal Medicine | 12 |
| Tough Guy | 13 | Treatment month | 11 |
| Belief | 12 | Reduce with Luck | 13 |
| Day recovery | 12 | Rest recovery | 11 |
| Development recovery | 11 | Keeper talent choice | 14 |
| Roll Luck | 15 | Multiple-shot Luck | 12 |
| Blast killing blow | 13 | Automatic hits at zero | 12 |

### Reading D–G names

The pattern is `family.ruleset.route[.detail…].language`. The ruleset is `7e` or `pulp` at the start and the language is `en` or `zh`. A route can change the draft's rules or take the original character to the other table. Boundary probes use English.

- **D** uses `D.7e.cap.manual.review.en` and similar names. The first detail is `free` for no campaign, `cap` for a campaign with the 80 limit, or `open` for no limit. Campaign cases request the opposite ruleset so the campaign must decide. Methods are `manual`, `roll`, `quick_fire` and standard-only `point_buy`. Each has `basic` (skill form and unchecked confirmation) and `review` (Accountant, choices, allocated skills, story, gear and weapon). Of 84 main paths, 42 finish unchecked, 24 pass Review directly and 18 confirm unspent points. Other branches use `listen.80` or `listen.81`, `draft` for repeated or stale submissions, recovery, rules and wizard screens, `extra` for age, rerolls, review corrections, join offers and Pulp options, `special` for grouped choices and specializations, and `edge` for form limits. These probes can end in a draft.
- **E** starts from a finished sheet. `table` is the current campaign channel, `away` is the lounge while still playing and `free` leaves the campaign first. For example, `E.pulp.free.mind.restart.en` follows the INT form across a client restart. The field paths also use `save`, `twice` and `stale`. Other paths exercise the skill command, weapon catalogue, weapon edits and ammunition, armour, all backstory boxes, key connection, portrait, money, gear and sheet pages. `keeper` covers Change sheet, commands, quiet and away delivery, repeated answers and intervening edits. `edge` probes numeric limits. Short named cases include belief, archive and restore, unchanged saves and joining while a form is open.
- **F** uses a membership route followed by `clean` or `marks`. The latter adds a phobia, improvement tick and damaging hit before leaving, removal, approval, refusal, replacement, invitation, copy or campaign end. `cross` tries the other ruleset with the gate closed, opens it, joins and returns to the original campaign.
- **G** uses `basic`, `review`, `marks`, `unconscious`, `dying`, `warning`, `duplicate`, `foreign`, `broken` and `export`. The attachment uses the tests' small in-memory AcroForm with fields from a seeded sheet. It has no document metadata or artwork. The status cases finish, ask to join, get approval and open the resulting sheet. Export records the player and Keeper replies when blank PDFs are absent.

### R · Restart during play

| Group | Scenarios | Numbered steps |
| --- | ---: | ---: |
| rolls | 72 | 483 |
| fight | 62 | 692 |
| hurt | 55 | 465 |
| sanity | 42 | 324 |
| panels | 399 | 9,885 |
| twice | 74 | 671 |
| announcer | 8 | 36 |

Two full runs with different Python hash seeds give byte-identical files.

Read a name like `R.hurt.aid-saved.old.pulp` as group, point of interruption, way back in, and ruleset. In this case a failed First Aid roll has already been raised with Luck. After the restart the healer presses the old Heal button, follows the reply to roll #1 and treats one of two injured people. Compare `aid-luck`, where Luck is spent after the restart.

- **rolls** follows Push, Luck, Tick, combined and opposed checks, talent decisions, concealed checks and psychic payments. The Keeper, assistant, subject and another participant try the concealed roll number.
- **fight** follows damage, armour, target and hit menus, splitting shots, automatic fire, blast distances, NPCs, Tough Guy and a jam. Check both the ammunition on the weapon and which hits have already been applied.
- **hurt** follows wound, dying, hourly and weekly rolls, First Aid, a fatal push, Avoid death and a killing blow.
- **sanity** follows a partly rolled party prompt, reducing a loss, INT, belief, Mythos, both bout tables, a running bout, an insane talent and self-help.
- **panels** covers Set, the Console, History, join approval, development, rest, Luck recovery and finished sheet forms. Add condition and Change sheet save on submission. The separate confirmation cases exercise Adjust and removing a condition.
- **twice** either replaces the client again after recovery or has two actors open independent copies and answer in order. The latter uses one restart.
- **announcer** interrupts final delivery of a real skill edit by temporarily suppressing the announcer's delivery function. The committed outbox is left intact. Two fresh clients run the real startup sweep, then the player opens the sheet. Compare one pending edit, a quiet Keeper edit, both together and two pending edits by different players. Look for `channel` messages and the delivery and late flags in `sheet_outbox`.

The routes are `old` for a dead button, menu or form, `rolls` for the numbered roll, `panel` for the Keeper Console and its links or commands, and `typed` for a fresh command. A `restart` step replaces the offline client and runs its ready handler. If it names a control, the same step includes the first attempt on that dead control. An `old control` step goes back to a message on the same replacement client. Follow the actor and message IDs, especially for private copies. A dead form sends its identifier. Values are typed again on a live form.

Draft names use `R.panels.draft.method.screen.ruleset`. Each cut plays the corresponding D path up to the named interaction, then tries the old control and uses the recovered view or reopens Morgan by name. A box, its form and its save preview are separate cuts. The main paths use the capped campaign and Accountant, including age or archetype and talents, occupation choices, allocation, backstory, gear, weapons, Review, unspent points when applicable, and unchecked completion. Point buy is standard only. The `extra` paths sample side screens such as age changes, grouped choices, specializations, experience packages and ruleset switches. They need not finish the draft. R uses English.

The fake client holds views alive during play so Python garbage collection cannot decide whether a live post gets edited. R drops the four weak post lookups when replacing the client. It also fixes SQLite's one-argument `julianday('now')` to the replay clock for decisions that calculate elapsed time. No database is restored from the recording. The client restart leaves the Python process and in-memory SQLite database running. The sweep does not model a crash between Discord accepting a post and the database recording delivery.

One path ends in `unavailable` on purpose: in `A.psychic.hp-dead` the cost is closed because the hero is dead, and the next step records that the CON button is gone. A new `unavailable` step after a change means a person at the table would have had nothing to press.

## Add a case

Add a uniquely named `case` before `asyncio.run(run())` at the foot of `replay.py`. Use one of the existing helpers and a single-line description. For example, these are independent additions.

```python
case("A.example", "Take 8 HP through an open Keeper adjustment.", direct, "open", 8)
case("B.example", "Choose half blast damage in Chinese.", waiting, "ring", "answer", 1, zh=True)
case("C.example", "Push a failed skill to 09 in standard 7e.", skill_roll, 80, "push", 9, std=True)
```

For a new sequence, write an async helper taking `g` first. Use `g.cmd`, `g.check`, `g.keep`, `g.press` and `g.submit`. Keep a returned post to press it later. `P`, `E`, `T`, `K` and `A` identify the main player, second player, third player, Keeper and assistant. A control can be named by attribute path, zero-based index or a label fragment prefixed with `~`. When a step also edits a prior roll, select the intended roll's view explicitly if both have the same button. New waiting prompts use `questions` plus an opener in `question` and any additional change in `intervene`.

## Determinism and limits

- Each case gets a private copy of the suite's prepared SQLite database in shared memory. The fixture extends the campaigns of `tests/test_keeper_adjust.py` with participants, skills and weapons. Starting resources and talents are fixture inputs. Wound marks, changes under test, reverts and answers go through the real handlers.
- The Python wall clock and SQLite's `strftime` start at noon UTC on 2026-01-15 and advance one second per interaction. The transcript replaces timestamp strings, Discord time tags and source paths. The database URI and Discord-generated component IDs are omitted. Stable row, interaction and message IDs remain. JSON keys are sorted and files use UTF-8 with LF endings.
- Dice are supplied through the test queue. Percentiles take units then tens. Each action has 80 trailing ones for incidental effects, with all consumed dice logged so a new draw is visible. An invalid or exhausted queue raises.
- In D, characteristic rolls, age checks and random talents use that same queue. D–G check that the clicked button is enabled and the chosen values are on the menu. A form sends the fields listed in the step over the defaults on its opening screen. Grouped occupation choices use zero-based field numbers.
- The cases sample combinations. A defence is followed when the post offers it. Some routes provide no Tough Guy or resistance control. The two bout summary tables use Battered for the HP effect. The casting table has a separate HP loss. The ordinary Luck menu stops at Extreme. The separate Pulp tie spend is exercised.
- Fake interactions cannot reproduce gateway delivery, real timeouts, network errors, simultaneous clicks, or Discord suppressing a second click after a view stops. A repeated press calls the saved component with a fresh interaction ID. Private prompts can be probed by a different actor even when the live client would hide them.
- Restart cases build a fresh offline client against the same database, with no live views, and call the bot's dead-control lookup and reply. They do not restart the OS process. A numbered roll is opened where one exists. Only controls actually reoffered can be used, including the intermediate patient menus and blast Apply. A prompt held only in memory may have no roll number or no way to resume. Expiry uses the expired-message path without waiting out a timer.
- The baseline records observed behaviour, including refusals. It cannot establish rules correctness or cover every possible ordering. A change to a fixture, schema, translated label or Discord serialisation can also cause a difference. Inspect the first differing action before interpreting subsequent changes.
