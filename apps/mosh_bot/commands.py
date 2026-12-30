"""Slash signatures for the shared sheet, roll, history and help screens."""
from discord import app_commands

from engine.discord import replies, rolls, roll_options, sheet_command as entry
from engine.discord.help import Help, Page, Start, Topic
from engine.storage.connection import get_conn
from engine.table import audience
from engine.table.roster import roster
from engine.text.i18n import render
from apps.mosh_bot import care, combat, death
from moshbot import care as procedures
from moshbot.content import content
from moshbot.sheet import learned, skill_line


Sheet = app_commands.Range[int, 1]


def guide():
    def start(tx, asker):
        recovery = content().rules["recovery"]
        gm = roster(tx).list_for(asker.user, audience.gm_roles())
        flags = {"warden"} if gm else set()
        if content().combat:
            flags.add("fight")
        if content().creation:
            flags.add("creation")
        return Start("help_warden_start" if gm else "help_start", also="rest_health",
                     also_params=dict(hours=recovery["hours"], save=content().saves[recovery["save"]]),
                     flags=frozenset(flags))

    return Help("help_command", "mosh_title", 0x296575, start,
                (Topic("table", "help_table", (Page("help_body"),), giving=True),
                 Topic("campaign", "help_campaign", (Page("help_join"),), pings=True),
                 Topic("warden", "help_warden", (Page("help_tools"),), when="warden", pings=True),
                 Topic("fight", "help_fight", (Page("help_combat"), Page("help_injuries")), when="fight"),
                 Topic("care", "help_care", (Page("help_medical", params=lambda: dict(aid=procedures.aid())),
                                                      Page("help_survival"))),
                 Topic("creation", "build_help", (Page("build_intro"),), when="creation"),
                 Topic("dock", "dock_help", (Page("dock_guide"), Page("dock_guide_leave"))),
                 Topic("contractors", "contract_title", (Page("contract_help"),)),
                 Topic("ship", "ship_title", (Page("ship_help"), Page("ship_upkeep"), Page("battle_help"),
                                                Page("battle_limits"), Page("eco_help"), Page("ship_manual"))),
                 Topic("pdf", "pdf_title", (Page("pdf_help"),)),
                 Topic("utilities", "utility_title", (Page("utility_help"),))))


async def sheets(it, current: str):
    return await entry.owned_choices(it, current)


async def subjects(it, current: str):
    return await roll_options.suggestions(it, current, entry.selected_sheet(it, getattr(it.namespace, "sheet", None) or None))


async def skills(it, current: str):
    number = await entry.owned_sheet(it, getattr(it.namespace, "sheet", None) or None)
    if not number:
        return []
    with get_conn(it.client.db_path) as tx:
        return skill_choices(tx, number, current)


def skill_choices(tx, number, current):
    known = set(learned(tx, number).values())
    return [app_commands.Choice(name=skill_line(row), value=code) for code, row in content().skills.items()
            if code in known and current.casefold() in row["name"].casefold()][:25]


async def roll(it, sheet, subject, advantage, disadvantage, skill=None, bonus=None, reason=None, session_edge=False):
    number = await entry.owned_sheet(it, sheet, missing="roll_sheet", denied="roll_sheet")
    if number is None:
        return
    options = dict(skill=skill, advantage=advantage, disadvantage=disadvantage, bonus=bonus, reason=reason)
    if session_edge:
        options["session_edge"] = True
    return await rolls.start(it, subject, options, character=number)


def register(bot):
    death.register(bot)
    combat.register(bot, skills, sheets)
    care.register(bot, skills, sheets, subjects)
    rolls.register_history(bot, "Review your rolls and campaign rolls here.", "Open this roll and its remaining choices.",
                           sealed=lambda sheet: render("death_lookup", sheet=sheet))

    @app_commands.autocomplete(sheet=sheets)
    async def typed(interaction, sheet: Sheet = None, name: str = None):
        return await entry.typed_sheet(interaction, sheet, name, "mosh")

    @app_commands.describe(guided="Start a guided draft. Its working name and rolls are public.")
    @app_commands.autocomplete(sheet=sheets)
    async def sheet_command(interaction, sheet: Sheet = None, name: str = None, guided: bool = False):
        return await entry.guided_sheet(interaction, sheet, name, guided, "mosh", usage="build_usage")

    bot.tree.command(name="sheet", description="List or open sheets. Give a name to create a sheet or copy one.")(
        sheet_command if content().creation else typed)

    def options(fn):
        return app_commands.describe(sheet="Your sheet number. Optional with just one sheet.",
                                     advantage=render("roll_advantage"), disadvantage=render("roll_disadvantage"))(fn)

    def fixed(fn):
        return app_commands.describe(bonus=render("roll_bonus"), reason=render("roll_reason"))(fn)

    @bot.tree.command(name="test", description="Roll a Stat Check or Save with an optional skill.")
    @app_commands.autocomplete(sheet=sheets, subject=subjects, skill=skills)
    @fixed
    @options
    async def test(interaction, subject: str, sheet: Sheet = None, skill: str = None,
                   bonus: app_commands.Range[int, 1, 999] = None, reason: app_commands.Range[str, 1, 60] = None,
                   advantage: bool = False, disadvantage: bool = False):
        if subject.casefold() in ("panic", "rest"):
            return await replies.private(interaction, render("roll_unknown"))
        return await roll(interaction, sheet, subject, advantage, disadvantage, skill, bonus, reason)

    @bot.tree.command(name="panic", description="Make a separate Panic Check. For a critical use its button.")
    @app_commands.autocomplete(sheet=sheets)
    @options
    @app_commands.describe(session_edge="Spend your class’s once-per-session advantage on this Panic Check.")
    async def panic(interaction, sheet: Sheet = None, advantage: bool = False, disadvantage: bool = False,
                    session_edge: bool = False):
        return await roll(interaction, sheet, "panic", advantage, disadvantage, session_edge=session_edge)

    @bot.tree.command(name="rest", description="Make a Rest Save using your lowest Save.")
    @app_commands.autocomplete(sheet=sheets, skill=skills)
    @fixed
    @options
    async def rest(interaction, sheet: Sheet = None, skill: str = None,
                   bonus: app_commands.Range[int, 1, 999] = None, reason: app_commands.Range[str, 1, 60] = None,
                   advantage: bool = False, disadvantage: bool = False):
        return await roll(interaction, sheet, "rest", advantage, disadvantage, skill, bonus, reason)
