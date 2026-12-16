# Review brief: hidden rolls and English-only menus (coc-dice-bot fork)

You are reviewing an UNCOMMITTED change in the git repo at <repo> (a Discord dice bot, Python, discord.py). Base commit is HEAD (37a3b10). See the change with `git diff HEAD` plus the new untracked file tests/test_hidden_and_english.py. Read the surrounding code, not only the diff. This is a READ-ONLY review: do not edit, create, stage or commit anything.

## What the change is meant to do

1. Hidden rolls. `/check` and `/roll` gain a `hidden` boolean option (default false).
   - A hidden /check is shown only to the roller (ephemeral) and stored with visibility "private", inside or outside a campaign channel.
   - When the roller is a campaign participant rolling in the campaign's channel, the hidden roll is written to the campaign history for the Keepers, exactly as rolls are when the campaign's roll_visibility is "private". A Keeper's or non-member's hidden roll is not written there.
   - Everything that follows from the roll (the Spend Luck prompt and its result, cancel) must stay private: nothing about a hidden roll may be posted publicly.
   - /roll is never stored; hidden only makes the reply ephemeral.
   - Behaviour without `hidden` must be unchanged.
2. English-only menus. Upstream shows English and Chinese together in fixed text. Now: command descriptions, option choices, form labels and placeholders are English only; the skill and characteristic lists offered by autocomplete follow the user's display language (get_language: "en", "zh" or "both"; default "en" unless the Discord locale is Chinese). Chinese names and aliases must still be accepted as INPUT, and a user who chose Chinese or bilingual with /language must still get Chinese where the code can vary by user.

## What to look for

- Any path where a hidden roll's result, or a later change to it, becomes visible to others or is posted in the channel.
- Code that assumed "private" implies "in a campaign" (or "participant") and now misbehaves when a roll is private without a campaign, or private in a campaign whose rules say public. Look at cocbot/rolls/service.py, apps/discord_bot/roll_views.py, cocbot/ui/roll_text.py, the /rolls command, the Keeper history, and cocbot/pulp/ (Pulp Luck spends decide visibility separately).
- Regressions in behaviour without the new option, and in upstream (standard 7e) behaviour.
- Discord limits: option and command descriptions at most 100 characters, choice names at most 100, at most 25 options per command.
- Chinese text still shown to an English-language user anywhere (not only in apps/discord_bot): embeds, autocomplete, buttons, modals, error messages.
- Anything a Chinese-language user lost that the code could still have given them.
- Whether the new tests really pin the behaviour (a test that would pass with the feature broken is a finding).
- Docs: README.md, docs/PULP.md section 7 and docs/ROLLS.md were updated; say if they state something the code does not do.

## Rules

- Never read, print or list any .env file.
- You may run the tests: `.venv/Scripts/python -m pytest -q tests/test_hidden_and_english.py` (a few seconds). Do not run the whole suite; it has been run (627 passed).
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout of 270000 ms or less. Do not check or estimate the clock to pace yourself; the work is bounded by this brief's scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If what is denied is the access itself (secrets, network, files outside your area, anything destructive or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure which: treat it as access. List every denial in your report.

## Report

Findings, most severe first. For each: file:line, what is wrong, a concrete scenario (inputs and state leading to the wrong result), and how sure you are. Then list what you checked and found correct. Do not pad: if you find nothing in an area, say so in one line.
