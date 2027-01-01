"""Resolving game callbacks is deferred until the launcher has made its choice."""
from engine.game import Commands, ExceptionTexts, FreeRoll, Game, Reports, Schema, Texts


class Imperium(Game):
    def confirmation_kind(self, action, need):
        if "burn" in need.reasons:
            return "discard"
        if action.kind == "gm":
            operation = action.data["data"].get("operation")
            if operation in ("superiority", "refund"):
                return "discard"
            if operation == "xp_award":
                return "commit"
        if "xp" in need.reasons:
            if action.kind == "refund":
                return "discard" if not need.shown["target"] else None
            if action.kind == "xp_award":
                return "commit"
        if need.reasons in (("heal",), ("treatment",), ("repaired",)):
            return "commit"
        return super().confirmation_kind(action, need)


GAME = Imperium(
    step_discards=("redo_grant", "clear"),
    command_counterparts={"keeper": "gm", "warden": "gm",
                          "check": "test", "character": "sheet"},
    key="im", title="Imperium Maledictum", env_prefix="IM_", env_file="im.settings",
    free_roll=FreeRoll(),
    reports=Reports.journal("imbot.sheet:report_resources", "imbot.history:report_reading"),
    data_dir="im-data", db_default="im-data/im.sqlite3", first_migration="001_im_sheet.sql",
    variants={"im": "im_title", "combatant": "variant_combatant"}, default_variant="im", made_variants=("combatant",),
    roles={"keeper": "role_gm", "assistant": "role_assistant", "player": "role_player"},
    campaign_gm_role="keeper", gm_roles=("keeper", "assistant"), campaign_assistant_role="assistant",
    campaign_rules="imbot.switches:switches",
    campaign_roster="imbot.campaigns:Roster", campaign_answering="engine.table.campaign_actions:answering",
    unanswered_by="imbot.campaigns:unanswered_by",
    named_campaign="imbot.campaigns:named_campaign",
    made_campaign="imbot.combatants:made_campaign",
    event_scope="imbot.campaigns:event_scope",
    schema=Schema(
        sheet_table="im_sheets",
        sheet_data=(
            "im_afflictions", "im_armour", "im_characteristics", "im_combatants", "im_conditions",
            "im_creation", "im_critical_wounds", "im_gear", "im_skills", "im_specialisations",
            "im_standing", "im_standing_seed", "im_talents", "im_weapons", "im_xp_log",
        ),
        sheet_work={
            "im_tasks": "imbot.handover.led_tasks",
            "im_corruption": "imbot.handover.retirement_work",
            "question_records": "engine.table.housekeeping.inspect",
        },
        folders=("imbot/schema", "engine/schema")), first_install=False,
    operations=("campaign_rules", "steps", "step_entry", "step_start", "step_delete", "step_finish",
                "sheet_screens", "sheet_storage", "roll_screens", "pick_screens", "decisions", "help"),
    load_content="imbot.content:load_content",
    commands=Commands(("apps.im_bot.commands:fate_commands", "apps.im_bot.commands:wound_commands",
                       "apps.im_bot.commands:condition_commands", "apps.im_bot.commands:combatant_commands",
                       "apps.im_bot.commands:xp_commands", "apps.im_bot.campaigns:Campaign", "apps.im_bot.campaigns:GM",
                       "apps.im_bot.campaigns:Cast", "apps.im_bot.extended:commands", "apps.im_bot.pdf:Pdf"),
                      ("apps.im_bot.commands:register", "apps.im_bot.patrons:register"),
                      reveal_notify="engine.table.pings:revealed_owner",
                      quick_answer=True, cast_actions=True, dead_press="apps.im_bot.campaigns:dead_press",
                      after_ready=("apps.im_bot.campaigns:recover_requests",),
                      sheet_links="apps.im_bot.care:sheet_links",
                      event_controls="apps.im_bot.care:event_controls",
                      roll_controls="apps.im_bot.care:roll_controls",
                      post_controls="apps.im_bot.influence:controls",
                      campaign_screen="apps.im_bot.campaigns:CampaignScreen",
                      decisions=("engine.discord.transfer:kinds", "apps.im_bot.extended:campaign_decisions",
                                 "apps.im_bot.campaigns:talent_decisions")),
    texts=Texts({"en": "English"}, "imbot.catalogue:ENTRIES", exceptions=ExceptionTexts("imbot.creation:exception_active"),
                refusals={
        "campaign_elsewhere": "camp_elsewhere", "join_needs_ready": "camp_ready",
        "campaign_unavailable": "camp_unavailable",
        "campaign_question_closed": "camp_closed", "campaign_request_replaced": "camp_replaced",
        "invitation_unlinked": "camp_invitation_unlinked",
    }), adjust_digits=9, help="apps.im_bot.commands:guide",
    value_list="imbot.sheet:value_list", sheet_storage="imbot.sheet:sheet_storage",
    sheet_forms="imbot.sheet:sheet_forms", read_values="imbot.sheet:read_values",
    sheet_starts=("im", None, "build_name", "build_guide", "build_enter"),
    creation_steps="imbot.creation:creation_steps", step_view="imbot.creation:step_view",
    creation_state="imbot.sheet:creation_state", start_sheet="imbot.changes:start_sheet",
    finish_sheet="imbot.changes:finish_sheet", copy_sheet="imbot.changes:copy_sheet",
    roll_sheets=("target",),
    housekeeping="imbot.changes:housekeeping",
    forget_sheet="imbot.changes:forget_sheet", sheet_view="imbot.sheet:sheet_view",
    delete_refusal="imbot.changes:delete_refusal",
    restore_screen="imbot.sheet:restore_screen", name_of="imbot.sheet:name_of",
    rules_in_force="imbot.subjects:rules_in_force", suggest_subjects="imbot.subjects:suggest_subjects",
    resolve_subject="imbot.subjects:resolve_subject", make_change="imbot.changes:make_change",
    tell="imbot.changes:tell", check_options="imbot.rolls:check_options",
    start_test="imbot.rolls:start_test", read_result="imbot.history:read_result",
    show_result="imbot.history:show_result", offers_for="imbot.rolls:offers_for",
    answer="imbot.rolls:answer", pick_list="imbot.talent_sheet:pick_list", pick_card="imbot.talent_sheet:pick_card",
    answer_with="imbot.rolls:answer_with",
)
