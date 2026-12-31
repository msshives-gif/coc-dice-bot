# Slash-command index

For anyone who needs to find the code behind a slash command: where it is registered, what it calls, which test
covers it, and whether what it posts has to work again after a restart.

## Imperium Maledictum campaigns

`imbot/game.py::GAME` registers `apps/im_bot/campaigns.py::Campaign` for
`/campaign create|info|join|leave` and `apps/im_bot/campaigns.py::GM` for
`/gm invite|remove|assistant|channel|rename|end|panel`. Both use
`engine/discord/campaign_commands.py::CampaignCogBase`. Leave, remove and end use
the shared stored decisions. The panel opens a private join review and a separate
denial confirmation. See [playing in a campaign](../im-setup.md#playing-in-a-campaign)
and `tools/proof/cases/im_campaign.py`.

## How a command is registered

The Call of Cthulhu bot builds its command tree in `engine/discord/bot.py::GameBot.setup_hook`. It adds four cogs (`CharacterCog`,
`CampaignCog`, `KeeperCog`, `PulpCog`, each a `commands.GroupCog` that is one top-level group) and then calls
`engine/discord/bot.py::register_commands`. It follows the order in `cocbot/coc.py::GAME` for
`/roll`, `/check`, `/rolls` and `/adjust`, adds the shared `/language` (`engine/discord/language.py::register`,
only for a game with two or more languages), `/help` (`engine/discord/help.py::register`, for a game that declares
`Game.help`) and `/report` (`engine/discord/report.py::register`, for a game that declares `Game.reports`), then sets
the error handler.
The bot registers no context-menu commands.

Every command goes through the wrapper in `engine/discord/announcer.py`:

- `GameBot` is built with `tree_cls=announcer.Tree`. `engine/discord/announcer.py::Tree.command` replaces
  `@tree.command` for the free commands.
- In a cog, a subcommand is declared with `@announcer.command(...)`
  (`engine/discord/announcer.py::command`), not `app_commands.command`.
- Both wrap the callback with `engine/discord/announcer.py::_entry`, which runs it through
  `engine/discord/announcer.py::run`. `run` opens a sheet-outbox request
  (`engine/storage/requests.py::request`) around the callback, so every sheet change written during the
  command is recorded under that interaction. When the callback returns, `run` posts those changes and then
  sweeps the channel's older undelivered ones (`engine/discord/announcer.py::sweep`). See [writes](writes.md).
- `engine/discord/announcer.py::Tree.add_command` refuses, with a `TypeError` at start-up, any command whose
  callback was not wrapped this way. A plain `@app_commands.command` in a cog therefore stops the bot from starting.
- `/report` uses `announce=False` so a report about a stuck announcement never resends it in public.
  Its private reply can carry a [shareable context file](../ARCHITECTURE.md#the-shareable-file).

Buttons and forms get the same wrapper through `engine/discord/announcer.py::View` and
`engine/discord/announcer.py::Modal`.

All command errors that escape a callback reach one handler, the `tree.error` function at the end of
`engine/discord/bot.py::register_commands`, which calls `engine/discord/replies.py::reply_error`.
Use `replies.language` for the presser, `replies.private` for a private answer and `replies.error_text`
when the refusal belongs inside a screen. Public and private messages share `replies.send_parts`.
Use `engine/errors.py` for shared refusals and stale screens.
`cocbot/characters/errors.py` holds `Conflict`, `AgeChangeAsks` and `UnspentPoints`.
The number of digits in an adjustment comes from `cocbot/coc.py::GAME`.
`engine/text/post_text.py::split_message` breaks long replies at line ends where possible.
`engine/text/post_text.py::split_groups` keeps related lines together and repeats the heading
when a group spans messages.

`tests/test_command_limits.py` builds this tree offline (the four cogs, then `register_commands`) and checks every
name and description against Discord's upload limits.

## Autocomplete

The command groups register their autocomplete callbacks. Several commands share the same callbacks.

- `/character`: `CharacterCog.live_autocomplete`, `archived_autocomplete`, `any_autocomplete`,
  `skill_autocomplete` and `allocation_autocomplete` in `apps/discord_bot/sheet/characters_cog.py`, wired at the end of the class.
- `/campaign` and `/keeper`: the campaign option uses `engine/discord/campaign_commands.py::CampaignCogBase.gm_campaigns`,
  `CampaignCogBase.primary_campaigns` or `CampaignCogBase.any_campaigns`. They list active campaigns through
  `engine/table/campaigns.py::Membership.list_for`. For commands using `engine/table/campaigns.py::resolve_campaign`,
  an explicit number checks membership. Otherwise a matching channel takes precedence over a sole matching
  campaign. The action checks the required role. Leave has its own selection and refusals when no number is given.
  `/campaign join` uses `engine/discord/campaign_commands.py::CampaignCogBase.join_characters` with the game’s ready list.
  The investigator option of `/keeper adjust`, `sheet`,
  `low_hp`, `check`, `pdf` and `change` uses `apps/discord_bot/keeper/adjust_commands.py::investigator_choices`.
- `/check`'s subject (and its `also` option) and `/keeper party`'s `what` both use
  `apps/discord_bot/play/rolls/check_subjects.py::subject_choices`. The four `/check` autocompletes are wired in
  `apps/discord_bot/play/rolls/check_command.py::register_check_autocompletes`.

Two oddities: `/character view` and `/character pdf` accept an archived investigator, but their autocomplete
offers live ones only. `/keeper rules` wires its campaign autocomplete on its own line, outside the loop that wires
the others.

## The index

"Restart" says whether the command's own reply carries a control that is a stored question, and of which kind
(the `kind` passed to `ask`). A stored question is rebuilt after a restart; a plain view's buttons die with the
process and a press is answered by `apps/discord_bot/recovery/dead_buttons.py`. The screens of `/character` and of the
Console are not stored either, but their controls carry a `screen:` id, so a dead press draws the screen again
from the database. How all of this works: [restart](restart.md).
Kinds are stored names: [stored names](stored-names.md). Later posts (a follow-up after a roll, a wound) carry
their own questions and are not listed here.

"Test" is the test file that exercises the command most directly. "service only" means no test calls the
command; the file tests the function it calls.

### `/character` (`apps/discord_bot/sheet/characters_cog.py::CharacterCog`)

| Subcommand | Handler | Does the work | Test | Restart |
|---|---|---|---|---|
| create | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.create` | `cocbot/campaigns/creation.py::plan_creation`; the form's submit `apps/discord_bot/sheet/editor.py::CreateModal.on_submit` calls `cocbot/characters/service.py::InvestigatorService.create` | `tests/test_creation_flow_ui.py` | The form is not stored. After it comes the editor (as `edit`) or, for Pulp, the archetype step (see `edit`) |
| list | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.list_` | `engine/discord/sheets.py::collection`, `apps/discord_bot/sheet/sheet_view.py::sheet_entries` | `tests/test_discord_layer.py` | Yes (`screen:jlist:`) |
| view | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.view` | `engine/discord/sheet_open.py::open_page`, `apps/discord_bot/sheet/sheet_view.py::sheet_view` | `tests/test_creation_flow_ui.py` | Yes (`screen:jtab:`) |
| pdf | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.pdf` | `apps/discord_bot/sheet/sheet_pdf_command.py::player_pdf`, `cocbot/export/sheet_pdf.py::fill` with `cocbot/export/pdf_layout.py` | `tests/test_keeper_discord.py` | No (a file) |
| import | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.import_` | `apps/discord_bot/sheet/sheet_import_command.py::import_command`, `cocbot/export/sheet_import.py::import_sheet` with `cocbot/export/import_fields.py` and `cocbot/export/import_draft.py::_import` | `tests/test_character_sheet_import.py` (service only) | As `edit` (the reply carries the editor) |
| edit | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.edit` | `engine/discord/sheet_editor.py::draw` and `cocbot/sheet/editor.py::save` | `tests/test_discord_layer.py` | Replacement rolls, unchecked finishes and archiving use stored confirmations. The characteristics, resources and skill forms also record their opening values. **Occupation & skills** uses `apps/discord_bot/creation/creation_views.py::open_creation`. With no default, one draft is used directly and several open a private `draft.pick` menu. Stored decisions include `sheet.step` for Roll on Characteristics or Archetype, `sheet.finish` for Review, `sheet.package` for unsaved names and package prompts, `sheet.age` for an Age split or undo (`apps/discord_bot/creation/creation_views.py::attach`) |
| select | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.select` | `cocbot/characters/collection.py::Collection.select` | `tests/test_discord_layer.py` | Finished investigators only. A draft opens privately in the editor. Finish selects it if no selection applies. |
| unselect | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.unselect` | `cocbot/characters/collection.py::Collection.clear_selection` | `tests/test_discord_layer.py` | No |
| skill | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.skill` | `cocbot/characters/service.py::InvestigatorService.set_skill`; withdraws open `sheet.skill` forms (`cocbot/db/question_records.py::withdraw_forms`) | `tests/test_discord_layer.py` | No |
| tick | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.tick` | `cocbot/rolls/improvement.py::set_tick` | `tests/test_keeper_discord.py` | No |
| development | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.development` | `apps/discord_bot/play/rolls/improvement_views.py::run_development`, `cocbot/rolls/improvement.py::develop` | `tests/test_keeper_discord.py` | No (text only) |
| archive | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.archive` | `cocbot/characters/collection.py::Collection.archive` | `tests/test_stale_screens.py` | No |
| restore | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.restore` | `cocbot/characters/collection.py::Collection.restore` | `tests/test_stale_screens.py` | No |
| copy | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.copy` | `cocbot/characters/collection.py::Collection.copy` | `tests/test_keeper_discord.py` | No |
| delete | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.delete` | `engine/discord/sheets.py::delete` asks through `cocbot/characters/journal.py::delete_sheet`, which calls `cocbot/characters/collection.py::Collection.delete` | `tests/test_stale_screens.py` | Yes (stored confirmation) |
| occupation | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.occupation` | `apps/discord_bot/creation/creation_views.py::render_step` (the card); Take calls `cocbot/occupations/choices.py::OccupationChoices.set_occupation` | `tests/test_discord_layer.py` | No |
| allocate | `apps/discord_bot/sheet/characters_cog.py::CharacterCog.allocate` | `apps/discord_bot/creation/points_views.py::command_preview`; Save calls `cocbot/occupations/allocation.py::SkillAllocation.allocate_batch` | `tests/test_discord_layer.py` | No (`PointsPreviewView`) |

### `/campaign` (`apps/discord_bot/campaigns/campaign_cog.py::CampaignCog`)

| Subcommand | Handler | Does the work | Test | Restart |
|---|---|---|---|---|
| create | `apps/discord_bot/campaigns/campaign_cog.py::CampaignCog.create` | `engine/discord/campaign_commands.py::create`, `engine/table/roster.py::CampaignRoster.create` (and `set_rules` when a ruleset is given) | `tests/test_keeper_discord.py` | No |
| info | `apps/discord_bot/campaigns/campaign_cog.py::CampaignCog.info` | `engine/discord/campaign_commands.py::info`, `cocbot/campaigns/roster.py::CampaignRoster.channel_rules` | `tests/test_keeper_discord.py` | No |
| join | `apps/discord_bot/campaigns/campaign_cog.py::CampaignCog.join` | `engine/discord/campaign_commands.py::join`, `engine/discord/campaign_commands.py::join_action`, `engine/table/roster.py::CampaignRoster.join` | `tests/test_keeper_discord.py` | No |
| leave | `apps/discord_bot/campaigns/campaign_cog.py::CampaignCog.leave` | `engine/discord/campaign_commands.py::leave`, `engine/discord/campaign_confirmations.py::confirm_leave`, `engine/table/roster.py::CampaignRoster.leave` | `tests/test_campaign_investigators.py` | Yes: `campaign.leave` (`engine/discord/campaign_confirmations.py::_confirm_command`) |

### `/keeper` (`apps/discord_bot/keeper/keeper_cog.py::KeeperCog`)

`day`, `rest`, `recovery` and `party` have no campaign option: they act on the campaign of the channel they are
typed in.

| Subcommand | Handler | Does the work | Test | Restart |
|---|---|---|---|---|
| panel | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.panel` | `apps/discord_bot/keeper/roster_views.py::render_roster` | `tests/test_keeper_discord.py` | No (`RosterView`). Its waiting list is read from open questions (`cocbot/campaigns/waiting.py::keeper_waiting`) |
| invite | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.invite` | `engine/discord/campaign_commands.py::invite`, `engine/table/roster.py::CampaignRoster.invite` | `tests/test_keeper_discord.py` | No |
| remove | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.remove` | `engine/discord/campaign_commands.py::remove`, `engine/discord/campaign_confirmations.py::confirm_remove`, `engine/table/roster.py::CampaignRoster.remove_player` | `tests/test_keeper_discord.py` | Yes: `campaign.remove` |
| assistant | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.assistant` | `engine/discord/campaign_commands.py::assistant`, `engine/table/roster.py::CampaignRoster.set_assistant` | `tests/test_keeper_discord.py` | No |
| channel | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.channel` | `engine/discord/campaign_commands.py::channel`, `engine/table/roster.py::CampaignRoster.link_channel`, `unlink_channel` | `tests/test_campaigns.py` (service only) | No |
| rules | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.rules` | `engine/table/roster.py::CampaignRoster.set_rules` (or `cocbot/campaigns/roster.py::CampaignRoster.rules` to show) | `tests/test_campaign_creation_limits.py` | No |
| luck_recovery | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.luck_recovery` | `apps/discord_bot/play/luck/pulp_views.py::keeper_luck_recovery`, `cocbot/pulp/service.py::PulpService.recover_luck_campaign` | `tests/test_pulp_discord_play.py` | Yes: `campaign.luck` (`apps/discord_bot/play/luck/pulp_views.py::confirm_then_post`) |
| development | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.development` | `apps/discord_bot/play/rolls/improvement_views.py::keeper_development`; each press calls `cocbot/rolls/improvement.py::develop` | `tests/test_skill_development.py` | Yes: `develop` per participant button (`apps/discord_bot/play/rolls/improvement_views.py::DevelopmentView`), `self_help` when run again (`SelfHelpView`), `recovery` for insanity recovery offers |
| day | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.day` | `apps/discord_bot/play/sanity/game_day_views.py::day_command`, `cocbot/campaigns/sanity_day.py::begin_day` | `tests/test_daily_sanity.py` | Yes: `rest` (`apps/discord_bot/play/wounds/rest_recovery_views.py::RestDayView`), `recovery` (`apps/discord_bot/play/sanity/game_day_views.py::RecoveryOffers`) |
| rest | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.rest` | `apps/discord_bot/play/wounds/rest_recovery_views.py::rest_command`, `cocbot/campaigns/wounds.py::day_rest` | `tests/test_daily_sanity.py` | Yes, when any are due: `recovery` offers |
| recovery | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.recovery` | `apps/discord_bot/play/wounds/rest_recovery_views.py::recovery_command`, `cocbot/campaigns/wounds.py::post_recovery` | `tests/test_wound_recovery.py` | Yes: `week` (`apps/discord_bot/play/wounds/rest_recovery_views.py::RecoveryView`). The "post it again" confirmation within twelve hours is not stored |
| adjust | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.adjust` | `apps/discord_bot/keeper/adjust_commands.py::keeper_command`, `cocbot/campaigns/quick_adjust.py::keeper_adjust`, `engine/rolling/adjust.py::parse_adjust` | `tests/test_keeper_adjust.py` | Only when it asks before writing: `typed.zero` or `typed.resist` (an HP loss), `bout` (a Sanity loss during a bout), `magic` (an MP loss) |
| low_hp | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.low_hp` | `cocbot/pulp/low_hp.py::keeper_set_low_hp` | `tests/test_character_creation_rules.py` (service only) | No |
| sheet | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.sheet` | `apps/discord_bot/keeper/sheet_and_check.py::sheet_command`, `cocbot/campaigns/roster.py::CampaignRoster.entry`, `engine/discord/sheet_open.py::open_page` | `tests/test_keeper_concealed_checks.py` | Yes (`screen:jtab:`, read-only) |
| check | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.check` | `apps/discord_bot/keeper/sheet_and_check.py::check_command`, `cocbot/campaigns/concealed.py::concealed_check` | `tests/test_keeper_concealed_checks.py` | No (`apps/discord_bot/keeper/sheet_and_check.py::PostConcealedView`). Its **Post it** carries `concealed:<roll>` and is rebuilt for the Keeper who rolled it, from the old button or `/rolls roll:N` |
| party | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.party` | `apps/discord_bot/keeper/party_views.py::party_command`, `cocbot/campaigns/party.py::readout` | `tests/test_party_roll_prompts.py` | The private readout no (`ReadoutView`); the roll prompts its buttons post: `party` (`apps/discord_bot/keeper/party_prompts.py::PromptView`) |
| pdf | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.pdf` | `apps/discord_bot/sheet/sheet_pdf_command.py::keeper_pdf`, `cocbot/export/sheet_pdf.py::fill` with `cocbot/export/pdf_layout.py` | `tests/test_sheet_pdf_layout.py` (service only) | No (a file) |
| change | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.change` | `cocbot/campaigns/keeper_sheet.py::keeper_change` | `tests/test_keeper_changes_self_help_and_campaign_end.py` | No |
| rename | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.rename` | `engine/discord/campaign_commands.py::rename`, `engine/table/lifecycle.py::rename` | `tests/test_campaign_confirmations.py` (rename during confirmation) | No |
| end | `apps/discord_bot/keeper/keeper_cog.py::KeeperCog.end` | `engine/discord/campaign_commands.py::end`, `engine/discord/campaign_confirmations.py::confirm_end`, `engine/table/lifecycle.py::check_end`, `engine/table/lifecycle.py::end` | `tests/test_keeper_changes_self_help_and_campaign_end.py`, `tests/test_campaign_confirmations.py` | Yes: `campaign.end` |

### `/pulp` (`apps/discord_bot/play/luck/pulp_cog.py::PulpCog`)

The six Luck spends all go through `apps/discord_bot/play/luck/pulp_views.py::start_spend`: a private preview from
`cocbot/pulp/luck_preview.py::LuckPreview.preview`, then Confirm runs the spend. That confirmation is a stored `spend`
question (`apps/discord_bot/play/luck/pulp_views.py::confirm_then_post`).
`cocbot/ui/luck_text.py` formats the prompt, result and recovery report.
`cocbot/ui/table_text.py` formats rolled entries and random talent draws.

| Subcommand | Handler | Does the work | Test | Restart |
|---|---|---|---|---|
| scratch | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.scratch` | `cocbot/pulp/service.py::PulpService.scratch` | `tests/test_pulp_discord_play.py` | Yes: `spend` |
| cheat_death | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.cheat_death` | `cocbot/pulp/service.py::PulpService.avoid_death` | `tests/test_pulp_discord_play.py` | Yes: `spend` |
| shrug_fumble | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.shrug_fumble` | `cocbot/pulp/service.py::PulpService.ignore_fumble` | `tests/test_luck_healing_warnings.py` | Yes: `spend` |
| sanity | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.sanity` | `cocbot/pulp/service.py::PulpService.halve_sanity` | `tests/test_pulp_campaign_actions.py` | Yes: `spend` |
| conscious | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.conscious` | `cocbot/pulp/service.py::PulpService.stay_conscious` | `tests/test_pulp_discord_integration.py` | Yes: `spend` |
| talent_luck | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.talent_luck` | `cocbot/pulp/service.py::PulpService.talent_spend` | `tests/test_talent_roll_options.py` | Yes: `spend` |
| recover | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.recover` | `cocbot/pulp/service.py::PulpService.recover_luck` | `tests/test_pulp_discord_play.py` | Only when run again within twelve hours: `personal.luck` (`apps/discord_bot/play/luck/pulp_cog.py::confirm_recovery`) |
| wound | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.wound` | `cocbot/campaigns/hits.py::plan`; applied by `apps/discord_bot/play/luck/pulp_cog.py::apply_wound` and `apps/discord_bot/play/wounds/hit_resistance.py::write_wound` | `tests/test_pulp_discord_play.py` | Yes when the hit asks first: `wound` (`apps/discord_bot/play/wounds/hit_resistance.py::wound_choice`); with `apply:false` and the insane CON talent: `preview` (`apps/discord_bot/play/wounds/hit_resistance.py::con_view`) |
| heal | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.heal` | `cocbot/pulp/service.py::PulpService.heal` | `tests/test_pulp_discord_play.py` | No |
| table | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.table` | `cocbot/pulp/rules.py::roll_table`, `cocbot/pulp/rules.py::random_talents` | `tests/test_pulp_table_results.py` | Yes: `table` and `table.mark` on the Apply and mark buttons (`apps/discord_bot/play/sanity/table_views.py::table_view`); an amnesia result adds `amnesia` (`apps/discord_bot/play/sanity/pulp_amnesia.py::amnesia_view`) |
| talents | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.talents` | `cocbot/ui/talent_text.py::talents_messages` | `tests/test_pulp_discord_play.py` | No (the choice and understanding buttons are plain views) |
| talent_add | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.talent_add` | `cocbot/pulp/talents.py::HeroTalents.add_talent` | `tests/test_pulp_discord_play.py` | No |
| talent_remove | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.talent_remove` | `cocbot/pulp/talents.py::HeroTalents.remove_talent` | `tests/test_pulp_discord_prompts.py` | No |
| reference | `apps/discord_bot/play/luck/pulp_cog.py::PulpCog.reference` | `cocbot/ui/pulp_text.py::reference_text` | None found | No |

### Top-level commands

`apps/discord_bot/coc_commands.py` wires autocomplete into `/check` and recovery into `/rolls`, and declares
`/help`'s starting cards and topics (`apps/discord_bot/coc_commands.py::help_page`). `/language`, `/help` and `/report`
are the engine's: `/language` built from the game's `Texts.languages`, `/help` from the cards and topics the game
declares, `/report` behind
`cocbot/coc.py::GAME`'s `reports`.

| Command | Handler | Does the work | Test | Restart |
|---|---|---|---|---|
| /report | inner `report` in `engine/discord/report.py::register` | `engine/discord/report.py::file`, then the game's `cocbot/bug_reports.py::save` and `cocbot/bug_reports.py::snapshot` (`cocbot/report_context.py::share_text`) | `tests/test_bug_reports.py` | No |
| /help | inner `help_page` in `engine/discord/help.py::register` | `apps/discord_bot/coc_commands.py::help_page` (the starting card from `cocbot/help_situation.py::read`; the topics, the Keeper's only for a Keeper or assistant) | `tests/test_bug_reports.py` | Yes: `engine/discord/help.py::restore` |
| /roll | `roll` in `engine/discord/roll_command.py::register_roll` | `engine/discord/roll_command.py::roll_terms`, `cocbot/campaigns/checks.py::dice_terms`, `engine/rolling/expression.py::parse`, `engine/rolling/expression.py::roll` | `tests/test_roll_terms.py` | No |
| /check | `check`, then `plain_check` in `apps/discord_bot/play/rolls/check_command.py::register_check` | `cocbot/rolls/check_run.py::run_check`, `cocbot/campaigns/checks.py::plan_check`, `cocbot/pulp/roll_talent_service.py::RollTalentService.check` | `tests/test_roll_discord.py` (37 test files call `/check`) | See below |
| /rolls | `rolls` in `engine/discord/rolls.py::register_history` | `cocbot/rolls/history.py::recent`, `cocbot/rolls/history.py::detail`, `apps/discord_bot/recovery/roll_controls.py::recover_roll_controls` | `tests/test_roll_discord.py` | It is a restart route itself: `roll:N` attaches the roll's stored questions and live Luck and Push again |
| /language | inner `language` in `engine/discord/language.py::register` | `engine/text/preferences.py::set_language` | `tests/test_discord_layer.py` | No |
| /adjust | `adjust` in `apps/discord_bot/keeper/adjust_commands.py::register_adjust` | `apps/discord_bot/keeper/adjust_commands.py::player_command`, `cocbot/campaigns/quick_adjust.py::player_adjust`, `engine/rolling/adjust.py::parse_adjust` | `tests/test_keeper_adjust.py` | Only when it asks before writing: `typed.zero` or `typed.resist`, `bout`, `magic`, and `personal` outside a campaign (`apps/discord_bot/play/wounds/zero_hit.py::personal_offer`). The confirmation before lowering a value uses `apps/discord_bot/keeper/adjust_commands.py::ADJUST_CONFIRM_PREFIX` for `tr3_adjust:<interaction>:set` and `:cancel`. After a restart either button reports expiry |

`/check` has several routes, chosen in the inner `go` function:

- A plain check posts the roll with `apps/discord_bot/play/rolls/roll_views.py::RollActionsView`. Its Apply, healing, psychic,
  bout and therapy buttons are stored (`roll.effect`, `personal.heal`, `psychic.pay`, `roll.bout`,
  `therapy.recorded`). Its Luck and Push buttons are not; they open `luck` and `push` questions when pressed.
  After a restart, `/rolls roll:N` offers Luck and Push again.
- `opposed:true` goes to `apps/discord_bot/play/rolls/contest.py::start_opposed`. Its Roll against, Luck and Roll
  damage buttons are not stored; their custom ids carry the roll number, and
  `apps/discord_bot/play/rolls/contest.py::recover_control` rebuilds them after a restart. Later steps store `defence`,
  `tie` and `swap`.
- `bullets:` and `shots:` go to `apps/discord_bot/play/combat/shot_sets.py::auto_fire` and
  `apps/discord_bot/play/combat/shot_sets.py::several_shots`; their damage controls store `damage.*` kinds. The shooter's
  Spend Luck on a set of shots carries `set.luck:<roll>` and is rebuilt from the set.
- A declared talent part whose effect the Keeper picks posts `apps/discord_bot/play/rolls/keeper_pick_views.py::KeeperPickView`
  (`talent`) and rolls nothing yet.
- The weapon picker that runs first (`apps/discord_bot/play/combat/weapon_pick_views.py::picking`) is not stored.

`/check`'s inner `plain_check` is also stored in `check.extras["plain_check"]`; a party prompt's Roll button
(`apps/discord_bot/keeper/party_prompts.py::PromptView`) rolls through it.

## Counts

63 commands a player can type: 18 under `/character`, 4 under `/campaign`, 20 under `/keeper`, 14 under `/pulp`,
and 7 top-level. A throwaway script that builds the tree as `tests/test_command_limits.py` does printed the same
63 and the same handlers.
