AUDIT KV2-A
THE GATE: PASSED. Every first-round finding in my lens is closed when replayed, nothing found working is broken, and no new BLOCKER or MAJOR turned up in Kv/Kv2, Kv3 or Hr.

Work folder: <scratch>/rv19/work-a. Scripts are test_a1.py, test_a2.py, test_a6.py, test_a7b.py, test_a8.py, test_a9.py, strings_a8.py and mutate.py. Outputs are *_out.json(l) and suite_src.log. Planted copies are in m/<id>. Every run used the given interpreter, cwd src (or the copy), PYTHONDONTWRITEBYTECODE=1 and -p no:cacheprovider. Afterwards, src/ and papers/ have no file newer than the papers and no __pycache__.

== FIRST-ROUND FINDINGS IN MY LENS ==
| Finding | State | What I ran and what came out |
|---|---|---|
| B MAJOR 2 (post-commit CheckTargetError, second roll) | CLOSED | test_a1.py used review B's own sequence: a pick of "easier", Alice's first press held at its ack, a second "without" press queued (it was acknowledged and waiting), the gate released, and an error raised once in the first task at RollService._get after the commit. That made 28 cells: 7 classes x 2 buttons x 2 stored rules. The classes were CheckTargetError, InvalidState, ValidationError, sqlite3.OperationalError, RuntimeError, plus two of mine, RequestGone (the view reads it as "closed, nothing rolled") and KeyError. All 28 gave exactly 1 roll (public), view.closed and is_finished True, the roller told the FAILED /rolls warning, the queued press told "This request is closed." and 0 edits. |
| (same, BEFORE the commit) | as designed | The same 28 cells, with the error raised in RollService.roll_check inside the transaction. CheckTargetError, InvalidState and ValidationError are stated refusals: the first press wrote nothing (it got "❌ planted target error" or the pulp_changed text), the request stayed open, and the queued press then rolled once. OperationalError, RuntimeError and KeyError close the request with 0 rows written (byte-equal counts) and the FAILED warning, and the queued press is refused as closed. RequestGone closed it with the tk_gone text and nothing rolled. docs/PULP.md:466 agrees ("a failure before the roll closes it too, with nothing rolled"). |
| B MINOR 1 (/check and the apply button answer nothing) | CLOSED | test_a2.py test_l2_check and test_l2_apply cover 4 classes x TABLE/LOUNGE x en/zh/both after the commit. Both callers answer one ephemeral send_message with kv_roll_stored ("⚠️ The roll was made and stored, but showing it failed: look at `/rolls` to see it." / "⚠️ 这次检定已掷出并记录，但显示时出现故障：请用 `/rolls` 查看。" / both, joined by \n), with 0 follow-ups. /check stores 1 roll and 0 'roll' history lines. Apply stores 1 replacement plus 1 talent row, and a second press is refused "already replaced by roll #N" (no second replacement). BEFORE the commit nothing is swallowed. On /check, CheckTargetError gives "❌ ..." and InvalidState gives reply_error, both ephemeral, while OperationalError and RuntimeError still escape the callback as before. On apply, InvalidState gives _err, and CheckTargetError, OperationalError and RuntimeError escape as before. In every case 0 rows were written. |
| B MINOR 2 (three survivors) | CLOSED | Planted again, one copy each, run against tests/test_lane_kv.py. Extreme heal made caller-only: 24 subtests of TableTests::test_heal_by_a_participant_is_posted_for_every_kind_and_option fail. A stored private rule rewritten to public on an unrelated change: RulesDisplayTests::test_another_rule_changed_keeps_a_stored_private_and_reads_public fails. The /check hidden description promising hiding to campaign players: WordsTests::test_the_hidden_options_say_what_they_do fails. |
| B MINOR 3, A MINOR 1-3, A NOTE 4 (docs) | CLOSED | See lens 9 below. ROADMAP.md:44-46 is true. ROLLS.md section 1 is retitled (line 5) and its section 6 (line 137) agrees with PULP.md. PULP.md:466 is right. PULP.md:816 matches what I measured. CAMPAIGNS.md:80 and README:99-100 are narrowed. MANUAL_TESTING:185, the K step (/check 50 hidden:True) and the heal step's Pulp precondition are fixed. |
| A NOTE 5 (/roll hidden by a participant) | CLOSED by Kv3 | See lens 7. |
| A lens 1 gaps (Luck button cell; a second channel) | CLOSED | TableTests::test_the_luck_button_on_a_participants_check, and SIDE in WHO (176 cells). Both run green. |
| B lens 2 / lens 3 results | NOT REOPENED | See lens 5. |

== NEW FINDINGS ==
BLOCKER: none. MAJOR: none.

MINOR 1. The fix brief's Z1 clause that cancellation passes through has no test.
- Where: cocbot/pulp/roll_talents.py:245-251 (_after_commit).
- Class: a stated invariant with no test. Z1 says a BaseException that is not an Exception passes through unwrapped, but no test reaches it.
- What I ran: changing `except Exception as e:` to `except BaseException as e:` (copy m/M2) passed the whole suite: 1133 passed, 11131 subtests (232.7 s, run alongside another job).
- Impact: none reachable today. The read is synchronous, so asyncio cannot deliver a CancelledError there, and only KeyboardInterrupt or SystemExit would be wrapped. No one sees a difference.

NOTE 1. A planted mistake in Hr survives, but it cannot be reached.
- Where: cocbot/campaigns/creation.py:152.
- What I ran: storing the asked ruleset raw instead of normalize()d (copy m/M7) passed the whole suite: 1133 passed, 11131 subtests.
- Why it cannot be reached: Discord's choices only ever pass "pulp" or "coc7e".

NOTE 2. A failure after the commit while the result is drawn leaves the caller unanswered (by reading).
- Where: apps/discord_bot/main.py:206-214 (ordinary /check) and apps/discord_bot/roll_views.py:154-158 (apply).
- What happens: once run_check or apply has returned, roll_embed and roll_view run outside every handler. A failure there leaves the caller with no answer (discord.py's error path), with the roll stored.
- Why only a NOTE: nothing reads it as a refusal, and a second apply press is refused "already replaced". It is unchanged by these lanes and outside Z2 ("nothing else about either caller changes"). The F1-F4 fault model governs the Keeper-picks press.

NOTE 3. In a post-commit fault, a participant's public roll is seen only by the roller.
- What I ran: test_a2/test_a1. Whenever a post-commit fault is planted (both callers, and both request buttons), the result reaches the roller only privately (the warning, then /rolls). The Keeper sees nothing in the channel and has no history line.
- Why only a NOTE: it needs an injected fault the player cannot cause. It is the accepted design of Tk3 and Kv2.

NOTE 4. /roll hidden:true now reads the database before rolling (by reading).
- Where: apps/discord_bot/main.py:128-139.
- What changes: Kv3 makes /roll hidden:true, by anyone, read the database first. A database error there (anything but a CharacterError) now leaves that /roll unanswered, including a Keeper's or one outside a campaign. Before Kv3, /roll never touched the database.
- Why only a NOTE: the failure is outside the fault model, which covers the Keeper-picks press.

NOTE 5. CAMPAIGNS.md:80's first sentence lists only "/check and Pulp actions" as open.
- Since Kv3, a participant's /roll is open there too. The same paragraph says /roll hidden:true is refused, and README:99 lists /roll.
- It is incomplete, not false.

NOTE 6. The whole suite ran over its time budget on this machine.
- Whole suite on src: 1133 passed, 11131 subtests passed, 103 warnings, EXIT=0, 160.2 s. conftest prints "OVER the whole suite's budget of 150s".
- test_lane_tk.py alone took 74.2 s, against 46 s inside the suite run.
- Other processes were probably running at the same time, so this is not a clean measurement. The dispatcher should time it on an idle machine.

NOTE 7. Hr's documented limit is true and is reached as written.
- Where: PULP.md:720.
- What I ran (test_a9 A9H): an override at the command, then the Keeper switches the campaign to Pulp, or turns other_rulesets on, before the form is sent. The result is a 7e investigator made for that campaign. The note still says the campaign "plays Call of Cthulhu 7e".
- This agrees with hr-brief H2 ("decided when the command is used").

== LENS RESULTS ==
1. Statements after each commit in roll_talents.py:
- check: line 499 commits. The only statement after it is line 500, `return _after_commit(roll.id, lambda: CheckOutcome(self.rolls._get(roll.id)))`.
- apply: line 584 commits. The only statement after it is line 585, `return _after_commit(new_id, lambda: ApplyOutcome(self.rolls._get(new_id), old.id))`.
- The replay paths read without committing. _begin (363-365) commits only a leftover transaction, before any roll.
- RollStored subclasses Exception directly: it is neither a CharacterError nor a CheckTargetError.

Handlers that can catch what leaves:
- main.py /check: CheckTargetError, CharacterError and RollStored are separate branches; RollStored gets the warning.
- roll_views _apply: NotFound, CharacterError and RollStored are separate branches; RollStored gets the warning.
- run_check: it catches only around require_keeper, which runs before the roll.
- _roll_body: RequestGone, PickWithdrawn, CheckTargetError and CharacterError are caught only around run_check. RollStored falls to the outer `except Exception`, which closes the request and sends FAILED.
- There is no tree.on_error in apps/.

Nothing after a commit reads as "refused, nothing written" to any caller.

2. See the B MINOR 1 row above.

3. Ten of my own planted mistakes (and two extra), against the targeted files and, for survivors, the whole suite:

| Id | Planted mistake | Result |
|---|---|---|
| M1 | Narrow catch restored (CharacterError only) | 4 failed: test_x4 (target error after commit, x2) and both StoredRollAnswerTests |
| M2 | `except BaseException` | SURVIVED the whole suite (MINOR 1) |
| M3 | /check's RollStored answer made public | 3 failed: test_check_answers_a_stored_roll |
| M4 | Apply's answer rendered in 'en' always | 2 failed: test_the_after_roll_talent_button_answers_a_stored_replacement |
| M5 | Apply's RollStored handler removed | 1 failed: the same test |
| M6 | /check's RollStored handler removed | 1 failed: test_check_answers_a_stored_roll |
| M7 | asked stored raw | SURVIVED the whole suite (NOTE 1) |
| M8 | Override condition ignores allow_other_ruleset | 6 failed: test_hr1 |
| M9 | The "gone" form of the note never used | 12 failed: test_hr3 |
| M10 | Control names swapped | 12 failed: test_hr3 |
| M11 | Note dropped when the campaign is gone | 12 failed: test_hr3 |
| M12 | Note's campaign name replaced by "?" | test_hr1 6, test_hr2 6, test_hr3 12 failed |

4. Census:
- FAULT_CASES = 50, counted from _fault_cases: 14 entries x 2 ways (28), 5 raises, 7 cancellations, 4 V8 cases, 6 Kv2 cases. 28+5+7+4+6 = 50, and the comment's arithmetic is right.
- TableTests walked = 176: 8 who x (3 hidden-capable actions x 2 + 5 others) = 88 per rule, x 2 rules. Right.
- Heal walked = 72: 2 rules x 3 channels x 3 kinds x extreme x medicine. Right, and every option /pulp heal takes is covered.
- No census case or path was dropped by Kv2 or Kv3.
- No expected value in the Kv2, Kv3 or Hr tests is computed by the code under test. The STORED, KV_REFUSED_ZH and note texts are written by hand, and "rolls public" is a literal checked against rules_summary's output. The run_cell use of render("pp_posted") predates these lanes and is noted by review B. test_lane_hr imports NAME_MAX_LEN, a limit and not an expectation.
- I found no test that cannot fail. Every new test was killed by at least one plant above.

5. Review B's lens 2 and 3 results all still hold (test_a2 l5, test_a7b):
- Paths into a stored roll: roll_check is called only from RollTalentService.check, and check only from run_check. Its two callers (/check, and _roll_body) both plan through plan_check. No CheckPlan is built with hidden=True anywhere else.
- Refusal: 72 hidden /check refusals, covering 50, STR, intimidate and an unknown subject x declare (none, scary, scary:intimidate:easier) x TABLE/SIDE x en/zh/both. All were ephemeral kv_hidden_refused with a byte-equal database dump.
- Stored format: a rules row that says private round-trips byte for byte, and the plan reads it as rules "private" and private=False. An explicit private is refused with kv_rules_private_retired and no new version. critical_max 3 makes version 4 with "roll_visibility": "private" kept. An explicit public makes version 5 "public". The summary says "rolls public" / "检定公开".
- Old rows: an old private row (made with the helper) reads visibility "private" with 1 history line, and /rolls tags it "private".

The five files on their own:
| File | Passed | Subtests | Seconds |
|---|---|---|---|
| tests/test_lane_kv.py | 17 | 282 | 6.37 |
| tests/test_lane_tk.py | 51 | 1249 | 74.22 |
| tests/test_lane_r.py | 81 | 495 | 27.57 |
| tests/test_lane_ha.py | 84 | 48 | 11.43 |
| tests/test_lane_hr.py | 4 | 69 | 3.92 |

Whole suite: see NOTE 6.

6. Hr's decision (test_a6, 128 cells through the command and its form):
- The grid: the campaign's ruleset (7e, Pulp) x other rulesets (off, on) x the option (none, coc7e, pulp, "PULP") x the source. The sources were the option by id, the option by name in another case, the channel, the only campaign, "none", no campaign at all, a direct message (an invited member's only campaign) and a direct message with "none".
- I wrote the expected rule from hr-brief.md H1. All 128 cells match it for the ruleset stored, the campaign stored, and exactly one note naming the right two rulesets, or no note.
- The note appears in exactly the 15 cells where the option differs from the campaign's ruleset and other rulesets are off (16 by the rule, but "pulp" x a Pulp campaign does not override).
- There is still exactly one condition at the decision point (creation.py:151). Its only caller is characters_cog.create, whose `except CharacterError` still serves ha_campaign_not_choosable. ha_create_mismatch is referenced nowhere (one test asserts it is absent).
- The removed lane-Ha test pinned two things, the refusal (retired) and "with other rulesets on, a pulp option keeps pulp for the campaign". The second is pinned by test_hr1's TABLE row ("coc7e", True, "pulp", "pulp", None) and its stored campaign.
- Test gap (a NOTE): test_hr1 has no direct-message source and no other letter case. I ran both and they are right.
- Disclosure: I had seen test_lane_hr.py's text inside hr.diff before writing my table.

7. Kv3: the one decision is _refuse_hidden in cocbot/campaigns/checks.py:104-109. plan_check (line 122) and refuse_hidden_roll (111-115), which /roll calls at main.py:135, both use it.
- Shared decision: planting `ctx is not None` -> `camp is not None` there (copy m/K1) failed 24 table subtests. That covers Keeper, assistant, member without a hero and outsider x both rules, for /check, for /check with a request and for /roll alike. One change moved both commands.
- /roll table (test_a2 l7): 2 rules x 9 who (the participant in TABLE and in SIDE, Keeper, assistant, member with no hero, outsider, Alice in another campaign's channel, outside a campaign, direct message) x hidden x {1d6, "not dice"}.
  - The participant with hidden (both channels, both rules, both expressions) is refused: ephemeral kv_hidden_refused, parse_and_roll called 0 times, and the database dump equal.
  - Everyone else with hidden is shown only to the caller, with the dice called once.
  - Without hidden it is posted, or the ephemeral "❌ Invalid dice expression" for a bad expression.
  - Every cell left the database byte-equal.
- The refusal in English, Chinese and both is exact (en, zh, en+"\n"+zh).
- /check's refusal: the English text and its behaviour are unchanged (72 runs, above). Its Chinese text changed with Kv3, 检定 to 掷骰, which is still true for /check.

8. Strings:
- Added: kv_roll_stored, hr_created_override, hr_created_override_gone, hr_control_rules, hr_control_switch. Changed: kv_hidden_refused (zh). Removed: ha_create_mismatch.
- Each is used in production, has English and Chinese, and has equal placeholders.
- Lengths with an 80-character name (NAME_MAX_LEN, Latin and CJK):
  - The refusal is at most 415 characters (both).
  - The note line is at most 586 characters.
  - The whole creation message, both languages, Pulp, including the gone case, is at most 1565 characters (limit 2000).
  - kv_roll_stored is at most 116 characters.
- Descriptions: /roll hidden is 87 characters and /check hidden 87 characters. The /character create `ruleset` description is 95 characters and true: "a campaign that takes no other wins".

9. Docs:
- No sentence in docs/, README.md or the catalogue still says /roll hidden works everywhere or for a participant: I searched for /roll near hidden, "stay hidden", "still hide" and "everywhere". README:99-100 and 143-144, CAMPAIGNS.md:80 and 86, PULP.md:666-672 and MANUAL_TESTING.md:142 match Kv3.
- Z4: ROADMAP.md:44-46 is true. ROLLS.md:5 (heading) and :137 are true. PULP.md:466 is true per lens 1. PULP.md:816 (test_a9): a refused first reply to talent_add or talent_remove still changes the hero's talents with +1 campaign_events, and to table it stores nothing (rolls, campaign_events and pulp_events +0).
- Z5 limits, each run:
  - A /check delivered twice with the same interaction id makes 2 rolls. True.
  - A stored private rule is carried forward (lens 5). True.
  - Heal is posted (ephemeral False) with 0 new campaign_events. True.
  - The declare autocomplete at difficulty hard with hidden typed offers "Scary: the Keeper picks the effect (before the roll)". True.
  - A refused public post falls back to private: true by reading pulp_views.py:49-59 and 92-104.
- PULP.md:186-194 ("Making a character for a campaign") matches Hr: lens 6, the controls named in test_hr3 and my gone-case run. PULP.md:720's limit is true (NOTE 7).

== NOT COVERED ==
- A real Discord client, and Discord redelivering an interaction.
- The Luck flow on an old private roll: I did not run it myself; the suite's tests cover it.
- The display-time failures in NOTE 2 and the /roll database failure in NOTE 4: read, not run.
- I did not run the whole suite on mutants that the targeted files already killed. A test that fails in its own file fails in the whole suite too.

== DENIALS ==
None. One slip: my first attempt to write test_a1.py used shell redirection from standard input, which the brief forbids. It produced an empty file, which I overwrote by writing the file from an argument. I did not read audit-kv2-b-out.md, brief-b.md, codex-b.log or work-b/ (the other reviewer's material). No .env was read, and no bot was started.
