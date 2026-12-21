"""Campaign selection and autocomplete for both command groups."""
from __future__ import annotations

from typing import Optional, Sequence

import discord
from discord import app_commands
from discord.ext import commands

from apps.discord_bot.posts import replies
from apps.discord_bot.posts.panels import Ctx
from cocbot.campaigns.quick_adjust import find_investigator
from cocbot.campaigns.service import KEEPER_ROLES, ROLE_KEEPER, Campaign, CampaignService
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvestigatorService, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg


CAMPAIGN_DESC = "Campaign (defaults to this channel's campaign)"


def campaign_command_context(db_path: str, interaction: discord.Interaction) -> Ctx:
    lang = replies.language(db_path, interaction)
    return Ctx(db_path=db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
               channel_id=getattr(interaction, "channel_id", None))


def campaign_context_for(svc: InvestigatorService, inv: Investigator, channel_id: Optional[int]):
    """The campaign context when ``inv`` is its owner's investigator in this channel's campaign."""
    cctx = CampaignService(svc.conn).context(inv.owner_user_id, channel_id)
    return cctx if cctx is not None and cctx.investigator.id == inv.id else None


def resolve_campaign(svc: CampaignService, user_id: object, channel_id: Optional[object], ref: Optional[str],
                     roles: Sequence[str]) -> Campaign:
    """Explicit campaign, else this channel's campaign, else the only one the user has that role in."""
    if ref:
        if not str(ref).strip().isdigit():
            raise NotFound(Msg("campaign_not_found"))
        camp, _ = svc.get(user_id, int(ref))           # NotFound for non-members
        return camp
    here = svc.campaign_for_channel(channel_id)
    if here is not None and svc.role_of(here.id, user_id) in roles:
        return here
    mine = svc.list_for(user_id, roles)
    if len(mine) == 1:
        return mine[0][0]
    if not mine:
        if here is not None:
            return here         # the service will answer with the right refusal
        raise NotFound(Msg("kp_no_campaigns"))
    raise NotFound(Msg("kp_choose_campaign"))


def resolve_keeper_target(conn, interaction: discord.Interaction, investigator: str, campaign: Optional[str]):
    svc = CampaignService(conn)
    camp = resolve_campaign(svc, interaction.user.id, getattr(interaction, "channel_id", None), campaign,
                            KEEPER_ROLES)
    return camp, find_investigator(svc, interaction.user.id, camp.id, investigator)


class CampaignCogBase(commands.GroupCog):
    def __init__(self, bot: commands.Bot, db_path: str) -> None:
        self.bot = bot
        self.db_path = db_path
        super().__init__()

    def ctx(self, interaction: discord.Interaction) -> Ctx:
        return campaign_command_context(self.db_path, interaction)

    async def _campaign_choices(self, interaction: discord.Interaction, current: str, roles: Sequence[str]):
        with get_conn(self.db_path) as conn:
            mine = CampaignService(conn).list_for(interaction.user.id, roles)
        cur = current.lower().strip()
        return [app_commands.Choice(name=f"{c.name} (#{c.id})"[:100], value=str(c.id))
                for c, _ in mine if not cur or cur in c.name.lower() or cur == str(c.id)][:25]

    async def keeper_campaigns(self, interaction: discord.Interaction, current: str):
        return await self._campaign_choices(interaction, current, KEEPER_ROLES)

    async def primary_campaigns(self, interaction: discord.Interaction, current: str):
        return await self._campaign_choices(interaction, current, (ROLE_KEEPER,))

    async def any_campaigns(self, interaction: discord.Interaction, current: str):
        return await self._campaign_choices(interaction, current, (*KEEPER_ROLES, "player"))
