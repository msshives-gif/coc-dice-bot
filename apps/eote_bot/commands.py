"""Discord supplies slash options. Shared screens handle edits, questions and history."""
from discord import app_commands

from engine.discord import replies, roll_options, rolls, sheet_command as entry
from engine.discord.help import Help, Page, Start, Topic
from engine.text.i18n import render
from eotebot.content import content
from eotebot.dice import LIMIT


Sheet = app_commands.Range[int, 1]
Count = app_commands.Range[int, 0, LIMIT]
Short = app_commands.Range[str, 1, 60]


def guide():
    def start(tx, asker):
        return Start("help_start")

    def kinds():
        labels = content().labels
        return dict(kinds=", ".join(labels.values()), example=labels[content().roles["force"]], limit=LIMIT)

    return Help("help_command", "eote_title", 0x254963, start,
                (Topic("checks", "help_checks", (Page("help_options"), Page("help_pool", params=kinds))),
                 Topic("manual", "help_manual", (Page("help_table"),))))


async def subjects(it, current: str):
    if getattr(it.namespace, "pool", None):
        return []
    sheet = entry.selected_sheet(it, getattr(it.namespace, "sheet", None) or None)
    return (await roll_options.suggestions(it, current, sheet))[:25]


async def sheets(it, current: str):
    return await entry.owned_choices(it, current)


def register(bot):
    rolls.register_history(bot, render("cmd_history"), render("opt_number"))

    @bot.tree.command(name="sheet", description=render("cmd_sheet"))
    @app_commands.autocomplete(sheet=sheets)
    @app_commands.describe(sheet=render("opt_sheet"), name=render("opt_name"))
    async def sheet_command(interaction, sheet: Sheet = None, name: str = None):
        return await entry.typed_sheet(interaction, sheet, name, "eote", limit=100)

    @bot.tree.command(name="test", description=render("cmd_test"))
    @app_commands.describe(subject=render("opt_subject"), sheet=render("opt_sheet"),
                           **{item.key: item.label for item in rolls.options()})
    @app_commands.autocomplete(sheet=sheets, subject=subjects)
    @app_commands.choices(difficulty=[app_commands.Choice(name=row["label"], value=key)
                                     for key, row in content().difficulties.items()])
    async def test(interaction, subject: Short, sheet: Sheet = None, difficulty: str = None,
                   boost: Count = 0, setback: Count = 0,
                   upgrade_ability: Count = 0, upgrade_difficulty: Count = 0,
                   downgrade_ability: Count = 0, downgrade_difficulty: Count = 0,
                   remove_setback: Count = 0, remove_boost: Count = 0,
                   reason: Short = None, pool: str = None):
        if pool is not None:
            if sheet is not None:
                return await replies.private(interaction, render("roll_conflict"))
        else:
            missing = "roll_sheet" if difficulty is not None else "roll_missing"
            sheet = await entry.owned_sheet(interaction, sheet, missing=missing, denied="sheet_owner")
            if sheet is None:
                return
        options = dict(difficulty=difficulty, boost=boost, setback=setback,
                       upgrade_ability=upgrade_ability, upgrade_difficulty=upgrade_difficulty,
                       downgrade_ability=downgrade_ability, downgrade_difficulty=downgrade_difficulty,
                       remove_setback=remove_setback, remove_boost=remove_boost, reason=reason, pool=pool)
        return await rolls.start(interaction, subject, options, character=sheet)
