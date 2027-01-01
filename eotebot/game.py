"""Registration shared by the standalone and universal launchers."""
from engine.game import Commands, ExceptionTexts, FreeRoll, Game, Reports, Schema, Texts


class Edge(Game):
    def confirmation_kind(self, action, need):
        if "end" in need.reasons or action.kind == "pay":
            return "discard"
        if {"award", "advance"} & set(need.reasons) or action.kind == "take" and "gear" in need.reasons:
            return "commit"
        return super().confirmation_kind(action, need)

    def uses(self, screen):
        if screen == "step_start":
            from eotebot.content import content  # Read only after the installation is selected.
            return super().uses(screen) and bool(content().creation)
        return super().uses(screen)


GAME = Edge(
    command_counterparts={"keeper": "gm", "warden": "gm",
                          "check": "test", "character": "sheet"},
    key="eote", title="Edge of the Empire", env_prefix="EOTE_", env_file="eote.settings",
    free_roll=FreeRoll("Roll numbered dice in public without saving. For recorded symbol dice use /test pool:."),
    reports=Reports.journal("eotebot.sheet:report_resources", "eotebot.rolls:report_reading"),
    data_dir="eote-data", db_default="eote-data/eote.sqlite3", first_migration="001_eote_sheet.sql",
    default_variant="eote", variants={"eote": "eote_title", "rival": "fight_rival", "nemesis": "fight_nemesis",
                                        "minion": "fight_minion"},
    made_requires_gm=True, made_variants=("rival", "nemesis", "minion"), made_campaign="eotebot.cards:campaign",
    named_campaign="eotebot.cards:named_campaign",
    roles={"gm": "role_gm", "assistant": "role_assistant", "player": "role_player"},
    campaign_gm_role="gm", gm_roles=("gm", "assistant"), campaign_assistant_role="assistant",
    campaign_rules="eotebot.campaigns:switches",
    campaign_roster="eotebot.campaigns:Roster", campaign_answering="engine.table.campaign_actions:answering",
    event_scope="eotebot.campaigns:event_scope", delete_refusal="eotebot.campaigns:delete_refusal",
    schema=Schema(
        sheet_table="eote_sheets",
        sheet_data=(
            "eote_cards", "eote_creation", "eote_gear", "eote_injuries", "eote_scores", "eote_skills", "eote_talents",
            "eote_weapons",
        ),
        sheet_work={
            "eote_recovery": "eotebot.encounters.offers",
            "eote_treatments": "eotebot.healing.blockers",
            "question_records": "engine.table.housekeeping.inspect",
        },
        folders=("eotebot/schema", "engine/schema")),
    waiting_members=True,
    waiting_host="apps.eote_bot.combat:waiting_host",
    sheet_starts=("eote", None, "build_name", "build_start", "build_entry"),
    step_commits=("take", "apply", "finish"),
    step_discards=("restart", "undo", "typed", "reset_species", "reset_career", "reset_spec"),
    creation_steps="eotebot.creation:creation_steps", step_view="eotebot.creation:step_view",
    step_valid="eotebot.creation:step_valid",
    step_ticks="eotebot.creation:step_ticks",
    operations=("campaign_rules", "steps", "step_ticks", "step_entry", "step_start", "step_delete", "step_finish",
                "sheet_screens", "sheet_storage", "pick_screens", "roll_screens", "decisions", "help", "waiting"),
    load_content="eotebot.content:load_content",
    commands=Commands(("engine.discord.campaign_commands:Campaign", "apps.eote_bot.campaigns:GM",
                       "apps.eote_bot.campaigns:Cast", "apps.eote_bot.campaigns:Destiny",
                       "apps.eote_bot.pdf:Pdf"), ("apps.eote_bot.commands:register",),
                      step_editor="apps.eote_bot.commands:step_editor",
                      open_draft="eotebot.creation:open_draft", build_text="eotebot.creation:build_text",
                      sheet_answer=("match_field", "eotebot.campaigns:check_table"),
                      cast_invitations=True, reveal_notify="eotebot.rolls:reveal_notify",
                      cast_actions=True, recent_cast_rolls=True,
                      campaign_screen="apps.eote_bot.campaigns:CampaignScreen",
                      decisions=("engine.discord.transfer:kinds", "engine.discord.campaign_confirmations:decision_kinds",
                                 "apps.eote_bot.campaigns:assistant_decisions"),
                      roll_controls="apps.eote_bot.spending:controls",
                      roll_preview="apps.eote_bot.recovery:preview", roll_saved="apps.eote_bot.encounters:refresh",
                      dead_press="apps.eote_bot.encounters:restore"),
    texts=Texts({"en": "English"}, "eotebot.catalogue:ENTRIES", exceptions=ExceptionTexts("eotebot.changes:exception_active"),
                escape_names=True,
                singular={"rest_dose": "rest_dose_one", "fight_provisional": "fight_provisional_one"},
                uncertain_post="delivery_uncertain", refusals={
        "campaign_elsewhere": "camp_elsewhere", "join_needs_ready": "camp_ready",
        "campaign_unavailable": "camp_unavailable", "campaign_question_closed": "camp_closed",
        "campaign_request_replaced": "camp_replaced",
        "invitation_unlinked": "match_unlinked",
        "invited_sheet_gone": "match_gone", "invited_sheet_only": "match_sheet",
    }),
    adjust_digits=9, help="apps.eote_bot.commands:guide",
    value_list="eotebot.sheet:value_list", sheet_storage="eotebot.sheet:sheet_storage",
    sheet_forms="eotebot.sheet:sheet_forms", read_values="eotebot.sheet:read_values",
    creation_state="eotebot.sheet:creation_state", start_sheet="eotebot.changes:start_sheet",
    finish_sheet="eotebot.changes:finish_sheet", copy_sheet="eotebot.changes:copy_sheet",
    roll_sheets=("helper", "opponent", "rival", "target"),
    housekeeping="eotebot.changes:housekeeping",
    forget_sheet="eotebot.changes:forget_sheet", sheet_view="eotebot.sheet:sheet_view",
    restore_screen="engine.table.contracts:indexed_screen", name_of="eotebot.sheet:name_of",
    make_change="eotebot.changes:make_change", tell="eotebot.changes:tell",
    pick_list="eotebot.sheet:pick_list", pick_card="eotebot.sheet:pick_card",
    rules_in_force="eotebot.rolls:rules_in_force", suggest_subjects="eotebot.rolls:suggest_subjects",
    resolve_subject="eotebot.rolls:resolve_subject", check_options="eotebot.rolls:check_options",
    start_test="eotebot.rolls:start_test", read_result="eotebot.rolls:read_result",
    show_result="eotebot.rolls:show_result", offers_for="eotebot.rolls:offers_for",
    answer="eotebot.rolls:answer",
)
