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

Replay, with your own script and not only the builder's tests, the three private-campaign
corrections from `reports/audit-am2-gpt.md` M1 (Insane accuracy with four applies then Luck; Insanely
intimidating with Scary changing Hard to Regular; Insane vision turned by Luck) and the Insane
language case from `reports/audit-al-talents2-closing-record.md` F1, and for each: the player's final message, the Keeper's
History lines for every roll in the chain, and the stored rows. The Keeper's line must say a
consequence is the Keeper's to apply exactly when the player's final message does; a replaced roll
must say which roll replaced it and carry no instruction. Then read the decision code
(`consequence`, `keeper_record`, the history renderer) and the new tests: is there one decision used
by both surfaces; are the tests' expectations authored. Also confirm `skills_as_printed` is gone from
every file under `data/`, that the loader and the bot still load and validate the Pulp data, and that
the full suite passes.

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
