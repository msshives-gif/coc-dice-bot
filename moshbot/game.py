"""The offline tools and launcher select this installation before reading settings."""
from engine.game import Commands, ExceptionTexts, FreeRoll, Game, Reports, Schema, Texts


class Mothership(Game):
    def confirmation_kind(self, action, need):
        if action.kind == "contractor" and action.data["data"].get("loadout"):
            return "discard"
        if action.kind in ("ship_new", "enemy_new"):
            return "commit"
        return super().confirmation_kind(action, need)

    def uses(self, screen):
        if screen == "step_start":
            # The shared list offers its pair of starts only with the optional tables.
            from moshbot.content import content
            return super().uses(screen) and bool(content().creation)
        return super().uses(screen)


GAME = Mothership(
    command_counterparts={"keeper": "warden", "gm": "warden", "cast": "warden",
                          "check": "test", "character": "sheet"},
    key="mosh", title="Mothership", env_prefix="MOSH_", env_file="mosh.settings",
    free_roll=FreeRoll(),
    reports=Reports.journal("moshbot.sheet:report_resources", "moshbot.rolls:report_reading"),
    data_dir="mosh-data", db_default="mosh-data/mosh.sqlite3", first_migration="001_mosh_sheet.sql",
    made_variants=("horror", "contractor", "ship", "enemy"), default_variant="mosh",
    touches="moshbot.engagements:touches",
    made_campaign="moshbot.sheet:made_campaign", made_owner_access="moshbot.contractors:owner_access",
    variants={"enemy": "enemy_title", "ship": "ship_title", "mosh": "mosh_title", "horror": "horror_title", "contractor": "contract_single"},
    roles={"warden": "role_warden", "assistant": "role_assistant", "player": "role_player"},
    campaign_gm_role="warden", gm_roles=("warden", "assistant"), campaign_assistant_role="assistant",
    campaign_roster="moshbot.campaigns:Roster", campaign_answering="engine.table.campaign_actions:answering",
    may_unseal="moshbot.death:may_unseal",
    event_scope="moshbot.campaigns:event_scope", delete_refusal="moshbot.campaigns:delete_refusal",
    schema=Schema(
        sheet_table="mosh_sheets",
        sheet_data=(
            "mosh_accounts", "mosh_care", "mosh_conditions", "mosh_debt_relief", "mosh_defence",
            "mosh_drafts", "mosh_origins", "mosh_projects", "mosh_scores", "mosh_skills", "mosh_survivors",
            "mosh_weapons", "mosh_ship_crew",
        ),
        sheet_work={
            "mosh_deaths": "moshbot.death.retirement_work",
            "mosh_ship_hits": "moshbot.engagements.removal",
            "mosh_ships": "moshbot.campaigns.delete_refusal",
            "mosh_enemy_ships": "moshbot.campaigns.delete_refusal",
            "mosh_horrors": "moshbot.campaigns.delete_refusal",
            "mosh_contractors": "moshbot.campaigns.delete_refusal",
            "question_records": "engine.table.housekeeping.inspect",
        },
        folders=("moshbot/schema", "engine/schema")),
    sheet_starts=("mosh", None, ("build_name", "field_name"), "build_start", "build_entry"),
    step_commits=("take",),
    step_discards=("manual", "restart", "reset"),
    creation_steps="moshbot.creation:creation_steps", step_view="moshbot.creation:step_view",
    waiting_host="apps.mosh_bot.campaigns:waiting_host",
    step_ticks="moshbot.creation:step_ticks",
    operations=("steps", "step_ticks", "step_entry", "step_start", "step_delete", "step_finish",
                "sheet_screens", "sheet_storage", "pick_screens", "roll_screens", "decisions", "help", "waiting"),
    load_content="moshbot.content:load_content",
    commands=Commands(("apps.mosh_bot.campaigns:Campaign", "apps.mosh_bot.campaigns:Warden",
                       "apps.mosh_bot.contractors:Contractor", "apps.mosh_bot.horrors:Horror", "apps.mosh_bot.downtime:Credits",
                       "apps.mosh_bot.downtime:Downtime", "apps.mosh_bot.ships:Ship", "apps.mosh_bot.pdf:Pdf"),
                      ("apps.mosh_bot.commands:register",), cast_actions=True, recent_cast_rolls=True,
                      reveal_notify="engine.table.pings:revealed_owner",
                      sheet_links="apps.mosh_bot.downtime:sheet_links",
                      campaign_screen="apps.mosh_bot.campaigns:CampaignScreen",
                      decisions=("engine.discord.transfer:kinds", "engine.discord.campaign_confirmations:decision_kinds", "apps.mosh_bot.crew:kinds"),
                      dead_press="apps.mosh_bot.crew:dead_press", event_controls="apps.mosh_bot.crew:called",
                      post_controls="apps.mosh_bot.crew:controls", roll_controls="apps.mosh_bot.crew:private_controls"),
    texts=Texts({"en": "English"}, "moshbot.catalogue:ENTRIES", exceptions=ExceptionTexts("moshbot.changes:exception_active"),
                escape_names=True,
                uncertain_post="delivery_uncertain", refusals={
        "campaign_elsewhere": "camp_elsewhere", "join_needs_ready": "camp_ready",
        "campaign_unavailable": "camp_unavailable",
        "campaign_question_closed": "camp_closed", "campaign_request_replaced": "camp_replaced",
    }),
    adjust_digits=9, help="apps.mosh_bot.commands:guide",
    value_list="moshbot.sheet:value_list", sheet_storage="moshbot.sheet:sheet_storage",
    sheet_forms="moshbot.sheet:sheet_forms", read_values="moshbot.sheet:read_values",
    creation_state="moshbot.sheet:creation_state", start_sheet="moshbot.changes:start_sheet",
    finish_sheet="moshbot.changes:finish_sheet", copy_sheet="moshbot.changes:copy_sheet",
    roll_sheets=("target",),
    housekeeping="moshbot.changes:housekeeping",
    forget_sheet="moshbot.changes:forget_sheet", sheet_view="moshbot.sheet:sheet_view",
    restore_screen="engine.table.contracts:indexed_screen", name_of="moshbot.sheet:name_of",
    make_change="moshbot.changes:make_change", tell="moshbot.changes:tell",
    pick_list="moshbot.sheet:pick_list", pick_card="moshbot.sheet:pick_card",
    rules_in_force="moshbot.rolls:rules_in_force", suggest_subjects="moshbot.rolls:suggest_subjects",
    resolve_subject="moshbot.rolls:resolve_subject", check_options="moshbot.rolls:check_options",
    start_test="moshbot.rolls:start_test", read_result="moshbot.rolls:read_result",
    show_result="moshbot.rolls:show_result", offers_for="moshbot.rolls:offers_for",
    answer="moshbot.rolls:answer",
)
