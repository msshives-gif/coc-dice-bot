"""Call of Cthulhu's start-up data. Importing this never loads Discord or settings."""
from engine.game import Commands, FreeRoll, Game, Reports, Schema, Texts
from cocbot import event_kinds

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

class InvestigatorGame(Game):
    def sheet_recovery_hint(self, screen, index):
        if screen == "rows" and index == 8059:  # pre-Backstory possessions section
            return "sheet_moved_possessions"
        if screen in ("edit", "form") and index == 0:  # old inputs shared the main page tag
            return "sheet_moved_characteristics"

    def confirmation_kind(self, action, need):
        if action.kind == "editor":
            key = action.data["data"]["key"]
            if key == "finish":
                return "commit"
            if key == "roll":
                return "discard"
        return super().confirmation_kind(action, need)


GAME = InvestigatorGame(
    command_counterparts={"gm": "keeper", "warden": "keeper", "cast": "keeper",
                          "test": "check", "attack": "check", "sheet": "character"},
    key="coc", title="Call of Cthulhu 7e", first_install=True, campaign_gm_role="keeper",
    env_prefix="COC_", env_file=".env", data_dir="data", db_default="data/coc_journal.sqlite3",
    first_migration="001_coc.sql",
    variants={"coc7e": "pp_ruleset_coc7e", "pulp": "pp_ruleset_pulp"},
    free_roll=FreeRoll(
        "Roll dice like d20, 2d6+1, 1d3+1d4, 1d8+db.",
        "Dice expression (e.g., d20, 2d6+1, 1d10+1d6, 1d8+db for your damage bonus)",
        roller="cocbot.campaigns.checks:roller_investigator",
        choose_character="apps.discord_bot.play.draft_pick:before",
        hidden="Only you see the result (a campaign's players cannot use it in the campaign's channels)",
        refuse_hidden="cocbot.campaigns.checks:refuse_hidden_roll"),
    adjust_digits=3, dice_terms="cocbot.campaigns.checks:dice_terms",
    default_variant="coc7e", variant_aliases={"coc7": "coc7e"},
    roles={"keeper": "kp_role_keeper", "assistant": "kp_role_assistant", "player": "kp_role_player"},
    gm_roles=("keeper", "assistant"), campaign_assistant_role="assistant",
    # Return offers read History through CampaignService.later_belief.
    campaign_rules="cocbot.campaigns.switches:switches",
    campaign_roster="cocbot.campaigns.service:CampaignService",
    campaign_answering="cocbot.campaigns.questions:answering",
    campaign_participant="cocbot.campaigns.membership:participant",
    history_quiet_exclusions=(event_kinds.ROLL,),  # matches the sheet_event trigger
    held_sheet="cocbot.campaigns.roster:held_sheet",
    issues_url="https://github.com/msshives-gif/coc-dice-bot/issues/new",
    loggers="cocbot.coc:LOGGERS",
    sheet_lines="cocbot.ui.sheet_changes:lines",
    mark_changes="cocbot.db.sheet_outbox:mark",
    help="apps.discord_bot.coc_commands:help_page",
    reports=Reports(last="cocbot.bug_reports:last", save="cocbot.bug_reports:save",
                    snapshot="cocbot.bug_reports:snapshot"),
    schema=Schema(
        sheet_table="coc_sheets",
        sheet_data=(
            "campaign_conditions", "carried_marks", "investigator_occupation_picks",
            "investigator_quick_values", "investigator_skill_points", "investigator_skills",
            "investigator_talents", "investigator_ticks", "investigator_weapons", "pulp_events",
            "understanding_uses", "zero_hit_answers",
        ),
        sheet_work={
            "question_records": "cocbot.handover.bound_work",
        },
        folders=("data/sql", "engine/schema"), functions=("cocbot.db.sheet_outbox:install",),
                  before_open="cocbot.db.startup:check_destination", apply_with={13: 102, 14: 103, 15: 104, 16: 105}),
    operations=("campaign_rules", "run", "character", "copy_sheet", "forget_sheet", "write_test", "change_test", "action_groups",
                "sheet_view", "sheet_edit", "sheet_list", "confirm", "picker", "decisions", "waiting", "history",
                "attack_options", "help"),
    check_options="cocbot.combat_pick:check_options",
    attack_prompt="apps.discord_bot.play.combat.weapon_pick_views:restore",
    history_browser="apps.discord_bot.keeper.history_posts:browser",
    creation_selector="ruleset",
    waiting_host="apps.discord_bot.keeper.roster_views:waiting_host",
    # The shared sheet draws the investigator's pages (/character view, the Keeper's read-only view).
    sheet_view="apps.discord_bot.sheet.sheet_view:sheet_view",
    sheet_editor="apps.discord_bot.sheet.editor:page",
    editor_save="cocbot.sheet.editor:save",
    editor_form="apps.discord_bot.sheet.editor:form",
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
    archive_in_editor=True,
    housekeeping="cocbot.handover:housekeeping",
    forget_sheet="cocbot.db.repo_investigators:forget_sheet",
    load_content="cocbot.occupations.catalogue:load_content",
    pick_list="cocbot.ui.weapon_card:pick_list", pick_card="cocbot.ui.weapon_card:pick_card",
    commands=Commands(
        editor_return="apps.discord_bot.sheet.editor:return_step",
        build_text="cocbot.sheet.editor:build_text",
        open_draft="cocbot.sheet.editor:open_draft",
        editor_receipt="apps.discord_bot.campaigns.join_views:finish_offer",
        editor_link="apps.discord_bot.sheet.editor:link",
        groups=("apps.discord_bot.sheet.characters_cog:CharacterCog",
                "apps.discord_bot.campaigns.campaign_cog:CampaignCog",
                "apps.discord_bot.keeper.keeper_cog:KeeperCog",
                "apps.discord_bot.play.luck.pulp_cog:PulpCog"),
        free=("apps.discord_bot.coc_commands:register_check",
              "apps.discord_bot.coc_commands:register_rolls",
              "apps.discord_bot.keeper.adjust_commands:register_adjust"),
        roll_number="roll", rolls_per_channel=False,
        posted="apps.discord_bot.posts.questions:posted",
        fresh_recipients="apps.discord_bot.posts.questions:fresh_recipients",
        gm_notice="apps.discord_bot.posts.waiting:notice",
        has_open_question="apps.discord_bot.posts.questions:has_open_question",
        step_restore="apps.discord_bot.recovery.dead_buttons:restore_step",
        dead_press="apps.discord_bot.recovery.dead_buttons:catch",
        campaign_screen="apps.discord_bot.keeper.campaign_hooks:CampaignScreen",
        decisions=("engine.discord.transfer:kinds", "apps.discord_bot.play.combat.damage_offers:decision_kinds",
                   "engine.discord.campaign_confirmations:decision_kinds",
                   "apps.discord_bot.creation.arrangement_requests:decision_kinds",
                   "apps.discord_bot.keeper.history_posts:decision_kinds",
                   "apps.discord_bot.play.sanity.table_views:decision_kinds"),
        after_ready=("apps.discord_bot.coc_commands:expire_questions", "apps.discord_bot.coc_commands:sweep"),
    ),
    texts=Texts(
        languages={"en": "English", "zh": "简体中文"},
        locale_prefixes={"zh": "zh"}, variant_params=RULESET_PARAMS,
        names="cocbot.db.repo_skill_defs:skill_names_by_lang", name_params={"skill"},
        entries="cocbot.catalogue:CATALOG", defaults="cocbot.coc:PARAM_DEFAULTS",
        singular={
            "group_too_many": "fx18u_group_one", "ha_list_count": "fx18u_skill_one",
            "btn_finish_unspent": "btn_finish_unspent_1",
            "btn_finish_confirm": "btn_finish_confirm_1",
            "warn_occ_unspent": "warn_occ_unspent_1",
            "warn_int_unspent": "warn_int_unspent_1",
            "warn_arch_unspent": "warn_arch_unspent_1",
            "xp_warn_unspent": "xp_warn_unspent_1",
            "u5_fix_spend_occ": "u5_fix_spend_occ_1",
            "u5_fix_spend_int": "u5_fix_spend_int_1",
            "u5_fix_spend_arch": "u5_fix_spend_arch_1",
            "u5_fix_spend_pkg": "u5_fix_spend_pkg_1",
            "u5_fix_back_occ": "u5_fix_back_occ_1",
            "u5_fix_back_int": "u5_fix_back_int_1",
            "u5_fix_back_arch": "u5_fix_back_arch_1",
            "u5_fix_back_pkg": "u5_fix_back_pkg_1",
            "b16i_btn_finish": "b16i_btn_finish_1",
            "b16i_btn_finish_confirm": "b16i_btn_finish_confirm_1",
            "b15c_err_extra": "b15c_err_extra_1",           # n: the points shared (the problem's code stays one)
            "b15c_err_spare": "b15c_err_spare_1",
            "ag_dice_checks": "ag_dice_checks_1",
            "ag_dice_d10s": "ag_dice_d10s_1",
            "ag_dice_d100s": "ag_dice_d100s_1",
        },
        campaign_end_reason="fx13k_end_reason",
        refusals={
            "campaign_name_invalid": "campaign_name_invalid", "channel_taken": "channel_taken",
            "channel_not_linked": "channel_not_linked", "cannot_invite_self": "cannot_invite_self",
            "already_member": "already_member", "join_needs_ready": "join_needs_ready",
            "already_participating": "already_participating", "no_request": "no_request",
            "not_a_member": "not_a_member", "primary_cannot_leave": "primary_cannot_leave",
            "cannot_change_own_role": "cannot_change_own_role", "assistant_is_player": "assistant_is_player",
            "not_an_assistant": "not_an_assistant", "reason_too_long": "reason_too_long",
            "push_actor": "push_not_yours", "used": "nb_used", "ended": "fx13k_ended", "not_playing": "not_in_campaign",
            "campaign_missing": "campaign_not_found", "campaign_gm": "keeper_only",
            "participant_missing": "b3_dev_not_found",
            "campaign_primary_gm": "primary_keeper_only", "campaign_none": "kp_no_campaigns",
            "campaign_gm_join": "keepers_do_not_join", "campaign_remove_gm": "remove_keeper_via_assistant",
            "campaign_unavailable": "request_investigator_unavailable",
            "campaign_elsewhere": "un_join_other_campaign", "campaign_elsewhere_private": "un_join_other_campaign_unnamed",
            "campaign_same_name": "sw_k_rename_same", "campaign_name_taken": "fx13k_name_taken",
            "campaign_already_ended": "sw_k_already_ended",
            "campaign_choose": "kp_choose_campaign", "post_ended": "fx13x_ended", "post_left": "fx13x_left",
        },
    ),
)
