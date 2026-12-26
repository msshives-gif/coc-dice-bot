"""Game context and target selection for both command groups."""
from __future__ import annotations

from typing import Optional

import discord

from engine.discord import replies
from apps.discord_bot.posts.panels import Ctx, ctx_for
from cocbot.campaigns.quick_adjust import find_investigator
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvestigatorService
from engine.table.campaigns import resolve_campaign


CAMPAIGN_DESC = "Campaign (defaults to this channel's campaign)"


def campaign_command_context(db_path: str, interaction: discord.Interaction) -> Ctx:
    lang = replies.language(db_path, interaction)
    return ctx_for(db_path, interaction, lang)


def campaign_context_for(svc: InvestigatorService, inv: Investigator, channel_id: Optional[int]):
    """The campaign context when ``inv`` is its owner's investigator in this channel's campaign."""
    cctx = CampaignService(svc.conn).context(inv.owner_user_id, channel_id)
    return cctx if cctx is not None and cctx.investigator.id == inv.id else None


def resolve_keeper_target(conn, interaction: discord.Interaction, investigator: str, campaign: Optional[str]):
    svc = CampaignService(conn)
    camp = resolve_campaign(svc, interaction.user.id, getattr(interaction, "channel_id", None), campaign,
                            KEEPER_ROLES)
    return camp, find_investigator(svc, interaction.user.id, camp.id, investigator)
