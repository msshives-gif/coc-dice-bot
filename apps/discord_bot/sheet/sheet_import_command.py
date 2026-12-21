"""`/character import`: a form-filled sheet PDF attached to the command becomes a new draft
(cocbot.export.sheet_import), answered privately with what could not be taken as it was and the draft's editor."""
from __future__ import annotations

import asyncio
import logging
from typing import List

import discord

from apps.discord_bot.posts.panels import error_text
from apps.discord_bot.sheet.editor_views import render_panel
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.export import sheet_import as si
from cocbot.i18n import localize, localized_names, render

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
        await interaction.response.send_message(render("b16i_too_big", lang, mb=si.MAX_BYTES // (1024 * 1024)),
                                                ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        data = await sheet.read()
    except (discord.HTTPException, discord.NotFound):
        await interaction.followup.send(render("b16i_download_failed", lang), ephemeral=True)
        return
    try:
        fields = await asyncio.wait_for(asyncio.to_thread(si.fields_from_pdf, data), READ_SECONDS)
        read = si.read_fields(fields)
    except si.ImportRefused as e:
        await interaction.followup.send("⚠️ " + localize(e.msg, lang), ephemeral=True)
        return
    except asyncio.TimeoutError:          # a file that takes this long is not one of the two sheets
        await interaction.followup.send("⚠️ " + render("b16i_malformed", lang), ephemeral=True)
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
        if result is not None:          # the draft was kept (the import committed): the reply says so
            log.exception("reading back an imported draft failed")
            await interaction.followup.send(render("fx15x_failed_after", lang, name=result.investigator.name),
                                            ephemeral=True)
            return
        if isinstance(e, CharacterError):
            await interaction.followup.send(error_text(e, ctx), ephemeral=True)
            return
        log.exception("importing a sheet failed")
        await interaction.followup.send(render("fx15i_failed", lang), ephemeral=True)
        return
    inv = result.investigator
    kind = {c: localize(si.kind_label(inv), c) for c in ("en", "zh")}
    lines: List[str] = [render("b16i_done", lang, name=inv.name, kind=kind)]
    if result.taken_name:
        lines.append(render("b16i_done_taken", lang, taken=result.taken_name, name=inv.name))
    if result.marks_note:
        lines.append(localize(result.marks_note, lang))
    if result.notes:
        lines.append(render("b16i_done_notes", lang, n=len(result.notes)))
        lines += [f"- {localize(m, lang, names)}" for m in result.notes[:NOTES_SHOWN]]
        if len(result.notes) > NOTES_SHOWN:
            lines.append(render("b16i_more", lang, n=len(result.notes) - NOTES_SHOWN))
    if not warnings:
        lines.append(render("b16i_done_clean", lang))
    else:               # Review opens once an occupation is chosen; until then the editor lists them
        lines.append(render("b16i_done_review" if inv.occupation_id else "fx15i_done_editor", lang, n=warnings))
    text = _fit(lines)
    try:
        embed, view = render_panel(ctx, inv.id)
    except CharacterError:
        await interaction.followup.send(text, ephemeral=True)
        return
    await interaction.followup.send(text, embed=embed, view=view, ephemeral=True)


def _fit(lines: List[str], limit: int = 2000) -> str:
    """Whole lines within Discord's message limit; the last line (what Review holds) always kept."""
    last = lines[-1]
    out: List[str] = []
    for line in lines[:-1]:
        if sum(len(x) + 1 for x in out) + len(line) + len(last) + 2 > limit:
            out.append("…")
            break
        out.append(line)
    return "\n".join([*out, last])[:limit]
