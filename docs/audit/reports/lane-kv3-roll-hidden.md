REPORT LANE KV3

Worktree <repo> (lane-r @ 67d7528). Nothing is committed: 8 files have uncommitted changes, +90/-18.

1. R1 DONE. R2 DONE.
- The one decision is `_refuse_hidden(camp, ctx, hidden)` in cocbot/campaigns/checks.py. It raises InvalidState(Msg("kv_hidden_refused")) when `hidden and ctx is not None`. That is the same test that used to sit inline in plan_check; I moved it out, not copied it.
  - plan_check calls it with `_scope`'s result. Its behaviour is unchanged: same scope, same order, same exception.
  - The new `refuse_hidden_roll(conn, user_id, guild_id, channel_id)` runs `_scope` and then `_refuse_hidden(camp, ctx, True)`. Only /roll calls it.
- apps/discord_bot/main.py `roll`: when hidden is true, it reads the language and calls refuse_hidden_roll before `parse_and_roll`. A CharacterError goes to `reply_error` with a Ctx, the same way /check refuses. /roll without `hidden` never opens the database. I added refuse_hidden_roll to the existing import from checks.
- /roll's `hidden` description is now "Only you see the result (a campaign's players cannot use it in the campaign's channels)" (88 characters), the same text /check uses.
- Catalogue: in kv_hidden_refused, the Chinese now says 掷骰 (roll) instead of 检定 (check) in its first clause and in 重新检定 → 重新掷骰. The full text is "**{campaign}** 的频道中的掷骰对守秘人公开，因此未进行掷骰。请不带 `hidden` 重新掷骰；若不想让其他玩家看到，请在你与守秘人的私人频道中掷骰。" Reason: 检定 means a skill check, which /roll is not. The English was already true and is unchanged. No other catalogue string mentions /roll hidden.
- Docs changed:
  - docs/CAMPAIGNS.md:80: "`/check hidden:true` and `/roll hidden:true` by a participant are refused there … Hiding still works …: a Keeper's or assistant's own hidden `/check` or `/roll`, one by someone who does not play in the campaign, and any outside a campaign's channels." The old "`/roll hidden:true` everywhere" is gone.
  - docs/CAMPAIGNS.md:86: "(`hidden:true` on `/check` or `/roll` is refused there too, as above)". It used to say /roll hides there.
  - README.md:99-100: "The Keeper sees a participant's `/check`, `/roll` and Pulp actions … (a hidden `/check` or `/roll` by a Keeper or by anyone not playing stays hidden)".
  - README.md:144: "a campaign player's `/check` or `/roll` in the campaign's channels cannot be hidden".
  - docs/PULP.md:668: "cannot hide a `/check` or a `/roll` in the campaign's channels".
  - docs/MANUAL_TESTING.md:142: "`/roll 1d6 hidden:True` anywhere → only the roller sees it" became three steps: P in #table sees the same refusal and nothing is rolled; K in #table: only K sees it; P in #lounge: only P sees it.
  - Not changed, because they were already true: PULP.md:426, ROLLS.md:137, and MANUAL_TESTING:144 ("`hidden:True` there is refused like in #table" covers both commands).

2. Design decisions the brief left open:
- The shared function is private, `_refuse_hidden`. The public wrapper `refuse_hidden_roll` exists only to give /roll the `_scope` result.
- On the hidden path only, /roll reads the user's language so the refusal follows `/language`, as /check's does.
- The Chinese wording change described above.

3. Invariants. All tests are in tests/test_lane_kv.py. Each planted mistake was made in a scratch copy under <scratch>/kv3-pins/<M*>, then I ran test_lane_kv, test_lane_tk and test_lane_r.
- Invariant 1: in `TableTests.test_the_table`, the `/roll` branch of `expected()` now says participant + hidden → REFUSED with KV_REFUSED. `run_cell` drives /roll through a new `roll()` helper that wraps `parse_and_roll` in a mock. A refusal must be ephemeral, with 0 dice calls; every other cell must have exactly 1. The rolls table and campaign_events must be unchanged. The table walks 176 cells, as before.
- Invariant 2: new `TableTests.test_a_participants_hidden_roll_is_refused_in_every_language_before_the_expression_is_read`. It covers en, zh and both, each with "1d6" and "not dice", checking the exact call, the hand-written texts KV_REFUSED_ZH and KV_REFUSED_BOTH, and 0 dice calls. "not dice" without hidden gives the "❌ " expression error, ephemeral, with 1 dice call.
- Planted mistakes, with failures reported as subtest fails plus test fails:
  - M1, the refusal removed from roll: 10 fails (4 participant /roll hidden cells, plus 6 language/expression subtests).
  - M1b, dice rolled before the refusal: 39 fails (every /roll cell, through the dice-call count).
  - M2, the expression parsed before the refusal: 34 fails.
  - M2b, the Chinese reverted to 检定: 4 fails (the zh and both subtests).
  - M3, `_refuse_hidden` never refuses: 188 failed, across /check and /roll cells, test_lane_tk test_i2_* and the language test.
  - M3b, `_refuse_hidden` uses `camp is not None` instead of `ctx is not None`: 28 fails. For Keeper, assistant, member without a hero and outsider, the /check, Keeper-picks and /roll hidden cells fail together, under both stored rules, plus test_lane_tk i2. This shows one decision drives both commands.
- test_lane_kv, test_lane_tk and test_lane_r pass whole: 149 passed, 2026 subtests, 60 s.

4. Existing tests changed: test_lane_kv.py only.
- The `/roll` branch of `expected()`, because the brief changes those cells.
- The `/roll` branch of `run_cell`, to watch the dice function, check for refusals and count campaign_events rows.
- Added the `history_rows` and `roll` helpers, plus the authored constants KV_REFUSED_ZH and KV_REFUSED_BOTH.
- Counts: one new test function; the table stays at 176 cells.
- Full suite on my run: 1133 passed, 11131 subtests, 128.1 s against the 150 s budget, exit 0. I did not run the base suite, so the before count is not measured; with one test added it should be 1132.

5. Upstream files touched:
- apps/discord_bot/main.py, +15/-2: the hidden-path refusal block, the import, and the description. The block is the smallest that keeps the decision in checks.py and the reply in the bot's single error path.
- cocbot/i18n.py, 1 line (the Chinese wording).

6. UNCOVERED:
- No test pins /roll's `hidden` description text or its length. I did not extend test_the_hidden_options_say_what_they_do, because the brief does not ask for that check.
- No test pins the doc sentences.
- "/roll without hidden never opens the database" is not tested.
- The refusal in a direct message to a participant: the DM row in the table is "outside", so it is covered only as "not refused".

Denials: none. Long-running jobs: none; the longest single command was the 128 s full suite. The scratch copies under kv3-pins can be deleted.
