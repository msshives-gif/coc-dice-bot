"""`/character import`: a form-filled sheet PDF attached to the command becomes a new draft
(cocbot.export.sheet_import), answered privately with what could not be taken as it was and the draft's editor."""
from __future__ import annotations

import asyncio
from engine import launch
import logging
from typing import List

import discord

from engine.discord import replies
from apps.discord_bot.sheet.editor import render_panel
from engine.errors import CharacterError
from engine.storage.connection import busy, get_conn
from cocbot.export import sheet_import as si
from engine.text import limits
from engine.text.i18n import localize, localized_names, render

log = logging.getLogger(__name__)
NOTES_SHOWN = 12             # notes listed on the reply; Review lists them all
READ_SECONDS = 30            # the bot's own limit on reading one file's fields


async def import_command(cog, interaction: discord.Interaction, sheet: discord.Attachment) -> None:
    """Refuse what is not one of the two sheets before anything is made (the size before downloading it); read the
    fields off the event loop; make the draft; answer with the notes and the editor. The file is read into memory
    only, never written to disk, and dropped once its fields are read."""
    ctx = cog.ctx(interaction)
    lang = ctx.lang
    if sheet.size > si.MAX_BYTES:
        await replies.private(interaction, render("b16i_too_big", lang, mb=si.MAX_BYTES // (1024 * 1024)))
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        data = await sheet.read()
    except (discord.HTTPException, discord.NotFound):
        await replies.private(interaction, render("b16i_download_failed", lang))
        return
    try:
        fields = await asyncio.wait_for(launch.blocking(si.fields_from_pdf, data), READ_SECONDS)
        read = si.read_fields(fields)
    except si.ImportRefused as e:
        await replies.private(interaction, "⚠️ " + localize(e.msg, lang))
        return
    except asyncio.TimeoutError:          # a file that takes this long is not one of the two sheets
        await replies.private(interaction, "⚠️ " + render("b16i_malformed", lang))
        return
    finally:
        del data
    await finish_import(interaction, ctx, read)


async def finish_import(interaction: discord.Interaction, ctx, read: si.SheetRead) -> None:
    """The draft made from what was read, and the reply (after the response was deferred)."""
    lang = ctx.lang
    result = None
    try:
        with get_conn(ctx.db_path) as conn:
            result = si.import_sheet(conn, interaction.user.id, read)
            warnings = len(si.finish_warnings(conn, result.investigator))
            names = localized_names(conn)
    except Exception as e:
        if busy(e):
            raise
        if result is not None:          # the draft was kept (the import committed): the reply says so
            log.exception("reading back an imported draft failed")
            await replies.private(interaction, render("fx15x_failed_after", lang, name=result.investigator.name))
            return
        if isinstance(e, CharacterError):
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        log.exception("importing a sheet failed")
        await replies.private(interaction, render("fx15i_failed", lang))
        return
    inv = result.investigator
    kind = {c: localize(si.kind_label(inv), c) for c in ("en", "zh")}
    lines: List[str] = [render("b16i_done", lang, name=inv.name, kind=kind)]
    if result.taken_name:
        lines.append(render("b16i_done_taken", lang, taken=result.taken_name, name=inv.name))
    if result.marks_note:
        lines.append(localize(result.marks_note, lang))
    notes = [f"- {localize(m, lang, names)}" for m in result.notes]
    if notes:
        lines.append(render("b16i_done_notes", lang, n=len(notes)))
    if not warnings:
        last = render("b16i_done_clean", lang)
    else:               # Review opens once an occupation is chosen; until then the editor lists them
        last = render("b16i_done_review" if inv.occupation_id else "fx15i_done_editor", lang, n=warnings)
    text = report_text(lines, notes, lambda n: render("b16i_more", lang, n=n), last)
    try:
        embed, view = render_panel(ctx, inv.id)
    except CharacterError:
        await replies.private(interaction, text)
        return
    await interaction.followup.send(text, embed=embed, view=view, ephemeral=True)


def report_text(head: List[str], notes: List[str], more, last: str, limit: int = limits.MESSAGE) -> str:
    """The import's message within Discord's limit: the head, as many whole notes as fit (at most NOTES_SHOWN), the
    count of the rest (``more(n)``) and the last line (what Review holds), the count and the last line always kept.
    A head too long for even that is fitted by the one rule, the last line still whole."""
    for shown in range(min(len(notes), NOTES_SHOWN), -1, -1):
        rest = len(notes) - shown
        text = "\n".join([*head, *notes[:shown], *([more(rest)] if rest else []), last])
        if len(text) <= limit:
            return text
    tail = "\n".join(filter(None, (more(len(notes)) if notes else "", last)))
    return "\n".join(filter(None, (limits.fit("\n".join(head), limit - len(tail) - 1), limits.fit(tail, limit))))
