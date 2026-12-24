"""Call of Cthulhu's start-up data. Importing this never loads Discord or settings."""
from engine.game import Commands, Game, Reports, Schema, Texts

# Old messages in finished heroes' notes predate the book parameter.
QUICK_DEFAULTS = {"book": {"en": "Pulp Cthulhu p. 41", "zh": "《Pulp Cthulhu》第 41 页"}, "others": 5, "boost": 20}
PARAM_DEFAULTS = {c: QUICK_DEFAULTS for c in ("b15c_err_unfit", "b15c_err_unassigned", "b15c_err_other_occ",
                                             "b15c_err_other_boost", "b15c_occ_by_form", "b15c_warn_others",
                                             "b15c_how", "b15c_how_text", "b15c_ou_points", "fx15c_switch_text",
                                             "b16p2_quick_kept")}

RULESET_PARAMS = {"join_ruleset_mismatch": ("hero", "campaign"), "join_ruleset_mixed": ("hero", "campaign"),
                  "rules_ruleset_mixed": ("ruleset",)}

# Keep existing log filters working when the Discord modules move.
LOGGERS = {
    "engine.discord.bot": "cocbot",
    "engine.discord.announcer": "apps.discord_bot.posts.announcer",
    "engine.discord.channels": "apps.discord_bot.posts.channels",
    "engine.discord.post_views": "apps.discord_bot.posts.post_views",
    "engine.discord.replies": "apps.discord_bot.posts.replies",
}

GAME = Game(
    key="coc", title="Call of Cthulhu 7e", first_install=True, campaign_gm_role="keeper",
    env_prefix="COC_", env_file=".env", data_dir="data", db_default="data/coc_journal.sqlite3",
    first_migration="001_coc.sql",
    variants={"coc7e": "pp_ruleset_coc7e", "pulp": "pp_ruleset_pulp"},
    adjust_digits=3, dice_terms="cocbot.campaigns.checks:dice_terms",
    default_variant="coc7e", variant_aliases={"coc7": "coc7e"},
    roles={"keeper": "kp_role_keeper", "assistant": "kp_role_assistant", "player": "kp_role_player"},
    gm_roles=("keeper", "assistant"),
    held_sheet="cocbot.campaigns.roster:held_sheet",
    issues_url="https://github.com/msshives-gif/coc-dice-bot/issues/new",
    loggers="cocbot.coc:LOGGERS",
    sheet_lines="cocbot.ui.sheet_changes:lines",
    mark_changes="cocbot.db.sheet_outbox:mark",
    help="apps.discord_bot.coc_commands:help_page",
    reports=Reports(last="cocbot.bug_reports:last", save="cocbot.bug_reports:save",
                    snapshot="cocbot.bug_reports:snapshot"),
    schema=Schema(folders=("data/sql", "engine/schema"), functions=("cocbot.db.sheet_outbox:install",),
                  before_open="cocbot.db.startup:check_destination", apply_with={13: 102, 14: 103, 15: 104, 16: 105}),
    operations=("run", "character", "copy_sheet", "forget_sheet", "write_test", "change_test", "action_groups",
                "sheet_view", "sheet_edit", "sheet_list", "confirm", "picker", "decisions", "waiting"),
    waiting_host="apps.discord_bot.keeper.roster_views:waiting_host",
    # The shared sheet draws the investigator's pages (/character view, the Keeper's read-only view).
    sheet_view="apps.discord_bot.sheet.sheet_view:sheet_view",
    sheet_entries="apps.discord_bot.sheet.sheet_view:sheet_entries",
    delete_sheet="cocbot.characters.journal:delete_sheet",
    tell="cocbot.characters.journal:tell",
    restore_screen="apps.discord_bot.sheet.sheet_view:restore_screen",
    offers_for="cocbot.rolls.offers:offers_for",
    answer="cocbot.rolls.offers:answer",
    action_host="apps.discord_bot.play.rolls.offer_posts:host",
    may_change="cocbot.rolls.service:may_change",
    read_result="cocbot.rolls.service:read_result",
    read_values="cocbot.sheet.sections:read_values",
    sheet_forms="cocbot.sheet.sections:sheet_forms",
    value_list="cocbot.sheet.sections:value_list",
    make_change="cocbot.sheet.sections:make_change",
    name_of="cocbot.sheet.sections:name_of",
    rules_in_force="cocbot.campaigns.creation:rules_in_force",
    event_scope="cocbot.rolls.offers:event_scope",
    copy_sheet="cocbot.db.repo_investigators:copy_sheet",
    forget_sheet="cocbot.db.repo_investigators:forget_sheet",
    load_content="cocbot.occupations.catalogue:load_content",
    pick_list="cocbot.ui.weapon_card:pick_list", pick_card="cocbot.ui.weapon_card:pick_card",
    commands=Commands(
        edit_from_list="apps.discord_bot.sheet.characters_cog:edit_from_list",
        groups=("apps.discord_bot.sheet.characters_cog:CharacterCog",
                "apps.discord_bot.campaigns.campaign_cog:CampaignCog",
                "apps.discord_bot.keeper.keeper_cog:KeeperCog",
                "apps.discord_bot.play.luck.pulp_cog:PulpCog"),
        free=("apps.discord_bot.play.rolls.roll_command:register_roll",
              "apps.discord_bot.coc_commands:register_check",
              "apps.discord_bot.coc_commands:register_rolls",
              "apps.discord_bot.keeper.adjust_commands:register_adjust"),
        roll_number="roll", rolls_per_channel=False,
        posted="apps.discord_bot.posts.questions:posted",
        has_open_question="apps.discord_bot.posts.questions:has_open_question",
        dead_press="apps.discord_bot.recovery.dead_buttons:catch",
        decisions=("apps.discord_bot.campaigns.campaign_confirmations:decision_kinds",
                   "apps.discord_bot.play.sanity.table_views:decision_kinds"),
        after_ready=("apps.discord_bot.coc_commands:expire_questions", "apps.discord_bot.coc_commands:sweep"),
    ),
    texts=Texts(
        languages={"en": "English", "zh": "简体中文"},
        locale_prefixes={"zh": "zh"}, variant_params=RULESET_PARAMS,
        names="cocbot.db.repo_skill_defs:skill_names_by_lang", name_params={"skill"},
        entries="cocbot.catalogue:CATALOG", defaults="cocbot.coc:PARAM_DEFAULTS",
        singular={"group_too_many": "fx18u_group_one", "ha_list_count": "fx18u_skill_one"},
        refusals={"push_actor": "push_not_yours", "used": "nb_used", "ended": "fx13k_ended", "not_playing": "not_in_campaign"},
    ),
)
