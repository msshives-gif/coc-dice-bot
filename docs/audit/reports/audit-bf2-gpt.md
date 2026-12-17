AUDIT TK2-B
THE GATE: FAILED — The first-round findings in scope are closed, but a post-commit database read failure can leave the same request active and produce two recorded rolls.

Reviewed the frozen fa4a367 copy. All probes, reconstructed code, mutations and logs are under work-b/. No changes to src/ or papers/.

FIRST-ROUND FINDINGS

| Finding | Verdict | Replay and result |
|---|---|---|
| A MINOR 2 — raw difficulty autocomplete | CLOSED | matrix.py passed both `"hard"` and `"Hard"` as raw strings. TABLE returned `['scary:intimidate']`. LOUNGE returned both effect values. Replanting M13 failed `test_z7_the_declare_list_reads_a_raw_difficulty`, four failures. |
| A MINOR 3 — presses extend the request | CLOSED | dispatch.py, real local discord.py ViewStore with a controlled clock. A bystander moved the library's expiry from 1800 to 3500. The roller at second 1900 received “This request has ended”. Database dump unchanged. The new independent deadline works. See MINOR 1 below for its starting instant. |
| A NOTE 1 — stale caller comment | CLOSED | tests/test_lane_r.py:1281–1283 now correctly identifies run_check. Source search found the command and both request roll buttons using it. The complete lane R file passed. |
| A NOTE 2 — unchecked Keeper effect | CLOSED | pins.py returned `rt_impossible`, `rt_impossible`, `rt_choose` for easier on Regular, bonus at +5, and an unsupported effect on Hard. All dumps unchanged. Replanting M14 failed `test_z7_roll_with_an_effect_no_longer_possible_is_refused`, one failure. |
| A NOTE 4 — names can ping | CLOSED | delivery.py used a hero named `<@222222222222222222> @everyone`. Captured discord.py's outgoing request, pick, cancellation, private-result edit and webhook follow-up payloads locally. Every payload had `{'parse': []}`. The name remained visible. |
| A NOTE 5 — campaign or hero changes | CLOSED | pins.py replayed leave, archive, unlink, relink and rejoin with Newt, both roll buttons, starting private. All ten closed without a roll. Identical complete SQLite dumps, zero changes, no open transaction. |

I also replayed A MINOR 1. After Carol picked easier and was demoted, confirmation cleared the pick and returned the request to waiting. Rolling without the talent still worked. A NOTE 3 is addressed too. Nonzero requested dice appeared with the correct direction and magnitude.

The overlapping findings from review B concerning campaign identity, investigator identity, simultaneous pick changes, the deadline, request wording, mentions and bilingual rule summaries also passed my checks.

NEW FINDINGS

MAJOR 1 — A failed read after commit leaves a live request capable of a second roll.

cocbot/pulp/roll_talents.py:436–439,484–485
cocbot/rolls/service.py:274–276
apps/discord_bot/roll_views.py:430–470

Ran work-b/retry.py and work-b/busy.py.

The service commits the roll and then reads it back. The request marks itself closed only after run_check returns. A database exception between those two steps leaves the committed roll in SQLite and the request open. An empty declaration has no stored request-id replay check.

Exact reproduction using the real local ViewStore and a real SQLite lock:

1. Alice opens a private campaign request for Hard Intimidate with Scary. The Keeper picks easier.
2. Alice presses Roll without the talent.
3. At the first SELECT after COMMIT, a second connection takes an exclusive lock on the temporary database. It can already read roll #1, natural 65.
4. The service's read fails with `OperationalError: database is locked`.
5. Release the database lock. Alice presses the same button on the same message.

Output:

    request 10001
    press 10003 ... responses 0 closed False finished False lock False
    press 10004 ... responses 1 closed True finished True lock False
    rolls [(1, 65, 'private'), (2, 25, 'private')]
    talents []

The first press delivers no response. The original request remains active. On retry, the table sees the ordinary private-completion line and Alice receives 25. The Keeper's History contains both #1, 65 fail, and #2, 25 hard.

The interruption probe independently reproduced the following outcomes.

| First press | Retry | Stored rolls |
|---|---|---|
| With | With | One, replayed |
| With | Without | Two |
| Without | Without | Two |
| Without | With | Two |
| Without | Cancel | One, despite the cancellation saying “Nothing was rolled.” |

This requires a database failure in a narrow interval. I deliberately induced that condition. I did not reproduce duplication through ordinary simultaneous presses. The second reproduction used the original dispatched view, original button ID, normal service transaction and genuine SQLite contention. No second view was manufactured.

This meets the stated MAJOR bar because one request produced two recorded rolls.

MINOR 1 — The deadline starts before posting finishes.

apps/discord_bot/roll_views.py:342,407
apps/discord_bot/main.py:180–184
docs/PULP.md:451–452,809–811

Ran pins.py with a fake response that advanced the controlled clock by two seconds during initial send_message.

At 1,798.5 seconds after the response finished posting, the roller received:

    This request has ended: it lasts 30 minutes from when it was posted.

The view records monotonic time in its constructor, before the send. The original extension defect is closed, but initial delivery latency shortens the advertised window.

I also held a pick edit while Roll without arrived at age 1,799.9 seconds. Releasing the edit at age 1,800.1 produced the expiry refusal. The check uses time at lock acquisition.

Neither case wrote a roll. MINOR, independently of the gate failure.

MINOR 2 — An unsuccessful pick edit can leave the displayed pick and internal pick different.

apps/discord_bot/roll_views.py:423–425,436–438

Ran overlap.py.

The Keeper first successfully picked easier. I retained the displayed confirmation button, then made the Keeper's change to bonus die raise during edit_message.

The internal pick became bonus_die. Alice's original confirmation received:

    The Keeper's pick changed before your roll: nothing was rolled. The request shows the current pick.

The table still had the easier message because the edit failed. The refusal's final sentence was false. No wrong roll occurred. The lock released and cancellation still worked in the callback probe.

NOTE 1 — The default tests do not catch two of my ten mutations.

tests/test_lane_tk.py:642–665,759–786

The demoted-picker test covers confirmation with the talent. It does not establish that Roll without remains independent of that person's authority.

The deadline test accepts 29:59 and rejects 30:00. A deadline shortened by half a second survives.

Both production behaviors passed my independent probes. These are test gaps.

NOTE 2 — The campaign rule row's word “visible” is ambiguous.

docs/CAMPAIGNS.md:73

The final clause says only a participant's visible roll asks the Keeper. In matrix.py a participant's campaign-private roll also asked the Keeper whenever hidden was false and both effects were available.

The preceding hidden:true exception is correct. docs/PULP.md:418–424 states the distinction explicitly.

NOTE 3 — The existing result-button expiry description overstates when buttons stop answering.

docs/PULP.md:807–808
apps/discord_bot/roll_views.py:114,158–172
cocbot/pulp/roll_talents.py:523–524
cocbot/rolls/rules.py:150

Ran dispatch.py with an ordinary result holding Luck and Night Vision buttons. The local dispatcher extended its timeout after a bystander pressed at second 1700 and still answered that bystander at second 1900.

The service separately returned `luck_expired` and `rt_apply_expired` at age 1900. No late spend or application was permitted. This is inherited behavior and a documentation distinction.

INDEPENDENT SETTLING TABLE

Ran matrix.py through the actual registered /check callback, with temporary SQLite databases and fixed dice.

All 720 requested cells passed. I also made an undeclared check in every cell to examine the result controls.

| Outcome | Cells |
|---|---:|
| Bonus die | 144 |
| Easier | 96 |
| Keeper request | 36 |
| rt_choose | 252 |
| rt_impossible | 48 |
| rt_not_pulp | 144 |
| Total | 720 |

The authored expectations were:

| Difficulty | −5 | 0 | +4 | +5 |
|---|---|---|---|---|
| Regular | Bonus | Bonus | Bonus | Impossible |
| Hard | Both | Both | Both | Easier |
| Extreme | Both | Both | Both | Easier |

For both possible effects, only a campaign participant under keeper selection with hidden false started a request. Campaign visibility made no difference to selection. Every request was public.

Player selection, the Keeper's personal hero and outside-campaign rolls required an explicit effect. For example:

    Say which use of Scary you mean: pick one of ``scary:intimidate:easier``, ``scary:intimidate:bonus_die`` from the list. Nothing was rolled or spent.

Regular at +5 refused with “Scary cannot give a bonus die on this roll”.

The 144 DM cells used review A's fixture, which selects Ada for the guild only. They returned “Talents are declared or applied only where the Pulp ruleset is in force.”

I repeated all 144 DM cells after selecting Ada as the default hero. Results were 36 bonus, 24 easier, 72 choose, 12 impossible, zero requests, zero mismatches. This accounts for the different DM observations in the first reviews.

No two-effect application button appeared in any of the 864 undeclared controls. The rolled declarations likewise had none.

edges.py additionally exercised Handy on Electrical Repair and Operate Heavy Machinery across every net count from −5 through +5, all three difficulties, inside and outside the campaign. All 264 direct service application attempts returned `tk_apply_before_roll`.

UNCHANGED ONE-EFFECT AND PAID PARTS

I reconstructed the pre-lane production code and talent data under work-b/pre by reversing the whole-lane diff. copies.py verified every reverse hunk against the frozen source before applying it.

compare.py ran matching checks against both versions.

    button 264 different 0
    decl 132 different 0
    apply 16 different 0

These covered all eight free one-effect parts, the thirteen one-effect insane declarations and Master of Disguise. The button comparison covered all eleven net dice counts, all three difficulties and both campaign and personal play.

Master of Disguise paid 10 Luck on each successful declaration, refused at +5 without writing a roll, and left personal and campaign Luck at 30 each from starting values of 50. Both versions agreed.

ROLL AND RECORD EQUIVALENCE

Ran pair.py. All 36 paired comparisons passed.

Three talents × two effects × three net dice counts × two visibilities. Both campaigns used matching rules versions. One used Keeper selection and the other player selection.

Compared every stored roll field apart from timestamps and the expected talent_pick difference in the rule snapshot. Compared all talent fields apart from timestamps and the distinct interaction IDs, which were independently checked against their originating commands. Compared complete embed dictionaries, button labels, emoji and styles, result privacy and private Keeper event lines.

| Effect | Asked net | Recorded net | Difficulty | Natural |
|---|---:|---:|---|---:|
| Easier | −2 | −2 | Regular | 75 |
| Easier | 0 | 0 | Regular | 65 |
| Easier | +4 | +4 | Regular | 15 |
| Bonus | −2 | −1 | Hard | 65 |
| Bonus | 0 | +1 | Hard | 25 |
| Bonus | +4 | +5 | Hard | 15 |

Every declaration recorded the correct talent, part, effect, actor, `declared` and zero Luck cost.

Example private Keeper history:

    private roll: #5 Intimidate 50 (hard): 25 hard · 🤖 Auto · Scary: declared before the roll: a bonus die

All eighteen private pairs delivered the result ephemerally. Their public request edits contained no result embed or controls. All eighteen public pairs replaced the request with the result.

PIN, LOCK, WINDOW AND REPLAY

Pin — apps/discord_bot/roll_views.py:277–308,439–445,502–513.

Both roll buttons supply the originally stored campaign and investigator IDs. run_check first replans with the stored guild, channel, subject and hidden setting. It compares the active campaign ID, requires participant context, and checks the resolved investigator ID. Roll with it also rechecks the stored picker's authority in that campaign.

The ordinary command supplies neither pin nor picker. No ordinary command behavior changed in the comparisons above.

For every refused campaign or investigator pin, pins.py observed:

    dump equal True
    tx [(False, 0), (False, 0)]
    closed True locked False

Those transaction observations were taken before each connection closed. The public request said it no longer applied, with an ephemeral explanation for the roller.

Demotion cleared the pick and left the request open. Fresh skill values, changed selection rules and changed visibility behaved as required. Changing to 7e refused the declaration and left it open.

At the service boundary, keeper_picked=True alone does not establish authorization. edges.py showed that omitting picker, or omitting pin while supplying picker, bypasses that additional check. No request callback I found omits the required arguments.

Lock — apps/discord_bot/roll_views.py:414,430,489.

Pick, roll and cancel use the same per-view asyncio.Lock. The lock encloses permission checks, state changes, the service call and response delivery. async-with released it on every tested return and raised exception.

I instrumented the existing overlap helper. For both press orders it recorded:

    ['ready', 'blocked', 'release', 'release']

The second callback genuinely waited inside the first callback's pending edit. The tests do interleave presses.

My event-gated probe exercised all ordered pairs of confirmation, without, change of pick and cancel, both initial effects and both campaign visibilities.

    public 32 orderings Counter({1: 18, 0: 14})
    private 32 orderings Counter({1: 18, 0: 14})

No case produced two rolls. A stale confirmation refused. A completed result was never overwritten.

Injected failures during pick, refusal, roll edit, cancellation, invalidation, demotion, service execution, rendering and private follow-up all released the lock. Delivery failures after closure left the stored roll available and the view closed. The post-commit service exception in MAJOR 1 occurs before that closure.

Window — apps/discord_bot/roll_views.py:342,401–410.

The absolute check is `monotonic() - posted_at >= 1800`. In pins.py, a bystander and a Keeper pressed at minute 28. A pick at 1799.999 succeeded. At 1800 and 1860 the roller was refused with identical dumps. The library's sliding timeout cannot extend the effective deadline.

Replay — cocbot/pulp/roll_talents.py:330–339,436–439 and data/sql/105_roll_talents.sql:23.

Ordinary with/with, without/without, with/without and without/with each produced one roll in both visibilities. Replaying the original press after closure returned “This request is closed.” No database change followed.

The stored declaration uses the original command interaction ID. Independent requests 10107 and 10109 produced distinct rolls 9 and 10.

A deliberately reused declaration ID from the same actor replayed the original roll despite a different declaration. Bob using Alice's ID received `pulp_request_reused`. The database uniqueness constraint protects recorded talent request IDs. No natural ID collision was found.

An empty declaration has no such persisted key. Two direct empty-declaration calls with the same ID produced rolls 11 and 12. Ordinary view closure prevents that in normal use. MAJOR 1 demonstrates when that protection is lost.

DATA, STRINGS AND DOCUMENTATION

copies.py recursively compared the parsed talent JSON against the reconstructed version, including types, keys, ordering and list lengths. Exactly three values changed:

    /talents/30/parts/0/text
    /talents/35/parts/0/text
    /talents/36/parts/0/text

They are Scary, Shadow and Handy. No ID, key, mode, on, apply or other field changed.

    data.validate []
    doc comparison 86 86 0

The Talents in play table agrees with the data row for row.

compare.py drove /keeper rules, /campaign info and the actual /keeper panel command in English, Chinese and both, for standard 7e, Pulp with Keeper selection and Pulp with player selection.

overlap.py compared bilingual output against the corresponding monolingual lines:

    standard each line once in all 3
    pulp each line once in all 3
    player each line once in all 3

All three English 7e surfaces matched the reconstructed pre-lane text exactly. All three English Pulp surfaces matched after removing only the newly added selection clause. No prior setting disappeared.

Review B's rules-switch example produced 1,145 characters with a 40-character campaign name and 1,225 with an 80-character name. Both ended with the complete Chinese Luck explanation.

The talent sections and section 7 agree with the tested ordinary behavior apart from the timing and wording findings above. The previous bilingual result and Luck-button repetition from review B MINOR 4 remains reproducible. For example:

    Hard / 困难: −40 Luck / Hard / 困难：−40 幸运

This is inherited result formatting outside Z6's three rules-summary surfaces. I found no regression there.

BOT-WIDE MENTIONS

apps/discord_bot/main.py:42–45 sets `discord.AllowedMentions.none()`.

The configured values were:

    everyone=False, users=False, roles=False, replied_user=False

The bot's default prevents parsed user, role, everyone/here and reply notifications. It applies to ordinary sends, interaction replies, edits and follow-ups that inherit the client default.

I searched apps/ and cocbot/ for explicit allowed-mentions arguments, mention construction, notification dependencies and reply paths. There is no competing allowed-mentions setting.

Intentional mention text occurs in campaign information and membership confirmations, Keeper roster, pending requests, detail and history screens, and the after-roll actor attribution. These identify people. I found no workflow relying on the recipient receiving a notification.

Public user-controlled text also passes through the request and its later edits, public Pulp results and campaign talent announcements. delivery.py confirmed empty mention parsing on the new request paths and a webhook follow-up. Actual Discord notification delivery was not tested.

TEST QUALITY AND MUTATIONS

The settling table, button conditions, fixed dice, effect records, authorization messages and most new expectations in tests/test_lane_tk.py are authored independently.

Exceptions and limits:

- Lines 237, 378 and 435 obtain expected wording from render(), the same catalogue used by production.
- Lines 82–86 enumerate the current data through production readers, then compare against authored tables. The tables provide an independent check of the surviving census.
- Lines 558–563 compare row counts across tables. An update preserving row counts can escape that helper. My pin probes compared full dumps.
- Lines 973–984 select catalogue entries dynamically and check their count and structural consistency. That does not establish the correctness of every translation.
- The overlap tests actually overlap. The clock test controls the application clock and exercises the exact deadline. It does not model initial delivery delay or the library's independent inactivity timer.

Each mutation below ran the complete tests/test_lane_tk.py against a scratch copy, with the original restored between mutations. Counts are pytest-reported failures including subtest failures.

| Mutation | Result |
|---|---:|
| A13 Ignore raw-string difficulty | 4 failed |
| A14 Accept Keeper effect without membership check | 1 failed |
| 01 Remove campaign-ID comparison | 2 failed |
| 02 Remove participant-context requirement | 2 failed |
| 03 Require the old picker's authority even for Roll without | SURVIVED |
| 04 Give each callback a fresh lock | 2 failed |
| 05 Ignore a changed displayed pick | 1 failed |
| 06 Allow the exact 1800-second boundary | 9 failed |
| 07 Expire half a second early | SURVIVED |
| 08 Enable user mentions | 4 failed |
| 09 Display negative penalty magnitude | 1 failed |
| 10 Pass an already bilingual rules summary into the enclosing message | 6 failed |

Eight of my ten mutations were caught. Both surviving first-round mutations were caught.

The mutation removing the effect-membership check specifically failed the unsupported `drop_penalty` case. It returned `rt_impossible` where the authored expectation was `rt_choose`.

TEST RECEIPTS

All runs used the specified interpreter, PYTHONDONTWRITEBYTECODE=1 and pytest's cache provider disabled.

| Frozen src run | Passed | Subtests passed | Warnings | Seconds |
|---|---:|---:|---:|---:|
| tests/test_lane_tk.py | 32 | 764 | 1 | 16.08 |
| tests/test_lane_r.py | 81 | 495 | 1 | 22.49 |
| tests/test_pulp_data.py | 22 | 239 | 0 | 0.19 |
| Combined data, talent parts, T3, T4 and roll-talents files | 115 | 4,550 | 1 | 13.27 |
| Whole suite | 1,094 | 10,291 | 103 | 110.91 |

No failures on frozen src. The full suite reported itself within its 150-second budget.

NOT COVERED

- Live Discord delivery, notifications, client rendering, command synchronization and restart behavior. No bot startup or Discord connection.
- Natural frequency of the database contention demonstrated in MAJOR 1. The failure was induced at the post-commit read. I found no ordinary overlapping-button sequence that duplicates a roll.
- Independent concurrent bot processes or external campaign writers changing state during planning.
- A complete two-account manual walkthrough, visual accessibility and unrelated Pulp mechanics beyond the requested regression controls.
- Rulebook interpretation. This review used the supplied lane and fix briefs.

DENIALS

None. One search used an unsupported Windows wildcard path and was repeated with the directory and a file glob. An initial probe supplied the wrong fixture source for insane talents and was corrected before comparison.

No long-running jobs remain. All review scripts, reconstructed copies and receipts are in work-b/.