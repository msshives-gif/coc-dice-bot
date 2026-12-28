# One check, from the command to the post and back

This page is for someone about to change how a check is rolled, posted or settled, who needs to know which
function does each step and what each step writes.

It follows one roll: a player in a Pulp campaign's channel types `/check` with a skill and a `declare:`
talent part that costs Luck. The post offers an Apply button for another talent part and a Spend Luck
button, and the player presses Spend Luck. Who may write each value, and the guard tests, are in
[writes](writes.md). What survives a restart is in [restart](restart.md).

For the throw itself, `cocbot/mechanics/check_dice.py::roll_d100_bonus_penalty_candidates`
draws the units digit before the tens digits from `engine/rolling/dice.py::roll_d10`.
`cocbot/mechanics/check_dice.py::bp_candidates_from` also reads dice already on the table
when a talent changes the choices.

`engine/storage/connection.py::get_conn` opens the connection. Each writer uses
`engine/storage/one_tx.py::one_tx`. A standalone writer owns the commit. A nested writer
uses a savepoint, even on a plain SQLite connection. A stored answer gets its outer transaction
from `cocbot/campaigns/questions.py::answering`.

## The roll

| # | Where | What happens | What is written, and in which transaction |
|---|-------|--------------|-------------------------------------------|
| 1 | `apps/discord_bot/coc_commands.py::register_check` calls `apps/discord_bot/play/rolls/check_command.py::register_check`, which registers `/check` through `engine/discord/announcer.py::Tree.command` | The handler runs inside `engine/discord/announcer.py::run`, which opens the interaction context with `engine/storage/requests.py::request` | Nothing yet |
| 2 | `check`, defined inside `register_check` | Refuses bad option mixes, builds `cocbot/rolls/check_run.py::CheckArgs`, and calls `apps/discord_bot/play/combat/weapon_pick_views.py::picking`. Its `go` sends several shots, automatic fire and `opposed:` elsewhere (below) and everything else to `plain_check`, also defined inside `register_check` | Nothing. The `declare:` list the player picked from came from the option's autocomplete, in `register_check_autocompletes`, which asks `cocbot/pulp/roll_talents.py::declare_choices` |
| 3 | `plain_check` | Calls `cocbot/rolls/check_run.py::run_check` with `tx=None` (no stored question on a typed `/check`) | Nothing itself |
| 4 | `cocbot/rolls/check_run.py::run_check` | Opens a connection. `cocbot/campaigns/checks.py::plan_check` reads who rolls here: the participant's hero, the campaign's rules and version, the resolved skill (a `cocbot/campaigns/checks.py::CheckPlan`). Then the title (`cocbot/skill_names.py::specialization_title`), the dice checks, a combined roll, a waiting CON or INT roll, a range band and a weapon pick, all before any dice | Read first and carry any new specialization in memory. A supplied transaction covers the entire check. For a picked weapon, `judge_hit` or a campaign CON or INT check with judgement enabled, `run_check` opens `one_tx` and repeats the plan under the lock |
| 5 | `cocbot/pulp/roll_talent_service.py::RollTalentService.check` | Reads the declared part (`RollTalentService.resolve_declare`). If a Keeper must pick its effect, it returns an `ask` and rolls nothing (step 8). Adds the automatic talent die | Nothing yet |
| 6 | same, inside the roll writer | An ask or replay discards proposed definitions. Before a new roll, `cocbot/specializations.py::save_planned` saves them independently unless a caller already owns the transaction. The roll writer opens `one_tx`. Checks the declared part again on the talents as stored now. `RollTalentService._pay` charges its Luck through `cocbot/pulp/service.py::PulpService._apply`. Then the run die (`cocbot/pulp/runs.py::carry`), the roll itself through `cocbot/rolls/service.py::RollService.roll_check` with `commit=False`, and the talent rows | The roll block commits before the result is read back, or releases its savepoint in a grouped check. It writes a `pulp_events` row of kind `talent_spend`; in a campaign, `cocbot/campaigns/changes.py::CampaignChanges.pulp_change_in_tx` lowers `investigators.luck` and logs a `pulp_talent_spend` History event; the `rolls` row (plus its weapon, combined subject and round of ammunition where there are any); `roll_talents` rows (`auto`, `declared`); a run's record; insane-talent failure records; a psychic-skill warning line. Migration 185's triggers add a pending `sheet_outbox` row for the Luck change in the same transaction |
| 7 | back in `run_check`, after the roll block | The follow-ups: `cocbot/combat.py::record_range`, the dying and CON judges in `cocbot/pulp/con_checks.py` and `cocbot/pulp/states_std.py`, the INT judge in `cocbot/campaigns/sanity_int.py`, an augmented use's Sanity (`cocbot/pulp/augment.py::settle`) | Each commits its own write, or joins the `one_tx` of step 4 when there is one. A failed follow-up leaves an independently committed roll in place. A grouped check unwinds on a propagated failure |

A failed read after commit raises `cocbot/pulp/roll_talent_service.py::RollStored`.
The roll survives and `plain_check` points to `/rolls`. Inside a grouped check the read is still
part of the outer transaction. Failure rolls the group back, clears the provisional roll number
and leaves a weapon menu open for another press. Each standalone opposed side also finishes its write before loading
the roll or comparison for the reply.

## The post and its buttons

| # | Where | What happens | What is written |
|---|-------|--------------|-----------------|
| 8 | `plain_check` | If step 5 returned an `ask`, `apps/discord_bot/play/rolls/keeper_pick_views.py::keeper_request` posts a `apps/discord_bot/play/rolls/keeper_pick_views.py::KeeperPickView` and stops | A stored question of kind `talent`, committed on its own |
| 9 | `apps/discord_bot/play/rolls/check_post.py::roll_embed` | Builds the result's card (`apps/discord_bot/play/rolls/check_post.py::roll_card`, a `Display`) from the stored roll and its talent rows with `cocbot/ui/roll_talent_text.py::roll_talent_lines` and `apps/discord_bot/play/rolls/check_embed.py::check_card`, and draws it with `engine/discord/cards.py::draw`. The verdict and level come from `cocbot/rolls/outcome.py::outcome`, which reads the `Context` that `cocbot/rolls/service.py::_roll` loaded with the row | Nothing |
| 10 | `apps/discord_bot/play/rolls/roll_views.py::roll_view` | Builds `apps/discord_bot/play/rolls/roll_views.py::RollActionsView`: Push, Spend Luck (when `RollService.luck_status` allows it), one Apply button per free talent part `RollTalentService.refusal` allows, and the next-step buttons. The offer group can expire while a longer talent run stays on the same joined view | Each Apply button registers a stored question of kind `roll.effect` through `apps/discord_bot/posts/questions.py::Decision`. Each is its own small committed write, made before the post is sent. The Spend Luck button has no stored question of its own |
| 11 | `plain_check` | `engine/discord/sheet_receipts.py::Receipt` reads this interaction's pending `sheet_outbox` rows and appends their lines (here, the Luck the talent cost) to a public roll's embed. Then the post is sent | `engine/discord/post_views.py::hold` calls `apps/discord_bot/posts/questions.py::posted`, which writes the message id onto each open question. `Receipt.claim` marks the outbox rows `claimed` |
| 12 | `apps/discord_bot/play/wounds/wound_views.py::after_check`, `apps/discord_bot/play/rolls/after_roll.py::after_read`, `apps/discord_bot/play/rolls/after_roll.py::after_augment` | Follow-up posts for a roll the bot judged (CON, INT, augmentation) | Nothing for an ordinary skill check |
| 13 | end of `announcer.run` | Delivers any outbox rows of this interaction still pending (a private roll's sheet change is still announced in the channel), then retries the channel's older pending rows | Delivery state of those rows |

## Back: the Spend Luck press

| # | Where | What happens | What is written |
|---|-------|--------------|-----------------|
| 14 | `apps/discord_bot/play/rolls/luck_offers.py::open_menu` | Every button callback on an `announcer.View` runs inside `announcer.run`. Reads `RollService.luck_status` again and builds `apps/discord_bot/play/rolls/luck_offers.py::LuckMenu`, the roller's private choice of difficulty | A stored question of kind `luck`, with the roll's `state_version` and the prices shown, committed on its own when the view is built |
| 15 | `apps/discord_bot/play/rolls/luck_offers.py::answer` | The shared runner checks the quoted price and reading. A duplicate gets the receipt privately. Otherwise `with_cost` (next row) takes over | Nothing yet |
| 16 | `apps/discord_bot/play/rolls/psychic_costs.py::with_cost` | Enters `apps/discord_bot/posts/questions.py::Question.answering`, which calls `cocbot/campaigns/questions.py::answering`: `one_tx`, the question re-checked (still open, Luck still allowed, same `state_version`). If a psychic power's cost still has a hit-point part to settle, it asks that question (`psychic.hit`) first and spends nothing | All of step 17 is one transaction |
| 17 | `cocbot/rolls/service.py::RollService.spend_luck`, then `cocbot/rolls/offers.py::settle` | `RollService._spend` answers a replayed request id with its first result and refuses a stale panel; updates the roll; takes the Luck; records the event; withdraws a tick the roll no longer earns. `settle` re-settles what followed from the old result: a judged roll (`cocbot/pulp/judged.py::undo`), a Sanity INT roll, a week's recovery roll, a psychic cost, a combat Luck spend | `rolls` (`luck_spent`, `effective`, `effective_level`, `state_version` + 1); in a campaign `CampaignService.spend_luck_in_tx` (`investigators.luck`, a `luck_spend` History event), outside one a guarded `UPDATE investigators`; a `roll_events` row of kind `luck_spent` with the interaction id; the question marked `answered`; a pending `sheet_outbox` row from the triggers. Committed when `answering` ends |
| 18 | `apps/discord_bot/play/rolls/luck_offers.py::show` | Runs after the transaction has closed. Edits the private confirmation, redraws the public post with `roll_embed` and a fresh `roll_view`, claims the outbox rows on it, and posts any follow-ups | New `roll.effect` questions for the redrawn Apply buttons; delivery state |

Pressing Apply instead (`apps/discord_bot/play/rolls/roll_views.py::RollActionsView._apply`) takes the same road through
`with_cost` and `answering` on its `roll.effect` question. Inside the transaction
`cocbot/pulp/roll_talent_service.py::RollTalentService.apply` writes a new `rolls` row
(`cocbot/rolls/service.py::RollService.insert_replacement`) and an `applied` `roll_talents` row naming the roll
it replaces, then `settle_change` runs. The old roll row is never changed.

## When a push fails

The shared line form submits the quote to `engine/table/actions.py::answer`. Under that lock,
`cocbot/rolls/offers.py::answer` calls `cocbot/rolls/push.py::push` and settles the consequences.
`apps/discord_bot/play/rolls/offer_posts.py::CheckPost.followups` posts the attempt with the player's
line, refreshes the first post and any private copy used, then delivers the consequences.
`cocbot/ui/roll_text.py::result_lines` adds `push_pushed_line`, `push_failed_keeper` and, for failed casting,
`fx18z_cast`. `apps/discord_bot/play/rolls/after_roll.py::judged_lines` can add `sw_w_push_failed`
for a judged CON failure. Check `apps/discord_bot/play/rolls/failed_casting.py::casting_button`
and `apps/discord_bot/play/wounds/fatal_first_aid.py::fatal_lines` for special follow-ups.
The wording for those keys lives in `cocbot/catalogue.py`.

## The same path entered elsewhere

- **Party prompt.** A prompted player's Roll press (`apps/discord_bot/keeper/party_prompts.py::PromptView`) calls the
  very `plain_check` that `/check` uses, through `check.extras["plain_check"]`. A prompt that carries a
  Sanity loss or an award passes its stored question, so `plain_check` runs `run_check` inside
  `question.answering(interaction, "roll")`. The roll's own `BEGIN` becomes a savepoint, and the prompt's
  `_stored` callback (counting the roll, entering the loss) writes in the same transaction. Without a
  question, `_stored` runs after the roll has committed. A Keeper's press for a player who has not rolled
  goes to `apps/discord_bot/play/rolls/followup_checks.py::keeper_roll_for_player`, which calls `run_check` directly with the
  player's user id, no request id and the campaign and hero pinned, and posts the roll itself.
- **Opposed roll.** `/check opposed:true` leaves at `go` for
  `apps/discord_bot/play/rolls/contest.py::start_opposed`. It does not use `run_check`. It plans with the same
  `plan_check`, then `cocbot/rolls/opposed.py::start` opens its own `BEGIN IMMEDIATE`, rolls through
  `cocbot/pulp/roll_talent_service.py::RollTalentService.roll_auto` (the automatic die and a declared run talent; no
  Luck is paid), and marks the row as starting an opposed roll. The answer is
  `cocbot/rolls/opposed.py::answer`, one transaction again. Luck on either side goes through the same
  `LuckMenu` and the shared offer runner. Publication holds one lock across changes of the public message ID. Each draw
  reads the saved verdict and retires the previous comparison and any separate damage and tie controls.
  The answer post records the public addresses, both sides' revision, the verdict and the questions on that
  comparison. Rulings wait for publication before checking their IDs. A failed replacement retires the old verdict
  with a pointer to the saved rolls. A recovered edit that finds the message deleted can send the comparison and
  consequences once during that press. The channel link is checked before each public part.
  Luck spent to break a tie is
  written by `cocbot/rolls/opposed.py::spend_tie_luck` itself, not by `RollService.spend_luck`.
- **Keeper's concealed check.** `/keeper check` reaches `apps/discord_bot/keeper/sheet_and_check.py::check_command` and
  `cocbot/campaigns/concealed.py::concealed_check`. That function opens its own `BEGIN IMMEDIATE`, builds the
  `CheckPlan` itself (no `plan_check`), rolls through `RollTalentService.roll_auto` with no Luck scope, and
  logs a `concealed_roll` History event in the same transaction. The post is private and its
  `apps/discord_bot/keeper/sheet_and_check.py::PostConcealedView` holds no stored question.
- **A Keeper's pick of a talent effect.** The roller's press on the request from step 8 runs
  `apps/discord_bot/play/rolls/keeper_pick_views.py::KeeperPickView._roll_body`, which calls `run_check` inside the `talent`
  question's `answering` transaction, with the pick and the original interaction id.
- **Automatic fire and several shots** (`/check bullets:` and `shots:`) leave at `go` for
  `apps/discord_bot/play/combat/shot_sets.py` → `cocbot/combat_sets.py`, which rolls its own sets in its own transactions. That path is not
  traced here.
