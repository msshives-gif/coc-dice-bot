# Changing the code

For anyone about to change this bot's code, person or coding agent: read this page first.

The bot is a Discord dice bot for Call of Cthulhu 7th edition and Pulp Cthulhu. Players keep
their investigators in Discord, roll checks against them, and play in campaigns that a Keeper
runs from a private console. Everything is stored in one SQLite database, and every rule the
bot applies is listed with its book page in `docs/PULP.md` and `docs/ROLLS.md`.

The rules that are easy to break (no rulebook text, private files, commit hooks, migration
numbers, one running copy, pushing) are in [AGENTS.md](AGENTS.md). Read them; they are not repeated here.

## Shared engine and game layers

- `engine/` holds game selection, settings, text rendering, errors, dice expressions,
  adjustments, storage, startup and Discord delivery. It may import the standard
  library and other engine modules in `ENGINE_ORDER`. Only `engine/config.py` may import
  the optional dotenv reader. Only the isolated helper in `engine/forms/worker.py` may
  import the optional PDF library in the engine. Only `engine/discord/` may import discord.py
  or other modules in `engine/discord/`. Keep launchers in `apps/`.
  The HTTP adapter in `engine/discord/dns.py` and `engine/discord/response_watch.py`
  uses `discord.http.aiohttp` for the session's resolver, connector and trace hooks.
  These APIs depend directly on the aiohttp version in `requirements.txt`. Check both
  libraries together on upgrades. The import checker sees only the discord.py import.
- `cocbot/` holds this game's checks, investigators, campaigns, Pulp rules, text catalogue
  and database operations. It imports neither `apps` nor `discord`.
- `apps/discord_bot/` holds this game's slash commands, embeds, buttons, forms and recovery code.
  `apps/discord_bot/main.py` chooses the game before importing the shared bot.
  `engine/discord/bot.py::GameBot` adds command groups and registers free commands in
  description order. Keep game-specific control and sheet callbacks in the description.
- `cocbot/ui/` supplies text and layout for posts and screens without Discord objects.
  Many `cocbot/` feature modules also import from it.

`tools/layers.py` checks package order. Game code can use the engine, with `engine/discord/`
reserved for the Discord side. The engine cannot import a game or an app, even inside a
function or a type guard. `tools/layers_allowed.txt` accepts no engine exceptions.

## Where each moment of play lives

| Moment | Rules and storage | Discord |
|---|---|---|
| Per-application startup lock | `engine/instance.py` | |
| Building, throwing and replaying symbol dice | `engine/rolling/pool.py` | |
| Edge of the Empire installation and typed sheets | `eotebot/game.py`, `eotebot/content.py`, `eotebot/schema/001_eote_sheet.sql`, `eotebot/sheet.py`, `eotebot/changes.py`, `eotebot/catalogue.py` | `apps/eote_bot/__init__.py`, `apps/eote_bot/main.py`, `apps/eote_bot/commands.py` |
| Edge of the Empire official sheets | `eotebot/sheet_forms.py`, `eotebot/form_map.py`, `eotebot/character_pdf.py` | `apps/eote_bot/pdf.py`, `apps/eote_bot/campaigns.py` |
| Edge of the Empire checks and history | `eotebot/dice.py`, `eotebot/rolls.py`, `eotebot/checks.py`, `eotebot/fear.py` | `apps/eote_bot/commands.py`, `apps/eote_bot/checks.py` |
| Campaign rules | `engine/table/campaign_rules.py`, `cocbot/campaigns/switches.py`, `eotebot/campaigns.py`, `imbot/switches.py` | `engine/discord/campaign_rules.py` |
| Shared campaign counts, signed notices and roles | `engine/table/counts.py`, `engine/table/signed.py`, `engine/table/pings.py` (visible changes and waiting players), `engine/table/roster.py`, `engine/table/campaign_actions.py`, `engine/schema/021_campaign_counts.sql` | `engine/discord/campaign_commands.py`, `engine/discord/join_offer.py`, `engine/discord/campaign_screen.py` |
| Edge of the Empire campaigns and Destiny | `eotebot/campaigns.py`, `eotebot/destiny.py`, `eotebot/catalogue_campaigns.py` | `apps/eote_bot/campaigns.py` |
| Journal write permissions | `engine/table/permits.py`, `engine/table/contracts.py` | |
| Installed forms, isolated reading and filling | `engine/forms/__init__.py`, `engine/forms/kit.py`, `engine/forms/worker.py`, `engine/forms/mapped.py` | `engine/discord/forms.py`, `engine/discord/form_commands.py` |
| Private JSON, catalogue installation and saved references | `engine/storage/content.py` (shape checks, checked paths and `InstalledContent`) | |
| Typed sheet commands and receipts | `engine/table/changes.py` (names, copy checks and field parsing), `engine/table/exceptions_log.py` (sheet warnings and GM review), `engine/table/outcomes.py` (refusal, redraw and receipt helpers) | `engine/discord/sheet_command.py` (selection and ownership) |
| Starting a journal roll | `engine/table/records.py::option_values` and `engine/table/records.py::Option` (defaults, types, ranges and conflicts) | `engine/discord/rolls.py` (command and form submission), `engine/discord/roll_options.py` (subject suggestions and typed values) |
| Edge combat spends and history | `eotebot/spending.py` | `apps/eote_bot/spending.py` |
| Edge purchases and carrying | `eotebot/advancement.py`, `eotebot/gear.py`, `eotebot/sheet_rows.py`, `eotebot/progress_data.py`, `eotebot/tree_data.py`, `eotebot/trees.py`, `eotebot/catalogue_progress.py` | `apps/eote_bot/advancement.py` |
| Edge encounters and recovery | `eotebot/encounters.py`, `eotebot/rest.py`, `eotebot/healing.py`, `eotebot/minions.py` | `apps/eote_bot/encounters.py`, `apps/eote_bot/recovery.py` |
| Edge attacks and cards | `eotebot/attacks.py`, `eotebot/hits.py`, `eotebot/cards.py`, `eotebot/weapons.py`, `engine/table/pending.py` | `apps/eote_bot/combat.py` |
| Mothership PDF sheets | `moshbot/sheet_forms.py`, `moshbot/form_map.py`, `moshbot/pdf_values.py`, `moshbot/character_pdf.py`, `moshbot/manifest.py`, `moshbot/catalogue_pdf.py` | `apps/mosh_bot/pdf.py` |
| Mothership installation and typed entry | `moshbot/game.py`, `moshbot/content.py`, `moshbot/schema/001_mosh_sheet.sql`, `moshbot/sheet.py`, `moshbot/changes.py`, `moshbot/catalogue.py` | `apps/mosh_bot/__init__.py`, `apps/mosh_bot/main.py`, `apps/mosh_bot/commands.py` |
| Mothership credits, shore leave and training | `moshbot/accounts.py`, `moshbot/downtime.py`, `moshbot/downtime_content.py`, `moshbot/catalogue_downtime.py`, `moshbot/schema/105_mosh_downtime.sql`, `moshbot/schema/106_mosh_debt_relief.sql` | `apps/mosh_bot/downtime.py`, `apps/mosh_bot/campaigns.py` |
| Mothership guided drafts | `moshbot/creation_content.py`, `moshbot/creation.py`, `moshbot/creation_changes.py`, `moshbot/catalogue_creation.py`, `moshbot/schema/103_mosh_creation.sql` | `apps/mosh_bot/commands.py`, `engine/discord/steps.py` |
| Mothership campaigns, signed changes and crew effects | `moshbot/campaigns.py`, `moshbot/crew.py`, `moshbot/warden.py`, `moshbot/catalogue_campaigns.py`, `moshbot/schema/100_mosh_campaigns.sql` | `apps/mosh_bot/campaigns.py`, `apps/mosh_bot/crew.py`, `apps/mosh_bot/receipt_posts.py` (closing public prompts), `engine/schema/017_posts.sql` |
| Mothership attacks, equipment and injuries | `moshbot/attacks.py`, `moshbot/gear.py`, `moshbot/combat.py`, `moshbot/wounds.py`, `moshbot/combat_content.py`, `moshbot/catalogue_combat.py`, `moshbot/schema/101_mosh_combat.sql` | `apps/mosh_bot/combat.py`, `apps/mosh_bot/crew.py::called` and `apps/mosh_bot/crew.py::pay` (direct Wound costs and excess) |
| Mothership contractors and card combat | `moshbot/cards.py`, `moshbot/contractors.py`, `moshbot/wages.py`, `moshbot/contractor_content.py`, `moshbot/catalogue_contractors.py`, `moshbot/schema/107_mosh_contractors.sql` | `apps/mosh_bot/contractors.py` |
| Mothership manifests, crew checks, Megadamage, travel and repairs | `moshbot/ships.py`, `moshbot/ship_moves.py`, `moshbot/ship_content.py`, `moshbot/catalogue_ships.py`, `moshbot/schema/109_mosh_ships.sql`, `moshbot/schema/111_mosh_ship_repairs.sql`, `moshbot/upkeep_content.py`, `moshbot/upkeep.py`, `moshbot/repairs.py`, `moshbot/crew.py`, `moshbot/warden.py` | `apps/mosh_bot/ships.py`, `apps/mosh_bot/ship_choices.py`, `apps/mosh_bot/crew.py` |
| Mothership ship economy | `moshbot/economy.py`, `moshbot/economy_content.py`, `moshbot/fittings.py`, `moshbot/bankruptcy.py`, `moshbot/resupply.py`, `moshbot/catalogue_economy.py`, `moshbot/schema/113_mosh_ship_economy.sql` | `apps/mosh_bot/ships.py`, `apps/mosh_bot/ship_choices.py` |
| Mothership ship combat | `moshbot/battle_content.py`, `moshbot/enemies.py`, `moshbot/engagements.py`, `moshbot/ship_checks.py`, `moshbot/ship_hits.py`, `moshbot/catalogue_battle.py`, `moshbot/schema/112_mosh_ship_combat.sql` | `apps/mosh_bot/ships.py`, `apps/mosh_bot/battle.py`, `apps/mosh_bot/ship_choices.py` |
| Mothership horror cards | `moshbot/horrors.py` | `apps/mosh_bot/horrors.py` |
| Mothership Death Saves | `moshbot/death.py`, `moshbot/schema/104_mosh_death_and_horrors.sql` | `apps/mosh_bot/death.py` |
| Mothership recovery, treatment, doses and survival | `moshbot/care_content.py`, `moshbot/care.py`, `moshbot/oxygen.py`, `moshbot/catalogue_care.py`, `moshbot/schema/102_mosh_care.sql` | `apps/mosh_bot/care.py`, `apps/mosh_bot/campaigns.py`, `apps/mosh_bot/crew.py` (receipts, roll controls and restart routing) |
| Mothership checks, Stress, Panic and Rest | `moshbot/rolls.py` (test and answer callbacks), `moshbot/roll_display.py` (dice and history lines), `moshbot/rules.py` | `apps/mosh_bot/commands.py` |
| Extended tests | `imbot/extended.py`, `imbot/schema/117_im_extended.sql`, `imbot/catalogue_extended.py` | `apps/im_bot/extended.py` |
| Combatant profiles and weapons | `imbot/card_profiles.py`, `imbot/schema/112_im_card_profiles.sql` | `apps/im_bot/combatants.py` |
| Imperium Maledictum Corruption | `imbot/corruption.py` (track and rows), `imbot/corruption_changes.py` (decisions), `imbot/corruption_content.py`, `imbot/catalogue_corruption.py`, `imbot/schema/113_im_corruption.sql` | `apps/im_bot/corruption.py` (exposure and follow-up buttons) |
| Sharing a draft in one channel | `engine/storage/builds.py` (binding, presser, and a sharing ended away from its card) | `engine/discord/open_build.py` (public card and live controls) |
| Returning to a campaign | `cocbot/campaigns/rejoin.py` | `apps/discord_bot/campaigns/rejoin.py` |
| Writing for a game that uses the shared journal | Use `engine/table/actions.py::run` for the transaction (its checks of who may write in `engine/table/authority.py`), `engine/table/action_lock.py` for the write lock and preview savepoint, `engine/table/action_preview.py` for callback terms and dependency checks, `engine/table/records.py` for inputs and outcomes, `engine/table/confirmation.py` for confirmation IDs, `engine/table/prompts.py` for a pending confirmation's stored terms and its Cancel, `engine/table/receipts.py` for a request's saved answer, `engine/table/contracts.py` and `engine/table/editor.py` for game callbacks, `engine/table/typed_box.py` for named numbers, `engine/table/ticks.py` for a list ticked several at a time (its bounds and what a press does) and `engine/table/journal.py` for test and event writes. | — |
| Guided drafts | `engine/table/steps.py` (ordered steps and inputs) | `engine/discord/steps.py` (navigation, review and restart), `engine/discord/step_layout.py` (host controls and overflow), `engine/discord/step_ticks.py` (grouped selections), `engine/discord/step_preview.py` (preview, leave controls and claims), `engine/discord/form_drafts.py` (private input recovery), `engine/discord/step_place.py` (destinations and compact addresses) |
| Sealed roll storage | `engine/schema/019_sealed.py` widens the visibility constraint. | — |
| Reading tests and contests | `engine/table/results.py` evaluates histories, checks comparisons and selects offers for a viewer. | — |
| Taking back consequences while a roll stays open | `engine/table/standing.py` finds the outstanding events, checks whether undo is safe and writes reversals. | — |
| Writing a set of checks | `engine/table/test_sets.py::run_set` groups readings, payments and contests. Both insert paths use `engine/table/shown_ids.py` for the reference printed on a roll. `cocbot/rolls/service.py` supplies eligibility and result callbacks. | — |
| Campaign records, roles and links | `engine/table/campaigns.py` (membership, selection, cast and whether a post can still act), `engine/storage/campaigns.py`, `engine/storage/channel_links.py` | `engine/discord/channels.py` |
| Shared number visibility | `engine/table/secrecy.py` (last disclosure and live updates) | — |
| Personal Influence | `imbot/standing.py` (sheet and test choices), `imbot/standing_data.py` (validation and backfill), `imbot/standing_changes.py` (editing and mission review), `imbot/catalogue_standing.py`, `imbot/schema/114_im_standing.sql` | `apps/im_bot/standing.py` (personal and GM suggestions) |
| Patron requests on a test | `imbot/influence.py` (version, preview, decision), `imbot/schema/110_im_influence_requests.sql`, `imbot/catalogue_influence.py` | `apps/im_bot/influence.py` (public controls and private review) |
| Imperium Maledictum character and party PDFs | `imbot/form_map.py`, `imbot/sheet_forms.py`, `imbot/character_pdf.py`, `imbot/pdf_import.py`, `imbot/party_pdf.py`, `imbot/catalogue_pdf.py` | `apps/im_bot/pdf.py` |
| Imperium Maledictum patrons | `imbot/patrons.py` (campaign draft, viewer and history), `imbot/patron_reveals.py` (private row IDs and party snapshots), `imbot/schema/109_im_patron_reveals.sql`, `imbot/patron_content.py`, `imbot/patron_pdf.py` (party and GM copies), `imbot/patron_form.py` (field map, helper calls and installation check), `imbot/patron_import.py` (preview and confirmation), `imbot/catalogue_patrons.py`, `imbot/schema/108_im_patrons.sql` | `apps/im_bot/patrons.py` (party and GM screens), `apps/im_bot/patron_delivery.py` (board updates and disclosure notices), `apps/im_bot/patron_card.py` (card projections), `apps/im_bot/patron_link.py` (from a cast sheet), `apps/im_bot/patron_upload.py` (private import controls) |
| Imperium Maledictum conditions and healing | `imbot/effect_content.py` (validation), `imbot/effects.py` (roll instructions), `imbot/care.py` (recovery and follow-up checks), `imbot/catalogue_effects.py` (words) | `apps/im_bot/care.py` (roll, hit and Wounds controls) |
| Imperium Maledictum campaigns | `imbot/campaigns.py` (eligibility, profile and review), `imbot/catalogue_campaigns.py` (words), `imbot/schema/107_im_campaigns.sql` | `apps/im_bot/campaigns.py` (groups, panel and recovery) |
| Running journal actions and reopening private sheets | `engine/text/neutral.py`, `engine/text/utility_words.py` (shared wording), `engine/text/box_text.py` (typed entry and retries), `engine/text/names.py` (tolerant name matching) | `engine/discord/interactions.py` (delivery and confirmation), `engine/discord/sheet_receipts.py` (public destination checks and fallback), `engine/discord/confirm.py` (confirmation before one screen action, plus controls, settled replies and private delivery shared with the decision post), `engine/discord/sheet_editor.py`, `engine/discord/sheet_fields.py`, `engine/discord/sheets.py` (screen controls, forms and edits), `engine/discord/sheet_viewer.py` (viewer access and page lookup), `engine/discord/sheet_navigation.py` (addresses and tabs), `engine/discord/sheet_questions.py` (confirmation terms and restart registration), `engine/discord/sections.py` (section rows, selections and controls), `engine/discord/sheet_list.py` (the viewer’s sheets and their actions), `engine/discord/sheet_page.py` (a page checked, and drawn as a card), `engine/discord/sheet_open.py` (a page opened from a command, by its tabs and after a restart), `engine/discord/picker.py` (host registration, search, navigation and saving), `engine/discord/pick_sources.py` (host and frame definitions), `engine/discord/pick_listing.py` (list and card checks, short codes and drawing controls), `engine/discord/pick_layout.py` (list filtering and page sizes), `engine/discord/pick_controls.py` (menus and page turns shared with embedded lists), `engine/discord/tick_menu.py` (a page of a list ticked several at a time: its menu and what it says about the ticks), `engine/discord/recovery.py` (old controls) |
| Showing journal tests and answering invitations | `engine/table/actions.py`, `engine/table/results.py` | `engine/discord/action_groups.py` (roll offers), `engine/discord/rolls.py` (commands, forms and press routing), `engine/discord/roll_options.py` (suggestions and option parsing), `engine/discord/roll_access.py` (who can answer and which sheet applies), `engine/discord/roll_posts.py` (sending, editing and private history), `engine/discord/roll_layout.py` (control rows, invitations and paging), `engine/discord/roll_address.py` (saving and resolving public message addresses), `engine/discord/roll_redraw.py` (redraw a roll in its original channel) |
| An attack, character options, kinds of answer and rulings, a follow-up for the player of a named record (`Offer.may` "named"), one change across two records | `engine/table/actions.py`, `engine/table/authority.py::follow_up`, `engine/table/journal.py::Journal.open_contest`, `engine/table/contracts.py::answer_with`, `engine/table/contracts.py::touches` | `engine/discord/attacks.py` (the attack flow and private options), `engine/discord/rolls.py` (starting the test and handling follow-ups), `engine/discord/action_groups.py::answer_control`, `engine/discord/roll_access.py::answerer` (who may answer) |
| Imperium Maledictum talents | `imbot/talents.py` (requirements, derived effects, roll reminders), `imbot/talent_content.py` (catalogue validation), `imbot/talent_changes.py` (taking, using and removing), `imbot/schema/103_im_talents.sql` | `imbot/talent_sheet.py` (page, section and picker), `imbot/catalogue_talents.py` (words) |
| Imperium Maledictum | `imbot/game.py`, `imbot/content.py`, `imbot/rules.py`, `imbot/history.py`, `imbot/wounds.py` (wound arithmetic), `imbot/wound_changes.py` (damage, Critical Wounds, conditions, Fumbles), `imbot/wound_text.py` (what the table reads about them), `imbot/attacks.py` (the attack's arithmetic), `imbot/attack_content.py` (cover, enemy roles, the traits an attack applies), `imbot/attack_changes.py` (the attack test with what it fires, the target's answer, a Fumble), `imbot/attack_apply.py` (the pending result and its Apply), `imbot/attack_records.py` (an attack as the journal holds it, read only), `imbot/attack_text.py` (the attack's result, from the journal), `imbot/combatants.py` (combatant cards), `imbot/catalogue_attacks.py` (their text), `imbot/gear.py` (weapon profile, armour by location, encumbrance), `imbot/gear_content.py` (the armoury lists), `imbot/gear_sheet.py` (the Weapons, Armour and Gear pages and the lists the picker offers), `imbot/gear_changes.py` (gear writes), `imbot/gear_forms.py` (reading what is typed into a gear form) | `apps/im_bot/__init__.py`, `apps/im_bot/main.py` (launcher), `apps/im_bot/commands.py` (commands and suggestions) |
| Imperium Maledictum guided creation | `imbot/creation.py` (options and saved progress), `imbot/creation_changes.py` (writes), `imbot/creation_content.py` (tables), `imbot/schema/105_im_creation.sql`, `imbot/details.py` (personal details and review), `imbot/detail_content.py` (private data), `imbot/outfitting.py` (kits and shopping), `imbot/starting_xp.py` (purchase previews and Redo), `imbot/schema/106_im_details.sql` | `apps/im_bot/commands.py::register` |
| Imperium Maledictum experience | `imbot/advancement.py` (prices and limits), `imbot/experience.py` (quotes and journal), `imbot/xp_sheet.py` (balances, form and log), `imbot/talents.py::purchase` and `imbot/talent_changes.py::buy` (a talent bought with XP in play, and `give_back` for its Take back), `imbot/talent_purchases.py` (read only: the taking each purchase added and what blocks its Take back), `imbot/schema/104_im_advancement.sql` | `apps/im_bot/commands.py::xp_commands`, `imbot/talent_sheet.py` (the XP log's talent list and card), `imbot/catalogue_experience.py` (words) |
| Engine package initializers | `engine/__init__.py`, `engine/rolling/__init__.py`, `engine/storage/__init__.py`, `engine/text/__init__.py`, `engine/table/__init__.py` | `engine/discord/__init__.py` |
| Discord callbacks and sheet changes by game | | `engine/discord/registry.py` |
| Universal launcher and per-game startup | | `apps/universal/__init__.py`, `apps/universal/main.py`, `engine/discord/universal.py` |
| Server enablement and legacy controls | `engine/storage/bot_store.py` | |
| Server settings and disable confirmations | | `engine/discord/bot_admin.py` |
| Publishing each server's commands | | `engine/discord/publication.py` |
| Routing controls and finding a game's command | | `engine/discord/routing.py` |
| Choosing a channel's game for a shared command | | `engine/discord/resolver.py` |
| Private answers before a game is selected | | `engine/discord/game_free.py` |
| Keeping scheduled interaction tasks alive | | `engine/discord/tasks.py` |
| Building each game's commands and selecting the commands for a server | | `engine/discord/command_sets.py` |
| Combining shared command declarations and checking Discord limits | | `engine/discord/merged.py` |
| Database generation and posted controls | `engine/storage/generation.py` | `engine/discord/controls.py` |
| Rolling dice | `engine/rolling/dice.py` (throws), `engine/rolling/expression.py` (sums), `cocbot/campaigns/checks.py::dice_terms` and `cocbot/characters/sheet_values.py::damage_bonus_of` (the investigator’s dice) | `engine/discord/roll_command.py` (`/roll`) |
| Rolling a check | `cocbot/mechanics/check_dice.py` (bonus and penalty dice), `cocbot/mechanics/checks.py` (success levels), `cocbot/rolls/push.py`, `cocbot/rolls/offers.py`, `cocbot/ui/roll_text.py`, `cocbot/rolls/check_run.py`, `cocbot/campaigns/checks.py`, `cocbot/characters/check_target.py`, `cocbot/skill_names.py`, `cocbot/rolls/service.py`, `cocbot/rolls/outcome.py`, `cocbot/pulp/roll_talents.py` (records and choices), `cocbot/pulp/roll_talent_service.py` (check and apply), `cocbot/ui/roll_talent_text.py` | `apps/discord_bot/play/rolls/check_command.py` (`/check`), `apps/discord_bot/play/rolls/deadlines.py` (restart timers), `apps/discord_bot/posts/option_labels.py` (autocomplete labels), `apps/discord_bot/play/rolls/check_subjects.py` (shared with `/keeper party`), `apps/discord_bot/play/rolls/keeper_pick_views.py`, `apps/discord_bot/play/rolls/check_post.py`, `apps/discord_bot/play/rolls/roll_views.py`, `apps/discord_bot/play/rolls/offer_posts.py`, `apps/discord_bot/play/rolls/push_delivery.py` (finishing a saved Push), `apps/discord_bot/play/rolls/luck_offers.py` (prices and receipts for checks, contests and sets), `engine/discord/replies.py`, `apps/discord_bot/play/rolls/check_embed.py`, `apps/discord_bot/play/rolls/after_roll.py`, `apps/discord_bot/play/rolls/failed_casting.py`, `apps/discord_bot/play/rolls/roll_actions.py`, `apps/discord_bot/play/rolls/followup_checks.py`, `apps/discord_bot/play/rolls/judged_undo.py`, `apps/discord_bot/play/rolls/psychic_costs.py` |
| Opposed checks | `cocbot/rolls/opposed.py` | `engine/discord/contests.py`, `apps/discord_bot/play/rolls/contest.py`, `apps/discord_bot/play/rolls/comparisons.py` |
| Improvement and development | `cocbot/rolls/improvement.py` | `apps/discord_bot/play/rolls/improvement_views.py`, `apps/discord_bot/play/rolls/tick_posts.py` (manual ticks on public posts) |
| Roll history | `cocbot/rolls/service.py`, `cocbot/ui/roll_text.py` | `engine/discord/rolls.py` (history command), `engine/discord/roll_posts.py` (recent rolls and private copies), `engine/discord/roll_layout.py` (controls and notices), `apps/discord_bot/recovery/roll_controls.py`, `cocbot/rolls/history.py` (`/rolls`) |
| A fight | `cocbot/combat.py`, `cocbot/combat_hits.py`, `cocbot/combat_fire.py`, `cocbot/combat_attacks.py`, `cocbot/combat_damage.py`, `cocbot/combat_apply.py`, `cocbot/damage_offers.py`, `cocbot/combat_sets.py`, `cocbot/combat_pick.py`, `cocbot/combat_ammo.py`, `cocbot/combat_luck.py`, `cocbot/ui/weapon_card.py` (the weapons list's entries and card) | `apps/discord_bot/play/combat/combat_result.py`, `apps/discord_bot/play/combat/damage_views.py`, `apps/discord_bot/play/combat/shot_sets.py`, `apps/discord_bot/play/combat/combat_views.py`, `apps/discord_bot/play/combat/damage_offers.py` (Apply and Armour), `apps/discord_bot/play/combat/apply_views.py`, `apps/discord_bot/play/combat/damage_text.py`, `apps/discord_bot/play/combat/weapon_pick_views.py`, `apps/discord_bot/play/combat/fumbles.py`, `apps/discord_bot/play/combat/talent_run_controls.py`, `apps/discord_bot/play/combat/pulp_tough_guy.py`, `apps/discord_bot/play/combat/soak_views.py`, `apps/discord_bot/play/combat/ammo_views.py`, `apps/discord_bot/play/combat/appearance.py`, `apps/discord_bot/play/combat/combat_luck_views.py` |
| Player and Keeper adjustments | `cocbot/campaigns/quick_adjust.py` | `apps/discord_bot/keeper/adjust_commands.py`, `apps/discord_bot/keeper/magic_point_shortfall.py`, `apps/discord_bot/play/wounds/adjust_post.py` |
| Wounds and healing | `cocbot/campaigns/hits.py`, `cocbot/campaigns/wounds.py`, `cocbot/pulp/states.py`, `cocbot/pulp/states_std.py`, `cocbot/pulp/con_checks.py`, `cocbot/pulp/condition_text.py`, `cocbot/ui/wound_text.py` | `apps/discord_bot/play/wounds/adjust_post.py` (adjustments and follow-up buttons), `apps/discord_bot/play/wounds/wound_views.py`, `apps/discord_bot/play/wounds/rest_recovery_views.py` (daily rest and weekly recovery), `apps/discord_bot/play/wounds/zero_hit.py`, `apps/discord_bot/play/wounds/wound_followups.py`, `apps/discord_bot/play/wounds/heal_views.py`, `apps/discord_bot/play/wounds/wake_views.py`, `apps/discord_bot/play/wounds/fatal_first_aid.py`, `apps/discord_bot/play/once_views.py`, `apps/discord_bot/play/wounds/hit_resistance.py` |
| Sanity | `cocbot/campaigns/sanity_loss.py`, `cocbot/campaigns/sanity_day.py` (daily loss and insanity), `cocbot/campaigns/sanity_int.py` (INT rolls), `cocbot/campaigns/sanity_revert.py` (reverts and reductions), `cocbot/campaigns/sanity_mythos.py` (Mythos awards), `cocbot/campaigns/sanity_bouts.py` (bout buttons and rolls) | `apps/discord_bot/play/sanity/sanity_loss_views.py`, `apps/discord_bot/play/sanity/bout_gate.py` (bout before a loss), `apps/discord_bot/play/sanity/sanity_reduce_views.py` (Reduce with Luck), `apps/discord_bot/play/sanity/sanity_day_views.py`, `apps/discord_bot/play/sanity/sanity_news.py` (loss and Mythos text), `apps/discord_bot/play/sanity/game_day_views.py` (new day and insanity recovery), `apps/discord_bot/play/sanity/bout_roll.py`, `apps/discord_bot/play/sanity/insane_talent_draw.py`, `apps/discord_bot/play/sanity/belief_views.py`, `apps/discord_bot/play/sanity/psychoanalysis_views.py`, `apps/discord_bot/play/sanity/pulp_amnesia.py` |
| Creating an investigator | `cocbot/characters/errors.py` (name conflicts, age and unspent points), `cocbot/occupations/catalogue.py::occupation_name`, `cocbot/characters/service.py` (investigator edits), `cocbot/characters/draft_rules.py` (validation, limits and ruleset switches), `cocbot/characters/import_values.py` (the import write context), `cocbot/characters/characteristics.py`, `cocbot/occupations/choices.py`, `cocbot/occupations/allocation.py`, `cocbot/occupations/rules.py` (budgets, choices and creation checks), `cocbot/occupations/point_batches.py` (occupation and archetype point changes), `cocbot/occupations/service.py`, `cocbot/occupations/creation_steps.py` (the order of the steps, where a draft resumes and why, the ways back), `cocbot/sheet/review.py` (what Review lists, in which order, and where each fix goes), `cocbot/pulp/hero_creation.py` (archetypes and creation talents), `cocbot/pulp/talents.py` (choices) | `apps/discord_bot/sheet/editor.py`, `apps/discord_bot/creation/creation_views.py`, `apps/discord_bot/creation/places.py` (private navigation), `apps/discord_bot/creation/occupation_views.py`, `apps/discord_bot/creation/choices_form.py`, `apps/discord_bot/creation/choices_views.py`, `apps/discord_bot/creation/skill_picker_views.py`, `apps/discord_bot/creation/specialization_views.py`, `apps/discord_bot/creation/allocation_views.py`, `apps/discord_bot/creation/point_forms.py`, `apps/discord_bot/creation/pulp_creation_views.py`, `apps/discord_bot/creation/pulp_steps.py` (Archetype and Talents screens), `apps/discord_bot/creation/pulp_options.py` (options and ruleset screens), `apps/discord_bot/creation/points_views.py`, `apps/discord_bot/creation/points_box.py` (fill, parse, preview and save point boxes), `apps/discord_bot/creation/review_views.py`, `apps/discord_bot/creation/age_views.py`, `apps/discord_bot/creation/arrange_views.py`, `apps/discord_bot/creation/arrangement_requests.py` (approval and withdrawal), `apps/discord_bot/creation/campaign_choice_views.py`, `apps/discord_bot/creation/characteristic_views.py`, `apps/discord_bot/creation/characteristic_methods.py`, `apps/discord_bot/creation/creation_display.py`, `apps/discord_bot/creation/experience_views.py`, `apps/discord_bot/creation/package_decisions.py`, `apps/discord_bot/creation/pulp_talent_choice.py` |
| The sheet | `cocbot/sheet/editor.py` (eligibility and writes), `cocbot/ui/editor.py` (notices), `cocbot/sheet/sections.py` (row values, forms and changes), `cocbot/characters/collection.py` (ownership and selection), `cocbot/characters/acting.py` (personal investigator for play and sheets), `cocbot/ui/sheet_text.py`, `cocbot/characters/sheet_values.py` (reading), `cocbot/characters/skill_bases.py`, `cocbot/characters/sheet_edit.py` (writing), `cocbot/characters/sheet_log.py` (History), `cocbot/export/sheet_pdf.py`, `cocbot/export/pdf_layout.py`, `cocbot/export/sheet_import.py`, `cocbot/export/import_fields.py`, `cocbot/export/import_draft.py` | `apps/discord_bot/sheet/editor.py` (the editor), `apps/discord_bot/sheet/sheet_view.py` (the list entries, the pages the shared sheet draws, the Keeper's read-only view), `apps/discord_bot/sheet/editor_fields.py` (form declarations), `apps/discord_bot/sheet/sheet_pdf_command.py`, `apps/discord_bot/play/draft_pick.py`, `apps/discord_bot/sheet/characters_cog.py`, `apps/discord_bot/sheet/sheet_import_command.py`, `apps/discord_bot/sheet/weapon_list_views.py` (the weapons section's picker and Reload) |
| The Keeper Console | `cocbot/campaigns/roster.py` (conditions), `cocbot/campaigns/waiting.py` (Waiting on you), `cocbot/campaigns/changes.py` (adjustments), `cocbot/campaigns/records.py` (events and resources), `cocbot/campaigns/service.py` (History and reverts), `cocbot/db/history.py`, `engine/storage/history.py`, `engine/rolling/adjust.py`, `cocbot/ui/keeper_text.py`, `cocbot/ui/pulp_text.py` | `apps/discord_bot/keeper/keeper_cog.py` (`/keeper`), `apps/discord_bot/keeper/change_options.py`, `apps/discord_bot/keeper/roster_views.py` (roster and join requests), `apps/discord_bot/keeper/keeper_views.py` (detail and forms), `engine/discord/history.py` (History pages and undo), `apps/discord_bot/keeper/history_posts.py` (event lines and consequences), `apps/discord_bot/keeper/history_notes.py` (private reminders), `apps/discord_bot/keeper/console_panels.py` (shared panels), `engine/discord/waiting.py` (waiting list and ranges), `apps/discord_bot/recovery/console_recovery.py` (pending confirmations), `apps/discord_bot/campaigns/campaign_context.py` (choose the campaign and investigator for a sheet, PDF or concealed check), `apps/discord_bot/keeper/sheet_and_check.py`, `apps/discord_bot/keeper/party_views.py` (private party readout and forms), `apps/discord_bot/keeper/party_repeat.py` (repeat publication), `apps/discord_bot/keeper/party_prompts.py` (public rolls and awards), `apps/discord_bot/keeper/party_status.py` (prompt progress and receipts) |
| Campaign screens | `engine/table/campaign_terms.py` (membership, pending requests and saved terms), `engine/table/campaign_actions.py` (membership_scope, review, answering), `moshbot/game.py` (bindings and Commands.recent_cast_rolls) | `engine/discord/campaign_commands.py` (selection, autocomplete and command bodies), `engine/discord/campaign_confirmations.py` (leave, remove and end), `engine/discord/campaign_requests.py` (add_menu, reopen, join review and denial), `engine/discord/campaign_screen.py` (hooks), `apps/discord_bot/keeper/campaign_hooks.py` (investigators, warnings, text keys and old confirmations) |
| Campaigns | `engine/table/roster.py` (membership, links and versioned settings), `engine/table/lifecycle.py` (rename and archive), `engine/table/campaign_actions.py` (journal requests), `engine/table/campaign_events.py` (shared History kinds), `cocbot/campaigns/journal.py` (action data and scope), `cocbot/campaigns/membership.py` (participant values), `cocbot/campaigns/roster.py` (sheet checks, conditions and rule profiles), `cocbot/campaigns/rules.py`, `engine/text/variant_text.py`, `cocbot/event_kinds.py` | `apps/discord_bot/campaigns/campaign_cog.py` (`/campaign`), `apps/discord_bot/campaigns/campaign_context.py` (shared with `/keeper`), `apps/discord_bot/campaigns/join_views.py` (join offers after Finish), `engine/discord/post_views.py::announce`, `engine/discord/channels.py::gm_mention` |
| Pulp table actions | `cocbot/pulp/table_results.py`, `cocbot/pulp/table_changes.py`, `cocbot/pulp/hit_choices.py`, `cocbot/pulp/talents.py`, `cocbot/pulp/luck_preview.py` (costs and refusals), `cocbot/pulp/service.py` (actions and recovery), `cocbot/pulp/rules.py`, `cocbot/ui/talent_text.py`, `cocbot/ui/luck_text.py`, `cocbot/ui/table_text.py`, `cocbot/ui/pulp_text.py` (reference) | `apps/discord_bot/play/luck/pulp_cog.py`, `apps/discord_bot/play/luck/pulp_views.py`, `apps/discord_bot/play/sanity/table_targets.py`, `apps/discord_bot/play/sanity/table_views.py`, `apps/discord_bot/play/sanity/table_legacy.py` |
| Which game runs | `engine/game.py` (description type), `cocbot/coc.py` (Call of Cthulhu), `cocbot/__init__.py` (first installation and offer), `engine/launch.py` (selection, reserved names, account and file checks), `engine/text/i18n.py`, `engine/text/preferences.py` (locale), `cocbot/db/repo_skill_defs.py` (skill names), `engine/config.py` | `apps/discord_bot/__init__.py` (offer), `apps/discord_bot/main.py` (entry point), `apps/discord_bot/coc_commands.py` (free commands and ready callbacks), `engine/discord/language.py` (`/language`, for a game with two or more languages) |
| Help and bug reports | `engine/table/reports.py` (journal desk, private context and shareable file), `cocbot/bug_reports.py` (the stored report, the operator's snapshot and the shareable file), `cocbot/report_context.py` (what the reporter's file shows), `engine/table/contracts.py::Ticket` (what a game stores), `cocbot/help_situation.py` and `imbot/help_situation.py` (what each game's `/help` starting card is chosen from) | `engine/discord/help.py` (`/help`: the starting card and topics a game declares, paging, Back and restart), `engine/discord/report.py` (`/report`; the bot's version from `engine/version.py`), `apps/discord_bot/coc_commands.py::help_page`, `apps/im_bot/commands.py::guide` |
| Commands and startup | `engine/storage/connection.py`, `engine/storage/migrate.py`, `engine/bootstrap.py`, `cocbot/occupations/catalogue.py`, `engine/errors.py` | `engine/discord/bot.py`, `engine/discord/dns.py` (HTTP address refresh), `engine/discord/response_watch.py`, offline launch in `tests/startup_game.py` and `tests/test_game_startup.py` |
| Recording and announcing sheet changes | `engine/storage/requests.py` (interaction context and pruning), `cocbot/db/sheet_outbox.py` (recorder), `cocbot/ui/sheet_changes.py` (lines) | `engine/discord/announcer.py` (interaction delivery and outbox sweep), `engine/discord/sheet_receipts.py` (receipts, change lines, outbox marking and public link checks) |
| Archiving and moving sheets | `engine/table/housekeeping.py`, `engine/table/recovery.py`, `engine/table/attack_prompts.py`, `engine/text/housekeeping.py`, `engine/table/transfer.py` | `engine/discord/transfer.py` |
| Persistent questions | `engine/storage/questions.py`, `cocbot/db/question_records.py`, `cocbot/campaigns/questions.py` | `engine/discord/decision_posts.py` (delivery and edits), `engine/discord/decision_types.py` (stored questions, choices and game callbacks), `engine/discord/decisions.py` (registration, controls, answers under the lock and restart handling), `apps/discord_bot/posts/questions.py` |
| Who may press | `engine/table/audience.py` (the vocabulary and the check; who may see a sheet), `engine/text/refusals.py` (the words of every refusal) | `engine/discord/replies.py` (`admit` and `refuse`) |
| Posting and shared controls | `cocbot/campaigns/questions.py`, `engine/text/post_text.py` (splitting, escaping and reasons), `engine/table/console_text.py` (mentions and waiting entries), `engine/table/waiting_feed.py` (roll and event reminders), `engine/storage/one_tx.py` | `engine/discord/announcer.py` (interaction wrappers and post delivery), `engine/discord/notifications.py` (recipients per part and retry protection), `engine/discord/sheet_receipts.py` (receipts, channel checks and public sends), `engine/discord/delivery.py` (what a press showed), `engine/discord/menu_reset.py` (a menu drawn again after a pick that left its message as it was), `engine/text/limits.py` (Discord's limits: fitting text, paging), `engine/discord/limits.py` (checking a payload against them), `engine/discord/cards.py` (a roll's card), `engine/discord/post_views.py`, `apps/discord_bot/posts/panels.py`, `apps/discord_bot/posts/questions.py`, `apps/discord_bot/posts/waiting.py` (new requests for the primary Keeper), `engine/discord/screen_tags.py`, `apps/discord_bot/play/post_gate.py`, `apps/discord_bot/play/once_views.py` |
| After a restart | `cocbot/campaigns/questions.py` | `apps/discord_bot/recovery/dead_buttons.py`, `apps/discord_bot/recovery/private_buttons.py` (Join and Cancel), `apps/discord_bot/recovery/closed_controls.py` (answered draft, Join and payment prompts), `apps/discord_bot/recovery/question_recovery.py`, `apps/discord_bot/recovery/step_questions.py` (pending creation decisions), `apps/discord_bot/recovery/roll_question_recovery.py`, `apps/discord_bot/recovery/screen_recovery.py`, `apps/discord_bot/recovery/sheet_ids.py` (older sheet pages), `apps/discord_bot/recovery/play_control_recovery.py`, `apps/discord_bot/recovery/talent_recovery.py`, `apps/discord_bot/recovery/contest_ids.py`, `apps/discord_bot/recovery/console_recovery.py` |
| Package initializers | — | `apps/discord_bot/__init__.py`, `apps/discord_bot/campaigns/__init__.py`, `apps/discord_bot/creation/__init__.py`, `apps/discord_bot/keeper/__init__.py`, `apps/discord_bot/play/__init__.py`, `apps/discord_bot/play/combat/__init__.py`, `apps/discord_bot/play/luck/__init__.py`, `apps/discord_bot/play/rolls/__init__.py`, `apps/discord_bot/play/sanity/__init__.py`, `apps/discord_bot/play/wounds/__init__.py`, `apps/discord_bot/posts/__init__.py`, `apps/discord_bot/recovery/__init__.py`, `apps/discord_bot/sheet/__init__.py` |

Every command, its handler and its service: [docs/code/commands.md](docs/code/commands.md).
One check followed from the command to its buttons and back: [docs/code/a-check.md](docs/code/a-check.md).

For a major wound, start with `states_std` for standard 7e, then `combat_views.applied_post`,
`adjust_post.post_content` and `wound_views.std_view` for the three posts. On the Keeper Console,
leave one slot on row 2 for the waiting range button, row 3 for the Dismiss menu and one slot on
row 4 for Undo. Tag the host before attaching the list so its controls keep their own addresses.
Only `engine/storage/waiting_hidden.py` writes personal dismissal preferences.

### Adding a creation step

1. Check `STEPS` and `CreationService.next_step` in `cocbot/occupations/service.py`, and the order, names,
   resume and redirects in `cocbot/occupations/creation_steps.py` (`ROW`, `PULP_ORDER`, `TITLES`, `heading`,
   `pulp_next_step`, `step_to_draw`, `WHY`). For Pulp, check `PULP_STEPS` in `pulp_creation_views`.
2. Wire `creation_views.render_step` and `UNSAVED`. Row 4 already has five standard
   buttons including Sheet. `StepView.navigation` puts the Age link in the last free row above them.
3. Check `cocbot/sheet/review.py::findings` and `cocbot/sheet/review.py::resume`. Add an `editor` entry if the editor opens the step.
4. Append stable codes in `apps/discord_bot/creation/places.py`. Check `apps/discord_bot/creation/places.py::tag_step`,
   `apps/discord_bot/recovery/screen_recovery.py::_step` and `apps/discord_bot/recovery/step_questions.py::present`.
   Run `tests/test_questions.py`.
   Exempt a view only for navigation or forwarding. Decisions that change play need a stored question.

## The pages for changing the code

- [docs/code/commands.md](docs/code/commands.md): every slash command, where it is registered,
  the handler, the service and the test file.
- [docs/code/a-check.md](docs/code/a-check.md): one `/check` from the command to the post and back.
- [docs/code/writes.md](docs/code/writes.md): who may write hit points, magic points, Sanity,
  Luck, conditions, roll verdicts, questions and the sheet outbox, the tests that enforce it, and
  where transactions begin and end.
- [docs/code/restart.md](docs/code/restart.md): what survives a restart, and the checklist for
  adding a button.
- [docs/code/stored-names.md](docs/code/stored-names.md): names written to the database or to
  Discord, which must never be renamed.
- [docs/code/text-keys.md](docs/code/text-keys.md): the text catalogue and an index of its key
  families.
- [docs/code/release.md](docs/code/release.md): shipping a change to the live bot.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the data model and the design decisions.

## Tests

Import the shared Discord responses, followups, interactions and form helpers from `tests.fakes`.
They live in `tests/fakes.py`. Keep each fixture's player and channel IDs local to that fixture.

Run `python -m pytest -q` from the project's virtual environment. The suite ends with its wall
time against a budget (`BUDGET_SECONDS` in `tests/conftest.py`) and its slowest test files.
Over budget means tests to cut or set-up to share. Tests get a database from
`tests/helpers.py::fresh_db`, which copies one bootstrapped database. While you work, run the
test files your change touches; run the whole suite once per batch, before a push.
`tests/test_docs.py` runs `tools/docs_check.py`, which checks that every link, backticked
path and `file.py::name` in the docs exists: when you move or rename code, it names the
pages to fix.

When to write a test at all, and when to delete one: [AGENTS.md](AGENTS.md), "Pace and tests".

`tests/test_event_kinds.py::test_luck_actions_have_history_kinds` checks every call under
`cocbot/` and `engine/` to a method named `_apply` or `_run`, or to `pulp_change_in_tx`, regardless of receiver.
Pass a string literal from `PULP_LUCK` as the positional or keyword `kind`, including when
using `partial`. Healing has its own History entry. List calls that forward a checked kind
in `LUCK_EXEMPTIONS` with the file, enclosing function and reason. Rename unrelated
methods or list the calls there.

## The replay

The replay plays about 2,500 scripted table sequences through an offline Discord client with
seeded dice and a fixed clock: hits, questions, rolls, creation, sheet editing, joining, the PDF
exchange, and a restart cut into every kind of sequence. It records what the table would see
and what the database holds.

- `python tools/replay/replay.py <source dir> <output file>` records one tree of the code
  (about 150 seconds). Two runs of the same code give byte-identical files.
- `python tools/replay/diff.py a b` checks the exact recording. Both it and
  `python tools/replay/cmp_tables.py a b` reject missing, duplicate or out-of-order steps
  and scenarios. The latter checks stored state. Repeat `--allow table.column` to permit
  specific value changes and see their counts. Unused allowances, wildcards,
  row additions and removals still fail.
- Recordings go in the git-ignored `.replay/` folder. Never commit one.
- A refactoring must leave the recording identical. A behaviour change must explain every
  difference.

The [move to the journal](docs/code/release.md) retires old controls. Test that switch
with the copier and `tests/test_control_generation.py`. For changes within one database
lineage that affect a posted control, run
`python tools/cross_version.py <old dir> <new dir> [--out file]` with the previous release and
the candidate. It saves posts and databases offline, preserves the IDs exactly as posted,
reopens them in a fresh candidate process,
and checks decisions and repeated presses against uninterrupted play. For random-id controls,
it compares replies and post edits with a restart of the previous release. Exit 1 names failing
sequences. Use `--out .replay/upgrade.json` to inspect the replies and final state.

## Moving code

Keep Python files under `apps/discord_bot/`, `cocbot/` and `engine/` at 700 lines or fewer, except for the text
catalogue in `cocbot/catalogue.py`. Split larger files by subject.
`tests/test_layers.py` enforces the limit and checks that the table above names every engine and
Discord file. `LARGE` in `tools/packages.py` sets an individual ceiling for
a Discord file still above the limit.

For whole modules, run `python tools/rehome.py MANIFEST --json plan.json` from the checkout
with only `old/path.py -> new/path.py` lines. Keep a BEFORE copy and its command tree and replay.
Inspect the plan and the strings listed for hand review, then repeat with `--apply` and run the
printed checks. Keep definition moves and splits separate.

After any change under `tools/`, run `python tools/selfcheck.py`. It checks good and
broken examples, then rechecks earlier moves from Git. Use `--quick` for examples alone.

- `python tools/patch_targets.py DIR` checks module names patched in tests and tools.
  Inspect dynamic and bulk targets and verify that each test exercises the intended lookup.
  The patched module must read the name as a global. Reading it through another module
  or importing it inside a function elsewhere does not count. Each line in
  `tools/patch_targets_allowed.txt` excuses one patch site without a global read.
  Unused entries fail the check.
- `python tools/layers.py DIR` measures imports against the intended order in
  `tools/packages.py`. Drop each mapping when the destination folder supplies it.
  `--check` rejects new and stale exceptions. Use `--check --manifest MANIFEST`
  with the same declarations as the move checker to see matching renames as moved.
  The importer and the target must each stay in their original package.
  `--write-allowed` regenerates `tools/layers_allowed.txt`. Review the diff and
  keep only removals and verified moves.
- `python tools/imports.py DIR --json graph.json` lists imports by name, cycles and conflicts to inspect before lifting an import.
  A top-level cycle exits 1.
- `python tools/lift_imports.py DIR --json plan.json` explains each local import by name. Add `--apply` to move the safe names.
  - A name leaves a function only if every local binding of it goes. The tool also keeps imports
    to preserve restart lookups, keep a comment with its import or avoid leaving a suite empty.
- `python tools/moved.py BEFORE AFTER MANIFEST` checks definitions and name bindings against the declared moves.
  - The checker follows each local name through the declared moves. Changing the source, moving
    an import within its suite, or splitting or merging statements leaves the import local.
    An import moved within its suite must still come before every use of its name.
    Keep the same objects in the same order in each branch. Removing only some imports of one
    name from a function fails.
  - For a lifted import, the same name must resolve to the same stable object at the top of the file.
    The checker examines both trees. It shares module resolution and the reading of patches with
    the lifter. Use `--json lifts.json` for accepted lifts, including redundant imports removed.
    Omit the manifest for lifts alone.
  - Keep imports inside try and type guards. The checker allows a declared move out of a try
    catching only project exceptions if another moved name already loads both the old and new
    modules at the top of the respective files. Review each reported site and handler class.
    The other lift checks still apply.
  - Declare class members only for definitions in the class body. After a transfer between
    classes, every unresolved call is a difference. Read these by hand, including calls on
    unrelated receivers with the same method name. An instance attribute rename cannot be declared.
  - Review each printed string constant changed by a whole-module rename.
  - Run `python tools/cold_start.py DIR` after every lift. The checker rejects direct third-party
    lifts outside Discord. It cannot prove safe start-up order, availability of indirect optional
    dependencies or absence of indirect writes. Check the reported write sites by hand.
  - In AFTER, project imports (even unused or local ones) and module attribute uses must resolve to existing modules or bindings.
  - When a definition enters or leaves a module, it may switch between `Alias.name` and `name` if both resolve to that module's own unshadowed definition. Check each listed rewrite.
  - At definition time, including defaults, decorators, annotations and class bodies, the bare name must be bound exactly once.
  - Generic type parameters shadow module names in their scope.
  - Keep the original spelling for moves involving `apps/discord_bot/main.py` or `scripts/`. Running as `__main__` can create separate globals.
  - A moved name may leave the source's existing `__all__` or join the destination's. A declared removal (`-`) may drop just its own entry. Keep all other entries in order and ensure every entry resolves.
  - Use `+ path.py::name` or `- path.py::name` for a new or gone definition or module assignment. Review the printed source and any logger changes.
  - Declare a matching `-` and `+` name as a move. If the two definitions are unrelated, end both lines with `distinct`.
  - Use `~ path.py::module docstring` or `~ path.py::Outer.method docstring` with the BEFORE name (including nested functions). Review both texts. The docstring must change, appear or disappear. All other syntax and binding checks still apply.
  - Never use `~` on a `.command` or `app_commands.context_menu` callback. Discord uses its docstring for the command description.
- `python tools/catalogue_same.py BEFORE AFTER` compares both languages and the other catalogue data.
- `python tools/cold_start.py DIR --json commands.json` checks fresh imports and restart lookups and records the offline command tree.

A move lands with an identical replay, exit 0 from `moved.py` with its manifest, a passing
`catalogue_same.py` and an unchanged command tree. Compare the two command files with an ordinary diff.

Review these by hand on every move. The tools can miss them.

- Search for strings that name code, including test targets like `patch("module.name")`,
  `getattr(module, "name")` and comparisons with `__name__`.
- Live values can build text keys outside the families in [docs/code/text-keys.md](docs/code/text-keys.md).
  For every key rename, run the replay and search the new tree for the old key.
- Check import order effects beyond what importing each module first can reveal.
- Keep star imports out. The tools cannot tell which names they bind.

## Conventions for new code

For a new journal game, follow [Adding a game](docs/adding-a-game.md#5-how-a-game-plugs-into-the-existing-setup).
Use the shared sheet writers’ helpers in the table above and `engine/table/contracts.py::revise`
after a sheet change. Keep the proof adapter small with `tools/proof/journal_adapter.py` and
`tools/proof/journal_facts.py`.

These apply to new code. Existing names are not renamed wholesale.

- **Names say what a thing does.** Modules, functions and text keys are named for what they do,
  never for the piece of work that added them: no `fx18`, `b16`, `_next`, `_old`.
- **Text keys.** Put new text in `cocbot/catalogue.py`. For existing command and control text, English check
  labels, game data and error fallbacks, see [text outside the catalogue](docs/code/text-keys.md#text-outside-the-catalogue).
  A new key is
  `<moment>_<what>` (for example `sanity_loss_title`), with the English and the Chinese side by
  side. Existing text keys are frozen, as is every stored name:
  [docs/code/stored-names.md](docs/code/stored-names.md) and
  [docs/code/text-keys.md](docs/code/text-keys.md).
- **Put new imports at the top.** Older local imports can be unmarked. Keep one local only to break a cycle, guard an optional or
  type-only dependency, defer expensive work or registration, preserve a late lookup of a mutable
  or patched name, or avoid a binding conflict. Add a short comment saying why unless
  `tools/imports.py` reports the cycle.
- **Keep game code out of `engine/`.** Use generic names such as `gm`, `character`, `variant`
  and `test` for a roll against a number.
  Supply game-specific lookups through `engine/game.py::Game`. Keep references to game modules
  in the game's description. `cocbot` never imports `apps`, `discord` or `engine.discord`.
- **Discord package order.** Import from the same package or an earlier one in `tools/packages.py`.
  For an exception, import only the names needed as the first statement of the function or branch
  that needs it. Record the reason below. The list matches `tools/layers_allowed.txt`.
  - `campaigns.rejoin -> discord.play` asks a returning investigator's play questions again.
  - `creation.arrange_views -> discord.sheet` returns to the editor on Save or Back.
  - `creation.campaign_choice_views -> discord.sheet` returns to the editor on Back, including when Pulp options no longer apply.
  - `creation.characteristic_methods -> discord.sheet` redraws the editor after preview, Save or Back.
  - `creation.characteristic_views -> discord.sheet` opens the sheet forms and checks the overwrite warning before rolling.
  - `creation.creation_views -> discord.sheet` opens the editor from the step menu.
  - `creation.pulp_creation_views -> discord.sheet` returns to the editor from Pulp options or a ruleset choice.
  - `creation.review_views -> discord.sheet` opens the editor after Finish and the relevant sheet form or page for a fix.
  - `keeper.keeper_views -> discord.recovery` reopens the pending decision when an old Adjust form is submitted again.
  - `play.sanity.insane_talent_draw -> discord.recovery` reopens the saved Add decision for a previous talent draw.
  - `posts.panels -> discord.sheet` opens or redraws the editor after creation, a save or a stale screen.
- **Private replies.** Use `engine/discord/replies.py` for the presser’s language,
  private answers and error wording. Put the view on the last part with `replies.private`.
  Check who may press with `replies.admit` and an audience of `engine/table/audience.py`; it refuses in
  words itself. A press that goes no further for another reason says why with `replies.refuse` and a typed
  reason; the words are in `engine/text/refusals.py`, never written at the site.
  A press that showed nothing gets one private note from `replies.settle`, which claims no outcome;
  a public post that answers a press marks it with `delivery.shown`:
  [when a press shows nothing](docs/code/restart.md#when-a-press-shows-nothing).
- **Forms.** A form field is added with `engine/discord/announcer.py::Modal.add_text`. A one-line hint
  under a field is its `description=`, from a `hint_` text key; Discord shows it only on a form whose
  `LABELS` is true.
- **Buttons.** A button that must still work after a restart is a stored question, or carries an id that
  the dead-button reply reads: [docs/code/restart.md](docs/code/restart.md).
- **The sheet.** Every sheet change goes through the writers named in
  [docs/code/writes.md](docs/code/writes.md): hit points only through
  `cocbot/campaigns/hits.py::apply`, a roll's result only through `cocbot/rolls/service.py`.
  Magic points, Sanity, Luck and conditions have several writers today; a new write follows the
  nearest one in kind and does not add another route.
- **Commands.** Register a command through `engine/discord/announcer.py` (its `Tree.command`
  or `command`), so that sheet changes it makes are delivered:
  [docs/code/commands.md](docs/code/commands.md).
- **Schema changes** go in a new migration ([AGENTS.md](AGENTS.md), "Migrations").
  List the game's folder first. Use 001 for its identifying migration
  and 100 or higher for its later files. Reserve 002 through 099 for `engine/schema/`.
  Keep schema changes in the folder that owns the tables.
