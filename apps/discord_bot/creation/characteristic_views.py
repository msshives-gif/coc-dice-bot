"""Characteristics and the guarded roll also offered after choosing an archetype."""
from __future__ import annotations

import discord

from apps.discord_bot.creation.creation_views import StepView, base_embed, open_creation
from apps.discord_bot.posts.panels import service
from apps.discord_bot.posts.questions import Decision, Question
from cocbot.characters.models import STATUS_DRAFT
from cocbot.occupations import creation_steps
from cocbot.sheet import editor
from cocbot.ui.editor import characteristic_lines, rolled_text
from engine.discord import replies, sheets, step_layout
from engine.errors import CharacterError


class RollingStep(Question, StepView):
    def decision(self, state):
        if hasattr(self, "roll_button"):
            notes = {k: state[k] for k in ("previous_core", "reroll") if state.get(k)}
            return Decision(self.roll_button).declare(
                self.ctx.db_path, "sheet.step", "opener", user=self.ctx.owner_id,
                investigator=self.investigator_id, channel=self.ctx.channel_id,
                data=dict(guild=self.ctx.guild_id, rev=self.rev, step=self.roll_step, state=notes))

    async def _roll(self, interaction):
        from apps.discord_bot.sheet.editor import ask_before_roll
        await replies.defer_private(interaction)
        try:
            if await ask_before_roll(interaction, self.ctx, self.investigator_id, self.rev, self.drawn):
                return
            with self.roll_button.question.answering(interaction, "roll"), service(self.ctx) as svc:
                inv = svc.roll_characteristics(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev)
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, self.ctx.db_path)
        await self.show(interaction, "characteristics", content=rolled_text(inv, self.ctx.lang), saved=True)


async def return_to_values(it, ctx, iid, content=None):
    await open_creation(it, ctx, iid, "characteristics", content=content)


def characteristics_step(r):
    draft = r.inv.status == STATUS_DRAFT
    if draft:
        card = base_embed(r, "characteristics")
    else:
        card = discord.Embed(title=f"{r.inv.name} · {r.t('u1_step_characteristics')}",
                             color=discord.Color.dark_teal())
    card.description = characteristic_lines(r.inv, r.lang)
    view = CharacteristicsView(r, draft)
    if draft and view.arrange_button.disabled and any(v is not None for v in r.inv.characteristics.values()):
        card.description += "\n" + r.t("arr_full_roll")
    return card, view


class CharacteristicsView(RollingStep):
    roll_step = "characteristics"

    def __init__(self, r, draft):
        from apps.discord_bot.sheet.editor import viewer
        super().__init__(r.ctx, r.inv.id, self.roll_step)
        tx = r.svc.conn
        self.inv = r.inv
        enabled = editor.controls(tx, r.inv, viewer(r.ctx, r.inv.id))
        fields = [(key, ", ".join(r.t("res_luck") if stat == "LUCK" else stat
                                  for stat in editor.stats(tx, r.inv, key)), "") for key in ("chars1", "chars2")]
        self.edit_select = sheets.Controls.choose_keys(self, fields, None, r.lbl("edit_field", 150), self._edit, row=1)
        if not draft:
            self.sheet_button, = step_layout.jumps(self, "", [("sheet", r.lbl("nav_sheet", 80), self._to_sheet, "📄")])
            return
        for key, code, icon, cb in (("roll", "editor_roll", "🎲", self._roll),
                                    ("arrange", "arr_btn", "🔀", self._arrange),
                                    ("point_buy", "sw_p_btn_point_buy", "🧮", self._method("point_buy")),
                                    ("quick_fire", "sw_p_btn_quick_fire", "⚡", self._method("quick_fire"))):
            if key in enabled:
                button = discord.ui.Button(label=r.lbl(code, 80), row=0, emoji=icon, disabled=not enabled[key],
                                           style=discord.ButtonStyle.secondary)
                button.callback = cb
                setattr(self, key + "_button", button)
                self.add_item(button)
        order = creation_steps.heading(tx, r.inv)
        target = step_layout.neighbours(order, self.roll_step)[1]
        self.next_button, = step_layout.jumps(self, self.roll_step, [
            (target, r.lbl("chars_next", 80), self._goto(target), "▶️")], row=2)
        self.onward(self.next_button)
        self.unfinished = bool(r.inv.missing_characteristics)
        self.forward(self.roll_button, self.unfinished)

    async def interaction_check(self, interaction):
        return await sheets.allowed(interaction, self.ctx.owner_id, self.ctx.channel_id)

    async def _edit(self, it, key):
        from apps.discord_bot.sheet.editor import modal
        self.compare_first()
        await it.response.send_modal(modal(self.ctx, self.inv, key))

    async def _arrange(self, it):
        from apps.discord_bot.creation.arrange_views import show_arrange
        await replies.defer_private(it)
        await show_arrange(it, self.ctx, self.investigator_id)

    _arrange.defer_update = True

    def _method(self, key):
        async def open_form(it):
            from apps.discord_bot.creation.characteristic_methods import MethodModal
            self.compare_first()
            await it.response.send_modal(MethodModal(self.ctx, self.inv, key))
        return open_form
