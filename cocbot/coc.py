"""Call of Cthulhu's start-up data. Importing this never loads Discord or settings."""
from cocbot.game import Commands, Game, Schema, Texts

# Old messages in finished heroes' notes predate the book parameter.
QUICK_DEFAULTS = {"book": {"en": "Pulp Cthulhu p. 41", "zh": "《Pulp Cthulhu》第 41 页"}, "others": 5, "boost": 20}
PARAM_DEFAULTS = {c: QUICK_DEFAULTS for c in ("b15c_err_unfit", "b15c_err_unassigned", "b15c_err_other_occ",
                                             "b15c_err_other_boost", "b15c_occ_by_form", "b15c_warn_others",
                                             "b15c_how", "b15c_how_text", "b15c_ou_points", "fx15c_switch_text",
                                             "b16p2_quick_kept")}

GAME = Game(
    key="coc", title="Call of Cthulhu 7e",
    env_prefix="COC_", env_file=".env", data_dir="data", db_default="data/coc_bot.sqlite3",
    first_migration="001_core_schema.sql",
    variants={"coc7e": "pp_ruleset_coc7e", "pulp": "pp_ruleset_pulp"},
    default_variant="coc7e", variant_aliases={"coc7": "coc7e"},
    roles={"keeper": "kp_role_keeper", "assistant": "kp_role_assistant", "player": "kp_role_player"},
    issues_url="https://github.com/msshives-gif/coc-dice-bot/issues/new",
    issue_link="cocbot.bug_reports:issue_link",
    schema=Schema(folders=("data/sql",), functions=("cocbot.db.sheet_outbox:install",)),
    load_content="cocbot.occupations.catalogue:load_content",
    commands=Commands(
        groups=("apps.discord_bot.sheet.characters_cog:CharacterCog",
                "apps.discord_bot.campaigns.campaign_cog:CampaignCog",
                "apps.discord_bot.keeper.keeper_cog:KeeperCog",
                "apps.discord_bot.play.luck.pulp_cog:PulpCog"),
        free=("apps.discord_bot.coc_commands:register_report",
              "apps.discord_bot.play.rolls.roll_command:register_roll",
              "apps.discord_bot.coc_commands:register_check",
              "apps.discord_bot.coc_commands:register_rolls",
              "apps.discord_bot.coc_commands:register_language",
              "apps.discord_bot.keeper.adjust_commands:register_adjust"),
        dead_press="apps.discord_bot.recovery.dead_buttons:catch",
        after_ready=("apps.discord_bot.coc_commands:expire_questions", "apps.discord_bot.coc_commands:sweep"),
    ),
    texts=Texts(
        languages={"en": "English", "zh": "简体中文"},
        entries="cocbot.catalogue:CATALOG", defaults="cocbot.coc:PARAM_DEFAULTS",
        singular={"group_too_many": "fx18u_group_one", "ha_list_count": "fx18u_skill_one"},
    ),
)
