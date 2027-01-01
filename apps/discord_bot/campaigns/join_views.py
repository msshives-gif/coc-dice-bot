"""Offer campaigns to join after an investigator is finished."""
from __future__ import annotations

from typing import Optional

import discord
from discord.utils import escape_markdown

from engine.discord import merged, replies, sheet_editor
from engine.discord.campaign_commands import join_action
from engine.discord.campaign_screen import press
from apps.discord_bot.posts.panels import Ctx, OwnedView
from apps.discord_bot.posts.questions import Question
from apps.discord_bot.campaigns.rejoin import announce_join
from cocbot.campaigns.service import CampaignService
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import playing_campaign
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, render
from engine.table import audience, contracts


def join_offers(conn, user_id: object, channel_id: Optional[object], inv: Investigator):
    """Check each Finish destination independently. Joining rechecks under the write lock."""
    svc = CampaignService(conn)
    here = svc.campaign_for_channel(channel_id)
    if playing_campaign(conn, inv.id) is not None:
        return
    found = []
    made_for = svc.campaign(inv.creation_campaign_id) if inv.creation_campaign_id else None
    if made_for and made_for.status == "active":
        found.append(made_for)
    else:
        invited = svc.list_for(user_id, statuses=("invited",))
        if len(invited) == 1 and len(InvestigatorService(conn).list(user_id)) == 1:
            found.append(invited[0][0])
    if here and all(c.id != here.id for c in found):
        found.append(here)
    for camp in found:
        if audience.is_gm(conn, camp.id, user_id):
            yield camp, Msg("keepers_do_not_join")
            continue
        try:
            svc._check_join(camp.id, user_id, inv, named=True)
        except CharacterError as exc:
            yield camp, exc.args[0]
        else:
            yield camp, None


def restore_offer(conn, ctx, iid, destination):
    """The saved invitation is for this campaign only, even on a card with two offers."""
    campaign = CampaignService(conn).campaign(destination)
    if not campaign or campaign.status != "active":
        raise InvalidState(Msg("fxcc_ended"))
    return JoinOfferView(ctx, iid, [campaign])


class JoinOfferView(Question, OwnedView):
    """One "Join <campaign>" button per offered campaign: what ``/campaign join`` does with this investigator."""

    def __init__(self, ctx: Ctx, investigator_id: int, campaigns: list):
        super().__init__(ctx)
        self.investigator_id = investigator_id
        for index, camp in enumerate(campaigns):
            b = discord.ui.Button(label=label("un_btn_join", ctx.lang, 80, campaign=camp.name),
                                  style=discord.ButtonStyle.secondary if index else discord.ButtonStyle.success,
                                  row=4, emoji="🎲")
            from apps.discord_bot.posts.questions import Decision
            question = Decision(b).ask(ctx.db_path, "join.offer", "opener", user=ctx.owner_id, investigator=investigator_id,
                                       channel=ctx.channel_id, data=dict(campaign=camp.id, guild=ctx.guild_id))
            b.callback = self._joiner(camp.id, question)  # type: ignore[assignment]
            self.add_item(b)
            if not index:
                self.join_button = b

    def _joiner(self, campaign_id: int, question):
        async def join(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.ctx.owner_id:
                return await replies.refuse(interaction, "not_yours", self.ctx.db_path)

            def accept(tx):
                # This stored offer identifies a campaign the player was shown.
                camp = CampaignService(tx).campaign(campaign_id)
                if camp and camp.status == "archived":
                    raise InvalidState(Msg("fxcc_ended"))
                return join_action(tx, self.ctx.owner_id, campaign_id, self.investigator_id, self.ctx.lang)

            try:
                text, post, offers, notify = press(self.ctx, interaction, campaign_id, "join", accept,
                                                   character=self.investigator_id, question=question, answer=campaign_id)
            except CharacterError as e:
                await replies.reply_error(interaction, e, self.ctx.db_path)
                return
            # Joining advances the revision and can change which actions are available.
            embed, view = self.redraw()
            await replies.edit_private(interaction, text, view, embed=embed, fallback=True)
            self.stop()
            await announce_join(interaction, self.ctx, campaign_id, post, offers, notify=notify)
        return join

    def redraw(self):
        ctx = self.ctx
        owner = contracts.Viewing(str(ctx.owner_id), self.investigator_id, ctx.lang,
                                  ctx.channel_id, ctx.guild_id, audience.EDIT)
        return sheet_editor.panel(ctx.db_path, owner)

    def move_to(self, view):
        for button in list(self.children):
            self.remove_item(button)
            view.add_item(button)
            if not hasattr(view, "join_button"):
                view.join_button = button
            else:
                button.style = discord.ButtonStyle.secondary

    async def reopen(self, interaction, offers, *, notice=None):
        """Keep the original questions on the same sheet after a restart."""
        try:
            embed, view = self.redraw()
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, self.ctx.db_path)
        if not hasattr(view, "select_button"):
            return await replies.private(interaction, render("action_gone", self.ctx.lang))
        view.select_button.style = discord.ButtonStyle.secondary
        for offer in offers:
            offer.move_to(view)
        await replies.edit_private(interaction, notice or render("con1c_recovered", self.ctx.lang), view,
                                   embed=embed, fallback=True)


def finish_offer(interaction, investigator_id, view, *, ctx=None):
    """Keep the saved invitation on the private receipt, including basic Finish."""
    if hasattr(view, "select_button"):
        view.select_button.style = discord.ButtonStyle.secondary
    if ctx is None:
        from apps.discord_bot.campaigns.campaign_context import campaign_command_context
        ctx = campaign_command_context(interaction.client.db_path, interaction)
    with get_conn(ctx.db_path) as conn:
        inv = InvestigatorService(conn).get(ctx.owner_id, investigator_id)
        destinations = list(join_offers(conn, ctx.owner_id, ctx.channel_id, inv))
        if not destinations:
            invited = CampaignService(conn).list_for(ctx.owner_id, statuses=("invited",))
            if invited and playing_campaign(conn, inv.id) is None:
                return merged.join_text(interaction, render("join_choose", ctx.lang, number=inv.id))
            return ""
    offers = [camp for camp, reason in destinations if not reason]
    buttons = JoinOfferView(ctx, inv.id, offers)
    lines = []
    for button, camp in zip(buttons.children, offers):
        lines.append(render("join_offer_command", ctx.lang, button=escape_markdown(button.label),
                            number=inv.id, target=camp.id))
    buttons.move_to(view)
    lines.extend(render("join_offer_blocked", ctx.lang, campaign=escape_markdown(camp.name), reason=reason)
                 for camp, reason in destinations if reason)
    return merged.join_text(interaction, "\n".join(lines))
