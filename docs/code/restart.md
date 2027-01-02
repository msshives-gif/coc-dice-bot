# What survives a restart

This page is for anyone changing or adding a button, menu or form, who needs to know what still works
after the bot restarts and how to make a new control come back.

An ordinary restart keeps the database generation. A [switch or restore](release.md)
advances it. Buttons, menus and forms with a missing or different stamp get a private
expiry reply before any lookup. The recovery rules below apply to the current generation.

Discord's view objects disappear on restart. A press on a dead control is caught and
answered privately. When the press belongs to a stored
question it gets a fresh copy of the same control that answers the same stored row, except on the shared decision
post, which answers the press directly ("The decision post" below); when its custom id names a
roll, a loss or a screen, it gets that control or screen rebuilt from the database.

## What does not survive

- **Every view and form.** The bot registers no persistent views: there is no `add_view`,
  `add_dynamic_items`, `DynamicItem` or `on_interaction` in `apps/` or `engine/discord/`. `engine/discord/bot.py::GameBot.setup_hook`
  checks the configured test bot ID and closes on mismatch. It calls `engine/bootstrap.py::bootstrap`
  to migrate the database and sync the occupation catalogues. It logs issue-link status for `/report`,
  adds cogs, registers free commands and syncs globally. Only after a successful upload does it
  clear legacy commands in `DISCORD_GUILD_ID`, if set. A view built with `timeout=None` (`apps/discord_bot/play/sanity/pulp_amnesia.py::amnesia_view`) lasts only as long as
  the process. The Amnesia decision still answers by its stored address after that.
- **Old controls.** Timeout and restart have the same private explanation in
  `engine/text/box_text.py`. A press that completes an action or finds its receipt shows the outcome.
  A private Join offer goes through the ordinary Join callback when the original offer can be identified.
  Cancelling a sharing warning returns to the draft. A repeated damage press shows the recorded result.
- **Old posts.** When recovery retires an only-you card, a disabled label in the control row points to
  the new answer. Neither content nor embeds are sent back with the edit.
  The first game uses `engine/discord/recovery.py::clear_dead` for this cleanup.
  Any game that clears dead cards must use it. Only an ephemeral card or
  one-to-one DM with no known different reader can lose controls this way. Public posts and group DMs
  keep every control, even when the owner presses the only button. A stored outcome can still redraw a post.
- **Forms.** The editor and creation screens return unsaved text privately with a route back on the
  current card. A field can identify the control to name. It never authorizes opening a sheet or
  saving an answer. A submission that already committed has its own receipt. A shared build's
  opaque address alone cannot authorize drawing the sheet. Other stored questions may offer
  **Reopen form**.
- **In-memory state.** Module-level registries of live posts, used to edit a post again later:
  `apps/discord_bot/play/combat/combat_views.py::damage_posts`,
  `apps/discord_bot/play/wounds/wound_followups.py::wound_posts`, `apps/discord_bot/play/sanity/sanity_day_views.py::int_posts`. After a
  restart a later change cannot redraw those old posts. A view's `message` (set by
  `engine/discord/post_views.py::hold`) is gone too, so an old post's buttons are not removed when their time
  would have run out. Public buttons can stay visible even after a press. The creation screens' per-player display
  choice (`apps/discord_bot/creation/point_forms.py::_SHOW_ALL`) resets.
  `engine/discord/announcer.py::_active` (sheet deliveries in progress) is empty again; their rows are still
  `pending` in the database and the start-up sweep retries them.
- **Roll messages.** A public roll keeps its message ID in `posts` after a restart.
  On a Luck spend the bot looks up the original message in that channel and redraws it.
  An inaccessible message gets a private pointer to `/rolls`. The hunt for an address
  never uses the private copy, including a concealed check or a fallback.
- **Other process state.** `engine/discord/contests.py::watch` installs the client's
  `_contest_posts` and deletion listeners on demand. Concealed publication locks (`sheet_and_check._posting`),
  recovery tasks (`dead_buttons._TASKS`) and timing counters (`response_watch._late_count` and `_next_late`) reset.
  Per-request context also ends, including `questions.restoring_question` and `_parent`, `engine/storage/requests.py::current`
  and `copying_sheet`, and the connection borrowed through `connection.using_connection`.
- **Older fight-back menus** carry only a roll number. Their reply names the roll to reopen.

## The time windows

Two sorts of limit are mixed here. The roll windows are checked against the roll's stored time, so a restart
never extends them: a rebuilt Luck, Push or tick control still refuses after 30 minutes. The damage post, weapon
pick, Reload, panel and development limits are a view's `timeout`, held in memory: they end the original
post's buttons, and a copy rebuilt later starts a timeout of its own. The waiting-list, expiry and outbox
limits are ages read from the database.

| What | How long | Where it is set |
|---|---|---|
| Luck, Push, the skill tick, an opposed roll's answer and Luck, Reduce with Luck, after-roll talents | 30 minutes from the roll | `cocbot/rolls/rules.py::LUCK_WINDOW_SECONDS` (also `cocbot/rolls/opposed.py::OPPOSED_WINDOW_SECONDS`, `cocbot/rolls/improvement.py::TICK_WINDOW_SECONDS`, `cocbot/campaigns/sanity_loss.py::WINDOW_SECONDS`) |
| The damage post's view (Armour, Apply) | 30 minutes | `apps/discord_bot/play/combat/combat_views.py::DAMAGE_WINDOW` |
| Damage in the Console's waiting list | From the original question, 2 hours if untouched or 24 hours if partly applied | `cocbot/campaigns/waiting.py::_damage_waiting` |
| Opposed rolls, failed pushes, failed Sanity rolls and successful Sanity rolls awaiting loss | 30 minutes from the roll | `cocbot/campaigns/waiting.py::roll_reminders` |
| Weapon pick, empty-weapon Reload, shotgun targets and Add | 10 minutes | `apps/discord_bot/play/combat/weapon_pick_views.py::PICK_WINDOW`, `apps/discord_bot/play/combat/ammo_views.py::WINDOW` |
| Private panels and their forms by default | 15 minutes | `apps/discord_bot/posts/panels.py::PANEL_TIMEOUT` |
| Rearrange and its questions | 30 minutes of inactivity. Each press updates its own message with a fresh token. | `apps/discord_bot/creation/arrange_views.py::PREVIEW_TIMEOUT` |
| A development phase's post | 12 hours | `apps/discord_bot/play/rolls/improvement_views.py::DEVELOPMENT_WINDOW_SECONDS` |
| A stored question left open | 60 days, then marked `stale` with answer `expired` | `cocbot/db/question_records.py::expire`, run in `on_ready` |
| Delivered sheet-change rows | deleted after 30 days; pending rows never | `engine/storage/requests.py::prune` |

The Keeper's talent pick request (`apps/discord_bot/play/rolls/keeper_pick_views.py::KeeperPickView`) keeps its own 30-minute
clock in memory (`posted_at`). When it is rebuilt, `rebuild` moves that clock back by the time since the
question was asked.

## What survives, and how

### Stored questions

During the initial switch the [copier](release.md) marks open questions `stale` with
answer `new database` and pending notices `offline` in the same transaction as the
generation change. An ordinary restart leaves those decisions alone.

Each stored question occupies one row of `question_records` in `engine/schema/015_questions.sql`.
Game readers use the `questions` view in `data/sql/104_coc_questions.sql`.

- `kind`: what is asked (the table below). The names are stored and frozen: see [stored names](stored-names.md).
- `snapshot`: JSON with `data` (everything needed to draw the control again), `prompt` (the text shown with it),
  `premises`, `sets` and `amounts` (the values the answer depends on), and for the campaign confirmations a
  `roster`.
- `audience`: who may answer. `cocbot/campaigns/questions.py::allowed` reads it through the engine's check
  (`cocbot/campaigns/questions.py::AUDIENCES` maps each stored name onto `engine/table/audience.py`). In every case the press must
  come from the channel the question was asked in. `opener` is the person it was asked of (and, in a campaign,
  still a member); `opener_keeper` is that person if they still hold a Keeper role; `keeper` is any Keeper or
  assistant of the campaign; `either` is the person asked or a Keeper; `member` is any member; `rollers` is
  either roller of an opposed roll outside a campaign.
- the subject's ids (`campaign_id`, `investigator_id`, `roll_id`, `damage_id`, `event_id`, `condition_id`,
  `bout_id`), `channel_id`, `message_id`, `user_id`.
- `status`: `open`, `answered`, `stale` (the subject changed, or expired) or `withdrawn` (replaced or closed).

`cocbot/campaigns/questions.py` checks the audience and the subject. It uses
`cocbot/db/question_records.py` to map links and select related rows. The engine serializes
answers and records the outcome in `engine/storage/questions.py`.

- `apps/discord_bot/posts/questions.py::Question.ask` stores the row (or, while a copy is being rebuilt, reuses the
  existing one) and tags every control's custom id as `question:<question_id>:<suffix>`
  (`engine/discord/screen_tags.py::StoredQuestion.tag`). The custom id is what brings a press back to the row.
  A screen that is built before it is pressable says which question it asks with
  `apps/discord_bot/posts/questions.py::Question.declare` and asks it with
  `apps/discord_bot/posts/questions.py::Question.attach`, once: the creation screens do, so what a step shows
  (`apps/discord_bot/creation/creation_views.py::draw_step`) writes nothing.
- `apps/discord_bot/posts/questions.py::Question.present` sends the control and records its prompt, channel and
  message. `apps/discord_bot/posts/questions.py::posted` records the message of a view sent another way;
  `engine/discord/post_views.py::hold` calls it.
- `apps/discord_bot/posts/questions.py::Question.answering` wraps `cocbot/campaigns/questions.py::answering`: one
  `BEGIN IMMEDIATE` transaction that re-reads the row, checks the audience, the channel and the subject
  (`cocbot/campaigns/questions.py::check`), yields the connection for the writes and marks the row answered.
  The first of two competing copies wins; the second is told "This button has been used already." A subject
  that changed closes the row as `stale` and the presser is told why.
- `apps/discord_bot/posts/questions.py::Decision` stores one decision for a few controls on a shared post that
  carries several decisions.

### Question kinds

"Asked in" is where `ask` is called with that kind. "Rebuilt as" is what
`apps/discord_bot/recovery/question_recovery.py::rebuild` builds for it. The final branches for treatment,
roll actions and damage live in `apps/discord_bot/recovery/roll_question_recovery.py::rebuild_roll`.
Contest rulings use `apps/discord_bot/play/rolls/comparisons.py::stored_ruling` directly.
Some names are composed at run time, including `campaign.`, `damage.` and `run.`. The table decisions
use `apps/discord_bot/play/sanity/table_views.py::decision_kinds` both live and after restart. The older
ids are read in `apps/discord_bot/play/sanity/table_legacy.py`.

A **Resume** in the last column means `rebuild` returns `apps/discord_bot/recovery/question_recovery.py::resume`: one Resume
button that re-checks the row and then calls the named function, which asks the question again under the same
id. A form is never sent straight back: `recover` wraps it in a **Reopen form** button
(`engine/discord/action_groups.py::ReopenForm`), because Discord only opens a form in answer to a press.

| Kind | What it asks | Audience | Asked in | Rebuilt as |
|---|---|---|---|---|
| `draft.pick` | choose a draft for the pending sheet command or roll | opener | `apps/discord_bot/play/draft_pick.py::DraftPick` | `apps/discord_bot/play/draft_pick.py::restore` lists current drafts again |
| `sheet.step` | Roll on Archetype or Characteristics, Age screens before update 29, package menus before cut 29.8 and Review's Finish before cut 30.5 | opener | `apps/discord_bot/creation/creation_views.py::attach` | `apps/discord_bot/recovery/step_questions.py::present` |
| `sheet.package` | unsaved names and bases, Mythos or a discard prompt | opener | `apps/discord_bot/creation/creation_views.py::attach` | `apps/discord_bot/creation/package_decisions.py::resume` |
| `sheet.age` | an Age split to save, a refused split to correct, or an undo to confirm (Cancel closes it) | opener | `apps/discord_bot/creation/age_views.py::AgeStepView` | `apps/discord_bot/recovery/step_questions.py::present` |
| `sheet.finish` with step `review` | Finish on Review | opener | `apps/discord_bot/creation/review_views.py::ReviewStepView.decision` | `apps/discord_bot/recovery/step_questions.py::present` |
| `sheet.ruleset` | switch a draft between 7e and Pulp | opener | `apps/discord_bot/creation/pulp_options.py::render_ruleset` | the same warning and confirmation |
| `sheet.method` | save, edit or go back on a characteristics method's preview | opener | `apps/discord_bot/creation/characteristic_methods.py::MethodPreview` | the same preview and terms, including invalid entries |
| `sheet.undo_age` | undo the applied age band, or keep the age (Keep closes it) | opener | `apps/discord_bot/creation/age_views.py::AgeChangeView` | `apps/discord_bot/recovery/step_questions.py::age_change` |
| `sheet.characteristics` | the characteristics form | opener | `cocbot/sheet/editor.py::opened` | the current editor, with an expired-form notice |
| `sheet.skill` | the skill form | opener | `cocbot/sheet/editor.py::opened` | the current editor, with an expired-form notice |
| `sheet.resources` | the resources form | opener | `cocbot/sheet/editor.py::opened` | the current editor, with an expired-form notice |
| `join.offer` | join a campaign with this investigator | opener | `apps/discord_bot/campaigns/join_views.py::JoinOfferView` | the same class |
| `join` | the Keeper approves or refuses a join request | opener_keeper | `engine/discord/campaign_requests.py::RequestView` | `engine/discord/campaign_requests.py::restore_request` |
| `console` with `data.deny` | confirm denying a join request | opener_keeper | `engine/discord/campaign_requests.py::Denial` | `apps/discord_bot/recovery/console_recovery.py::restore_console` resumes the same row |
| `rejoin` | ask a wound prompt again after a return | keeper | `cocbot/campaigns/rejoin.py::offers` | `apps/discord_bot/campaigns/rejoin.py::ApplyView` |
| `console` with an event | a History revert | opener_keeper | `apps/discord_bot/keeper/history_posts.py::_ask` | `engine/discord/decisions.py::press` |
| `console` | other Console confirmations before a write | opener_keeper, or opener outside a campaign | `apps/discord_bot/keeper/keeper_views.py::ask_confirmation` | `apps/discord_bot/recovery/console_recovery.py::restore_console` |
| `keeper.adjust` | the Console's Adjust form | opener_keeper | `apps/discord_bot/keeper/keeper_views.py::AdjustModal` | the same form |
| `keeper.change` | the Console's Change sheet form | opener_keeper | `apps/discord_bot/keeper/keeper_views.py::ChangeModal` | the same form, once it has been seen |
| `keeper.condition` | the Console's Condition form | opener_keeper | `apps/discord_bot/keeper/keeper_views.py::ConditionModal` | the same form |
| `creation.arrange` | approve or refuse a draft arrangement | Keeper or assistant | `apps/discord_bot/creation/arrangement_requests.py::request` | shared decision post, original public buttons only |
| `campaign.leave` | confirm leaving a campaign | opener | `engine/discord/campaign_confirmations.py::_confirm_command` | not rebuilt: the shared decision post answers it (below) |
| `campaign.remove` | confirm removing a player | opener_keeper | `engine/discord/campaign_confirmations.py::_confirm_command` | not rebuilt: the shared decision post answers it (below) |
| `campaign.end` | confirm ending a campaign | opener_keeper | `engine/discord/campaign_confirmations.py::_confirm_command` | not rebuilt: the shared decision post answers it (below) |
| `campaign.luck` | confirm the Keeper's campaign Luck recovery | opener_keeper | `apps/discord_bot/play/luck/pulp_views.py::confirm_then_post` | Resume, `apps/discord_bot/play/luck/pulp_views.py::keeper_luck_recovery` |
| `spend` | confirm a Pulp Luck spend | opener | `apps/discord_bot/play/luck/pulp_views.py::confirm_then_post` | Resume, `apps/discord_bot/play/luck/pulp_views.py::start_spend` |
| `personal.luck` | confirm a hero's own Luck recovery | opener | `apps/discord_bot/play/luck/pulp_cog.py::confirm_recovery` | Resume, `apps/discord_bot/play/luck/pulp_cog.py::confirm_recovery` |
| `typed.zero` | the ruling for a typed hit at 0 HP | keeper | `apps/discord_bot/keeper/adjust_commands.py::hit_choice` | `apps/discord_bot/keeper/adjust_commands.py::restore_adjustment` |
| `typed.resist` | Insane Constitution before a typed hit | either | `apps/discord_bot/keeper/adjust_commands.py::hit_choice` | `apps/discord_bot/keeper/adjust_commands.py::restore_adjustment` |
| `magic` | confirm a magic-point shortfall before a typed adjustment | opener_keeper or opener | `apps/discord_bot/keeper/magic_point_shortfall.py::MagicChoice` | the same class |
| `personal` | the ruling for a hit at 0 HP outside a campaign | opener | `apps/discord_bot/play/wounds/zero_hit.py::personal_offer` | `apps/discord_bot/play/wounds/zero_hit.py::ZeroChoice` |
| `undo` | undo a personal hit at 0 HP | opener | `apps/discord_bot/play/wounds/zero_hit.py::PersonalUndo` | the same class |
| `luck` | which difficulty to buy with Luck | opener | `apps/discord_bot/play/rolls/luck_offers.py::LuckMenu` for checks, sides and sets | `apps/discord_bot/recovery/roll_controls.py::restore_price` matches old prices against the stored question. Sides and sets keep their own redraw |
| `push` | an older form for a second attempt | opener | `apps/discord_bot/recovery/roll_controls.py::old_offer` | submit the line against the original roll |
| `tick` | tick a side of an opposed roll | opener | `apps/discord_bot/play/rolls/improvement_views.py::tick_button` | `apps/discord_bot/play/rolls/improvement_views.py::recovered_opposed_tick` |
| `roll.effect` | apply a talent part to the roll | opener | `apps/discord_bot/play/rolls/roll_views.py::RollActionsView` | `apps/discord_bot/play/rolls/roll_views.py::RollActionsView` |
| `personal.heal` | heal with this roll outside a campaign | opener | `apps/discord_bot/play/rolls/roll_views.py::RollActionsView` | `apps/discord_bot/play/rolls/roll_views.py::RollActionsView` |
| `psychic.pay` | pay a psychic power's magic-point cost | opener | `apps/discord_bot/play/rolls/roll_views.py::RollActionsView` | `apps/discord_bot/play/rolls/roll_views.py::RollActionsView` |
| `roll.bout` | the Keeper rolls the bout a roll calls for | keeper | `apps/discord_bot/play/rolls/roll_views.py::RollActionsView` | `apps/discord_bot/play/rolls/roll_views.py::RollActionsView` |
| `therapy.recorded` | treat a patient with a Psychoanalysis roll | opener | `apps/discord_bot/play/rolls/roll_views.py::roll_view` | `apps/discord_bot/play/rolls/roll_views.py::roll_view` |
| `talent` | the Keeper picks a declared talent part's effect before the roll | either | `apps/discord_bot/play/rolls/keeper_pick_views.py::KeeperPickView` | the same class |
| `psychic.amount` | the amount of a varying psychic cost | opener | `apps/discord_bot/play/rolls/psychic_costs.py::PsychicAmountModal` | the same form |
| `psychic` | roll CON for a cost above the magic points left | opener | `apps/discord_bot/play/rolls/psychic_costs.py::PsychicConView` | the same class |
| `psychic.hit` | settle the hit-point part of a psychic cost first | opener | `apps/discord_bot/play/rolls/psychic_costs.py::with_cost` | Resume, re-running the parent question's own callback |
| `tie` | spend Luck to win an opposed tie | opener | `apps/discord_bot/play/rolls/comparisons.py::ruling` | the same function |
| `defence` | did the defender dodge or fight back | keeper, or rollers outside a campaign | `apps/discord_bot/play/rolls/comparisons.py::ruling` | the same function |
| `swap` | the other side was the attacker | keeper, or rollers | `apps/discord_bot/play/rolls/comparisons.py::ruling` | the same function |
| `npc` | the dice of a non-player character's damage | keeper | `apps/discord_bot/play/combat/damage_views.py::damage_form` | `apps/discord_bot/play/combat/damage_views.py::NpcDamageModal` |
| `bonus` | a non-player character's damage bonus | either | `apps/discord_bot/play/combat/damage_views.py::damage_form` | `apps/discord_bot/play/combat/damage_views.py::BonusModal` |
| `damage.post` | Apply and Armour on a damage post | keeper | `apps/discord_bot/play/combat/combat_views.py::damage_question` | `apps/discord_bot/play/combat/damage_offers.py::decision_kinds` |
| `damage.armour` | the Armour form on a damage post | keeper | `cocbot/damage_offers.py::open_armour` | `apps/discord_bot/play/combat/damage_offers.py::decision_kinds` |
| `damage.target` | whom the damage is applied to | keeper | `apps/discord_bot/play/combat/combat_views.py::damage_question` | `apps/discord_bot/play/combat/apply_views.py::restore_damage` (an `ApplyPickView`) |
| `damage.ring` | a blast target's distance | keeper | `apps/discord_bot/play/combat/combat_views.py::damage_question` | `apps/discord_bot/play/combat/apply_views.py::restore_damage` (a `BlastPickView`) |
| `damage.auto` | the target of an automatic-fire group | keeper | `apps/discord_bot/play/combat/combat_views.py::damage_question` | `apps/discord_bot/play/combat/apply_views.py::restore_damage` (an `AutoTargetPickView`) |
| `damage.hits` | which hits go to the chosen person | keeper | `apps/discord_bot/play/combat/combat_views.py::damage_question` | `apps/discord_bot/play/combat/apply_views.py::restore_damage` (a `HitPickView`) |
| `damage.zero` | the ruling for applied hits at 0 HP | keeper | `apps/discord_bot/play/combat/apply_views.py::pending_choice` | `apps/discord_bot/play/combat/apply_views.py::restore_damage` |
| `damage.resist` | Insane Constitution before an applied hit | either | `apps/discord_bot/play/combat/apply_views.py::pending_choice` | `apps/discord_bot/play/combat/apply_views.py::restore_damage` |
| `tough` | Tough Guy: pay for or apply a soak | either | `apps/discord_bot/play/combat/pulp_tough_guy.py::ToughGuyButtons` | `apps/discord_bot/play/combat/pulp_tough_guy.py::ToughGuyView` |
| `receipt` | enter the damage a Tough Guy receipt reduces | opener | `apps/discord_bot/play/combat/soak_views.py::SoakView` | the same class |
| `wound` | Insane Constitution before a personal wound | either | `apps/discord_bot/play/wounds/hit_resistance.py::wound_choice` | the same function |
| `preview` | the private wound preview's CON check | either | `apps/discord_bot/play/wounds/hit_resistance.py::con_view` | the same function |
| `injury` | Insane Constitution before a roll's injury | either | `apps/discord_bot/play/wounds/hit_resistance.py::injury_choice` | the same function |
| `apply.injury` | apply the injury a failed roll caused | either on a CON roll, else keeper | `apps/discord_bot/play/wounds/hit_resistance.py::injury_button` | `apps/discord_bot/play/rolls/roll_views.py::RollActionsView` |
| `con.wound` | roll CON after an applied Pulp wound | either | `apps/discord_bot/play/wounds/wound_followups.py::WoundNextView` | the same class |
| `conscious` | stay conscious with Luck | opener | `apps/discord_bot/play/wounds/wound_followups.py::ConsciousView` | the same class |
| `round` | stay conscious for the next round | either | `apps/discord_bot/play/luck/pulp_views.py::NextRoundView` | the same class |
| `con.dying` | roll CON while dying, or avoid death | either | `apps/discord_bot/play/wounds/wound_followups.py::DyingView` | the same class |
| `san.roll` | roll Sanity after avoiding death | opener | `apps/discord_bot/play/wounds/wound_followups.py::SanityRollView` | the same class |
| `con.major` | roll CON for a Major Wound (7e) | either | `apps/discord_bot/play/wounds/wound_views.py::MajorConView` | the same class |
| `con.standard` | roll CON while dying (7e) | either | `apps/discord_bot/play/wounds/wound_views.py::StdDyingView` | the same class |
| `con.hourly` | the hourly CON roll when stabilised | either | `apps/discord_bot/play/wounds/wound_views.py::StabilisedView` | the same class |
| `heal` | whom a First Aid or Medicine roll heals | opener | `apps/discord_bot/play/wounds/heal_views.py::HealPickView` | the same class |
| `heal.again` | heal the same injuries a second time anyway | opener | `apps/discord_bot/play/wounds/heal_views.py::HealAgainView` | the same class |
| `wake` | the Keeper's Wakes up on a heal's post | keeper | `apps/discord_bot/play/wounds/wake_views.py::WakeView` | the same class |
| `fatal.pick` | which patient a fatal First Aid outcome concerns | opener | `apps/discord_bot/play/wounds/fatal_first_aid.py::FatalPickView` | the same class |
| `fatal.rule` | the Keeper's ruling on that outcome | keeper | `apps/discord_bot/play/wounds/fatal_first_aid.py::FatalChoiceView` | the same class |
| `rest` | a day's rest for the campaign | keeper | `apps/discord_bot/play/wounds/rest_recovery_views.py::RestDayView` | the same class |
| `week` | a week's recovery roll | either on the post, opener for the dice menu | `apps/discord_bot/play/wounds/rest_recovery_views.py::RecoveryView`, `apps/discord_bot/play/wounds/rest_recovery_views.py::RecoveryDiceView` | `apps/discord_bot/play/wounds/rest_recovery_views.py::RecoveryDiceView` in both cases |
| `therapy` | the patient of a Psychoanalysis roll | opener | `apps/discord_bot/play/sanity/psychoanalysis_views.py::PatientPickView` | the same class |
| `therapy.month` | treat anyway inside the month | opener | `apps/discord_bot/play/sanity/psychoanalysis_views.py::TreatAgainView` | the same class |
| `run.verdict` | the Keeper's verdict on a talent run's roll | keeper | `apps/discord_bot/play/combat/talent_run_controls.py::controls` | `apps/discord_bot/play/combat/talent_run_controls.py::controls` |
| `run.end` | end a talent run | either | `apps/discord_bot/play/combat/talent_run_controls.py::controls` | `apps/discord_bot/play/combat/talent_run_controls.py::controls` |
| `int` | roll INT for temporary insanity | either | `apps/discord_bot/play/sanity/sanity_day_views.py::SanityButtons` | `apps/discord_bot/play/sanity/sanity_day_views.py::SanityView` |
| `mythos` | the Mythos caused this loss | keeper | `apps/discord_bot/play/sanity/sanity_day_views.py::SanityButtons` | `apps/discord_bot/play/sanity/sanity_day_views.py::SanityView` |
| `san.bout` | the Keeper rolls the bout of madness | keeper | `apps/discord_bot/play/sanity/sanity_day_views.py::SanityButtons` | `apps/discord_bot/play/sanity/sanity_day_views.py::SanityView` |
| `belief.first` | become a believer after a first-hand encounter | either | `apps/discord_bot/play/sanity/sanity_day_views.py::SanityButtons` | `apps/discord_bot/play/sanity/sanity_day_views.py::SanityView` |
| `recovery` | the Keeper ends an insanity | keeper | `apps/discord_bot/play/sanity/game_day_views.py::RecoveryOffers` | the same class |
| `loss` | the Keeper enters a Sanity loss | keeper | `apps/discord_bot/play/sanity/sanity_loss_views.py::SanityLossModal` | the same form |
| `reduce` | confirm the price of Reduce with Luck | opener | `apps/discord_bot/play/sanity/sanity_reduce_views.py::ReduceView` | Resume, `apps/discord_bot/play/sanity/sanity_reduce_views.py::ReduceView` |
| `bout` | is the bout over, before a loss is written | keeper | `apps/discord_bot/play/sanity/bout_gate.py::BoutQuestionView` | depends on the snapshot, see below |
| `belief` | confirm becoming a believer | opener | `apps/discord_bot/play/sanity/belief_views.py::ConfirmBelief` | the same class |
| `belief.luck` | pay Luck while becoming a believer | opener | `apps/discord_bot/play/sanity/belief_views.py::convert` | a button built in `rebuild` that calls `apps/discord_bot/play/sanity/belief_views.py::convert` |
| `amnesia` | restore talents or make the Crisis Luck roll | opener or either | `apps/discord_bot/play/sanity/pulp_amnesia.py::amnesia_view` | shared decision |
| `table` | apply a result, roll Luck, draw a name or add a talent | keeper or opener | `apps/discord_bot/play/sanity/table_views.py::table_view` | shared decision |
| `table.mark` | add a condition, including by form or from the saved draw | keeper | `apps/discord_bot/play/sanity/table_views.py::table_view` | shared decision |
| `table.hit` | rule on the hit raised by Apply | either, keeper or opener | `apps/discord_bot/play/sanity/table_views.py::_hit` | shared decision |
| `san.talent` | identify the offer when the loss has no Mythos question | keeper | `apps/discord_bot/play/sanity/sanity_day_views.py` | `apps/discord_bot/recovery/talent_recovery.py::recover_talent` |
| `san.add` | add the insane talent an insanity offers | opener | `apps/discord_bot/play/sanity/insane_talent_draw.py::insane_talent_view` | `apps/discord_bot/play/sanity/insane_talent_draw.py::restore_insane_talent` |
| `party.repeat` | send another party prompt | opener_keeper | `apps/discord_bot/keeper/party_repeat.py::confirmation` | expires with directions to open a fresh readout |
| `party` | one prompted player's roll on a party prompt | either | `apps/discord_bot/keeper/party_prompts.py::PromptView` | `apps/discord_bot/keeper/party_prompts.py::PromptView` or `apps/discord_bot/keeper/party_prompts.py::AwardPromptView` |
| `develop` | roll a participant's improvements | either | `apps/discord_bot/play/rolls/improvement_views.py::DevelopmentView` | the same class |
| `self_help` | self-help, or skip it, in the development phase | either | `apps/discord_bot/play/rolls/improvement_views.py::SelfHelpView` | the same class |

`bout` is one kind with seven origins. `BoutQuestionView` is built from the Sanity-loss form, a typed
adjustment, a Console form, a Pulp Luck spend, a table result, a Psychoanalysis treatment and becoming a
believer, and `rebuild` tells them apart by which key the snapshot's `data` has, tested in this order:
`typed` (`apps/discord_bot/keeper/adjust_commands.py::restore_adjustment`), `console`
(`apps/discord_bot/recovery/console_recovery.py::restore_console`), `belief` (built in `rebuild`), `spend`
(`apps/discord_bot/play/luck/pulp_views.py::restore_sanity_bout`), `table`
(`apps/discord_bot/play/sanity/table_views.py::table_bout`), `loss` (the loss form under a new `BoutQuestionView`),
`therapy` (a `PatientPickView` under one). A new origin needs its own key and its own branch, placed so that
an earlier test does not catch it first.

Several rebuilds return nothing when the subject has moved on: a sheet question whose sheet revision changed,
a Tough Guy offer whose payment changed, a roll question whose roll has a newer `state_version`, a damage post
already applied in full. The presser then gets the plain dead-button reply, except on the `damage.*` questions
of a split shot, sweep or blast applied in full: there `apps/discord_bot/play/combat/apply_views.py::finished_damage` shows
whoever may answer them the finished receipt, and `/rolls roll:N` does the same for a Keeper who cannot see the
roll itself.

### A press on a dead control

1. `engine/discord/bot.py::GameBot.dispatch` sees every `interaction` event.
   `engine/discord/response_watch.py::watch_response` times the first answer, including a defer,
   through discord.py 2.7's cached response (`_cs_response`). The first successful reply counts,
   including an error handler's reply. Answers taking over two seconds are logged individually.
   A single check after 90 seconds reports an unanswered interaction. Arrival delays over two seconds
   alone get one sample and count at most once a minute to limit clock skew noise. Warnings run
   off the event loop and include the interaction ID, control kind or command name and both timings.
   Control IDs can contain private sheet data and must stay out of logs.
2. The gateway parser defers button, menu and form dispatch to `engine/discord/recovery.py::admit`.
   A missing or foreign [generation](stored-names.md#database-generations) ends here with a private
   reply in the Discord locale. A new post with no stamp also gets logged. An old message can have
   current buttons after an edit. For a current ID we dispatch to discord.py with the full key and
   check its live store synchronously (dynamic items, message and global views, or modal ID).
   This depends on discord.py 2.7.1 internals. Only a definite miss reaches recovery.
   The interaction then carries the bare ID, while components on messages keep the stamp.
3. `engine/discord/recovery.py::catch` routes the miss. In Call of Cthulhu the decision post first claims
   `question:` buttons for the stored kinds that moved onto it. The shared routes handle its `jd:` ids,
   sheet pages and tabs, and the weapon list picker. An unrouted id in the engine's namespace gets the
   newer-version notice (see "Screens" below). The game's own handler,
   `apps/discord_bot/recovery/dead_buttons.py::reply`, runs last as its own task.
   The generation stamp also covers the random 32-character ids discord.py assigns to controls
   without an explicit id. These reach the same handler after a restart. The handler calls
   `apps/discord_bot/recovery/question_recovery.py::recover` with the id, which recognises three patterns:
   - `question:<question_id>:<suffix>`: a stored question, rebuilt as below.
   - `san.reduce:<roll>:<event>`: Reduce with Luck on a posted Sanity loss, rebuilt from the loss record by
     `apps/discord_bot/recovery/play_control_recovery.py::recover_reduction`. The loss itself is the offer; only confirming
     the price is a question (`reduce`).
   - `san.talent:<event>:<roll or 0>`: the insane-talent button on a loss post, rebuilt by
     `apps/discord_bot/recovery/talent_recovery.py::recover_talent` from its `mythos` or `san.talent` row.
4. `reply` reads the other ids itself:
   - `set.luck:<roll>` (the shooter's Spend Luck on a set of shots) and `san.resilient:<roll>:<event>:<suffix>`
     (the Resilient form of Reduce with Luck) go to `apps/discord_bot/recovery/play_control_recovery.py::recover_table_control`.
     It gives the shooter a private copy of the damage post with Spend Luck
     (`apps/discord_bot/play/combat/combat_luck_views.py::recover_set_luck`), or Reduce with Luck again.
   - A Sanity loss button can still have a random id. Match the pressed component and
     its loss label, then use the roll footer and check the roll, channel and audience.
   - A free insane-talent draw can have a public ✨ **Add** button with a random id.
     `apps/discord_bot/recovery/talent_recovery.py::legacy_add` checks the result, named participant,
     channel and earlier Mythos post. Undoing a removal can restore the original insanity.
     A matching offer uses its one `san.add` receipt. Recovery and refusals leave the post intact.
   - `concealed:<roll>`: **Post it** on a Keeper's concealed check not yet posted, rebuilt for the Keeper who
     rolled it, in the original channel, by `apps/discord_bot/keeper/sheet_and_check.py::recover_post`. Two copies pressed
     together publish once.
   - `apps/discord_bot/recovery/contest_ids.py::resume` runs the original callback for a current
     button on its message. The answer and side menu carry the offer digest. A submitted answer
     carries the opener and named fields. A stored judgement carries its choice key, and the private
     side price carries the difficulty on its own question. Missing terms never imply a selection.
   - Older `against:<roll>:<suffix>`, `opposed_luck:<roll>:<suffix>` and `opposed_damage:<roll>:<suffix>` on an opposed
     roll: `apps/discord_bot/play/rolls/contest.py::recover_control` gives the presser a private copy of only the
     action pressed: the answer button, their own side's Luck, or the winner's **Roll damage**. A
     `fight_back:<contest>:<suffix>` weapon picker is not rebuilt; the reply names the roll to reopen.
     An older private weapon menu has no contest id. It can suggest open contests in that channel.
   - `screen:<screen>:<channel>:<investigator>:<detail>:<suffix>`: navigation on a creation step, the sheet
     editor and its pages, the investigator list, the Console, History or a party prompt (see "Screens" below).
5. When offering a replacement control the answer is private. For a stored question, a `san.*` id or an opposed id, the post's buttons are
   left as they are and the reply carries the fresh control with "Recovered after restart or timeout.", or a
   line saying why the offer no longer stands. When nothing can be recovered (the question is closed, or the
   presser may not answer it), the reply is the plain restart text, or for an opposed id a line that the action
   is no longer open to the presser. A bystander on another player's roll gets a private ownership refusal.
   Cleanup only affects the presser's private card. A Keeper's reply ends with the pointer to
   **Waiting on you**.

### Screens

An open draft has one server channel. Only the owner can issue a fresh screen there, with
`/character edit` or the other creation entrances. A live `jbuild:` control or form uses
`engine/discord/open_build.py` to check the run, post, screen and revision. A dead one
only gives private directions. It never enters private sheet or question recovery. Unsaved
input can be lost. Ordinary posts can remain visible after Stop sharing or Finish.
The owner can still use private controls, including recovered ones. After a private
change, the old public card tells the presser which investigator changed and how the
owner can show the current screen. In a campaign channel, name the investigator or
supply the number because a bare Edit can select the character in play.
If the bot cannot post, or the original channel is unavailable, the owner can use
`/character edit` with that number in another channel and press the private Stop sharing button. It only cancels
that run. A second Edit opens the private sheet. This works without visiting the old channel.
When a write away from the card ends the sharing (Archive or Finish from a private screen, the
sheet list or a command), `engine/storage/builds.py::ending` reads the card's address inside that
write, and `engine/discord/announcer.py::run` has `engine/discord/open_build.py::ended` edit the card
once after the commit: controls removed, the ended banner and what became of the investigator. A
card that cannot be edited keeps its old look, with no new post and no retry; its controls no longer work.

`engine/discord/screen_tags.py::tag` puts a `screen:` prefix on the plain controls of a screen, and
`engine/discord/screen_tags.py::tag_form` on its forms. The id carries navigation only: the screen, the
channel, the investigator and a detail such as the page, the occupation card or the arrangement being made.
Private creation uses `apps/discord_bot/creation/places.py::tag_step` for coded `screen:jstep:` addresses.
Review's address also carries its page of Fix buttons (the place's page) and of hand-entered values (its
window), both zero on the first pages as issued before pages; a version that predates them answers a later page
with "This is no longer available." and the editor, and writes nothing. A step a Review Fix opened carries the
fixing bit and its Fix page (`apps/discord_bot/creation/creation_views.py::Fixing`) on every control that has a
step address: Occupation, Skill choices and its groups, Skill points and its panels, Talents, and Archetype except
its Roll button. After a restart those reopen still fixing, so Back (◀️ on the Review jump) returns to that Review
page, though to its first page of hand-entered values. No save returns to Review by itself, before or after a
restart: a save stays on its step with its ordinary message (`creation_views.py::AUTO_RETURN` is off). A screen whose controls answer a stored question keeps that question's
address instead and loses the way back after a restart: every control of the Age step and of the experience
package prompt, and Archetype's Roll button. They reopen through their question as without a Fix (the stored
decision format is unchanged); the cuts that move those decisions onto the shared presenter are to close this.
A talent's choice prompt opened from Review has the ordinary Talents address, so after a restart it reopens Talents.
A version older than the Fix return answers a fixing address with "This is no longer available." and the editor.
The "◀️ Review" a Fix adds to the sheet editor's pages
(`apps/discord_bot/creation/review_views.py::ReviewReturn`) has that Review page's address. A weapons list opened
from Review goes back to that Review's pages while it lives, bound to its message for as long as a private screen
lasts (`apps/discord_bot/sheet/weapon_list_views.py::from_review`); after a restart, once used, or from an older
control, its Back opens Review's first pages.
The shared reader passes a bounded place to `apps/discord_bot/recovery/dead_buttons.py::restore_step`.
Keep the codes in published order. Both the old tags and these places carry navigation only.
Treat those details as private. `apps/discord_bot/recovery/screen_recovery.py::recover` draws the screen again from the
database for the presser: a draft at its creation step, the editor, the Console roster or one
participant, History. The reply names the command that reopens it, and for a
form says that what was typed must be entered again. A press from another channel is told to reopen the screen
there. The `create`, `party` and `prompt` screens are not drawn again; the reply says which command to
run. An expired party publishing button describes the previous send and points to `/keeper party`.
The `party.sent` receipt identifies the readout and button even when the message address is unknown.
A crash after Discord accepts the post but before this receipt is stored can leave no record of that send.
Only a live readout asks whether to send another prompt. A used hidden roll points the Keeper
to the result codes. A dead `sheet.*` question whose screen is gone gets the command that resumes the draft or the editor.
For archived investigators the owner gets `/character restore` with the investigator number.

**Known limit of a roll-back: menus with a part new on every draw.** A menu picked again after its screen is
drawn again needs a new id each time (`docs/code/stored-names.md`). A release from before such an id cannot read it:
- History's row menu (`screen:jh:m:<the five numbers in base 36>:<12 hex>`): a pick on one drawn by a newer release gets
  the older release's ordinary refusal ("I couldn’t process this control. Reopen it with the original command."),
  asks nothing and changes nothing. History's buttons keep their shape and still work. `tools/cross_version.py`
  accepts exactly that answer, with the database unchanged, for exactly that control in exactly that id shape, only
  on a release whose History has no `Place.menu`, and prints it as a `NOTE` line.
- The second game's join-requests menu (`panel:<campaign>:<owner>:<channel>:<12 hex>`): "This is no longer
  available." from a release before it; `/gm panel` draws it again.
- The patron board's menus keep working on the release before this change: the board's reader already took the
  suffix. The `/help` topic menu (`screen:jhelp:m:<12 hex>`) keeps working on any release with the /help fix; a
  release before that fix refuses it as "I couldn’t process this control" too.

Shared screens go through `engine/discord/recovery.py::catch`. It routes `screen:jlist`, `jpage`, `jtab`, `jedit`,
`jform`, `jrows`, `jopen` and `jsec` to `engine/discord/sheet_open.py::restore`, and `screen:jpick` (the
list picker, both games) to `engine/discord/picker.py::restore`. Both redraw from the database without repeating
a write. A section entrance opens its named section. A positional selection clears if the opening revision
is missing or has changed. A sheet form with a receipt replays the saved answer. Without a receipt it says
"This form expired. Nothing was saved. Enter it again." above the redrawn screen, or gives just the refusal
if the screen is unavailable. The picker comes back on what opened it (a
section or a registered host, including the first game's weapons section), its category, page and chosen entry; a
typed search is not in the ID, so a picker that had one reopens unfiltered and says so, on a card too; a search
form says once that its words were not applied and asks for a new search. It names a restart only if the post
predates the bot's start. A category the list no longer offers reopens on every category. Take, Remove and every
row action carry the sheet revision the screen showed, so a stale screen writes nothing; a Take on a picker opened
from a game's own screen also reads the card again under the write, and a card that changed writes nothing and is
shown as it is now.

A list ticked several at a time (`engine/table/ticks.py::Many`, opened from a host with `many`) keeps its ticks
on the live screen only. After a restart an old control of it reopens on the game's saved choice, applies no
tick and writes nothing, including on an old Save. A marked suffix identifies unsaved ticks at draw time,
even in the shortest address. A category chosen on an old menu still applies. A picker opened from a step
restores that step and its return to Review. The host supplies `link=` support on its taken callback.
Each edition accepts one update. Browsing, search and typed returns keep the originating revision.
A newer revision shows the saved choice and requires a fresh press. Save checks the list, bounds and revision
again inside the write. A missing tick is named and a rejected replacement preserves surviving ticks.

A private pre-roll choice (`engine/discord/attacks.py::OptionView`) uses the same list and search, with
`ja:<question>:<version>.<action>` on its controls and forms. An `attack.option` saves the character, the
original check, any invitation number and the displayed options. An `attack.action` saves the terms of a
Reload. Shotgun targets and Add last only in the live view. After restart,
`apps/discord_bot/recovery/dead_buttons.py::reply` gives private directions without taking the action.
A party weapon pick
also names an `attack.slot` shared by all openers rolling for that player on that post. A stage change
advances the version. An older press only refreshes the current stage. The reader (`engine/discord/attacks.py::restore`) checks the
opener, channel, link and deadline, then calls `apps/discord_bot/play/combat/weapon_pick_views.py::restore`.
The first test claims the choice and any party slot in its own transaction. A handoff closes the
choice when the next question is created. A repeated selection points to its saved test. A Reload
stores its receipt in the transaction that changes the count. Changing the count on the sheet retires
the earlier Reload on its next press. An old search form without a stored
question can only ask the person to search again.

**Older controls of a moved screen** (plan 2.2, exception 1). Each is read by one adapter in its family's file and
stays until 60 days after its update and a read-only check on a copy of the live database finds nothing it could
address:

| Older ID | Drawn before | Read by | Answer |
|---|---|---|---|
| A random 32-digit hexadecimal ID, alone or after `roll:<number>:`, with the Push caption | update 18 | `apps/discord_bot/recovery/roll_controls.py::old_offer` | Open the current form for the check named on the post. Without a reliable address, give the private history hint. |
| `question:<number>:<suffix>` for an ordinary Tick or a Push form or its Reopen button | update 18 | `apps/discord_bot/recovery/roll_controls.py::old_offer` | Check the saved version and answer the offer under the same lock. Opposed comparisons retain their own Tick. |
| `screen:<step>:<channel>:<investigator>:<detail>:<suffix>` on buttons, menus and child forms | update 27 | `apps/discord_bot/creation/places.py::legacy` | Age, occupation, choices, allocation, Review, archetype and talents reopen through the current draw, including a card, group and category, points panel or preview when still available. Zero means the channel was unspecified. A lost draft or form has to be entered again. |
| `screen:weapons:<channel>:<investigator>:<selection>:<suffix>` on a button, a menu or a form | update 13 | `apps/discord_bot/recovery/screen_recovery.py::recover` | The shared weapons section with the saved row selected if it still exists. An empty selection opens the list of held weapons. A form saves nothing. |
| `screen:history:<channel>:<investigator or 0>:<campaign>:<suffix>` | update 26 | `apps/discord_bot/recovery/screen_recovery.py::recover` | reopens the first visible range privately. The suffix carried neither action nor offset. |
| `question:<id>:<suffix>` for a History revert | update 26 | `apps/discord_bot/keeper/campaign_hooks.py::_old_choice` | reads Confirm, Cancel or Resume from the pressed message. The shared decision checks the event, current role, channel and deadline. |
| `screen:console:<channel>:<investigator or 0>:<campaign>:<suffix>` on an older waiting button | update 25 | `apps/discord_bot/recovery/screen_recovery.py::recover` | reopens the roster or investigator at the first range privately. The suffix never identified a range. Other Console controls still use this shape. |
| `screen:catalogue:<channel>:<investigator>::<suffix>`, on a button, a menu or the search form of the weapons list | update 12 | `apps/discord_bot/recovery/screen_recovery.py::recover`, which calls `apps/discord_bot/sheet/weapon_list_views.py::legacy` | "Recovered the saved sheet…" above the picker at the start of the list (a form adds that it saved nothing); an archived investigator gets `/character restore` |

`engine/discord/recovery.py` registers each shared screen's prefix with its opt-in and the interactions it takes
(`engine/discord/recovery.py::register`):

| Prefix | Opt-in | Takes | Otherwise |
|---|---|---|---|
| `jg:` | `action_groups` | a roll button or its one-line form (`action_groups.restore`) | an invalid submission gets `action_gone` |
| `jr:` | `roll_post` | a button press (`rolls.press`) | a menu or a form gets `action_gone` |
| `jrf:` | `roll_form` | a form (`rolls.recover`) | a press goes on to the game's handler |
| `screen:jrules:` | `campaign_rules` | reopen saved values for the same GM and campaign, returning any submitted text privately | no draft or save survives |
| `screen:jwait:` | `waiting` | a button press through `engine/discord/waiting.py::press` | — |
| `screen:jwhide:` | `waiting` | Dismiss through `engine/discord/waiting.py::press` | — |
| `screen:jwshow:` | `waiting` | Undo through `engine/discord/waiting.py::press` | — |
| `screen:jpick:` | `picker` (part of `pick_screens`) | a press or a form; `picker.restore` checks which | — |
| `screen:jstep:` | `steps` or the host's `Commands.step_restore` | a press or a form reopens the saved step. The host accepts only a coded place | — |
| `screen:jopen:` | `sheet_view` | button opening a section on the named page | — |
| `screen:jlist:`, `jpage:`, `jrows:`, `jsec:`, `jedit:`, `jform:` | `sheet_list`, `sheet_view`, `sheet_edit` | a press or a form; `sheet_open.restore` checks which | — |
| `screen:jtab:` | `sheet_view` | a button press: `sheet_open.restore` opens the page the tab names, in place, as the live tab does | a menu or a form goes on to the game's handler |
| `c:`, `x:` | `confirm` | a button press (`_decision`); a menu gets `action_gone` | a form goes on to the game's handler |
| `jd:` | `decisions` | a press or a form (`decisions.restore`); a menu gets `action_gone` | — |

A claim (`engine/discord/recovery.py::claim`) is tried before these and before the engine's namespace: it takes only
the ids it says are its own and leaves every other id of its shape to the game's handler.
An open `sheet.step`, `sheet.package` or `sheet.age` reuses its original key and saved inputs after admission,
on the shared pending presenter (`engine/discord/step_layout.py::pending`). Age, Roll Now and package
require the same revision. Review refreshes the sheet and totals before offering Finish again.
Only the fresh action can answer the question. An older `sheet.step` of an Age screen is answered by the
fresh screen's own press. A closed `sheet.age` or `sheet.undo_age`, or an older Age undo
(`sheet.step`) its Cancel withdrew (`cocbot/campaigns/questions.py::cancelled_for_good`), says how it was settled (saved,
cancelled or no longer available) before the resume command. A plain Age write (no stored decision) checks the screen's
channel (`apps/discord_bot/creation/creation_views.py::same_channel`).

Review issues `sheet.finish` with step `review` and
the digest of the displayed terms. Older `sheet.step` Reviews reopen on their original question.
Each copy checks its own quote under the answer lock. Cancel closes that question on every copy.
When the notes overflow the card, a fresh press supplies the full quote in Review.txt before acceptance.
Rolling back to a reader that only knows pre-editor `sheet.finish` reopens the editor.

On Archetype only Roll characteristics carries that question. The card takes the core from the
saved draft. Nonempty re-roll notes travel with Roll so that cancelling an overwrite
can restore the same choices. Older empty notes are accepted. If values would be replaced, the editor
asks for a separate confirmation before rolling. Keep on a filled core saves the existing value.

Both buttons of a ruleset switch reopen the warning for the stored target and revision.
The card quotes losses and campaign settings from the current draft, even for an older
question without a saved warning. Confirm checks those terms again before switching.
Changed campaign terms refresh the same question, including on a shared build.
Asking at a new sheet revision forwards the previous question under the same lock.
Cancel withdraws the question on every copy and returns to the editor without changing the sheet.
An unsuccessful shared redraw still reports the committed cancellation to the presser.

The method preview and its leave prompt carry the same `question:` key. A press after restart
rechecks the original text and revision and shows the values on a fresh card. Earlier rows without
a prompt use the same reader. Only a fresh Save writes the sheet. Discard withdraws the question on
every copy. An earlier `screen:arrange` leave prompt has no question key and returns to the editor.

Points previews are live only. A marked suffix on the allocation address adds the preview loss
notice. Unmarked buttons still report that the screen expired. Both reopen the saved overview.
An expired Edit again form loses its text and follows the same route as a new box.

The editor claims each of the seven older creation prefixes separately for buttons and forms.
The other claim is
`question:` (opt-in `decisions`, button presses only): `apps/discord_bot/posts/questions.py::owns_decision` reads the stored row's
kind and takes the id only when that kind is on the decision post (`engine/game.py::Commands.decisions`). The engine's
shape test is unchanged, so a `question:` id of any kind that did not move still reaches the game's own handler; a
test lists the moved kinds against every kind in the table above (`tests/test_control_generation.py`).

An attack's buttons are roll controls (`jr:`): the target's answers are offers on its contest (`answer_<kind>`), and
the follow-ups on the result (a Fumble to roll, the named Apply and Decline) are offers on the sides' tests, all read
again from the journal on a press, so a restart between the attack, the answer and the Apply changes nothing. The
attacker's greyed "No answer" on a private copy (`jr:x:<contest>`) is disabled and never pressed.

A press reaches a screen only when the game uses it, and a game cannot switch a screen on without the screens its
controls open (`engine/game.py::LEADS`), so its own controls always come back. A sheet page goes further: it draws
Edit, Finish, Delete, Your sheets, a section's forms, its changes and its picker only when the game uses the
screen each opens (and supplies its writer), so a game that only shows its sheets (`sheet_view` alone) needs no
writer and offers nothing a restart could not answer. Who may see the sheet is read again at every press, live
or after a restart (`engine/discord/sheet_viewer.py::_access`): the owner, or a GM of the active campaign the character
plays in, who gets the page read-only; anyone else is refused in words.

**Sheet lists.** `engine/discord/sheet_list.py::restore` checks the person and channel before rebuilding a
menu. A selected category or sheet opens from current data. A button reopens the page or card and says
to choose again. A greyed action cannot open a question. Only the stored confirmation can authorize a
deletion. Its Cancel returns to the card when the question replaced it. The earlier private lists had no
owner, page or selected sheet in their IDs. `apps/discord_bot/recovery/sheet_ids.py::answer` opens the
presser's own list privately, checks the original user when available and says the old choice did not
take effect. Both old deletion buttons give the command for a fresh question. Retire these adapters
only after the same window and check as the earlier pages.

**Sheet editor.** `screen:jedit` and `screen:jform` carry the channel, character, user and page.
The list command, list controls and editor submissions acknowledge before channel resolution or
sheet reads. A list command fills its private reply by editing the original response, with one
private fallback if the edit fails. A delayed public announcement goes through its own channel
or stays queued. A private message stays in place for an update. Buttons that open a form must
still use their first response to open it.
The owner gets the current page privately. The editor records the request and return destination with
each successful edit. Both games record a direct form save and its form ID in the same transaction.
Another Submit with a new request ID shows the outcome and the current page. A no-change receipt
keeps the no-change notice. Recovery checks the receipt before reporting an expired form. A stale submission
names any known changed fields and redraws the current page. Opening a form again reads the saved
values afresh. No refused input carries over.
A section carries its origin in the suffix so Back can return to the editor page or creation step.
For a section with a separate picker, declare an alternate host for each return route in
`Section.hosts`. The host keeps the same origin on Take, Back and manual entry. The earlier
`screen:edit`, `screen:backstory` and `screen:story` reopen the corresponding editor page through
`apps/discord_bot/recovery/sheet_ids.py::answer`. `screen:create` points back to the create command.
The same adapter's `old_question` handles earlier `question` controls of kinds `sheet.finish`,
`sheet.roll`, `sheet.characteristics`, `sheet.resources` and `sheet.skill`. An old control cannot
repeat a write. Confirm recomputes the displayed totals under the write lock. A change to the campaign
can change these totals without moving the sheet revision. Cancel and the first press after expiry
restore the opening step when it still exists. Recovered Review controls travel with their
current card and totals. A recovered editor Finish or Roll asks again through
`engine/discord/sheet_editor.py::_again`.
The first press on a confirmation expired by the channel sweep can replace its question with the
current page. Later presses get a private reply so they cannot replace a newer screen.

**Older sheet pages.** Call of Cthulhu's sheet pages posted before they moved onto the shared sheet carry
`screen:view:` (the owner's, private or public) and `screen:keeper_sheet:` (a Keeper's) ids.
`apps/discord_bot/recovery/sheet_ids.py::answer` reads them ahead of `screen_recovery` and answers through the
shared sheet: the pressed tab, read from its label when that label is one tab's and no other button reads the same,
opens in place, as it would on a new page; otherwise the presser is told privately how to reopen the sheet, and the
post stays as it is. An owner's page turns only for its owner (anyone else, and a sheet that is gone, get the same
answer); a Keeper's only on a private message, and only while the sheet still plays in the campaign it names. It goes by the clean-up
rule for old ids: 60 days after the move, once no open post an old id could address remains. A confirmation goes to the screen
that asked for it (below). Any other id of the engine's shape
(`engine/discord/recovery.py::ENGINE_SHAPE`) may come from a newer version, after a roll-back: the presser gets
`control_newer` (use the command that shows the saved result or screen, and don't repeat the action), never
silence. A game's own handler (`Commands.dead_press`) gets everything else, and a game without one gets
`action_gone`. A new shared screen gets a new prefix of that shape and a `register` line beside the others;
registering one twice fails at import, and `tests/test_control_generation.py` lists every prefix against the ids
in the prefix table of [stored names](stored-names.md).

### The decision post

`engine/discord/decisions.py` is the shared post for a decision someone is waiting on: a stored question whose
choices are buttons (`jd:<question id>:<choice>`). A game declares each kind (`decisions.Kind`): its audience, how
it is drawn, whether it still stands, what a choice does under the lock, its waiting-list line and how its older ids
map to its choices. A press, live or after a restart, from any copy, is answered by the same function
(`engine/discord/decisions.py::press`):

- A stranger or a press elsewhere gets a private refusal. A sole opener who has left play or lost the required
  role gets the reason, and that question closes with the reason. The writer checks the audience again under lock.
- Only a button can press a choice. Only a choice declaring a form accepts a submission, with its required fields.
- Cancel withdraws the question for good. Confirm checks its terms again under the writer lock. When they
  stand, the answer and the action commit together. A permanent refusal closes it with the reason.
- A change asks again with the new terms. Retiring the old question as `stale`, `replaced` and inserting its
  successor are one transaction. If that fails, the original stays open.
- A later press privately reports the settlement, including a stored refusal. It leaves the message alone.

When the kind names its action, `engine/table/actions.py::run` keeps its event scope and receipt. The private
answer or replacement edits only a private standalone question. On a host or multi-question post
(`decisions.attach` or `decisions.View`), only the settled controls are greyed. The answer goes privately.

**Campaign posts.** `engine/table/campaigns.py::require` checks the campaign and character again at the press.
`engine/table/campaigns.py::require_active` checks the campaign alone for a post without a character.
`cocbot/campaigns/standing.py::roll_campaign` decides whether a stored roll has campaign scope; `require_roll` applies `engine/table/campaigns.py::require` to it.
The game selects the refusal keys through `Texts.refusals`.

**Join review.** The private panel reads `engine/discord/campaign_requests.py::render_request`.
Approve and Deny keep the displayed character and the original request revision across restart.
`engine/table/campaigns.py::Membership.membership_revision` omits the revision for a first request.
Even a new request for the same character invalidates the earlier review. Deny asks a separate
`console` question. Resume reopens that confirmation with the stored ID and data.

**Campaign confirmations** (`campaign.leave`, `campaign.remove`, `campaign.end`,
`engine/discord/campaign_confirmations.py::decision_kinds`) keep one game question each.
`engine/table/campaign_terms.py::campaign_terms` captures the campaign id and name, membership and its latest
event, the investigator and any pending investigator. End includes everyone being released and the names
with unrolled ticks supplied by `apps/discord_bot/keeper/campaign_hooks.py::CampaignScreen.terms`.
The prompt and comparison use the same locked reading. A changed membership, invitation,
request, name or warning is identified on the replacement. A roster alone or unreadable terms require a fresh
confirmation. If Remove has lost the identity of the target altogether, start the command again.
`engine/table/roster.py::CampaignRoster.check_leave`, `check_remove` and
`engine/table/lifecycle.py::check_end` still check eligibility. End captures destinations before unlinking,
checks for reassignment immediately before sending and announces once. A definite 403 or 404 before any part
was sent permits trying the next eligible destination.

**Old ids.** The game supplies the prefix, ownership check and adapter for its older buttons. Startup validates
the kinds and audiences before login. If ownership cannot be read, the press gets the private control-failed
reply. For these three kinds, `engine/discord/decisions.py::restore_old` uses the game's adapter for
`question:<question id>:<random suffix>`. It accepts one enabled red Confirm and grey Cancel in that order on
one row, or the single grey Resume from a restart reply. Resume checks the terms before showing the question.
An ambiguous press says "This is no longer available." The adapter stays until 60
days after the update that moved the kind and a read-only check on a copy of the live database finds no open
question an old id could address (plan 2.4).

### Rebuilding a stored question

`apps/discord_bot/recovery/question_recovery.py::recover` loads the row, checks the audience and the channel with
`cocbot/campaigns/questions.py::allowed`, checks the subject with
`cocbot/campaigns/questions.py::check_subject`, and calls `apps/discord_bot/recovery/question_recovery.py::rebuild`.

The contract that makes a copy answer the original row: `recover` sets the context variable `restoring_question` to
the row, and `rebuild` calls the same constructor the original post used, with arguments made from the
snapshot and the row's ids only. When that constructor calls `self.ask(...)` with the same kind,
`Question.ask` finds the row in `restoring_question`, inserts nothing, takes the stored `data` and the stored
`question_id`, and tags the controls with it. Any number of copies can exist; the first answer closes the
row for all of them.

So the constructor must be callable from stored data alone: no Discord objects, no in-memory state, nothing
that only the original command knew. A parent view built only to give a child its context asks with a
different kind, and `Question.ask` leaves it untagged.

A few kinds are re-asked through a Resume button instead (`apps/discord_bot/recovery/question_recovery.py::resume`), when the
original flow is a function that sends its own prompt rather than a view class. Several open questions at
once (from `/rolls`) are put on one post by `apps/discord_bot/recovery/question_recovery.py::Offers`, with pages supplied by
`engine/discord/post_views.py::JoinedView` when they would need more than Discord's five rows.
Separate instructions for many individual targets stay with their own decision in
`apps/discord_bot/recovery/question_recovery.py::Pages`.

Some `recover` rules are specific to one kind, and a new kind may need one: an answered `keeper.adjust` that
forwarded to a further question (its answer is `next:<id>`) recovers that further question; a `keeper.change`
form that was never seen says to open a new form; a `party` question recovers the first open row of the
prompt's group that the presser may answer; for `con.major` and `con.wound` the view's `validate_press` runs before the copy is
offered.

### `/rolls roll:N`

`apps/discord_bot/coc_commands.py::register_rolls` passes the recovery function to
`engine/discord/rolls.py::register_history`. With a roll number, `/rolls` calls
`apps/discord_bot/recovery/roll_controls.py::recover_roll_controls` and shows the roll's detail privately with whatever controls
come back. The reply is private; a control pressed from it posts as the original would have. Controls come
back only in the roll's own channel, and only to someone allowed to press them: the roller, a Keeper of the
campaign, or a question's own audience. Only the roller sees the roll's detail embed. Anyone else who gets
controls gets a line in its place (`fx16a_rolls_keeper` for a Keeper, `con1c_on_roll` otherwise); anyone
with no controls gets a permitted finished damage receipt or the ordinary "not found" refusal.

What it gathers, in this order:

1. Every open question on that roll in this channel (`recover` with `roll=`), with copies of the same
   question shown once. An applied `damage.post` counts too, because History can undo an application. For
   the roller, Luck and Push questions are skipped when the roll is not on a post: step 3 rebuilds those
   from the roll's current state. To these `recover` adds the winner's **Roll damage** on an opposed roll, and
   the shooter's Spend Luck on a set of shots (`recover_set_luck`) unless a `luck` question is already there.
   When it finds nothing for a Sanity roll, it tries the Reduce with Luck offer.
2. If no control came back for a public campaign Sanity roll, `_stored_controls` offers the Keeper
   **Sanity loss** while `cocbot/campaigns/sanity_loss.py::can_enter` allows it. A pending bout
   decision takes precedence over a second form. For other rolls it rebuilds the roll's own post view
   (`apps/discord_bot/play/rolls/roll_views.py::roll_view` with `recovery=True`) for a public campaign roll, or the
   **Roll damage** buttons of an attack whose damage was never rolled, refusing when the damage would be
   refused. Recovery reuses stored questions for bouts, injuries and fight decisions.
   A comparison's damage comes from the opposed result.
3. For the roller, live Push, Luck, Heal and Treat buttons
   (`apps/discord_bot/play/rolls/roll_views.py::RollActionsView`) when the roll is still eligible for them now. The
   30-minute window still applies.
4. For one side of an opposed roll, that side's answer or Luck through `recover_control`, unless an open Luck
   menu from step 1 already offers the prices.

A roll in a Keeper's concealed campaign check gets **Post it** for the Keeper who rolled it while it is not
posted (`recover_post`), and its own questions (step 1), nothing else. A successful post records
`concealed_post` in that campaign. The roller's `/rolls` list and detail then show a public result.
The stored roll, its owner and its available actions stay the same apart from **Post it**.

### The Keeper Console's waiting list

`cocbot/campaigns/waiting.py::keeper_waiting` builds **Waiting on you** in `/keeper panel` and on one
investigator's page (`apps/discord_bot/keeper/roster_views.py::render_roster`,
`apps/discord_bot/keeper/keeper_views.py::render_detail`), so a Keeper can find what is open after a restart without
pressing anything. It reads the database only and never rebuilds a view. The list includes

- open `keeper`, `either` and `member` questions whose subject still stands, in posting order with
  links to public posts. Development and self-help each link to the newest eligible copy.
- a reminder for the Keeper when a player owes a psychic cost on a public campaign roll. These
  `opener` questions stay with the player, including a pending CON roll.
- damage for two hours from the original question if untouched, or 24 hours if partly applied
  (`blast_shares` or `hits_left`). Later arrivals do not reopen a completed blast.
- open Tough Guy payments, even those paid without a question.
- for 30 minutes after the roll, answerable opposed rolls, failed pushes, failed Sanity rolls and
  successful Sanity rolls while the Keeper can still enter the loss. Only the roller sees a private
  reminder. After **Post it**, all Keepers and assistants can see the reminder. It links to the
  public copy while its recorded destination is still linked to that campaign. A thread's
  explicit link takes precedence over the link inherited from its saved parent. Without a verified
  address it keeps the channel and roll number.

`engine/discord/waiting.py::panel` draws six entries per group. A range press checks the opener, channel
and current campaign role, then calls the game's `waiting_host` to draw the same panel from fresh data.
If the range has emptied, it returns to the start. A failed feed says it is unavailable. An empty one
leaves the host alone.

`screen:jwhide:<place>:<snapshot><nonce>` carries the same five numbers as paging in compact form
([stored names](stored-names.md)). The older five-hex-field menu still routes. New menus also check
the viewer's current entries against the snapshot before hiding one. Dismiss stores a preference
in `waiting_hidden` for that campaign, viewer, occurrence and version of the line. Relative age is
excluded. Only matching open entries count toward **Show dismissed…**. Its menu can restore one
or go back, and `screen:jwait:x<viewer>:…` keeps paging within the dismissed list. A successful
whole-list read drops absent keys and obsolete versions. Detail pages never prune preferences.
`screen:jwshow:<viewer>:<channel>:<campaign>:<character>:<hidden_id>` removes that viewer’s
dismissal and checks whether the entry is still open. Neither control changes the original post,
the underlying decision or anyone else’s list.

`cocbot/ui/keeper_text.py::waiting_feed` supplies `wl_` plus the kind with dots turned into underscores.
A registered decision uses its audience and viewer-specific `waiting_label` instead. A missing key gets
a generic label. Keep private prompt text out of both. Check the source roll by id and campaign even
when a question has moved to a different linked channel. Until publication, only the roller sees
the concealed result in the card's recent changes or the questions tied to it on the waiting list.
The card selects the five newest changes visible to its reader. A local roll shortcut still
requires the original channel.

Only a confirmed public delivery to the same message in a linked channel can supply a jump target.
Older rows without delivery evidence show the channel when known. A private delivery tells its recipient
to review the prompt and directs another authorized viewer to check privately with the person asked.
`cocbot/campaigns/waiting.py::WaitingQuestion.player_roll` puts player rolls (`con.*`, `int`, `party`,
`week`, `develop`, `preview`) in a group of their own. `can_reopen` controls whether the Keeper sees
`/rolls roll:N` or just the channel and roll number. Ending a fight and choosing a damage target
remain possible after the roller leaves.

### The sheet outbox

`cocbot/db/sheet_outbox.py` records each change in `sheet_outbox` in the transaction that edits the sheet.
`engine/discord/announcer.py::run` posts the change with the interaction's reply.
[Writes](writes.md) covers how rows are written. For a restart what matters is that a change whose post never
went out stays `pending`. `engine/discord/bot.py::GameBot.on_ready` first marks open questions older than 60
days stale (`cocbot/db/question_records.py::expire`), then runs `engine/discord/announcer.py::sweep`. The
sweep deletes delivered rows older than 30 days (`engine/storage/requests.py::prune`) and posts every pending
batch to its channel with a late label. Each later interaction, except `/report`, also sweeps the pending rows
of its own channel. A crash between Discord accepting a message and the row being marked delivered can repeat
that message.

### Hosted roll offers

A hosted action uses `engine/discord/action_groups.py`. The address binds its test, version, key,
terms and deadline. A game can bind stable subject keys and localize the caption independently.
An earlier, wider set can match only when the game explicitly accepts it and explains omitted subjects.
A line form includes an opening interaction discriminator so two copies can be open at once.
The host keeps the submitted message for a private edit. A later decision can retain a deferred
update while live. After restart the bot can send a fresh private copy to the same player instead.

A private menu fits one page of 25 buttons, at most five per explicit row. Larger menus need a
paging design before use. On journal cards an explicit row layout replaces automatic group separation.
Mixed or overfull layouts fall back to automatic placement. The journal form route accepts numeric
input and refuses a hosted line form. Use a host for a line. A rollback to a bot without these
addresses cannot reconstruct a pending resistance choice that only carries an offer.

A saved Push keeps pending posts in the action receipt. Startup, the roller's next press on the
roll or its settled damage choice, and `/rolls` can finish them without rerunning the writer.
A delayed public send or edit requires the original campaign link, active player and investigator,
unchanged ownership and a public roll. Check again after history I/O and message lock waits.
Use a stored address when available. A retry from the original public post can identify it by
its roll footer in the same channel. A fresh send requires a readable history search.
An interrupted send requires positive identification by author, text and interaction ID or nonce.
If publication is unsafe or uncertain, close the public steps and leave only a private saved-roll
notice for the roller. A failed attempt remains on the Keeper's waiting list.
A private delivery needs the original actor's interaction. Discord cannot list ephemeral responses after
a crash, so a private reply accepted just before its acknowledgement was saved can be repeated.
Never publish private content to recover an expired interaction.

### Confirmations

`engine/discord/confirm.py` handles “are you sure?” before one screen action. A stored game question with
its own terms and audience goes on [the decision post](#the-decision-post). Both use
`engine/discord/confirm.py::pair` for the controls, `settled` for late replies and `deliver` for private delivery.
An edit timeout or refusal after a commit falls back to a private message. The public announcement still runs.
The two paths keep their own settlement and receipts. A screen that asks registers itself
with `engine/discord/confirm.py::asks` and gives each question its terms as plain data. The roll post uses
`roll`. The sheet uses `section_remove` for row removals with a named revision token and `sheet` otherwise.
Before the question is shown, its terms are stored with the Confirm's code
(`engine/table/prompts.py::remember`, a `question_records` row of kind `confirm`). A callback without a
restart presenter stores an empty asker. Its live button still needs the row. After restart a fresh Confirm
asks the person to start again, and Cancel still works.

**One way, when first pressed after a restart.** A question's Confirm reads the terms it was asked on and is
answered by the screen that asked, as its live button would be: the runner rebuilds the terms under its lock and
compares them with the fingerprint in the button. So it acts when they still stand; asks again, in its place, with
the new terms when they changed ("Something changed. Check the new details." and a new Confirm), and the old
question is closed as replaced under the same lock (its buttons then say "This question was replaced by a newer
one. Answer that one instead."); says why when it can no longer be done (expired, the row or sheet gone), in its
place, with the screen it replaced as that screen is now; and says "This was already cancelled." or shows the saved
result when it was settled already. A roll's offer whose terms changed is asked again only while the roll still
makes it, by a run that may only ask (`engine/table/actions.py::run`'s `ask_only`); otherwise the refusal and the
roll as it is now replace the question. A second press shows the saved result. Never nothing.

**A fresh screen Confirm needs an open question.** After receipt lookup, the writer checks for one matching
open row under lock (`engine/table/prompts.py::matches`), live and after restart. A missing, retired or
inconsistent row cannot authorize a write. Direct callers outside the screen API still use the runner's
ordinary confirmation. A saved receipt still replays.

**A button with no stored question never acts.** One drawn before questions were stored (before update 10), or a
code the bot never issued, cannot be told from a question cancelled on a version that kept a Cancel only in memory.
After the presser is admitted, it gets the saved answer of a matching receipt if there is one, and otherwise
"This action is no longer available. Please start again." (Confirm) or "This is no longer available." (Cancel,
which writes nothing). The reader for such buttons (`engine/discord/recovery.py::_UNSTORED`) stays, as plan 2.4
says, until 60 days after update 10 and a read-only check on a copy of the live database finds no open question an
old button could address. A stored question of a shape this version cannot read (a newer version asked it) gets
`control_newer`.

**Known limit of a roll-back.** The previous CoC bot kept ordinary public roll addresses in memory.
Permanent tests cannot take a legacy address. After a restart on that version, or for a roll it made
before upgrading, a Luck spend can post a correction instead of editing the original. Contest sides
and writable journal tests retain addresses in both versions.

A Cancel recorded by this version, then the Confirm of the same question pressed on
an older version within its 30 minutes: the older version cannot read the cancelled receipt (`KeyError('made')`),
writes nothing and answers with its generic error line. A Cancel pressed while an older version runs is kept only in
its memory: if this version then comes back, the stored question is still open and its Confirm can act.

After a downgrade to the previous release, recovering copies of one offer with `/rolls` can show the same
control twice. The older version compares the whole snapshot, including each copy's delivery record.
Pressing one copy settles the offer.

**Cancel is kept.** It writes, under the lock, a receipt whose `confirmation` is the button's code and whose outcome
is cancelled (`engine/table/prompts.py::cancel`), so a Confirm after it, from any copy, before or after a restart,
answers "This was already cancelled." Cancel needs no screen of the game's. A Cancel whose edit Discord refuses
sends its answer and the screen anew, saying to ignore the old buttons.

**How a stored question ends.** In the runner's transaction with the receipt: answered when its Confirm is saved
(`engine/table/prompts.py::settle_in`; the receipt names the question, so a second press finds it), stale when asked
again (`replace_in`). A Cancel on its own message withdraws it with its receipt through the final second.
After that, either button or a new question in its channel marks it stale as expired, without a receipt.
Only an open question can still act.
A late or second press of a settled question is answered privately and never draws over the message that
answered it first. The separate reply carries the saved result or the reason the question ended, without controls.
This includes questions closed without a write, whether expired or no longer available.

**One private screen, one post.** A question asked from a private page, section or private copy of a roll replaces
that screen (if Discord refuses that edit, once more, then as a new message; a stale screen's own controls still
refuse). Cancel puts the screen back as it is now, under "Cancelled."; Confirm replaces the question with the outcome
above the screen as it is now (a roll's: its private copy), and a change the table is told about is posted exactly
once, whatever becomes of the private answer. A question asked by a command, or beside a public post (a roll's), is
a new private message. A destructive question (Delete, Remove, Leave, End) has a red Confirm. Both live and recovered
presses must match a stamped button on the source message. Removing an investigator's section row
also requires the stored opening revision. The question shows the section and the row number on the card.
When the sheet has changed, the question closes and the owner must select a row again.
When the sheet has gone
or can no longer be deleted, dismissing its question marks it stale with the answer `unavailable`.

The first game's `apps/discord_bot/posts/panels.py::ConfirmView` draws its two buttons through the shared one
(`engine/discord/confirm.py::buttons`, red ✔️ Confirm or the named action, then Cancel), refuses through the shared
audience check (`OwnedView`), and keeps its callers' callbacks and its stored question, whose Cancel withdraws it for
good. Its callers keep the first game's restart model until their family moves (the campaign confirmations moved onto the
shared decision post in update 23, above):

| Caller | Confirms | Stored question | Moves with |
|---|---|---|---|
| `apps/discord_bot/creation/pulp_creation_views.py::RulesetSwitch` | the named switch and its listed losses | `sheet.ruleset` | creation, with the sheet claim and pending card above |
| `apps/discord_bot/keeper/keeper_views.py::ask_confirmation` | a Console change | `console` | the Keeper's adjustments and Console, after the stop |
| `apps/discord_bot/keeper/adjust_commands.py::player_command` | `/adjust` setting a value lower | none (its own `ADJUST_CONFIRM_PREFIX` ids) | adjustments, after the stop |
| `apps/discord_bot/keeper/party_views.py::ReadoutView._prompt_picked` | a party roll that includes someone down | none | party prompts, after the stop |
| `apps/discord_bot/play/luck/pulp_cog.py::confirm_recovery` | a hero's own Luck recovery again | `personal.luck` | Pulp spends, after the stop |
| `apps/discord_bot/play/luck/pulp_views.py::confirm_then_post` | a Pulp Luck spend, the Keeper's campaign Luck recovery | `spend`, `campaign.luck` | Pulp spends, after the stop |
| `apps/discord_bot/play/sanity/sanity_reduce_views.py::ReduceView.prompt` | Reduce with Luck | `reduce` | Sanity, after the stop |
| `apps/discord_bot/play/wounds/rest_recovery_views.py::recovery_command` | a rest recovery posted again | none | wounds and healing, after the stop |

A caller with no stored question keeps its old answers: its Cancel lives only as long as the view, and after a
restart its buttons get the first game's dead-press reply.

`apps/discord_bot/creation/experience_views.py::DiscardConfirmView` uses the shared pair. Keep withdraws the
prompt and restores any unsaved names under a fresh claim. Discard settles with the write. Plain menus and
older screen-addressed prompts reopen the package step. Earlier stored menus still answer once. A second
naming screen shares the first name's address. A stale claim shows the entries without applying them.

## When a press shows nothing

Discord shows "This interaction failed" when a press or a form gets no answer. The bot answers
every press it can, and it never claims an outcome it does not know. Both games' controls and forms
derive from `engine/discord/announcer.py::View` and `engine/discord/announcer.py::Modal`, and
`tools/unanswered.py` fails on a class that does not.

- **What a press showed is recorded.** `engine/discord/announcer.py::run` puts
  `engine/discord/delivery.py::watch` in front of the interaction's response, followup and
  original-response edit. A successful send, edit or form marks the press as shown. A defer only
  acknowledges it. A send Discord refused is kept. A public post or an edit of a stored public
  message is marked by the code that makes it (`delivery.shown`; `engine/discord/post_views.py::announce`
  marks its channel line). Taking a dead control's buttons off its post is not an answer
  (`delivery.not_an_answer`). A menu that only remembers a choice marks its defer
  with `delivery.selection_only`, and is listed in `tools/unanswered_allowed.txt`.
- **One note when nothing was shown.** When a button, menu or form is over (after this press's own
  sheet-change delivery, before late lines from other requests), `engine/discord/replies.py::settle`
  reads the record. If nothing was shown and it was no deliberate selection, it logs the interaction
  id and the callback, and sends one private note, the game's `reply_refused`: check before trying
  again, it may already be saved. The note is sent at most once per press. `on_error` adds no second
  note for a Discord refusal. A slash command is recorded but not settled here.
- **A live menu pick that opens a form** restores the screen's defaults so the player can dismiss the
  form and pick the same entry again. Discord can ignore a pick that already looks selected.
  `engine/discord/announcer.py::run` calls `engine/discord/menu_reset.py::redraw` for a controls-only
  edit under the host lock. Private panels use the press's webhook by message ID, then try the
  original response if Discord refuses. Public posts use the bot's message edit. A shared build
  includes the controls in its existing attribution edit under the card lock, after checking the
  stored build. Only the live view tracked for that message can restore its menu.
  The edit changes the picked menu's random ID suffix, preserving the database stamp, route,
  suffix length and any screen marker. Re-registering that same view retires the old key in
  discord.py. A late pick on a live private panel or shared card gets a private request to pick
  again. If the edit times out, either ID reaches the same menu until the view is registered
  again. A failed edit, an expired screen or a recovered press can leave the selection showing.
  After a refusal or a private reply alone, Discord may ignore the same choice until you reopen the menu's screen.
  `tests/fakes.py::check_controls` checks the dispatcher and host of menus drawn through the fakes.
- **A refusing check** (`interaction_check` returning False without an answer) gets the game's
  "not yours" text from the outermost check, also when the check comes from a mix-in.
- **An error** that reaches a view or form without its own `on_error` gets `replies.reply_error`,
  and the generic error line is not sent after something was shown.
- **After a restart**, `apps/discord_bot/recovery/dead_buttons.py::catch` and
  `engine/discord/recovery.py::catch` run their reply under the same record, error answer and note,
  and so do the buttons a recovered control puts back (`dead_buttons.answer`). A plain discord.py
  view built directly skips all of this: `tools/unanswered.py` reports one unless the allowlist names
  it with the reason its callbacks are safe.

Who may press is checked in one place, `engine/table/audience.py`: one vocabulary (`owner`, `actor`, `gm`,
`actor_or_gm`, `actor_if_gm`, `member`, `sides`, `others`, `named`, `named_or_gm`, `anyone`), resolved from the
campaign's people and the record's channel; it answers who may act, never who may see. A control checks its
presser with `engine/discord/replies.py::admit`, which sends the refusal itself. The check returns a typed
reason: `wrong_channel`, `gm_only`, `not_yours`, `starter` (the person who started it, where someone else must
answer), and, only to a person the record names, `left` (no longer an active person of its campaign) or
`no_longer_gm` (opened it as a GM, holds no GM role now). A refusal reaches the presser only through
`engine/discord/replies.py::refuse` (a typed reason) or `engine/discord/replies.py::reply_error` (a refusal a
rule raised, such as `engine/text/refusals.py::message`): its own private message, marked once, in the
presser's language (saved choice, then Discord's). The words for every reason, and for the shared rules runner's
reasons, are in one table, `engine/text/refusals.py`: `not_yours` is worded by the audience the presser is not
in, names who can act when the record carries a name the presser already sees (`audience.About.name`: the hero
on a public post), and on a private control (a form, a private message, or a record the presser may not see)
says only who can use such a control, the same for an existing and an absent record. A game names its own text
for a reason in `Texts.refusals` (`engine/game.py`; Call of Cthulhu: `nb_used` for `used`) and overrides the
shared `refuse_` keys only for its own vocabulary (Call of Cthulhu's Keeper, assistant and investigator). For a
named sheet the caller resolves its owner under its own lock and passes that user in `About.people`, so the
engine reads no game's tables. A stored `rollers` question keeps its old rule: one of the two stored users, with
no seat in the campaign required; ids compare as text.
`edit_private(..., fallback=True)` sends a replacement Discord refused as a new private message.

What this does not cover: a press whose answer goes out only through another object (a message edit
or a channel post that is not marked) can get the note after all. A press Discord delivers too late to
answer at all gets nothing, because any answer fails. Errors inside `interaction_check` itself are
answered only through `on_error`.

`tests/test_unanswered.py` presses through discord.py's own dispatch and runs `tools/unanswered.py`.
The scan is a lower bound: it names the paths where the generic note would stand in for words the code
could give (a return before any answer, a broad handler that swallows the error, a defer alone), and it
prints what it could not resolve.

## Adding a button: the checklist

**For a new confirmation**, use `engine/discord/confirm.py` before a single screen action. For a stored game
question with its own terms or a choice among several answers, use the shared decision post and
declare its kind in `engine/game.py::Commands.decisions` ("The decision post" above) instead of a view, a rebuild
branch and a `used` flag.

**Does it have to be a stored question?** Yes, if pressing it writes game state (a sheet, HP, MP, Sanity,
Luck, a condition, a roll's verdict, campaign membership) or settles a decision someone is waiting on.
`tests/test_questions.py` enforces this structurally: every `View` or `Modal` subclass in `apps/discord_bot/`
must descend from `Question` or be named in its `EXCEPTIONS`, with a reason a reviewer accepts. The
exceptions are menus, navigation, pickers and forms that lead to a question. A control that writes state and
is still kept in memory on purpose is a known limit: put it in `docs/PULP.md` section 7. The buttons on a
roll's own post (Luck, Push, Roll damage) are rebuilt from the roll record by `/rolls roll:N` instead of being
stored, and the controls with the other ids under "A press on a dead control" are rebuilt from the record their
id names. A new id of that sort needs its branch in `reply` and a row in [stored names](stored-names.md).

**How to make it one:**

1. Base the class on `apps/discord_bot/posts/questions.py::QuestionView` or
   `apps/discord_bot/posts/questions.py::QuestionModal` (or mix in `apps/discord_bot/posts/questions.py::Question`). For
   one decision among several on a shared post, wrap its buttons in `apps/discord_bot/posts/questions.py::Decision`.
2. After the controls are added, call `self.ask(db_path, "<kind>", "<audience>", data=..., ...)`
   (`apps/discord_bot/posts/questions.py::Question.ask`).
   - The kind is new and is stored for good: see [stored names](stored-names.md).
   - Pick the audience from `cocbot/campaigns/questions.py::allowed`.
   - Put in `data` everything `rebuild` needs, as plain JSON. A dataclass stored with `asdict` is read back
     with `Cls(**d)`, which freezes its field names.
   - Pass the subject's ids (`campaign`, `investigator`, `roll`, `damage`, `event`, `condition`, `bout`), so
     `check_subject` refuses once the subject is gone.
   - Pass `premises`, `sets`, `amounts` or `typed` for values the answer depends on (`docs/ARCHITECTURE.md`,
     "Questions awaiting an answer").
   - Pass `tx=` when the question must be created inside the caller's transaction.
3. Send it with `apps/discord_bot/posts/questions.py::Question.present`, or make sure
   `apps/discord_bot/posts/questions.py::posted` (or `engine/discord/post_views.py::hold`) records the message. The
   channel is recorded at `ask`, and a press from any other channel is refused.
4. In each callback, do every read and write that settles the answer on the connection from
   `with self.answering(interaction, answer) as tx:` (`apps/discord_bot/posts/questions.py::Question.answering`),
   and send the reply after the block. Optional checks go in `validate_press(tx, q)`.
5. Add a branch to `apps/discord_bot/recovery/question_recovery.py::rebuild` or its final dispatch to
   `apps/discord_bot/recovery/roll_question_recovery.py::rebuild_roll`. Check earlier prefix matches.
   Call the same constructor from `q`'s snapshot and ids. Return None when the subject no longer allows the offer.
   A Discord-free check that belongs to the kind goes in `cocbot/campaigns/questions.py::check`.
6. If the audience is `keeper`, `either` or `member`, add the text key `wl_<kind with _ for .>` in English and
   Chinese to `cocbot/catalogue.py`. A player roll also goes in `WaitingQuestion.player_roll`. If the Keeper's part
   can end while a player's button stays open, add the rule to
   `cocbot/campaigns/waiting.py::_keeper_offer`.
7. Add the kind to the table above and to [stored names](stored-names.md).

**How to test it.** Write a test for the restart path when the button guards something later work could
break: a wrong rebuild fails quietly, because the presser just sees a dead button.

- `tests/test_control_generation.py` sends stamped and unstamped controls through the gateway
  parser and checks that dead controls still get the game's own reply.
- `tests/test_buttons_after_restart.py` is the test of the dead-press path itself. Its `setUp` makes a
  campaign attack with a revolver (through `tests/test_weapon_combat.py`), keeps the old **Roll damage**
  custom id, and builds a new `GameBot` on the same database: the process after the restart. Its tests check
  that:
  - a press that a live view takes is answered once, by that view, even when the view stops before its first
    await;
  - a dead press loses the post's buttons and gets one private reply that names the restart and
    `/rolls roll:`;
  - a Keeper's dead form and an expired `/adjust` confirmation end with the Console pointer;
  - a concealed check's **Post it** comes back and only one copy publishes; split shots can be finished, and
    the shooter gets Spend Luck back from the second shot; a dead editor reopens the named draft for its owner
    only;
  - `/rolls roll:N` gives back Push, Luck, Heal, Tick and the stored attack's **Roll damage**, only in the
    original channel, and offers none of them again once used. Damage rolled again spends no second round.

  It has no list of kinds, so a new kind is not added to a table there. It gets a test method of its own,
  here or in its feature's test file, that makes the question live through the real command or press, kills
  the view, presses the old custom id through `apps/discord_bot/recovery/dead_buttons.py::reply` (or the gateway path
  `ConnectionState.parse_interaction_create`, as the first test does), presses the recovered control, and
  checks that the write happened once and that a second copy is refused. Working examples of the "kill the
  view" step: the new `GameBot` in this file's `setUp`, `restart` and `dead` in `tests/test_opposed_rolls.py`,
  `restart` in `tests/test_sanity_bout_triggers.py` (which stops the view and records its message with
  `posted`). Calling `apps/discord_bot/recovery/question_recovery.py::recover` directly with `custom=` or `roll=` is the
  shorter form many feature tests use.
- `tests/test_questions.py` fails when a new view or form class is neither a question nor a reviewed
  exception.
- The replay, `python tools/replay/replay.py <source dir> <output file>` (see
  [CONTRIBUTING](../../CONTRIBUTING.md)), has a restart family that cuts a restart into every kind of scripted
  sequence. Record the code before and after the change into the git-ignored `.replay/` folder and compare the
  two with `python tools/replay/diff.py a b` (what the table sees) and `tools/replay/cmp_tables.py` (what the
  database holds). A pure refactoring must leave the recording identical; a new button must explain every
  difference. A button that no scripted sequence presses is not exercised by the replay.
