# Closing review: fixes to "hidden rolls and English-only menus" (coc-dice-bot fork)

Repo: <repo>. The change is UNCOMMITTED: see it with `git diff HEAD` (base 37a3b10) plus the untracked file tests/test_hidden_and_english.py. READ-ONLY review: do not edit, create, stage or commit anything.

## Background

The change adds a `hidden` option to /check and /roll, and makes fixed menu text English-only while lists follow the user's display language (get_language: "en", "zh", "both"). A first review round found the hidden-roll logic correct and reported these defects, which have since been fixed. Verify each fix from the code and tests, do not take this list on trust:

1. Occupation names showed Chinese to English-language users (cocbot/ui/creation_text.py occupation_label used the bilingual display_name). Now uses occupation_name(occ, lang).
2. An occupation's Keeper note exists in Chinese only and was shown to English users. Now shown only for "zh" and "both".
3. In /check autocomplete (apps/discord_bot/main.py) the investigator's own trained skills ignored the user's language. Now labelled per language, and matched on the English name, the Chinese name or the key.
4. Form placeholder examples had been made English for everyone; they now follow the language through two new i18n entries (picker_search_example, occ_search_example).
5. A very long number typed into /check produced an autocomplete name over 100 characters. Now clipped.
6. Docs (README.md, docs/PULP.md section 7, docs/ROLLS.md) were corrected, including two accepted limits now written down: a separate /pulp Luck spend after a hidden roll is announced as usual; the import notes on 19 standard occupations still quote Chinese source terms.
7. Tests were extended (tests/test_hidden_and_english.py, and an English-user check inside tests/test_pulp_discord_creation.py test_every_new_screen_within_limits_in_every_language).

## What to do

- Confirm each fix is real and complete for its CLASS, not only the reported example: look for any other place where an English-language user (the default) is shown Chinese that the code could avoid, and any place where a Chinese or bilingual user lost Chinese they had before this change.
- Look for regressions the fixes introduced (for instance in the /check autocomplete ordering, de-duplication against the catalogue search, behaviour with no investigator, custom skills whose key is not in skill_defs).
- Check the docs say only what the code does.
- Say whether the new tests would fail if each fix were reverted.

## Rules

- Never read, print or list any .env file.
- You may run `.venv/Scripts/python -m pytest -q tests/test_hidden_and_english.py` (a few seconds) and small probes against a throwaway database in your scratch area. Do not run the whole suite (it was run after the fixes: 632 passed).
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout of 270000 ms or less. Do not check or estimate the clock to pace yourself; the work is bounded by this brief's scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If what is denied is the access itself (secrets, network, files outside your area, anything destructive or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure which: treat it as access. List every denial in your report.

## Report

Findings, most severe first, each with file:line, a concrete scenario and your confidence. Then what you checked and found correct. If you find nothing, say so plainly.
