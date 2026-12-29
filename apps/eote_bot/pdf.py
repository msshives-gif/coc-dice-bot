"""One private copy or one fresh draft. GM copies use the campaign's sheet permission."""
import discord
from discord import app_commands
from discord.ext.commands import GroupCog

from engine.discord import announcer, form_commands, replies, sheet_command
from engine.errors import CharacterError
from engine.text.i18n import Msg
from eotebot import character_pdf, sheet
from eotebot.sheet_forms import FORMS


async def send(it, n, campaign=None):
    def load(tx):
        viewer = form_commands.viewer(tx, it, n, campaign, select="pdf_select", missing="cast_target")
        return character_pdf.values(tx, n, viewer)

    return await form_commands.send(it, FORMS, "character", load, character_pdf.report)


async def cast(cog, it, sheet, campaign):
    try:
        cid = cog.resolve(it, campaign).id
    except CharacterError as exc:
        return await replies.reply_error(it, exc, cog.db_path)
    return await send(it, sheet, cid)


class Pdf(GroupCog, group_name="pdf", group_description="Private copies of official character sheets."):
    def __init__(self, bot, db_path):
        self.path = db_path

    @announcer.command(name="export", description="Get your own character as a filled PDF, including drafts.")
    async def export(self, interaction, sheet: app_commands.Range[int, 1] = None):
        return await form_commands.export_owned(interaction, FORMS, sheet, send)

    @export.autocomplete("sheet")
    async def choices(self, interaction, current: str):
        return await sheet_command.owned_choices(interaction, current)

    @announcer.command(name="import", description="Attach a filled character PDF to make a new draft.")
    async def load(self, interaction, file: discord.Attachment):
        return await form_commands.import_draft(
            interaction, FORMS, file, "eote", lambda raw: raw[FORMS.mapping("character").names["name"]],
            lambda: Msg("pdf_name", box=sheet.label("name")))
