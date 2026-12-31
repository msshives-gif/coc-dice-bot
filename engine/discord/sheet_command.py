"""Command entry points for journal sheets and their owner-only suggestions."""
import discord

from engine.discord import replies, sheets
from engine.storage.connection import get_conn
from engine.table import audience, contracts
from engine.text.i18n import render


def owned(it, sheet):
    with get_conn(it.client.db_path) as tx:
        game = contracts.current()
        if (game.made_requires_gm or game.made_owner_access) and not audience.sheet_access(tx, it.user.id, sheet):
            return False
        return tx.execute("SELECT 1 FROM live_characters WHERE character_id=? AND owner=?",
                          (sheet, str(it.user.id))).fetchone() is not None


def only_sheet(it):
    """The person's one sheet, when they have exactly one; a maker-owned card is never it."""
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("SELECT character_id,variant FROM live_characters WHERE owner=?",
                          (str(it.user.id),))
        rows = [row for row in rows if not contracts.made(row[1])]
        return rows[0][0] if len(rows) == 1 else None


def selected_sheet(it, sheet):
    return only_sheet(it) if sheet is None else sheet


async def owned_sheet(it, sheet, *, missing=None, denied="jr_sheet_denied"):
    """Omit missing for silent autocomplete. Commands supply the prompt for an ambiguous choice."""
    number = selected_sheet(it, sheet)
    if number is not None and owned(it, number):
        return number
    if missing:
        await replies.private(it, render(missing if number is None else denied))
    return None


def sheet_choices(rows, current, label=None):
    label = label or (lambda number, name, variant: f"#{number} · {name}"[:100])
    return [discord.app_commands.Choice(name=label(n, name, variant), value=n)
            for n, name, *variant in rows if current.casefold() in f"{n} {name}".casefold()][:25]


async def owned_choices(it, current: str, label=None):
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("SELECT character_id, name, variant FROM live_characters WHERE owner=? ORDER BY character_id",
                          (str(it.user.id),))
        game = contracts.current()
        if game.made_requires_gm or game.made_owner_access:
            rows = [(n, name, variant) for n, name, variant in rows if not contracts.made(variant)
                    or audience.sheet_access(tx, it.user.id, n)]
        return sheet_choices(rows, current, label)


async def guided_sheet(it, sheet, name, guided, variant, *, usage, limit=None, open_build=False):
    """Offer a guided start alongside the usual typed sheet operations."""
    if limit is None:
        limit = contracts.current().live_sheet_limit
    if open_build and (not guided or not it.guild_id or not it.channel_id or not contracts.current().commands.open_draft):
        return await replies.private(it, render(usage))
    if guided:
        if sheet is not None and (name or open_build):
            return await replies.private(it, render(usage))
        if sheet is not None:
            return await typed_sheet(it, sheet, None, variant, limit=limit)
        if not name or not name.strip():
            from engine.discord import steps
            game = contracts.current()
            if not game.uses("step_start"):
                return await replies.private(it, render(usage))
            return await steps.begin(it, key="guided", config=game.sheet_starts, share=open_build,
                                     lang=replies.language(it.client.db_path, it))
        await replies.defer_private(it)
        return await sheets.start(it, name, variant, limit=limit, data={"guided": True}, share=open_build)
    return await typed_sheet(it, sheet, name, variant, limit=limit)


async def typed_sheet(interaction, sheet, name, variant, *, limit=None):
    """List, view, start or copy an owned sheet from one command."""
    if limit is None:
        limit = contracts.current().live_sheet_limit
    if sheet is not None and not owned(interaction, sheet):
        return await replies.private(interaction, render("jr_sheet_denied"))
    if name is not None:
        if sheet is None:
            return await sheets.start(interaction, name, variant, limit=limit)
        return await sheets.copy(interaction, sheet, name, limit=limit)
    if sheet is None:
        return await sheets.collection(interaction)
    return await sheets.show(interaction, sheet)
