"""Confirm an MP shortfall once, before any part of a typed adjustment is written."""
from __future__ import annotations


import discord

from apps.discord_bot.views import OwnedView, reply_error
from cocbot.campaigns.quick_adjust import quick_adjust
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
    given = {f: t for f, t in raw.items() if (t or "").strip()}
    seen = {f: resource_value(inv, f) for f in given}
    try:
        target = parse_adjust(given, seen)
        if target["mp"] >= 0:
            return False
        CampaignService._clean_reason(reason)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return True
    short = -target["mp"]
    typed = ", ".join(f"{resource_name(f, ctx.lang)} {v.strip()}" for f, v in given.items())
    view = MagicChoice(ctx, cid, inv, given, seen, short, reason, keeper, quiet, console)
    text = render("fx17c3_magic", ctx.lang, name=inv.name, typed=typed, mp=inv.mp, short=short, hp=inv.hp)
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

    def _validate(self, conn, pay):
        _, inv = self._resolve(CampaignService(conn))
        for f, expected in {**self.seen, **({"hp": self.hp} if pay else {})}.items():
            current = resource_value(inv, f)
            if current != expected:
                raise InvalidState(Msg("changed_while_confirming", field=f.upper(), current=current, expected=expected))
        return inv

    def _write(self, conn, pay, with_san, values=None):
        from cocbot.campaigns.sanity_day import assess
        self._validate(conn, pay)
        raw = dict(self.raw if values is None else values)
        if not with_san:
            raw.pop("san", None)
        actor = self.ctx.owner_id
        # A separately typed HP adjustment is its own hit or heal, before the cost.
        before = None
        if pay:
            if "hp" in raw:
                before = quick_adjust(conn, actor, self._resolve, {"hp": raw["hp"]}, self.reason, self.quiet)
            raw["hp"] = f"-{self.short}"
        result = quick_adjust(conn, actor, self._resolve, raw, self.reason, self.quiet,
                              mp_over=self.keeper, magic_hit=pay, prior_hp=before)
        news = assess(conn, actor, self.cid, self.iid, result.san_event, self.ctx.lang)
        here = CampaignService(conn).campaign_for_channel(self.ctx.channel_id)
        public = self.console or (not self.quiet and here is not None and here.id == self.cid and result.posted)
        return result, news, public

    async def _choose(self, interaction, pay):
        from apps.discord_bot.adjust_commands import _ask_bout, _post, hit_choice
        ctx = self.ctx
        if not await self.interaction_check(interaction):
            return
        if self.used:
            await interaction.response.send_message(render("nb_used", ctx.lang), ephemeral=True)
            return

        async def post(it, out, said):
            result, news, public = out
            note = render("fx17c3_paid" if pay else "fx17c3_stopped", ctx.lang, short=self.short)
            await _post(ctx.db_path, it, result, ctx.lang, public, actor=ctx.owner_id, assessed=news,
                        said="\n".join(filter(None, (said, note))), console=self.console, tough=not pay or bool(result.prior_hp))

        try:
            with get_conn(ctx.db_path) as db, one_tx(db) as conn:
                inv = self._validate(conn, pay)
                bout = typed_loss_bout(conn, self.cid, self.iid, self.raw.get("san"))
                here = CampaignService(conn).campaign_for_channel(ctx.channel_id)
                private = self.quiet or not here or here.id != self.cid
                if not bout:
                    offer = hit_choice(conn, ctx, interaction, self.cid, inv, self.raw,
                                       lambda tx, v: self._write(tx, pay, True, v), post, private=private,
                                       short=self.short if pay else 0)
                    if not offer:
                        out = self._write(conn, pay, True)
        except CharacterError as exc:
            await reply_error(interaction, exc, ctx)
            return
        self.used = True
        self.stop()
        if bout:
            await _ask_bout(ctx.db_path, interaction, ctx, self.cid, self.iid, inv.owner_user_id, inv.name, bout,
                            self.raw, lambda tx, yes, v=None: self._write(tx, pay, yes, v), post,
                            public=not self.keeper, private_hit=private, short=self.short if pay else 0)
        elif offer:
            view, text = offer
            await interaction.response.send_message(text, view=view, ephemeral=private)
        else:
            await post(interaction, out, None)
