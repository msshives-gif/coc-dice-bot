AUDIT KV-B
VERDICT: REOPEN — A participant can privately change campaign check targets, and I reproduced two ways to store duplicate rolls. The specific V8 NotFound fix works.

FINDINGS

BLOCKER

None separately classified.

MAJOR 1 — A participant can privately change the values used by campaign rolls.

apps/discord_bot/characters_cog.py:221–244
apps/discord_bot/views.py:221–234, 309–345, 505–513, 549–550
cocbot/characters/service.py:389–412, 681–743
cocbot/campaigns/service.py:151–153

I ran work-b/probe.py against the frozen source.

1. Alice joins Masks with Ada, whose Intimidate is 50.
2. In Masks’ linked channel, Alice runs /character skill with Intimidate 97.
3. The sole reply is ephemeral. There are no follow-ups.
4. Alice runs /check Intimidate in that channel.
5. Alice opens /character edit in the same channel and submits STR 93 through the characteristics form.

Observed:

    Intimidate before                    50
    Intimidate after                     97
    Next stored campaign check target    97
    Campaign events before/after          7 / 7
    STR after the private form           93

Alice sees the new skill value and the edited sheet privately. The Keeper and table receive neither change. They see the changed target when Alice subsequently rolls publicly.

The campaign view substitutes current resources but retains permanent characteristics and skills. The editor disables the resource button, while the characteristic and skill controls remain enabled.

This is pre-existing behavior outside the lane’s changed files. V3 explicitly asked the builder to report additional actions of this kind. It meets the review’s severity definition.

MAJOR 2 — A post-commit CheckTargetError still permits a second roll on one Keeper-picks request.

cocbot/pulp/roll_talents.py:245–250, 498–499
cocbot/characters/check_target.py:75
apps/discord_bot/roll_views.py:551–571, 581–588
tests/test_lane_tk.py:20–25, 1940–1949

I ran work-b/queue.py using the actual button callbacks, the lane Tk interaction fakes and a separate database connection to verify commitment.

1. Open a Hard request and have the Keeper pick easier.
2. Hold Alice’s first roll acknowledgement.
3. Queue Alice’s Roll without and confirm it has acknowledged and is waiting.
4. Release the first acknowledgement.
5. Raise CheckTargetError once at RollService._get after commitment, restricted to the first task.
6. Allow the queued press to finish.

Observed with Roll with it first:

    First committed roll     #1, 25, regular, public
    First private response   ❌ planted target error
    Second committed roll    #2, 67, hard, public
    Public result edits      1

The Keeper and table see the second result. Alice receives the first error privately and can find both rolls in /rolls.

I ran both first buttons under both stored visibility settings. All four CheckTargetError cases duplicated the roll. All four matching NotFound controls retained exactly one roll, delivered the /rolls warning and refused the queued press as closed.

CheckTargetError is a separate exception class. The new wrapper catches CharacterError only. The view treats both classes as stated refusals.

The narrow V8 requirement concerning CharacterError is satisfied. This finding concerns the broader F3 fault model expressly stated in test_lane_tk.py. I found no ordinary SQLite read that spontaneously raises CheckTargetError here. The demonstrated failure requires injection.

MAJOR 3 — Replaying a request without a declaration stores another roll.

cocbot/pulp/roll_talents.py:434–453, 487–494
apps/discord_bot/roll_views.py:548–554
cocbot/rolls/service.py:191–230

I ran work-b/probe.py and independently repeated the ordinary-command case against the reconstructed pre-lane source using work-b/historic.py.

    Same ordinary /check ID 808       #1 natural 25, #2 natural 67
    Same request ID 809, without      #3 natural 32, #4 natural 54
    Same declared request ID 810     #5 twice, second replayed=True

For ID 808 I invoked the command callback twice with the same interaction ID. For ID 809 I delivered the same original command twice, obtained two request views and pressed Roll without on each.

Each invocation generated a public result in the fake. Alice’s stored history contained both rolls. No private campaign history event was involved.

The prior-request lookup and request ID storage in check are conditional on a declaration. An ordinary check and Roll without do not take that branch.

This was also reproducible before the lane. A second press on the same successfully closed view remains protected. I did not establish that Discord routinely redelivers an original command this way.

MINOR 1 — The ordinary command and after-roll button have no response for RollStored.

apps/discord_bot/main.py:168–195
apps/discord_bot/roll_views.py:138–155
cocbot/pulp/roll_talents.py:239–250

With a NotFound injected immediately after commitment, work-b/probe.py observed:

    Ordinary /check     RollStored escaped, one stored roll, zero replies
    Apply button        RollStored escaped, two stored rolls, zero replies

For Apply, the replacement and its applied talent were present. The original message received no update. A subsequent press using a new interaction ID privately reported that roll #2 had already replaced the original.

Neither caller sends the /rolls warning. The Keeper-picks view does. The original roll and replacement remain retrievable, so I have not classified this as a lost roll.

MINOR 2 — Three independently planted mistakes survive the entire suite.

tests/test_lane_kv.py:129–215, 316–343, 432–440

The surviving mistakes were:

- Making extreme campaign healing ephemeral.
- Rewriting an existing private rule to public when another setting changes.
- Advertising hidden checks as available to campaign players.

I verified that each mutation changed the relevant behavior. Full results are under lens 5.

MINOR 3 — Some documentation contradicts the implementation.

docs/ROADMAP.md:44–46 still lists public/private campaign roll settings as implemented.

docs/ROLLS.md:7–12 describes checks as having no stored roll identity or dice record. Lines 134–135 describe the actual persistent system. Line 135 also says no new private campaign event is written, although applying a talent to an eligible old private roll writes one.

docs/PULP.md:464 assumes a roll exists when the warning fails. I injected a planning failure followed by a refused warning. The request closed with zero rolls.

docs/PULP.md:798–799 says a refused first reply to /pulp table leaves a logged result. I injected HTTP 403 at the first response. Counts for rolls, campaign_events and pulp_events remained exactly unchanged. No result reached anyone.

docs/CAMPAIGNS.md:80, 86 and README.md:99–102 describe every roll as visible to the Keeper. Their exceptions elsewhere correctly preserve /roll hidden and nonparticipant hidden checks. The unconditional wording is broader than the implemented guarantee.

NOTE 1 — Delivery failures still permit private recovery of a campaign action.

apps/discord_bot/pulp_views.py:49–59, 92–104
apps/discord_bot/roll_views.py:228–235

I confirmed a campaign Luck spend with a public follow-up that raised HTTP 403. Alice received the result privately. The Keeper retained the campaign event showing Luck 30 → 20. The table received nothing.

A replay also returns the stored result privately without another change. A failed public Luck-message edit is logged and leaves the private confirmation intact.

These are existing delivery and replay behaviors. They do not consult the retired rule. The Keeper’s history retains the resource change.

NOTE 2 — The map contains stale and incomplete entries.

papers/map.md:18, 53–56, 63, 101, 201–205

The pre-lane implementation at 5afbf6a used _roll_body and edit_original_response after acknowledgement. A12 and E5 describe an older callback and edit mechanism.

B3(c) omits the distinct random-talents summary used by the former table writer. B5 describes detail_json as containing every result field, although event_id and replayed are excluded, and campaign recovery also writes an aggregate row.

The five-row reader table omits the Pulp private-result consumers and the private permanent-sheet changes demonstrated above. Some Pulp consumers are described separately in section A.

LENS RESULTS

1. Independent visibility reconstruction

I searched the source before opening the map. The initial non-catalogue search found 160 matches on 139 lines in 25 files. work-b/census.py independently enumerated the executable visibility attribute reads.

The resulting reader list follows.

- /roll, main.py:125–132. Reads hidden directly. A participant can still receive a private result. V2 explicitly preserves this.
- /check planning, campaigns/checks.py:44–45, 76–114. Reads hidden and campaign participant context. Hidden participants are refused before target resolution.
- Check storage, rolls/service.py:213–224. Reads plan.private for visibility and the private participant event. No new participant check reaches that branch through the command.
- Check response, main.py:187–195. Reads the stored roll.private.
- Keeper-picks, main.py:179–185 and roll_views.py:548–580. Public request and public result edit. No private-result branch remains.
- Luck, roll_views.py:117, 160–180, 211–245. Reads original roll privacy and the saved public-message reference. The prompt is private. Old private results remain private. New public results are updated publicly.
- After-roll talents, roll_views.py:138–155 and rolls/service.py:245–260. Edit the original message and copy old.visibility. An old private participant roll can still produce a private replacement and another Keeper history line.
- /rolls, main.py:197–209 and ui/roll_text.py:63, 89. Always caller-only and owner-filtered. Tags use stored visibility.
- Pulp confirmations, pulp_views.py:69–112, 120–210. Private prompt, public outcome, private replay and failed-delivery recovery. This includes the six Luck actions, next-round flow and Keeper recovery.
- /pulp table, pulp_cog.py:243–264. Always public.
- /pulp heal, pulp_cog.py:220–237. Public for hero.ctx, otherwise private.
- Talent additions and removals, pulp_cog.py:281–286, 299–342. Same participant-context decision.
- /pulp recover, wound, talents and reference, pulp_cog.py:172–213, 289–295, 354–356. Private. Recovery is refused in campaign channels. The other three are lookups.
- Declared Luck payment, pulp/roll_talents.py:501–519 and pulp/service.py:558–578. The payment detail defaults to private=False. Its roll follows the normal check response.
- Rules display, ui/keeper_text.py:46–50. Always renders public.
- Old history, campaigns/service.py:677–700, pulp/roll_talents.py:122–146, ui/keeper_text.py:104–140 and keeper_views.py:75, 83. Reads historical event references and talent information.
- Character collection, editing and creation screens remain caller-only. Draft generation is separate from active play. The finished-sheet edits are covered in MAJOR 1.
- Campaign administration, Keeper panels, language settings, validation errors and ownership refusals remain private. They do not decide roll visibility.

No executable reader still uses rules.roll_visibility to decide an outcome. The remaining direct attribute read is validation in campaigns/rules.py:98.

2. The one decision

Both command entry paths reach roll_views.run_check:277–307 and plan_check:290 before RollTalentService.check.

The service calls RollService.roll_check with commit=False. Its two command-facing roll insertion paths are fresh rolls and after-roll replacements. Replacements use the old roll and do not re-plan. Luck updates existing rows.

Direct service calls accepting a hand-built plan can bypass planning. I found no command constructing such a plan.

Eight refusal probes covered a number, characteristic, skill and invalid subject in two linked channels. Every result was:

    kv_hidden_refused    in_transaction=False    total_changes=0

Normal attempts to combine Keeper and active participant roles were refused with keepers_do_not_join and assistant_is_player. I also constructed overlapping stored records in the test database. Keeper and assistant roles both received private rolls with luck_scope none and zero roll-history events. Restoring the player role restored refusal.

Alice participating in X and rolling hidden in Y received an ephemeral personal-hero result, stored private against Y, with no campaign Luck scope.

The declared-request replay went through planning again. Changing it to hidden was refused before the replay lookup. The undeclared replay defect is MAJOR 3.

3. Stored format

Six tested rules/snapshot rows round-tripped byte for byte.

    Explicit private          kv_rules_private_retired
    Existing version 3        private
    Change critical_max       version 4, private
    Version 4 check plan      private=False
    Explicit public           version 5, public

The upstream RAW and standalone serialization assertions passed unchanged. The focused Kv and serialization run reported 13 passed, 172 subtests passed.

I reversed all 12 production-file diff sections in a scratch copy and generated four rolls using the pre-lane commands. The current reader recovered all four, including three with private rules snapshots.

After switching the campaign to public, an old private roll still supported private Luck prompt, cancellation, reopening and spending. The result changed from 32 to 30 through edits of the original message, with zero follow-ups. Its private detail tag and Keeper event remained.

Applying a talent to a separate copy of that old record produced a fifth private roll and a fifth Keeper history reference. Both old talent-bearing history lines rendered.

4. V8

After check’s commit at roll_talents.py:498, the only statement is the return through _after_commit, evaluating roll.id and a lambda that calls _get and constructs CheckOutcome.

After apply’s commit at line 583, the only statement is the corresponding return through _after_commit, evaluating new_id and a lambda that calls _get and constructs ApplyOutcome with old.id.

The wrapper executes read(), catches CharacterError and raises RollStored with the original cause. No remaining ordinary post-commit statement outside the wrapper performs a service read.

The earlier _begin commit clears an existing transaction before the new operation. It is separate from the roll’s final commitment.

NotFound injections produced the correct closed-request behavior on both Keeper-picks buttons. The ordinary command and Apply button allowed RollStored to escape, as reported in MINOR 1. The wider exception boundary is covered in MAJOR 2.

5. Tests and mutations

I independently walked all 154 command-table cells.

    Per stored rule
    Public                        29
    Caller-only                   17
    Other refusal                 29
    Exact Kv refusal               2

    Both rules
    Stored check rows             28
    Private campaign events        0

The table genuinely invokes command callbacks and confirmation buttons. Its expected visibility and Kv refusal text are authored independently.

Limitations:

- Lines 173 and 183 derive the posted-confirmation expectation from production render().
- Other refusals collapse to a generic refusal without checking their specific reason.
- The talent removal compares its visibility against the preceding addition.
- The table does not independently assert every resource change or every non-roll event.
- Some legacy-message expectations use roll_message, which recreates the production visibility split.

Historical fixture comparison against the reconstructed old commands found all four rolls rows equal after excluding timestamps. Differences were a missing request ID in the manually constructed Keeper pick, the former private=True payment detail becoming False, and shifted event IDs because store_rules omits the rules-change event.

The old-row helpers therefore faithfully reproduce the relevant roll rows but do not reproduce every related historical record.

Independent Tk census:

    Awaits                  33
    Matrix cells           300
    Failure scenarios       45
    Fault scenarios         44
    Catalogue strings       29

There are 33 actual awaits. The former private result’s edit and follow-up account for the reduction from 35.

Per stored visibility, the matrix contained 98 changed-screen cells, 22 initial-screen cells, 12 unlinked, 10 withdrawn and 8 after-commit. Total 150 × 2 = 300.

The failure scenarios total 45 across the 33 await sites, including the deliberately unreachable initial-response branch with zero scenarios. Four scenarios disappeared with the two removed private-result awaits.

The fault count remains 44. Fourteen Discord-call scenarios exercised two outcomes each, plus nine exception scenarios and seven cancellation scenarios. The four new NotFound cases replaced the four removed private-result cases. They cover both post-commit buttons and two pre-commit controls.

The catalogue contains 29 tk_ keys. Only tk_rolled_private disappeared.

I found no still-existing private-result await dropped from the Tk census. The broader exception-class gap remains.

Other changed tests:

- test_campaigns.py, test_keeper_discord.py — retain version, critical-band, visibility and event assertions.
- test_hidden_and_english.py — replaces participant success with exact refusal and retains legacy history and Luck checks.
- test_pulp_discord_play.py — positional callback adjustment only.
- test_pulp_fix2_discord.py — checks actual public posts and absence of new table events.
- test_pulp_fix3.py — retains action and history checks, but reduces the campaign confirmation wording loop from three languages to two. I separately checked all six bilingual prompts successfully.
- test_pulp_fix3_discord.py — retains mid-confirmation rule-change and public-post checks.
- test_pulp_roll_talents.py, test_pulp_talents_t4.py and test_pulp_talents_t5.py — retain historical replacement, consequence and talent-detail assertions through old-row helpers.
- test_roll_discord.py and test_rolls.py — retain private Luck flow and event-reference assertions, although their replacement fixtures no longer require a private rules snapshot.

Ten independently planted mistakes, each in its own copy:

    1  Refuse hidden for all campaign callers       16 failures
    2  Restore stored-rule privacy to CheckPlan     78 failures
    3  Make every heal private                      2 failures
    4  Make participant table rolls private         2 failures
    5  Accept explicit private settings             1 failure
    6  Catch KeyError instead of CharacterError     1 failure
    7  Expose hidden checks in DMs                  2 failures
    8  Make extreme healing private                 SURVIVED
    9  Rewrite private on unrelated rule change     SURVIVED
   10  Promise hidden checks to campaign players    SURVIVED

The first seven failed test_lane_kv.py. Each survivor passed the complete suite, with 1,124 tests and 10,938 subtests. I separately exercised the changed behavior of all three survivors.

6. Strings

The catalogue diff contains two additions, one change and four removals.

    Key                         English / Chinese / both
    kv_hidden_refused           279 / 172 / 452
    kv_rules_private_retired    228 / 105 / 334
    pp_kp_recover_confirm       358 / 202 / 561

These measurements used a 100-character campaign name. Both languages are present, placeholders match, and each key has a production caller.

The four removed keys have zero production references. The hidden descriptions measure 23 characters for /roll and 96 for /check.

The remaining private-result strings describe stored rolls, historical events, validation or the expressly preserved hiding cases. I found no current catalogue promise that a participant can hide a campaign check.

7. Upstream changes

    File                             Added / removed
    cocbot/campaigns/checks.py         9 / 6
    cocbot/campaigns/service.py        2 / 0
    apps/discord_bot/main.py           7 / 7
    apps/discord_bot/campaign_cog.py   3 / 7
    cocbot/ui/keeper_text.py           1 / 1

The service refusal, summary substitution and option removal are narrowly scoped. The checks changes include necessary imports and corrections to the former behavior description.

The main.py delta could technically have retained the unused hidden autocomplete value, saving a few changed lines. Its removal eliminates an obsolete decision input. I found no unrelated upstream behavior change.

8. Documentation

I read the requested sections of PULP.md and the privacy-related passages of CAMPAIGNS.md, ROLLS.md, README.md and ROADMAP.md.

The actionable contradictions are listed in MINOR 3. The principal participant refusal, historical privacy, Keeper-picks public result and Discord channel-permission descriptions agree with the implementation.

9. Test receipts

Frozen src, specified Python interpreter, bytecode disabled, pytest cache provider disabled.

    tests/test_lane_r.py
    81 passed, 495 subtests passed, 1 warning
    23.65 seconds

    Whole suite
    1,124 passed, 10,938 subtests passed, 103 warnings
    140.94 seconds

UNCOVERED AND LIMITS

I did not connect to Discord, start the bot, inspect the real repository or test a real client. Message visibility is established from callback arguments, recorded edits, follow-ups and database records. Actual client display and interaction redelivery remain unverified.

The exception and delivery-failure cases were deliberately injected. The post-commit CheckTargetError finding is specific to the declared fault model.

I did not exhaustively execute every character-creation screen or every combination of Pulp talent and healing options. Those additional paths were examined by reading where relevant.

All scripts, reconstructed source, mutation copies and logs are in work-b. The frozen source and papers were left unchanged.

DENIALS

None. No access or permission request was denied.