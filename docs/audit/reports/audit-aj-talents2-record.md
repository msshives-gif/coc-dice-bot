AUDIT T23-A: the roll record and the rules (talent stage 2 and the fix round, export e7dcc9d against 9f1126c)

Bar: the five invariants in briefs/audit-aj-talents2-record.md. I read the source cold: cocbot/pulp/roll_talents.py in full, the diffs of rolls/service.py, rolls/rules.py, mechanics/dice.py, pulp/rules.py, pulp/service.py, talents.json and tables.json, plus 105_roll_talents.sql, main.py /check and declare autocomplete, roll_views.py, and pulp_text.roll_talent_lines. I checked the data against book pp. 24-26, 62, 76-79. I did not read the other auditor's file in the scratchpad (reports/audit-ak2-gpt.md), so this review stays independent.

## 1. Findings

No blocker. One major, two minor, four notes.

### MAJOR M1: the roller picks a Keeper's-choice effect after seeing the dice
- **Class:** an effect choice the book gives to the Keeper is made by the roller, and only after the dice are known.
- **Invariant broken:** #1, dice honesty. No path may let a player choose among outcomes.
- **Parts affected:** three parts whose apply is ["easier","bonus_die"] (talents.json:880, 1014, 1050): Scary.intimidate, Shadow.stealth, Handy.repair. The book says "at the Keeper's discretion" for each (p. 26).
- **Where:** RollTalentService.display (cocbot/pulp/roll_talents.py:383) offers one button per effect, both at once. Probe I showed a hidden Hard Stealth roll with buttons "Shadow: the roll one difficulty level easier" and "Shadow: a bonus die".
- **Why it matters:** each path alone has the right distribution, and refusal (roll_talents.py:335) blocks a second use of the part. But the roller sees the result first and then picks. Seeing the dice tells the roller whether "easier" already succeeds. If it does, they take it; if not, they take the bonus die.
- **Measured advantage** (exact enumeration, ${W}/math_probe.py, P(success) at net 0):

  | Skill, difficulty | Easier always | Bonus always | Informed pick |
  |---|---|---|---|
  | 40, Hard | 0.400 | 0.360 | 0.520 |
  | 60, Hard | 0.600 | 0.510 | 0.720 |
  | 80, Hard | 0.800 | 0.640 | 0.880 |
  | 60, Extreme | 0.300 | 0.224 | 0.384 |

- **What the table sees:** the player, not the Keeper, picks between two buttons after the result is shown. A private roll leaves the Keeper no means to notice (see m1).
- **Unaffected:** every other after-the-roll effect is monotone and has a single effect per part (one more bonus die, one penalty die fewer, one step easier). Choosing whether to press after seeing never beats always pressing, so those are honest.
- **Source:** the brief's U5 asked for "each effect that is possible", so this is a design gap, not a builder slip. docs/PULP.md "Declaring a talent before the roll, applying one after it" does not mention it either.
- **Repair directions (dispatcher's call):**
  - make Keeper's-choice parts declare-only, with the effect named before the roll (already supported: declare_choices, rt_choose); or
  - show one button that records a request for the Keeper; or
  - let only the Keeper press.
- **Pin:** a census over every part with two or more apply effects, asserting no roll message offers two effects of one part after the roll.

### MINOR m1: the Keeper's record of a replacement roll does not say it is a replacement
- **Class:** a talent action reaches the Keeper's history without its tag or its link.
- **Invariant:** the record (#2) as the Keeper reads it, and V6 ("Keeper's history ... lines for talent actions").
- **Where:** RollService.insert_replacement (cocbot/rolls/service.py:248) logs the same "roll" summary a fresh roll gets. The Keeper's history renders it as ev_roll "private roll: {new}".
- **Probe I output, campaign_events:**
  - "#1 Stealth 60 (hard): 75 fail"
  - "#2 Stealth (trained) 60 (regular): 75 fail"
- **What the Keeper sees:** a second private roll of the same skill at another difficulty. Nothing names Shadow or says #2 replaces #1, and only the roller can open /rolls. The subject label also differs ("Stealth" against "Stealth (trained)": the fresh roll logs target.label, the replacement logs subject_label).
- **Repair:** the replacement's Keeper line names the talent part and "replaces #N" with the auto tag. Pin it in the V6 walk.

### MINOR m2: talent summaries still share 7 to 10 word runs with the book
- **Class:** V11 swept part texts only. The summaries in the same data are user-facing and were not swept.
- **Invariant:** AGENTS.md "no rulebook text" and #4 (texts that still copy the book closely).
- **Where they are shown:** sheet_text.py:77, 80; pulp_creation_views.py:352, 378; pulp_text.py:84, 86.
- **Evidence:** ${W}/ngram.py, 237 data strings of five or more words, word-token runs against the whole book text.
  - Part texts, how and on_fail: longest run is 6 words, which confirms the T3 report.
  - Summaries:
    - fast_load (talents.json:631), 10 words: [the book's wording, not repeated here]
    - insane_language entry summary, 9 words
    - handy (talents.json:1037), 8 words
    - night_vision (talents.json:84), beady_eye (talents.json:689) and insane_power's entry summary, 7 words each
    - bout tables' summaries, also 7 words
- These summaries were already in the base; the fix round left them.

### NOTE n1: a replacement roll opens a new 30-minute window
The new row gets a fresh created_at. A roll applied to at minute 29 can take Luck for 30 more minutes, and further applies are possible inside that window. section 7 of docs/PULP.md records this. It does not stop play.

### NOTE n2: refusal checks the roll's stored ruleset, not the campaign's current state
refusal (roll_talents.py:317) reads roll.rules.ruleset. It does not re-check the campaign's current ruleset or that the campaign and participant are still active, as Luck does in _spending_allowed_now. An apply within 30 minutes of a Keeper switching the campaign off Pulp still succeeds. This is a newly imagined edge case: it belongs on the section 7 list.

### NOTE n3: the declare autocomplete can offer entries /check will refuse
With no subject typed, the autocomplete calls declare_choices(inv.talents) without the ruleset check (main.py:257). A Pulp hero in a standard 7e campaign channel is offered entries that /check then refuses with rt_not_pulp. Nothing is written or spent. Probe D confirms the refusal and that no rows are written.

### NOTE n4: a Luck payment away from a roll does not withhold the improvement check
Master of Disguise paid with /pulp talent_luck away from a roll, with the die then added by hand (bonus_penalty 1), keeps its improvement check. Iron Liver's payment is in the same position, and docs/PULP.md section 7 says so for Iron Liver.

Same kind of gap: a success on a declared Insane language roll is judged against the hero's own skill, not 75, and it earns an improvement check. The book is silent; section 7 already records that the roll is judged against the skill.

## 2. Items

**U1 to U8:**
- U1: done. The schema check and the append-only check pass. Probe H applied 105 to a database at 104 holding 3 rolls: it applied once, a second run applied nothing, and foreign_key_check was clean.
- U2: done.
- U3: done. Luck comes from the right place (personal, or campaign 50 to 40 in probe E), is paid once (a replay changes nothing), and sits in the roll's transaction (probe J). Every refusal writes nothing (probe F, 7 cases).
- U4: done, with M1. Distribution, refusals, owner check, race, chain and Keeper record all check out (probes A, B, C, I).
- U5: done as briefed. The design is the source of M1.
- U6: done (builder tests pass).
- U7: done. Probe K: INT and "intelligence" get the die; Idea, idea and the Chinese alias get no die and no row.
- U8: done, but the docs do not mention the informed-choice issue (M1).

**V1 to V13:**
- V1: done (code read; the tests pass).
- V2: done. Tests pass; I spot-checked the data.
- V3: done. My own moment sweep against pp. 24-26 and 77-78 agrees with the report's changed/left list.
- V4: done (declared row with effect NULL; consequence shown on a failed roll).
- V5: done (wording; the limit is in section 7).
- V6: partly. The listed surfaces are done, but the replacement roll's Keeper line is untagged (m1).
- V7 to V10: done, on the strength of the passing tests and the code read.
- V11: done for part texts (longest run 6 words). Summaries were not swept (m2).
- V12: done (tests pass).
- V13: done.

## 3. What I ran
All runs used the frozen copy as the working directory, the project venv, -p no:cacheprovider and PYTHONDONTWRITEBYTECODE=1.

- **test_pulp_roll_talents.py, test_pulp_talents_t3.py, test_pulp_talent_parts.py:** 71 passed, 3483 subtests passed (20.6 s).
- **Full suite:** 856 passed, 103 warnings, 7686 subtests passed in 158.44 s, exit 0. The T3 report gives 842; I did not trace the difference. Afterwards `find -newer` showed no file written in the frozen copy.
- **${W}/math_probe.py:**
  - P2: applying a bonus die or dropping a penalty die matches a fresh roll at net+1, for every net from -5 to 4, every face. 0 mismatches. This is wider than the builder's -2 to +2.
  - P1: the M1 table above.
  - P5: no subject has two automatic parts, so "one die added, rows say bonus_die" cannot misstate.
- **${W}/test_probe_t23a.py** (12 probes, all passing; output printed with -s):
  - A: two threads, two connections, Scary easier and bonus at once. One succeeds; the other is refused with "already replaced by roll #2". Counts go from 1 roll to 2 rolls and 1 talent row.
  - B: after an apply, the old roll's Luck status is luck_not_latest and spend_luck is refused. The second effect of the same part, an insane declare part pressed as an apply, an apply on the replaced roll and Bob's press are all refused, and counts are unchanged. Chain [1, 2].
  - C: declare then apply the same part, and apply on an old roll: both refused.
  - D: a standard 7e hero's declare is refused with nothing written; the 7e roll has no rows. A Pulp hero in a 7e campaign gets declare refused, no automatic die and no rows.
  - E: Master of Disguise in a Pulp campaign. Campaign Luck 50 to 40, personal Luck unchanged. pulp_events has one talent_spend row with request 777. The roll's scope is campaign. A replay leaves every count unchanged.
  - F: 7 refusals (Luck short, wrong effect, easier at Regular, wrong subject, ambiguous, not held, at the limit). Every one leaves every count unchanged.
  - G: improvement checks:
    - plain success: earned
    - Insane stealth declared: earned (the book is silent)
    - Master of Disguise: withheld (p. 62)
    - Shadow declared: earned
    - replaced roll: withheld; its replacement: earned
  - I: the Keeper record of a replacement (m1).
  - J: roll_check made to raise after the roll insert, with Master of Disguise declared. Rolls, pulp_events and Luck are all unchanged.
  - K: Sharp Witted (U7 above).
  - L: bp 4 plus a declared Insane vision die gives net 5. Keen Vision's row has effect NULL and its line says capped. At bp -5 the declared die gives -4 and the automatic die -3, as docs/PULP.md says.
- **${W}/ngram.py:** m2.

## 4. Not covered, and denials
- **Not covered:**
  - real Discord behaviour (views after 30 minutes or a restart, edit_message on ephemeral messages);
  - the Chinese and bilingual wording of the new lines, beyond the passing tests;
  - V1, V2, V7, V8 and V9 only through their tests and a code read, not my own probes;
  - the docs table only through the V12 test;
  - no line-by-line review of the i18n strings.
- **Dispatcher could run:**
  - an M1 pin once a repair is chosen;
  - a test that the replacement's Keeper line names the talent.
- **Denials:** none.
- **Writes:** only scratch files under ${W}. Nothing in the frozen copies or in <home>; no .env read; the bot was not started.

Files (all under ${W}):
- math_probe.py
- test_probe_t23a.py
- ngram.py
- dump.py
