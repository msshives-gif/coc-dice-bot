"""First-hand belief on the loss post and voluntary belief in the sheet editor."""
from __future__ import annotations

import discord

from apps.discord_bot.views import OwnedView, reply_error
from cocbot.campaigns import belief
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, render


def _line(price, lang, prompt=False):
    text = render("fx17c3_confirm" if prompt else "fx17c3_converted", lang, name=price.name,
                  mythos=price.mythos, old=price.old, new=price.new, lost=price.old-price.new)
    if price.halved:
        text += "\n" + render("b16n_hardened_halved", lang, name=price.name, rolled=price.mythos,
                             loss=price.mythos // 2)
    return text


async def convert(interaction, ctx, iid, *, encounter=None, confirmed=None, private_loss=False):
    from apps.discord_bot.sanity_day_views import follow, send_post
    from apps.discord_bot.keeper_views import announce, post_channel
    try:
        actor = interaction.user.id
        if encounter is None and actor != ctx.owner_id:
            raise InvalidState(Msg("fx17c3_owner"))
        channel = interaction.channel_id
        if private_loss:
            # A Keeper can enter an adjustment privately from outside the campaign.
            channel = post_channel(ctx.db_path, encounter.campaign_id, channel)
            if channel is None:
                raise InvalidState(Msg("fx17c3_channel"))
        with get_conn(ctx.db_path) as db:
            paid, news, marked = belief.convert(db, actor, iid, channel, ctx.lang,
                                                encounter=encounter, confirmed=confirmed)
    except CharacterError as exc:
        await reply_error(interaction, exc, ctx)
        return False
    text = _line(paid, ctx.lang)
    view = None
    if marked:
        text += "\n" + render("b16n_hardened_set", ctx.lang, name=paid.name)
    if news:
        lines, view, _ = follow(ctx.db_path, actor, paid.campaign, iid, news.event_id, ctx.lang, assessed=news)
        text = "\n".join([text, *lines])
    elif paid.campaign is None and paid.old > paid.new:
        if paid.new == 0:
            text += "\n" + render("cs_s_int_at_zero", ctx.lang, name=paid.name, loss=paid.old)
        elif paid.old - paid.new >= 5:
            text += "\n" + render("qa_san_insanity", ctx.lang, loss=paid.old-paid.new)
    if str(channel) != str(interaction.channel_id):
        await interaction.response.send_message(_line(paid, ctx.lang), ephemeral=True)
        await announce(interaction, ctx.db_path, paid.campaign, text, ctx.lang, view)
    else:
        await send_post(interaction, text, view, ephemeral=paid.campaign is None)
    return True


class ConfirmBelief(OwnedView):
    def __init__(self, ctx, iid, price):
        super().__init__(ctx)
        self.iid, self.price = iid, price
        self.confirm_button.label = label("fx17c3_choose", ctx.lang, 80)

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def confirm_button(self, interaction, button):
        if await convert(interaction, self.ctx, self.iid, confirmed=self.price):
            self.stop()


async def choose(interaction, ctx, iid):
    try:
        if interaction.user.id != ctx.owner_id:
            raise InvalidState(Msg("fx17c3_owner"))
        with get_conn(ctx.db_path) as conn:
            cost = belief.price(conn, interaction.user.id, iid, interaction.channel_id)
    except CharacterError as exc:
        await reply_error(interaction, exc, ctx)
        return
    await interaction.response.send_message(_line(cost, ctx.lang, prompt=True), ephemeral=True,
                                            view=ConfirmBelief(ctx, iid, cost))
