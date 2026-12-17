# Narrow closing confirmation of a small fix round (lane T5) on a Discord dice bot

Work ONLY in the frozen copy `<scratch>/rv7-src` (export of commit 199880e of a Discord dice bot for Call of
Cthulhu 7e with a Pulp Cthulhu ruleset; Python 3.12, discord.py, SQLite; not a git repository; do not
read the real repository). The change as a diff (two large data files, from which one field was
deleted, are left out of it): `<scratch>/rv7-lane-t5.diff`.

Python: `<repo>/.venv/Scripts/python.exe` (run with the frozen copy as
the working directory; `-p no:cacheprovider` for pytest; PYTHONDONTWRITEBYTECODE=1).
`tests/test_pulp_talents_t5.py` shows how to drive `/check`, the Luck and talent buttons and the
Keeper's History screen with simulated interactions and fixed dice.

Papers (claims to check), in `docs/audit`:
`briefs/lane-t5-talent-fix3.md` (items Y1 to Y7), `reports/lane-t5-talent-fix3.md`, and the two closing checks it answers,
`reports/audit-al-talents2-closing-record.md` (F1, N1) and `reports/audit-am2-gpt.md` (M1, m1, m2, n2, n4). These and the frozen copy
are all you may read.

## The gate (this is the fourth look at this work; it closes on this)

Replay through the real commands, buttons and the Keeper's History screen, in English, Chinese
and bilingual mode, the three private-campaign corrections from `reports/audit-am2-gpt.md` M1 and the two
display items m1 (Beady Eye applied lines name the part) and m2 (the improvement line in bilingual
mode), plus n2 (an undeclared Insane language roll at skill 1 rolling 55) and the Insane language
case after Luck from `reports/audit-al-talents2-closing-record.md` F1. For each: what the player sees at the end, what the
Keeper's history says for every roll in the chain, and whether they agree. Then one many-talent
scene (as in your family's earlier report: ten rolls with declares, applies and Luck) and read the
Keeper's history for it start to finish: is any instruction there false, missing, or untagged; does
any message exceed Discord's limits (content 2000; embed description 4096, field 1024, total 6000;
button label 80).

A finding above a note needs: one of those reproductions still failing; the Keeper's line and the
player's message disagreeing about a consequence; a regression in what the earlier checks found
working; or a test in the new file whose expectation is read back from the code instead of authored.
Anything else is a note. No finding is a valid result.

## Report (short)

1. The gate: PASSED or FAILED, with the evidence for each reproduction.
2. Y1 to Y7: closed or not, one line each. 3. Findings, if any, with file:line and reproduction.
4. What you ran, what you did not cover, every denial.

## Working rules

- Read-only: change no file in the frozen copy or anywhere in `<home>`. Scripts and
  databases go in your own temp directory or in memory. Do not start the bot, do not connect to
  Discord, do not read, print or list any `.env` file. Build unusual characters with chr(); avoid
  backticks inside inline Python.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full suite takes about 185 seconds. Do not check or estimate the clock to pace yourself.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
