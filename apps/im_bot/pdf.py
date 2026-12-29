"""Private copies and fresh typed drafts. Resolve the reader again at delivery."""
import discord
from discord import app_commands

from engine.discord import announcer, campaign_commands, form_commands, sheet_command
from engine.errors import InvalidState
from engine.table import audience, contracts
from engine.table.campaigns import campaign_reference, resolve_campaign
from engine.table.roster import roster
from engine.text.i18n import Msg
from apps.im_bot.campaigns import GM
from imbot import character_pdf, party_pdf
from imbot.sheet_forms import FORMS, label


async def send(it, number, *, cast=False, campaign=None):
    def load(tx):
        cid = None
        if cast:
            cid = resolve_campaign(roster(tx), it.user.id, it.channel_id, campaign_reference(campaign),
                                   audience.gm_roles(), linked_refusal="camp_linked_role").id
            access = campaign_commands.gm_sheet_access(tx, it.user.id, number, cid, missing="cast_target")
        else:
            access = audience.sheet_access(tx, it.user.id, number)
            if not access:
                raise InvalidState(Msg("sheetpdf_select"))
        viewer = contracts.Viewing(str(it.user.id), number, "en", it.channel_id, access=access.mode, campaign=cid)
        return character_pdf.values(tx, number, viewer)

    return await form_commands.send(it, FORMS, "character", load, character_pdf.report, deferred=True)


class Pdf(campaign_commands.CampaignCogBase, group_name="pdf",
          group_description="Private copies of official character sheets."):
    parse_campaign = staticmethod(campaign_reference)
    linked_refusal = "camp_linked_role"

    @announcer.command(defer_private=True, name="export", description="Get your own character as a filled PDF, including drafts.")
    async def export(self, interaction, sheet: app_commands.Range[int, 1] = None):
        return await form_commands.export_owned(interaction, FORMS, sheet, send)

    @export.autocomplete("sheet")
    async def choices(self, interaction, current: str):
        return await sheet_command.owned_choices(interaction, current)

    @announcer.command(defer_private=True, name="import", description="Attach a filled character PDF to make a new draft.")
    async def load(self, interaction, file: discord.Attachment):
        return await form_commands.import_draft(
            interaction, FORMS, file, "im", lambda raw: raw[FORMS.mapping("character").names["name"]],
            lambda: Msg("sheetpdf_name", box=label("name")), deferred=True)

    @announcer.command(defer_private=True, name="cast", description="As GM, get a private character PDF for a cast member.")
    async def cast(self, interaction, sheet: app_commands.Range[int, 1], campaign: str = None):
        return await send(interaction, sheet, cast=True, campaign=campaign)

    cast.autocomplete("sheet")(GM.cast_choices)

    @announcer.command(defer_private=True, name="party", description="Get this campaign’s party PDF. GMs can name a campaign by number.")
    async def party(self, interaction, campaign: str = None):
        def load(tx):
            return party_pdf.values(tx, interaction.user.id, interaction.channel_id, campaign_reference(campaign))

        return await form_commands.send(interaction, FORMS, "party", load, character_pdf.report, deferred=True)
