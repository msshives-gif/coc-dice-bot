"""First-hand belief on the loss post and voluntary belief in the sheet editor."""
from __future__ import annotations

import discord

from apps.discord_bot.questions import Question, QuestionView, QuestionModal

from apps.discord_bot.views import OwnedView, reply_error
from cocbot.campaigns import belief
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, render


def _line(price, lang, prompt=False):
    if price.old == price.new:
        code = "fx18q_free_confirm" if prompt else "fx18q_free"
    else:
        code = "fx17c3_confirm" if prompt else "fx17c3_converted"
    text = render(code, lang, name=price.name,
                  mythos=price.mythos, old=price.old, new=price.new, lost=price.old-price.new)
    if price.mythos != price.sheet_mythos:
        text += "\n" + render("fx17y_at_loss", lang, used=price.mythos, sheet=price.sheet_mythos)
    if price.halved:
        text += "\n" + render("b16n_hardened_halved", lang, name=price.name, rolled=price.mythos,
                             loss=price.mythos // 2)
    return text


async def convert(interaction, ctx, iid, *, encounter=None, confirmed=None, private_loss=False,
                  pending=None, question=None, over=None, luck=None, decision=None):
    from apps.discord_bot.sanity_day_views import follow, send_post
    from apps.discord_bot.keeper_views import announce, post_channel
    try:
        actor = ctx.owner_id
        if pending is None and interaction.user.id != actor:
            raise InvalidState(Msg("fx17c3_owner"))
        channel = interaction.channel_id
        if private_loss:
            # A Keeper can enter an adjustment privately from outside the campaign.
            channel = post_channel(ctx.db_path, encounter.campaign_id, channel)
            if channel is None:
                raise InvalidState(Msg("fx17c3_channel"))
        offer = question or decision
        with (offer.answering(interaction, "believe" if over is None else str(over))
              if offer else get_conn(ctx.db_path)) as db:
            result = belief.convert(db, actor, iid, channel, ctx.lang, encounter=encounter, confirmed=confirmed,
                                    pending=pending, keeper=interaction.user.id, over=over, luck=luck)
    except CharacterError as exc:
        await reply_error(interaction, exc, ctx)
        return False
    if isinstance(result, belief.PendingLuck):
        from apps.discord_bot.questions import Decision
        from dataclasses import asdict
        view = OwnedView(ctx)
        button = discord.ui.Button(label=label("fx18q_convert", ctx.lang, 80), style=discord.ButtonStyle.danger)

        async def confirm(press):
            if await convert(press, ctx, iid, encounter=encounter, private_loss=private_loss, luck=result, decision=offer):
                view.stop()

        button.callback = confirm
        view.add_item(button)
        offer = Decision(button).ask(ctx.db_path, "belief.luck", "opener", user=ctx.owner_id, campaign=result.price.campaign,
                                     investigator=iid, channel=ctx.channel_id, event=result.source,
                                     premises={"reducible": result.source}, data=dict(price=asdict(result.price), source=result.source,
                                     news=asdict(encounter), private=private_loss, guild=ctx.guild_id))
        await interaction.response.send_message(render("fx18q_ask", ctx.lang, name=result.price.name),
                                                view=view, ephemeral=True)
        return True
    if result is None:
        await question._close(interaction, "fx18q_wait")
        if encounter is not None:
            await announce(interaction, ctx.db_path, encounter.campaign_id,
                           render("fx18q_wait", ctx.lang, name=pending.price.name), ctx.lang, None)
        return True
    if isinstance(result, belief.PendingBout):
        from apps.discord_bot.sanity_loss_views import BoutQuestionView

        async def answer(press, view, ended):
            await convert(press, ctx, iid, encounter=encounter, confirmed=confirmed, private_loss=private_loss,
                          pending=result, question=view, over=ended, luck=luck)

        cost = result.price
        from dataclasses import asdict
        view = BoutQuestionView(ctx, cost.campaign, result.event, cost.name, answer=answer,
                                details=dict(belief=asdict(result), owner=ctx.owner_id, guild=ctx.guild_id,
                                             news=asdict(encounter) if encounter else None, private=private_loss,
                                             luck=luck.source if luck else None, confirmed=bool(confirmed)))
        text = render("fx18q_bout", ctx.lang, name=cost.name, bout=result.what, cost=cost.old-cost.new)
        await view.present(interaction, text, ephemeral=encounter is not None)
        return False  # keep the player's confirmation usable if the Keeper defers
    paid, news, marked = result
    text = _line(paid, ctx.lang)
    shown = pending.price if pending else confirmed
    if shown and shown.old - shown.new != paid.old - paid.new:
        text += "\n" + render("con1c_belief", ctx.lang, old=shown.old-shown.new, new=paid.old-paid.new)
    if question is not None:
        text += "\n" + render("fx13z_bout_over_said", ctx.lang, name=paid.name)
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
    if question is not None:
        await question._close(interaction, "fx13z_bout_over_closed")
        await announce(interaction, ctx.db_path, paid.campaign, text, ctx.lang, view)
    elif str(channel) != str(interaction.channel_id):
        await interaction.response.send_message(_line(paid, ctx.lang), ephemeral=True)
        await announce(interaction, ctx.db_path, paid.campaign, text, ctx.lang, view)
    else:
        await send_post(interaction, text, view, ephemeral=paid.campaign is None)
    return True


class ConfirmBelief(Question, OwnedView):
    def __init__(self, ctx, iid, price):
        super().__init__(ctx)
        self.iid, self.price = iid, price
        from dataclasses import asdict
        self.ask(ctx.db_path, "belief", "opener", user=ctx.owner_id, campaign=price.campaign, investigator=iid,
                 channel=ctx.channel_id, amounts={"san": price.old}, data=dict(guild=ctx.guild_id, price=asdict(price)))
        self.confirm_button.label = label("fx17c3_choose", ctx.lang, 80)

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def confirm_button(self, interaction, button):
        if await convert(interaction, self.ctx, self.iid, confirmed=self.price, decision=self):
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
