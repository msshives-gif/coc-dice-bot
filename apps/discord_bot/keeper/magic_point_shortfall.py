"""Confirm an MP shortfall once, before any part of a typed adjustment is written."""
from __future__ import annotations

from functools import partial

import discord

from apps.discord_bot.posts import replies
from cocbot.campaigns import event_kinds as ek
from apps.discord_bot.posts.questions import Question, QuestionView, QuestionModal

from apps.discord_bot.play.wounds.adjust_post import post_adjustment
from apps.discord_bot.posts.panels import OwnedView
from cocbot.campaigns.quick_adjust import quick_adjust
from cocbot.campaigns.sanity_bouts import typed_loss_bout
from cocbot.campaigns.service import CampaignService, resource_value
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, render
from cocbot.campaigns.adjust_parse import parse_adjust
from cocbot.ui.keeper_text import resource_name
from cocbot.ui.quick_adjust_text import escape_markdown
from cocbot.db.sheet_outbox import typed
from cocbot.campaigns.sanity_day import assess
from cocbot.campaigns.hits import dead, plan


def shortfall(raw, inv):
    return max(0, -parse_adjust({"mp": raw["mp"]}, {"mp": inv.mp})["mp"])


async def ask_magic(interaction, ctx, cid, inv, raw, reason, *, keeper=False, quiet=False, console=False):
    """The three entry points share the same prompt. Leave other adjustments to their usual writer."""
    if not (raw.get("mp") or "").strip().startswith("-"):
        return False
    given = {f: t.strip().replace(" ", "") for f, t in raw.items() if (t or "").strip()}
    seen = {f: resource_value(inv, f) for f in given}
    try:
        target = parse_adjust(given, seen)
        if target["mp"] >= 0:
            return False
        reason = CampaignService._clean_reason(reason)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return True
    short = -target["mp"]
    typed = ", ".join(f"{resource_name(f, ctx.lang)} {v}" for f, v in given.items())
    view = MagicChoice(ctx, cid, inv, given, seen, short, reason, keeper, quiet, console)
    text = render("fx17c3_magic", ctx.lang, name=inv.name, typed=typed, mp=inv.mp, short=short, hp=inv.hp)
    if reason:
        text += f"\n_{escape_markdown(discord.utils.escape_mentions(reason))}_"
    if console:
        await view.present(interaction, text, ephemeral=True)
    else:
        await replies.private(interaction, text, view=view)
    return True


class MagicChoice(Question, OwnedView):
    def __init__(self, ctx, cid, inv, raw, seen, short, reason, keeper, quiet, console, hp=None):
        super().__init__(ctx)
        self.cid, self.iid, self.name = cid, inv.id, inv.name
        self.raw, self.seen, self.hp = raw, seen, inv.hp if hp is None else hp
        self.short, self.reason = short, reason
        self.keeper, self.quiet, self.console = keeper, quiet, console
        self.used = False
        self.pay.label = label("fx17c3_pay", ctx.lang, 80, short=short)
        self.stop_at_zero.label = label("fx17c3_stop", ctx.lang, 80)

        args = dict(raw=raw, seen=seen, short=short, reason=reason, keeper=keeper, quiet=quiet,
                    console=console, hp=self.hp)
        self.args = args
        self.ask(ctx.db_path, "magic", "opener_keeper" if keeper else "opener", user=ctx.owner_id,
                 channel=ctx.channel_id, campaign=cid, investigator=inv.id,
                 data=dict(args=args, guild=ctx.guild_id, channel=ctx.channel_id, lang=ctx.lang), typed=(raw, seen))

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def pay(self, interaction, button):
        await self._choose(interaction, True)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def stop_at_zero(self, interaction, button):
        await self._choose(interaction, False)

    def _resolve(self, svc):
        actor = self.ctx.owner_id
        if self.keeper:
            entry = svc.entry(actor, self.cid, self.iid)
            return svc.require_keeper(actor, self.cid), entry.investigator
        here = svc.context(actor, self.ctx.channel_id)
        if here is None or here.campaign.id != self.cid or here.investigator.id != self.iid:
            raise InvalidState(Msg("fx14l_bout_moved", name=self.name))
        return here.campaign, here.investigator

    def payment_note(self, out, pay, said):
        result, _, _, cost, short = out
        if cost is None and result.zero_hit is None:
            note = render("fxca_dead_short", self.ctx.lang, n=short)
        elif cost is None:
            note = None if said else render("fx18w_ignore", self.ctx.lang, n=result.zero_hit)
        elif short:
            note = render("fx17c3_paid" if pay else "fx17c3_stopped", self.ctx.lang, short=cost)
        else:
            note = None
        changed = (render("con1c_short", self.ctx.lang, old=self.short, new=short)
                   if self.short != short else None)
        return "\n".join(filter(None, (said, changed, note)))

    def _write(self, conn, with_san, values=None, *, pay, reduce=None):
        typed(self.reason, self.quiet)
        _, inv = self._resolve(CampaignService(conn))
        raw = dict(self.raw if values is None else values)
        if not with_san:
            raw.pop("san", None)
        actor = self.ctx.owner_id
        # A separately typed HP adjustment is its own hit or heal, before the cost.
        before = None
        cost = short = shortfall(raw, inv)
        planned = None
        if pay and dead(conn, self.cid, inv.id):
            # Keep the MP spend as an ordinary resource change. No hit owns it.
            cost = None if short else 0
        elif pay:
            if "hp" in raw:
                before = quick_adjust(conn, actor, self._resolve, {"hp": raw.pop("hp")}, self.reason,
                                      self.quiet, reduce=reduce)
            if reduce and cost:
                _, inv = self._resolve(CampaignService(conn))
                planned = plan(conn, self.cid, inv, "shortfall", cost, reduce=reduce,
                               continuation=bool(before and before.hp_event_id))
                cost = planned.damage
            # A resisted one-point shortfall spends MP normally and has no wound to link.
            if cost:
                raw["hp"] = f"-{cost}"
        result = quick_adjust(conn, actor, self._resolve, raw, self.reason, self.quiet,
                              mp_over=self.keeper, magic_hit=pay and bool(cost), prior_hp=before, planned=planned,
                              reduce=reduce if not pay else None)
        if pay and result.zero_hit and conn.execute(
                f"SELECT 1 FROM campaign_events WHERE event_id=? AND kind='{ek.HP_HIT}' AND old_value='ignore'",
                (result.hp_event_id,)).fetchone():
            cost = None  # The ruling already describes the ignored shortfall.
        news = assess(conn, actor, self.cid, self.iid, result.san_event, self.ctx.lang)
        public = self.console or (not self.quiet
                                  and (result.posted or reduce is not None))
        return result, news, public, cost, short

    async def _choose(self, interaction, pay):
        from apps.discord_bot.keeper.adjust_commands import ask_adjustment_bout, hit_choice
        ctx = self.ctx
        if not await self.interaction_check(interaction):
            return
        if self.used:
            await replies.private(interaction, render("nb_used", ctx.lang))
            return

        async def post(it, out, said):
            result, news, public = out[:3]
            await post_adjustment(ctx.db_path, it, result, ctx.lang, public, actor=ctx.owner_id, assessed=news,
                        said=self.payment_note(out, pay, said), console=self.console, tough=not pay or bool(result.prior_hp))

        write = partial(self._write, pay=pay)
        try:
            with self.answering(interaction, "pay" if pay else "stop") as conn:
                _, inv = self._resolve(CampaignService(conn))
                current = shortfall(self.raw, inv) if pay else 0
                bout = typed_loss_bout(conn, self.cid, self.iid, self.raw.get("san"))
                here = CampaignService(conn).campaign_for_channel(ctx.channel_id)
                private = self.quiet
                if not bout:
                    offer = hit_choice(conn, ctx, interaction, self.cid, inv, self.raw,
                                       lambda tx, v, **kw: write(tx, True, v, **kw), post, private=private,
                                       short=current, reason=self.reason,
                                       origin=dict(magic=self.args, pay=pay))
                    if not offer:
                        out = write(conn, True)
        except CharacterError as exc:
            await replies.reply_error(interaction, exc, ctx.db_path)
            return
        self.used = True
        self.stop()
        if bout:
            await ask_adjustment_bout(ctx.db_path, interaction, ctx, self.cid, self.iid, inv.owner_user_id, inv.name, bout,
                            self.raw, write, post,
                            public=not self.keeper, private_hit=private, short=current,
                            reason=self.reason, origin=dict(magic=self.args, pay=pay))
        elif offer:
            view, text = offer
            await interaction.response.send_message(text, view=view, ephemeral=private)
        else:
            await post(interaction, out, None)
