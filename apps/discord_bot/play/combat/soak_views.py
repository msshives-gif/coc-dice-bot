"""Enter damage on a Tough Guy receipt and reserve the points it absorbs."""
from __future__ import annotations

from typing import Optional
import logging

import discord

from engine.discord import replies
from apps.discord_bot.posts.panels import Ctx, OwnedView, ctx_for
from apps.discord_bot.posts.questions import Question, QuestionModal

from cocbot.campaigns.hits import plan
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, localize, render
from cocbot.pulp import data, tough_guy as TG
from cocbot.pulp.amnesia import refusal as suspended
from cocbot.pulp.service import PulpService
from cocbot.rulesets import PULP
from cocbot.ui.luck_text import needs_pulp_text

log = logging.getLogger(__name__)


def damage_allowance(talent_key: str) -> int:
    """How much of one round's damage a talent paid for with Luck takes off (Tough Guy), from its data; 0: none."""
    t = data.talent((talent_key or "").strip().lower())
    return int(t.effects.get("damage_reduction", 0)) if t is not None else 0


class SoakModal(QuestionModal):
    """Tough Guy: the round's damage and how much of it to take off (0 to the allowance)."""

    def __init__(self, parent: "SoakView"):
        lang = parent.ctx.lang
        super().__init__(title=label("tg_modal_title", lang, 45))
        self.parent = parent
        self.damage = self.add_text(label("tg_field_damage", lang, 45), required=True, max_length=3)
        self.off = self.add_text(label("tg_field_off", lang, 45, max=parent.allowance), required=True, max_length=2,
                                 default=str(parent.allowance))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.submit(interaction, str(self.damage.value), str(self.off.value))


def _soak_suspended(db_path: str, interaction: discord.Interaction, bound):
    """The refusal of taking damage off with a talent (Tough Guy) while the presser's hero has its talents
    suspended (None: allowed, or no hero here: the wound's own reading answers)."""
    key = next((k for k, t in data.talents().items() if t.effects.get("damage_reduction")), "tough_guy")
    try:
        with get_conn(db_path) as conn:
            hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                  getattr(interaction, "channel_id", None), bound=bound)
            return suspended(conn, hero.inv.id, key)
    except CharacterError:
        return None


def reserve_payment(tx, cid, iid, owner, event, absorbed, hit):
    if event is not None and absorbed:
        payment = TG.payment(tx, cid, iid)
        if not payment or payment.event != int(event) or payment.left < absorbed:
            raise InvalidState(Msg("b15t_receipt_used"))
        TG.record(tx, TG.USE, payment, iid, owner, absorbed, hp_event_id=hit,
                  lines=[(1, hit, absorbed)] if hit is not None else None)


class SoakView(Question, OwnedView):
    """Tough Guy's receipt: "Enter the damage" opens the form; the wound is then applied with the reduced damage
    exactly as /pulp wound applies it. Once."""

    def __init__(self, ctx: Ctx, allowance: int, key: str, event_id: Optional[int] = None, *, bound=None):
        super().__init__(ctx)
        self.allowance, self.key, self.used = int(allowance), key, False
        self.event_id = event_id            # the spend, so a Keeper's Apply that took it off is seen
        self.message = None
        self.soak_button = discord.ui.Button(label=label("tg_btn_damage", ctx.lang, 80), emoji="🛡️",
                                             style=discord.ButtonStyle.primary)
        self.soak_button.callback = self._open  # type: ignore[assignment]
        self.add_item(self.soak_button)
        with get_conn(ctx.db_path) as conn:
            hero = PulpService(conn).acting_hero(ctx.owner_id, ctx.guild_id, ctx.channel_id, bound=bound)
            self.iid = bound if bound is not None else hero.inv.id
        self.ask(ctx.db_path, "receipt", "opener", user=ctx.owner_id, investigator=hero.inv.id,
                 campaign=hero.ctx.campaign.id if hero.ctx else None, channel=ctx.channel_id,
                 amounts={"hp": hero.inv.hp}, data=dict(allowance=allowance, key=key, event_id=event_id,
                                                          guild=ctx.guild_id))

    async def _open(self, interaction: discord.Interaction) -> None:
        if self.used:
            await replies.refuse(interaction, "used", self.ctx.db_path)
            return
        self.message = getattr(interaction, "message", None)
        if self.event_id is not None:   # what is left of the payment (the hit's post may draw on it)
            left = self._left(interaction)
            if left is not None and left <= 0:
                await replies.reply_error(interaction, InvalidState(Msg("b15t_receipt_used")), self.ctx.db_path)
                return
            if left is not None:
                self.allowance = left
        await interaction.response.send_modal(SoakModal(self))

    def _left(self, interaction) -> Optional[int]:
        """The points left of this receipt's payment (0: used, ended or no longer the newest; None: no
        hero to read)."""
        try:
            with get_conn(self.ctx.db_path) as conn:
                hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                      getattr(interaction, "channel_id", None), bound=self.iid)
                p = TG.payment(conn, hero.ctx.campaign.id if hero.ctx is not None else None, hero.inv.id)
        except CharacterError:
            return None
        return p.left if p is not None and p.event == int(self.event_id) else 0

    async def submit(self, interaction: discord.Interaction, damage_text: str, off_text: str) -> None:
        from apps.discord_bot.play.luck.pulp_cog import apply_wound
        lang = self.ctx.lang
        damage, off = damage_text.strip(), off_text.strip()
        if not (damage.isdigit() and int(damage) <= 999 and off.isdigit() and int(off) <= self.allowance):
            await replies.private(interaction, f"⚠️ {render('tg_invalid', lang, max=self.allowance)}")
            return
        if self.used:
            await replies.refuse(interaction, "used", self.ctx.db_path)
            return
        damage, off = int(damage), int(off)
        why = _soak_suspended(self.ctx.db_path, interaction, self.iid)
        if why is not None and off:
            await replies.private(interaction, f"⚠️ {localize(why, lang)}")
            return
        ctx = ctx_for(self.ctx.db_path, interaction, lang)
        try:
            with get_conn(self.ctx.db_path) as conn:
                hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                      getattr(interaction, "channel_id", None), bound=self.iid)
                if hero.inv.id != self.iid:
                    raise InvalidState(Msg("pulp_changed"))
            camp = hero.ctx.campaign.name if hero.ctx is not None else None
            if hero.rules.ruleset != PULP:
                await replies.private(interaction, needs_pulp_text(hero.inv, camp, lang))
                return
            PulpService.hit_points(hero.inv)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        cid = hero.ctx.campaign.id if hero.ctx else None
        try:
            with get_conn(ctx.db_path) as conn:
                preview = plan(conn, cid, hero.inv, "receipt", damage, tough=off)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        absorbed = damage - preview.damage

        def reserve(tx, hit):
            reserve_payment(tx, cid, hero.inv.id, self.ctx.owner_id, self.event_id, absorbed, hit)

        note = render("tg_note", lang, name=hero.inv.name, damage=damage, off=absorbed, taken=preview.damage)
        self.used = True
        if preview.question == "resist":
            from apps.discord_bot.play.wounds.hit_resistance import wound_choice
            try:
                with self.answering(interaction, (damage, off)):
                    view = wound_choice(ctx.db_path, lang, hero, damage, interaction, reserve=reserve, lead=note, off=off,
                                        payment=self.event_id, absorbed=absorbed)
            except CharacterError as exc:
                self.used = False
                await replies.reply_error(interaction, exc, ctx.db_path)
                return
            await interaction.response.send_message(view.prompt(preview.damage), view=view, ephemeral=hero.ctx is None)
            return
        if not await apply_wound(ctx.db_path, interaction, ctx, hero, damage, note=note, reserve=reserve, off=off, question=self):
            self.used = False
            return
        self.soak_button.disabled = True
        self.stop()
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                log.warning("Could not disable Enter the damage")
