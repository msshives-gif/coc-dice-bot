"""Discord command signatures and selections. The journal authorizes the writes."""
import time

import discord
from discord import app_commands
from discord.ext.commands import GroupCog

from engine.discord import announcer, replies, rolls, sheets
from engine.storage.connection import get_conn
from engine.table.contracts import Change
from engine.text.i18n import render
from imbot.content import content
from imbot.rolls import COUNT_LIMIT, KINDS, MODIFIER_LIMIT, SL_LIMIT
from imbot.subjects import VALUE_LIMIT, finished_sheets, split_selection


PositiveID = app_commands.Range[int, 1]
SourceCount = app_commands.Range[int, 0, COUNT_LIMIT]
RollValue = app_commands.Range[int, -VALUE_LIMIT, VALUE_LIMIT]
Modifier = app_commands.Range[int, -MODIFIER_LIMIT, MODIFIER_LIMIT]
Levels = app_commands.Range[int, -SL_LIMIT, SL_LIMIT]

SHEET_HINT = "Your sheet number. Omit when you have just one."


def _owned(it, sheet):
    with get_conn(it.client.db_path) as tx:
        return tx.execute("SELECT 1 FROM characters WHERE character_id=? AND owner=?",
                          (sheet, str(it.user.id))).fetchone() is not None


def _only_sheet(it):
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("SELECT character_id FROM characters WHERE owner=? LIMIT 2",
                          (str(it.user.id),)).fetchall()
        return rows[0][0] if len(rows) == 1 else None


def _sheet_choices(rows, current):
    return [app_commands.Choice(name=f"#{n} · {name}", value=n)
            for n, name in rows if current.casefold() in f"{n} {name}".casefold()][:25]


async def _sheets(it, current: str):
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("SELECT character_id, name FROM characters WHERE owner=? ORDER BY character_id",
                          (str(it.user.id),))
        return _sheet_choices(rows, current)


async def _roll_sheets(it, current: str):
    with get_conn(it.client.db_path) as tx:
        return _sheet_choices(finished_sheets(tx, str(it.user.id)), current)


async def _subjects(it, current: str):
    if it.namespace.value is not None:
        return []
    sheet = it.namespace.sheet if it.namespace.sheet is not None else _only_sheet(it)
    return await rolls.suggestions(it, current, sheet)


async def _contests(it, current: str):
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("""
            SELECT contests.contest_id, label FROM contests JOIN tests ON test_id=first_test_id
            WHERE contests.channel=? AND starter<>? AND state='open' AND until>=?
            ORDER BY contests.contest_id DESC
        """, (str(it.channel_id), str(it.user.id), int(time.time())))
        return [app_commands.Choice(name=f"#{n} · {label}"[:100], value=n)
                for n, label in rows if current.casefold() in f"{n} {label}".casefold()][:25]


async def _test(it, subject, sheet, value, contest, **options):
    selected, subject = split_selection(subject)
    if selected is not None and sheet is not None and selected != sheet:
        return await replies.private(it, render("sheet_conflict", selected=selected, sheet=sheet))
    if value is None and sheet is None:
        sheet = selected or _only_sheet(it)
        if sheet is None:
            return await replies.private(it, render("select_test"))
    return await rolls.start(it, subject, options, character=sheet, number=value, contest=contest)


def _choices(names):
    return [app_commands.Choice(name=name, value=name) for name in names]


def register(bot):
    # Construct choices only after the private file has passed validation.
    data = content()

    options = {
        "subject": "Characteristic, skill, specialisation or a name for a roll without a sheet.",
        "sheet": SHEET_HINT,
        "value": "Supply a score instead of using a sheet.",
        "kind": "Without a sheet, select which double reminder to show.",
        "difficulty": f"Difficulty. Defaults to {data.default}.",
        "modifier": "Other change to the target, positive or negative.",
        "advantage": "Number of Advantage sources before any purchases.",
        "disadvantage": "Number of Disadvantage sources.",
        "added": "Total SL adjustment before Fate purchases.",
        "buy": "Ordinary Fate to spend on Advantage.",
        "buy_extra": "Extra Fate to spend on Advantage.",
        "choose": "Burn one Fate to pick a number from 1 to 100.",
        "no_spend": "Block Fate spending on this test. Burning remains available.",
    }

    def test_options(callback):
        kinds = [app_commands.Choice(name=render("kind_"+k), value=k) for k in KINDS]
        app_commands.describe(**options)(callback)
        app_commands.choices(difficulty=_choices(data.difficulties), kind=kinds)(callback)
        return app_commands.autocomplete(subject=_subjects, sheet=_roll_sheets)(callback)

    @bot.tree.command(name="sheet", description="List or view sheets. Add a name to create or copy one.")
    @app_commands.describe(sheet="View this sheet, or copy it if you also supply a name.",
                           name="Name for a new sheet or a copy.")
    @app_commands.autocomplete(sheet=_sheets)
    async def sheet_command(interaction, sheet: PositiveID = None, name: str = None):
        if sheet is not None and not _owned(interaction, sheet):
            return await replies.private(interaction, render("jr_sheet_denied"))
        if name is not None:
            if sheet is None:
                return await sheets.start(interaction, name, "im", limit=100)
            return await sheets.copy(interaction, sheet, name, limit=100)
        if sheet is None:
            return await sheets.collection(interaction)
        return await sheets.show(interaction, sheet)

    @bot.tree.command(name="test", description="Make a test or invite another player to oppose it.")
    @app_commands.describe(opposed="Open a contest in this channel.")
    @test_options
    async def test(interaction, subject: str, sheet: PositiveID = None, value: RollValue = None, kind: str = None,
                   difficulty: str = data.default, modifier: Modifier = 0, advantage: SourceCount = 0, disadvantage: SourceCount = 0,
                   added: Levels = 0, buy: SourceCount = 0, buy_extra: SourceCount = 0, choose: app_commands.Range[int, 1, 100] = None,
                   no_spend: bool = False, opposed: bool = False):
        await _test(interaction, subject, sheet, value, "open" if opposed else None, kind=kind,
                    difficulty=difficulty, modifier=modifier, advantage=advantage, disadvantage=disadvantage,
                    added=added, buy=buy, buy_extra=buy_extra, choose=choose, no_spend=no_spend)

    @bot.tree.command(name="answer", description="Answer an open contest here with your own test settings.")
    @app_commands.describe(contest="Open contest number shown on the invitation.")
    @app_commands.autocomplete(contest=_contests)
    @test_options
    async def answer(interaction, contest: PositiveID, subject: str, sheet: PositiveID = None, value: RollValue = None, kind: str = None,
                     difficulty: str = data.default, modifier: Modifier = 0, advantage: SourceCount = 0, disadvantage: SourceCount = 0,
                     added: Levels = 0, buy: SourceCount = 0, buy_extra: SourceCount = 0, choose: app_commands.Range[int, 1, 100] = None,
                     no_spend: bool = False):
        with get_conn(interaction.client.db_path) as tx:
            here = tx.execute("SELECT 1 FROM contests WHERE contest_id=? AND channel=?",
                              (contest, str(interaction.channel_id))).fetchone()
        if not here:
            return await replies.private(interaction, render("jr_invitation_missing"))
        await _test(interaction, subject, sheet, value, contest, kind=kind, difficulty=difficulty,
                    modifier=modifier, advantage=advantage, disadvantage=disadvantage, added=added,
                    buy=buy, buy_extra=buy_extra, choose=choose, no_spend=no_spend)

    @bot.tree.command(name="rolls", description="Privately review a roll or your recent rolls in this channel.")
    @app_commands.describe(number="Roll number. Either side opens the comparison.")
    async def recent(interaction, number: PositiveID = None):
        await rolls.history(interaction, number)

    @bot.tree.command(name="help", description="Show a private guide to sheets, tests, contests and Fate.")
    async def help_page(interaction):
        reminders = "\n".join("• " + line for line in data.reminders)
        embed = discord.Embed(colour=0x936C32, description=render("help_body", reminders=reminders))
        await replies.private(interaction, render("im_title"), embed=embed)


def fate_commands(bot, db_path):
    """Create the cog after bootstrap so its choices use this installation's data."""
    sheets.register_change(bot, "session")
    data = content()

    async def change(it, sheet, kind, **values):
        target = _only_sheet(it) if sheet is None else sheet
        if target is None:
            return await replies.private(it, render("select_sheet"))
        if not _owned(it, target):
            return await replies.private(it, render("jr_sheet_denied"))
        await sheets.change(it, Change(kind, target, (), "", values))

    class Fate(GroupCog, group_name="fate", group_description="Refresh Fate or record a use outside a test."):
        @announcer.command(name="session", description="Confirm a new session for one of your sheets.")
        @app_commands.describe(sheet=SHEET_HINT)
        @app_commands.autocomplete(sheet=_sheets)
        async def session(self, interaction, sheet: PositiveID = None):
            await change(interaction, sheet, "session")

        @announcer.command(name="other", description="Pay one point for an effect you apply at the table.")
        @app_commands.describe(sheet=SHEET_HINT, use="Choose the effect.", source="For spending, choose the point pool.")
        @app_commands.choices(use=_choices(data.uses), source=[app_commands.Choice(name="Ordinary", value="now"),
                                                            app_commands.Choice(name="Extra", value="extra")])
        @app_commands.autocomplete(sheet=_sheets)
        async def other(self, interaction, use: str, source: str = None, sheet: PositiveID = None):
            await change(interaction, sheet, "fate_other", use=use, source=source)

    return Fate()
