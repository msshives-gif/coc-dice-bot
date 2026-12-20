"""Confirm an MP shortfall once, before any part of a typed adjustment is written."""
from __future__ import annotations

from functools import partial

import discord

from apps.discord_bot.views import OwnedView, reply_error
from cocbot.campaigns.quick_adjust import check_resources, quick_adjust
from cocbot.campaigns.sanity_bouts import typed_loss_bout
from cocbot.campaigns.service import CampaignService, resource_value
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, render
from cocbot.pulp.one_tx import one_tx
from cocbot.ui.keeper_text import parse_adjust, resource_name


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
        await reply_error(interaction, e, ctx)
        return True
    short = -target["mp"]
    typed = ", ".join(f"{resource_name(f, ctx.lang)} {v}" for f, v in given.items())
    view = MagicChoice(ctx, cid, inv, given, seen, short, reason, keeper, quiet, console)
    text = render("fx17c3_magic", ctx.lang, name=inv.name, typed=typed, mp=inv.mp, short=short, hp=inv.hp)
    if reason:
        from cocbot.ui.quick_adjust_text import escape_markdown
        text += f"\n_{escape_markdown(discord.utils.escape_mentions(reason))}_"
    await interaction.response.send_message(text, ephemeral=True, view=view)
    return True


class MagicChoice(OwnedView):
    def __init__(self, ctx, cid, inv, raw, seen, short, reason, keeper, quiet, console):
        super().__init__(ctx)
        self.cid, self.iid, self.name = cid, inv.id, inv.name
        self.raw, self.seen, self.hp = raw, seen, inv.hp
        self.short, self.reason = short, reason
        self.keeper, self.quiet, self.console = keeper, quiet, console
        self.used = False
        self.pay.label = label("fx17c3_pay", ctx.lang, 80, short=short)
        self.stop_at_zero.label = label("fx17c3_stop", ctx.lang, 80)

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

    def _validate(self, conn, pay, with_san=True):
        _, inv = self._resolve(CampaignService(conn))
        seen = {k: v for k, v in self.seen.items() if with_san or k != "san"}
        if pay:
            seen["hp"] = self.hp
        check_resources(inv, seen)
        return inv

    def _write(self, conn, with_san, values=None, *, pay, reduce=None):
        from cocbot.campaigns.sanity_day import assess
        self._validate(conn, pay, with_san)
        raw = dict(self.raw if values is None else values)
        if not with_san:
            raw.pop("san", None)
        actor = self.ctx.owner_id
        # A separately typed HP adjustment is its own hit or heal, before the cost.
        before = None
        cost = self.short
        planned = None
        if pay:
            if "hp" in raw:
                before = quick_adjust(conn, actor, self._resolve, {"hp": raw.pop("hp")}, self.reason,
                                      self.quiet, reduce=reduce)
            if reduce:
                from cocbot.campaigns.hits import plan
                _, inv = self._resolve(CampaignService(conn))
                planned = plan(conn, self.cid, inv, "shortfall", cost, reduce=reduce,
                               continuation=bool(before and before.hp_event_id))
                cost = planned.damage
            # A resisted one-point shortfall spends MP normally and has no wound to link.
            if cost:
                raw["hp"] = f"-{cost}"
        result = quick_adjust(conn, actor, self._resolve, raw, self.reason, self.quiet,
                              mp_over=self.keeper, magic_hit=pay and cost > 0, prior_hp=before, planned=planned,
                              reduce=reduce if not pay else None)
        if pay and result.zero_hit and conn.execute(
                "SELECT 1 FROM campaign_events WHERE event_id=? AND kind='hp_hit' AND old_value='ignore'",
                (result.hp_event_id,)).fetchone():
            cost = None  # The ruling already describes the ignored shortfall.
        news = assess(conn, actor, self.cid, self.iid, result.san_event, self.ctx.lang)
        here = CampaignService(conn).campaign_for_channel(self.ctx.channel_id)
        public = self.console or (not self.quiet and here is not None and here.id == self.cid
                                  and (result.posted or reduce is not None))
        return result, news, public, cost

    async def _choose(self, interaction, pay):
        from apps.discord_bot.adjust_commands import _ask_bout, _post, hit_choice
        ctx = self.ctx
        if not await self.interaction_check(interaction):
            return
        if self.used:
            await interaction.response.send_message(render("nb_used", ctx.lang), ephemeral=True)
            return

        async def post(it, out, said):
            result, news, public, cost = out
            if cost is None:
                note = None if said else render("fx18w_ignore", ctx.lang, n=result.zero_hit)
            else:
                note = render("fx17c3_paid" if pay else "fx17c3_stopped", ctx.lang, short=cost)
            await _post(ctx.db_path, it, result, ctx.lang, public, actor=ctx.owner_id, assessed=news,
                        said="\n".join(filter(None, (said, note))), console=self.console, tough=not pay or bool(result.prior_hp))

        write = partial(self._write, pay=pay)
        try:
            with get_conn(ctx.db_path) as db, one_tx(db) as conn:
                inv = self._validate(conn, pay)
                bout = typed_loss_bout(conn, self.cid, self.iid, self.raw.get("san"))
                here = CampaignService(conn).campaign_for_channel(ctx.channel_id)
                private = self.quiet or not here or here.id != self.cid
                if not bout:
                    offer = hit_choice(conn, ctx, interaction, self.cid, inv, self.raw,
                                       lambda tx, v, **kw: write(tx, True, v, **kw), post, private=private,
                                       short=self.short if pay else 0, reason=self.reason)
                    if not offer:
                        out = write(conn, True)
        except CharacterError as exc:
            await reply_error(interaction, exc, ctx)
            return
        self.used = True
        self.stop()
        if bout:
            await _ask_bout(ctx.db_path, interaction, ctx, self.cid, self.iid, inv.owner_user_id, inv.name, bout,
                            self.raw, write, post,
                            public=not self.keeper, private_hit=private, short=self.short if pay else 0,
                            reason=self.reason)
        elif offer:
            view, text = offer
            await interaction.response.send_message(text, view=view, ephemeral=private)
        else:
            await post(interaction, out, None)
