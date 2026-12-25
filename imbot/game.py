"""Resolving game callbacks is deferred until the launcher has made its choice."""
from engine.game import Commands, Game, Schema, Texts


GAME = Game(
    key="im", title="Imperium Maledictum", env_prefix="IM_", env_file="im.settings",
    data_dir="im-data", db_default="im-data/im.sqlite3", first_migration="001_im_sheet.sql",
    variants={"im": "im_title", "combatant": "variant_combatant"}, default_variant="im", made_variants=("combatant",),
    roles={"keeper": "role_gm", "assistant": "role_assistant", "player": "role_player"},
    schema=Schema(("imbot/schema", "engine/schema")), first_install=False,
    operations=("steps", "sheet_screens", "sheet_storage", "roll_screens", "pick_screens"),
    load_content="imbot.content:load_content",
    commands=Commands(("apps.im_bot.commands:fate_commands", "apps.im_bot.commands:wound_commands",
                       "apps.im_bot.commands:condition_commands", "apps.im_bot.commands:combatant_commands",
                       "apps.im_bot.commands:xp_commands"),
                      ("apps.im_bot.commands:register",),
                      quick_answer=True),
    texts=Texts({"en": "English"}, "imbot.catalogue:ENTRIES"), adjust_digits=9, help="apps.im_bot.commands:guide",
    value_list="imbot.sheet:value_list", sheet_storage="imbot.sheet:sheet_storage",
    sheet_forms="imbot.sheet:sheet_forms", read_values="imbot.sheet:read_values",
    sheet_starts=("im", 100, "build_name", "build_guide", "build_enter"),
    creation_steps="imbot.creation:creation_steps", step_view="imbot.creation:step_view",
    creation_state="imbot.sheet:creation_state", start_sheet="imbot.changes:start_sheet",
    finish_sheet="imbot.changes:finish_sheet", copy_sheet="imbot.changes:copy_sheet",
    forget_sheet="imbot.changes:forget_sheet", sheet_view="imbot.sheet:sheet_view",
    restore_screen="imbot.sheet:restore_screen", name_of="imbot.sheet:name_of",
    rules_in_force="imbot.subjects:rules_in_force", suggest_subjects="imbot.subjects:suggest_subjects",
    resolve_subject="imbot.subjects:resolve_subject", make_change="imbot.changes:make_change",
    tell="imbot.changes:tell", check_options="imbot.rolls:check_options",
    start_test="imbot.rolls:start_test", read_result="imbot.history:read_result",
    show_result="imbot.history:show_result", offers_for="imbot.rolls:offers_for",
    answer="imbot.rolls:answer", pick_list="imbot.talent_sheet:pick_list", pick_card="imbot.talent_sheet:pick_card",
    answer_with="imbot.rolls:answer_with",
)
