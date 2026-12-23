"""Offer campaigns to join after an investigator is finished."""
from __future__ import annotations

from typing import Optional

import discord

from engine.discord import replies
from apps.discord_bot.posts.panels import Ctx, OwnedView
from apps.discord_bot.posts.questions import Question
from apps.discord_bot.campaigns.rejoin import announce_join
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import playing_campaign
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import label, render


def join_offers(conn, user_id: object, channel_id: Optional[object], inv: Investigator) -> list:
    """The campaigns the Finish message offers to join: in a channel of an active campaign whose Keeper (or
    assistant) the player is not, with an investigator in no campaign: that campaign, then the one the draft
    was made for when it is another active one the player does not run. Elsewhere: none."""
    svc = CampaignService(conn)
    here = svc.campaign_for_channel(channel_id)
    if here is None or playing_campaign(conn, inv.id) is not None:
        return []
    found = [here]
    made_for = svc._campaign(inv.creation_campaign_id) if inv.creation_campaign_id else None
    if made_for is not None and made_for.status == "active" and made_for.id != here.id:
        found.append(made_for)
    return [c for c in found if svc.role_of(c.id, user_id) not in KEEPER_ROLES]


class JoinOfferView(Question, OwnedView):
    """One "Join <campaign>" button per offered campaign: what ``/campaign join`` does with this investigator."""

    def __init__(self, ctx: Ctx, investigator_id: int, campaigns: list):
        super().__init__(ctx)
        self.investigator_id = investigator_id
        for camp in campaigns:
            b = discord.ui.Button(label=label("un_btn_join", ctx.lang, 80, campaign=camp.name),
                                  style=discord.ButtonStyle.primary, emoji="🎲")
            from apps.discord_bot.posts.questions import Decision
            question = Decision(b).ask(ctx.db_path, "join.offer", "opener", user=ctx.owner_id, investigator=investigator_id,
                                       channel=ctx.channel_id, data=dict(campaign=camp.id, guild=ctx.guild_id))
            b.callback = self._joiner(camp.id, question)  # type: ignore[assignment]
            self.add_item(b)

    def _joiner(self, campaign_id: int, question):
        async def join(interaction: discord.Interaction) -> None:
            from apps.discord_bot.campaigns.campaign_cog import join_action
            try:
                from apps.discord_bot.campaigns.campaign_confirmations import press
                text, post, offers = press(self.ctx, interaction, campaign_id, "join",
                                   lambda tx: join_action(tx, self.ctx.owner_id, campaign_id, self.investigator_id,
                                                          self.ctx.lang),
                                   hero=self.investigator_id, question=question, answer=campaign_id)
            except CharacterError as e:
                await replies.reply_error(interaction, e, self.ctx.db_path)
                return
            await replies.edit_private(interaction, text, fallback=True)   # joined: say so, even anew
            self.stop()
            await announce_join(interaction, self.ctx, campaign_id, post, offers)
        return join


async def offer_join(interaction: discord.Interaction, ctx: Ctx, investigator_id: int) -> None:
    """After Finish has answered: in a campaign's channel, a follow-up offering to join it (join_offers)."""
    with get_conn(ctx.db_path) as conn:
        inv = InvestigatorService(conn).get(ctx.owner_id, investigator_id)
        offers = join_offers(conn, ctx.owner_id, ctx.channel_id, inv)
    if offers:
        await replies.private(interaction, render("un_join_offer", ctx.lang, name=inv.name),
                              view=JoinOfferView(ctx, inv.id, offers))
