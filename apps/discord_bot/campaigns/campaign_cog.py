"""The /campaign commands for creating, inspecting, joining and leaving campaigns."""
from __future__ import annotations

from typing import Optional

import discord
from discord import app_commands

from apps.discord_bot.campaigns.campaign_context import CAMPAIGN_DESC
from apps.discord_bot.posts.option_labels import value_for
from engine.discord import announcer, campaign_commands
from engine.discord.campaign_commands import CampaignCogBase


# /campaign create's ruleset (the same two as /keeper rules ruleset:, see keeper/rule_options.py)
_CREATE_RULESETS = [app_commands.Choice(name="Standard Call of Cthulhu 7e", value="coc7e"),
                    app_commands.Choice(name="Pulp Cthulhu", value="pulp")]


class CampaignCog(CampaignCogBase, group_name="campaign", group_description="Campaigns: create, join, leave"):
    @announcer.command(name="create", description="Create a campaign; you become its Keeper")
    @app_commands.describe(name="Campaign name", link_channel="Link this channel to the campaign (default: yes)",
                           ruleset="Standard 7e or Pulp Cthulhu (default: the bot's default; /keeper rules changes it)")
    @app_commands.choices(ruleset=_CREATE_RULESETS)
    async def create(self, interaction: discord.Interaction, name: str, link_channel: bool = True,
                     ruleset: Optional[app_commands.Choice[str]] = None) -> None:
        settings = {"ruleset": ruleset.value} if ruleset is not None else {}
        await campaign_commands.create(self, interaction, name, link_channel, **settings)

    @announcer.command(name="info", description="Show this channel's campaign, its Keeper and its rules")
    async def info(self, interaction: discord.Interaction) -> None:
        await campaign_commands.info(self, interaction)

    @announcer.command(name="join", description="Join a campaign with one of your ready investigators")
    @app_commands.describe(investigator="Your investigator (name or #id)", campaign=CAMPAIGN_DESC)
    async def join(self, interaction: discord.Interaction, investigator: str, campaign: Optional[str] = None) -> None:
        await campaign_commands.join(self, interaction, investigator, campaign)

    join.autocomplete("campaign")(CampaignCogBase.invited_campaigns)

    @join.autocomplete("investigator")
    async def join_investigators(self, interaction: discord.Interaction, current: str):
        """Keep the engine's ready-only list and name search. All live investigators fit in one menu."""
        matches = await self.join_characters(interaction, current)
        number = current.strip().removeprefix("#")
        if number.isdecimal():
            visible = await self.join_characters(interaction, "")
            matches = [c for c in visible if c.value == number] + [c for c in matches if c.value != number]
        return matches

    @announcer.command(name="leave", description="Leave a campaign (your investigator keeps its values)")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def leave(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        if campaign and " (#" in campaign:
            campaign = value_for(campaign, await self.any_campaigns(interaction, campaign))
        await campaign_commands.leave(self, interaction, campaign)

    leave.autocomplete("campaign")(CampaignCogBase.any_campaigns)
