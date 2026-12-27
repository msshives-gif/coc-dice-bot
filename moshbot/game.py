"""The offline tools and launcher select this installation before reading settings."""
from engine.game import Commands, Game, Schema, Texts


GAME = Game(
    key="mosh", title="Mothership", env_prefix="MOSH_", env_file="mosh.settings",
    data_dir="mosh-data", db_default="mosh-data/mosh.sqlite3", first_migration="001_mosh_sheet.sql",
    variants={"mosh": "mosh_title"}, default_variant="mosh", roles={},
    schema=Schema(("moshbot/schema", "engine/schema")),
    operations=("sheet_screens", "sheet_storage", "pick_screens", "roll_screens", "help"),
    load_content="moshbot.content:load_content",
    commands=Commands((), ("apps.mosh_bot.commands:register",)),
    texts=Texts({"en": "English"}, "moshbot.catalogue:ENTRIES"),
    adjust_digits=9, help="apps.mosh_bot.commands:guide",
    value_list="moshbot.sheet:value_list", sheet_storage="moshbot.sheet:sheet_storage",
    sheet_forms="moshbot.sheet:sheet_forms", read_values="moshbot.sheet:read_values",
    creation_state="moshbot.sheet:creation_state", start_sheet="moshbot.changes:start_sheet",
    finish_sheet="moshbot.changes:finish_sheet", copy_sheet="moshbot.changes:copy_sheet",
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
