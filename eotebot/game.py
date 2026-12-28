"""Registration shared by the standalone and universal launchers."""
from engine.game import Commands, Game, Schema, Texts


GAME = Game(
    key="eote", title="Edge of the Empire", env_prefix="EOTE_", env_file="eote.settings",
    data_dir="eote-data", db_default="eote-data/eote.sqlite3", first_migration="001_eote_sheet.sql",
    default_variant="eote", variants={"eote": "eote_title"}, roles={},
    schema=Schema(("eotebot/schema", "engine/schema")),
    operations=("sheet_screens", "sheet_storage", "pick_screens", "roll_screens", "help"),
    load_content="eotebot.content:load_content",
    commands=Commands((), ("apps.eote_bot.commands:register",)),
    texts=Texts({"en": "English"}, "eotebot.catalogue:ENTRIES"),
    adjust_digits=9, help="apps.eote_bot.commands:guide",
    value_list="eotebot.sheet:value_list", sheet_storage="eotebot.sheet:sheet_storage",
    sheet_forms="eotebot.sheet:sheet_forms", read_values="eotebot.sheet:read_values",
    creation_state="eotebot.sheet:creation_state", start_sheet="eotebot.changes:start_sheet",
    finish_sheet="eotebot.changes:finish_sheet", copy_sheet="eotebot.changes:copy_sheet",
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
