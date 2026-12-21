"""Select a campaign and participant for a Keeper's sheet, PDF or concealed check."""
from __future__ import annotations

from typing import Optional

import discord

from cocbot.campaigns.quick_adjust import find_investigator
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService


def _ctx(db_path: str, interaction: discord.Interaction):
    from apps.discord_bot.campaigns.campaign_context import _ctx as campaign_ctx
    return campaign_ctx(db_path, interaction)


def _resolve(conn, interaction: discord.Interaction, investigator: str, campaign: Optional[str]):
    from apps.discord_bot.campaigns.campaign_context import resolve_campaign
    svc = CampaignService(conn)
    camp = resolve_campaign(svc, interaction.user.id, getattr(interaction, "channel_id", None), campaign,
                            KEEPER_ROLES)
    return camp, find_investigator(svc, interaction.user.id, camp.id, investigator)
