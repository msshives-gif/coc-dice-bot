AUDIT T5-A (closing confirmation of lane T5), frozen copy rv7-src (199880e)

1. THE GATE: PASSED. No findings; three notes.

My own script (audit_t5a/replay.py) uses the builder's harness: /check, the Spend Luck and talent buttons, and the real render_history (HistoryView.lines). The scenarios and expectations are mine. Each case ran in a fresh database for each of en/zh/both, 18 runs, 0 failures. For every roll in each chain it printed the player's final message, the Keeper's line, the rolls rows, the roll_talents rows and the campaign_events.

- Opus F1, Insane language (French 80, 78, Luck 38 -> 40):
  - Player: "judged against 75 ... 40 meets Regular, so no consequence".
  - Keeper #1: declared, no instruction.
  - Rows: rolls (78, eff 40, luck_spent 38); one declared row.
  - Control without the spend: both surfaces give the instruction ("judged against 75").
- GPT M1 language (French 70, 78, Luck 8 -> 70):
  - Before Luck, the Keeper line gives the instruction (control).
  - After Luck: player "70 meets Regular, so no consequence"; Keeper line has no instruction.
- Insane accuracy, four applies then Luck. Chain #1-#5, with natural/bp 95/-4, 95/-3, 95/-2, 95/-1, 55/0.
  - Before Luck: the player is told it is due; only #5 instructs; #1-#4 each say "replaced by roll #N+1 ... nothing on this roll is for the Keeper to apply".
  - After Luck 55 -> 50: no instruction anywhere.
  - Each replaced line keeps its declared or applied history.
- Insanely intimidating (Hard 50, 40; Scary -> #2 Regular):
  - Player cleared.
  - #1 "replaced by roll #2", no instruction. #2 has no instruction.
  - roll_talents: declared on #1, applied easier on #2 with replaces 1.
- Insane vision (Hard 32 -> 25 by Luck): player cleared; Keeper #1 has no instruction.

Decision code:
- consequence() (cocbot/pulp/roll_talents.py:105) is the single decision. It has no natural= path left.
- It is called by both of these:
  - the player's message: pulp_text.py:350 for declared parts and :364 for undeclared parts;
  - keeper_record: roll_talents.py:143, which _event calls when the history is drawn (campaigns/service.py:627).
- The replaced-roll branch sets due=False by design.

Tests' expectations are authored:
- WALK's due per kind;
- Y2's nine rows;
- the hand-built record JSON;
- LABELLED, from t4.
- i18n strings are used only for wording, not for the decision.
- None is read back from consequence().

Other checks:
- No file under data/ holds skills_as_printed or any key containing "printed" (5 JSON files walked, plus a raw text grep).
- On a fresh bootstrapped database, data.validate reports 0 problems; 22 archetypes, 40 talents and 4 tables load; Hunter has no skills_as_printed.
- CocBot built with register_commands lists campaign, check, keeper, language, pulp, roll and rolls. It was not started.
- Full suite: EXIT 0, "890 passed, 103 warnings, 8874 subtests passed in 179.61s". This matches the builder's count.

2. ITEMS
- Y1 CLOSED: the reproductions above.
- Y2 CLOSED: same decision at pulp_text.py:364; pinned by the builder's 9 authored rows. I did not replay these myself.
- Y3 CLOSED: the accuracy replay showed "Beady Eye (small target)" and "(into a melee)" on the message and on the Keeper's lines.
- Y4 CLOSED by code reading and the builder's test. I did not probe it myself.
- Y5 CLOSED: data, loader and dataclass are clean. Remaining "printed" mentions are only in issues notes (names), as the builder reported.
- Y6 CLOSED:
  - summary at talents.json:691 reads "An aimed shot at a small target ...";
  - LABEL_MAX and versus-with-apply refusals are in data.py:357-363.
- Y7 CLOSED:
  - MANUAL_TESTING steps 1, 4 and 5 now agree: Power Lifter is removed in step 4 and declared as unheld in step 5;
  - PULP.md:652 and :657 carry the two section-7 lines.

3. FINDINGS: none above a note.
- N1 (paper accuracy): reports/lane-t5-talent-fix3.md Y5 says docs/audit/tools/compare_transcriptions.py was "READER REPORTED, not edited". The diff does edit it, guarding both reads with "if skills_as_printed in ...". The edit is harmless; the report is stale.
- N2: unchanged from Opus T4. The history's separate "luck_spend" event shows only 50 -> 43, without naming the roll. Each roll line still shows the stored at-roll text, e.g. "#1 Spot Hidden 50 (hard): 32 success", where the "success" is pre-Luck and is the skill level, not the required one. It is not an instruction and does not disagree on any consequence, but the Keeper cannot see the post-Luck number on that line.
- N3: whether a talent can be applied after a Luck spend on the same roll (which would make Luck sit on a replaced roll) was not probed. It is outside the gate.

4. WHAT I RAN, NOT COVERED, DENIALS
Ran, all from the frozen copy as working directory with -B, PYTHONDONTWRITEBYTECODE=1 and -p no:cacheprovider:
- <scratch>/audit_t5a/replay.py
- <scratch>/audit_t5a/loadcheck.py
- the full suite.
A find -newer afterwards showed no file written in the frozen copy.

Not covered:
- my own probes of Y2, Y4 and Y6 (I relied on the builder's tests plus reading the code);
- real Discord;
- the quality of the Chinese wording.

Denials: none.

Mishap: one of my read-only grep commands included a stray "python -", which waited on stdin and was moved to the background. I killed that process (my own, PID 240). Nothing was written.
