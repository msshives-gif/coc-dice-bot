AUDIT T4-A (record, rules, data) - closing check of lane T4, frozen copy rv6-src (2899f8c)

VERDICT: one MAJOR (new in W10), two notes. Every reproduction from the two reviews in my lens now behaves as the fix intended, except GPT n2, which is unchanged by design.

1. ITEMS
- W1: CLOSED.
  - Exhaustive enumeration (my own script): skills 1-99 x regular/hard/extreme x net -5..+5, RAW and Pulp check rules. That is 6336 offered cases, enumerated face by face (multisets for 5-6 tens dice) against the real bp_candidates_from/applied_tens. Pressing or not after seeing the dice beat always pressing in 0 cases.
  - Census: no subject has a second after-roll "easier" part beside Scary/Shadow/Handy, so the roller cannot change the required difficulty to switch which effect is offered.
  - Probe A (Shadow on Stealth 60):
    - buttons: Hard = easier only, Regular = bonus only, Extreme = easier only;
    - forced bonus at Hard is refused with rt_apply_other_effect, counts unchanged;
    - declare_choices still lists both effects, and both declared rolls were written (declared/easier, declared/bonus_die).
- W2: CLOSED for the roll message.
  - consequence() against 75: 600 cases (number 1-100 x 3 difficulties, effective and natural) match the expected thresholds 75/37/15, 01 always meets, 100 never.
  - GPT's 4 rows plus Hard/Extreme rows in en/zh/both: the part's text and how are shown, and the line names "judged against 75" with the number.
  - After a Luck spend the player line re-judges correctly: 78 -> 40, "meets Regular, so no consequence".
  - The Keeper record is wrong after Luck: see MAJOR F1.
- W3 and W7 (loader and resolution): CLOSED.
  - Planted cases: a missing label, a blank label and an int label are refused. A label on a single-part talent is accepted (correct). versus 75.0 is refused; 1 and 100 are accepted.
  - talent_key_for: 59 talents, keys, names, upper case and padded, held in both orders. 0 wrong resolutions, 0 normalisation collisions, no key shared between pulp and insane, and a name never resolves when its talent is not held.
- W4: CLOSED (GPT m2 probe E).
  - Keeper's and outsider's personal hero in the campaign channel, public and hidden: luck_scope none and "Change SAN on your sheet yourself".
  - Participant: campaign scope and the Keeper line.
- W5: CLOSED for Opus n3 (probe C).
  - Pulp hero in a 7e campaign channel: autocomplete [] with no subject and with STR. Lounge control offers 2.
  - /check declare is refused in the 7e campaign with nothing written.
  - Luck-scope filtering: not probed beyond the suite.
- W6, W8, W9: not examined (outside my lens). The suite passes.
- W10: PARTLY CLOSED.
  - Opus m1 is fixed (probe B): the replacement line reads "#2 Stealth 60 (regular) ... Auto · Shadow: ... applied after the roll; this roll replaces roll #1". It has the same label as #1 and is tagged in en/zh/both.
  - Declared parts are named.
  - The consequence judgement ignores Luck and replacements (F1).
  - It is read from roll_talents only (append-only); history() goes through _event, so every line gets it.
- W11: CLOSED.
  - My sweep: all string values in data/pulp/*.json, two tokenisations. The longest run in user-facing prose is 6 words, in 18 strings (the same set the builder lists).
  - The two 7-token hits are occupations.json:4487 and :6839 "issues" (shown as creation warnings): the skill-point formula "EDU x2 + DEX x2 or STR x2", which is numbers and characteristic names, not prose.
  - Reworded strings checked against pp. 24-26, 77-79 and the bout tables: meanings hold, except note N1.
- W12: CLOSED.
  - GPT n3 (probe G): the plan made, the talent removed through another connection, then submitted as key, as "Power Lifter" and as "power lifter:lift". Each is refused talent_not_held, nothing is written, and no transaction is left open.
  - Master of Disguise variant: refused, Luck 50 -> 50, counts unchanged.
- W13: CLOSED. PULP.md has all four section-7 lines, and documents the Keeper record as "the roll as made" (see F1).
- Upstream tables:
  - The diff touches no data/sql file.
  - rolls/service.py: luck_scope extraction is line-for-line the old logic; the only other change is the replacement's record label.
  - Migration probe: a database at 104 holding 3 rolls and 1 roll_event applied only 105, then nothing on a second run. Schema and rows of rolls/roll_events are identical, foreign_key_check is empty and integrity_check is ok.

2. FINDINGS
MAJOR F1: the Keeper's record tells the Keeper to apply a consequence the bot has already judged not due.
- Class: a record line that judges an outcome on a stale state of the roll.
- Invariant broken: the Keeper's history and the player's message agree on whether a talent's failure consequence applies to the roll as it now stands.
- Where:
  - cocbot/pulp/roll_talents.py:134 keeper_record calls consequence(..., natural=True);
  - the text is i18n ev_rt_keeper (cocbot/i18n.py:1518), "the roll did not meet its required difficulty...; for the Keeper to apply".
- Repro 1 (probe J; private campaign roll; Language (French) 80; declare insane_language:speak:):
  - rolls 78, spends 38 Luck -> 40;
  - player message: "judged against 75, not the skill: 40 meets Regular, so no consequence";
  - Keeper history: "... 78 success · Manual · Insane language: the roll did not meet its required difficulty (judged against 75); for the Keeper to apply: <forgets their language>".
- Repro 2 (probe H; STR 60; declare insane_strength:die:bonus_die):
  - rolls 63, spends 3 Luck -> SUCCESS;
  - the player's consequence line is gone;
  - the Keeper line still says "for the Keeper to apply: <damage or breakage>";
  - the only other event, "spent Luck 50 -> 47", names no roll.
- Repro 3 (probe I; Hard Intimidate 50; declare insanely_intimidating):
  - rolls 40, Scary applied -> #2 Regular met; the player's consequence line is gone;
  - #1's Keeper line still instructs the consequence;
  - only #2's "replaces roll #1" hints otherwise.
- Why the bar is met: the line is a false instruction about what to apply, on the private surface where only the Keeper looks (the reason W10 exists). The PULP.md wording "the roll as made" does not reach the Keeper's screen.
- Fix direction (dispatcher's call):
  - judge with the roll's current effective state and its replacement (as the player line does); or
  - word the line conditionally and link the Luck spend to the roll.
- Pin: a walk over declared parts with on_fail x {no Luck, Luck turning it, applied replacement}, asserting the Keeper's line and the player's line agree.

NOTE N1: data/pulp/talents.json:691, the Beady Eye summary reworded in W11, dropped the "aiming" condition the book attaches to the small-target case (p. 25; the part text at :698 keeps it). The summary now reads broader than the rule. Nothing is automated off it.

NOTE N2: GPT n2 is unchanged at the SQL level, by design (W12 asked only for a code scan). INSERT OR REPLACE on an existing request_id still replaces a roll_talents row (probe F: row 1 declared/bonus_die became row 2 declared/NULL). No code path does it, and the scan test pins that.

Also seen, outside the bar:
- the loader accepts a 200-character label, and versus on a part with apply (Insane strength); no current data does either;
- skills_as_printed lists in occupations.json carry runs of up to 16 words of book text. No code renders them (data.py:186 only stores them), they were outside W11's "user-facing" scope, and they predate this round. Flag for the owner under the AGENTS.md "never commit extracted book text" rule.

3. WHAT I RAN (frozen copy as working directory, the venv, -B, PYTHONDONTWRITEBYTECODE=1, -p no:cacheprovider)
- Full suite: 878 passed, 103 warnings, 8602 subtests passed in 174.58s, exit 0 (matches the builder's count).
- audit_t4a/p1.py: W1 enumeration, 6336 cases, 0 violations; subject census; W7 collisions 0 and wrong resolutions 0.
- audit_t4a/audit_t4a_checks.py, 10 probes A-J through the real /check callback, buttons and RollService: all ran. F1 is from H, I and J.
- audit_t4a/p3.py: migration 104 -> 105 twice; W2 600 cases with 0 mismatches; 11 planted loader cases.
- audit_t4a/ngram_t4a3.py: W11 sweep, 277 strings (385 with skills_as_printed).
- No file was written in the frozen copy afterwards (find -newer: none).

4. NOT COVERED, AND DENIALS
- Not covered:
  - W6, W8, W9 and W5's Luck-scope filtering beyond the suite;
  - real Discord;
  - Chinese wording, beyond checking the tags exist;
  - GPT M1's constitution and sense-of-direction rows, relied on via the builder's passing test.
- Denials: none.
- Scratch files (all under <scratch>/audit_t4a/): p1.py, p3.py, audit_t4a_checks.py, ngram_t4a3.py, mig/.
