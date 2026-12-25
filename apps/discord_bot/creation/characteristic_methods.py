"""Point buy and quick fire on the characteristics step (cocbot.mechanics.methods; docs/ROLLS.md).

The sheet editor of a draft offers them beside Roll and the typing forms: one form with all eight characteristics
in one box, then a preview (each value, the points left, what is refused) with Save, Change and Back. Nothing is
written before Save, and Save writes through InvestigatorService.set_characteristics with the revision the preview
was drawn from. Presentation only.
"""
from __future__ import annotations

from typing import Dict, List, Optional

import discord

from engine.discord import replies, sheet_fields
from engine.table.contracts import FormField
from engine.text import limits
from apps.discord_bot.creation.arrange_views import ask_to_leave, named_values
from apps.discord_bot.posts.questions import Question

from apps.discord_bot.posts.panels import Ctx, service, OwnedModal, OwnedView
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.collection import check_current
from engine.errors import CharacterError, InvalidState, StaleScreen
from engine.text.i18n import Msg, label, localize, render
from cocbot.mechanics import methods as M
from cocbot.mechanics.derived import CHARACTERISTICS
from cocbot.mechanics.generation import formulas


def method_name(method: str, lang: str) -> str:
    return render("sw_p_m_name_pb" if method == M.POINT_BUY else "sw_p_m_name_qf", lang)


def judge(inv: Investigator, method: str, text: str):
    """(values, refusals, notes, points left or None)."""
    values, errors = M.parse(text)
    notes: List = []
    left: Optional[int] = None
    if method == M.QUICK_FIRE and inv.is_pulp and not inv.core_characteristic:
        return values, M.quick_fire(values, inv.ruleset, None), notes, left       # the archetype first
    if not errors:
        if method == M.POINT_BUY:
            errors, notes, left = M.point_buy(values)
        else:
            errors = M.quick_fire(values, inv.ruleset, inv.core_characteristic if inv.is_pulp else None)
    return values, errors, notes, left


class MethodModal(OwnedModal):
    def __init__(self, ctx: Ctx, inv: Investigator, method: str, text: Optional[str] = None):
        lang = ctx.lang
        title = (label("sw_p_m_title_pb", lang, 45, total=M.POINT_BUY_TOTAL) if method == M.POINT_BUY
                 else label("sw_p_m_title_qf", lang, 45))
        super().__init__(ctx, title, inv.id, rev=inv.rev)
        self.method, self.inv = method, inv
        array = ", ".join(map(str, M.quick_fire_array(inv.ruleset)))
        if method == M.POINT_BUY:
            ph = label("sw_p_m_ph_pb", lang, 100, total=M.POINT_BUY_TOTAL, lo=M.POINT_BUY_MIN, hi=M.POINT_BUY_MAX)
        elif inv.is_pulp:
            ph = label("sw_p_m_ph_qf_pulp", lang, 100, core=inv.core_characteristic or "?", array=array)
        else:
            ph = label("sw_p_m_ph_qf", lang, 100, array=array)
        start = text if text is not None else M.starting_text(method, inv.ruleset, inv.core_characteristic,
                                                               inv.characteristics)
        note = label("hint_point_buy_characteristics", lang, limits.FORM_HINT) if method == M.POINT_BUY else ""
        field = FormField(method, note, required=True, initial=limits.fit(start, 200, separators=(), mark=""),
                          maximum=200, style="paragraph", placeholder=ph,
                          caption=label("sw_p_m_label", lang, limits.FORM_LABEL))
        self.box = sheet_fields.add_field(self, field, lang)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        text = self.box.value or ""
        try:
            self.compare_first()
        except StaleScreen:
            return await stale_entries(interaction, self.ctx, self.inv.id, text)
        await show_preview(interaction, self.ctx, self.investigator_id, self.method, text, self.rev)


async def stale_entries(interaction, ctx, iid, text):
    from apps.discord_bot.sheet.editor import refresh_panel
    content = render("screen_stale", ctx.lang) + "\n" + render("creation_unsaved_values", ctx.lang)
    await refresh_panel(interaction, ctx, iid, content=content + "\n" + discord.utils.escape_markdown(text))


def preview_embed(inv: Investigator, method: str, values: Dict[str, int], errors, notes, left, lang: str):
    lines = [f"**{k}** {values[k]}" + (f"  ({render('pc_core_tag', lang)})" if inv.is_pulp and k == inv.core_characteristic else "")
             for k in CHARACTERISTICS if k in values]
    lines.append("")
    if method == M.POINT_BUY and values and (left is None or left >= 0):
        spent = sum(values.values())
        lines.append(render("sw_p_m_left" if left else "sw_p_m_full", lang, spent=spent, total=M.POINT_BUY_TOTAL,
                            left=M.POINT_BUY_TOTAL - spent if left is None else left))
    elif method == M.QUICK_FIRE and not errors:
        lines.append(render("sw_p_m_qf_ok", lang))
    if errors:
        lines.append(render("sw_p_m_refused", lang))
        lines += [f"• {localize(e, lang)}" for e in errors]
    lines += [f"• {localize(n, lang)}" for n in notes]
    lines.append(render("sw_p_m_luck", lang, dice=formulas(inv.ruleset)["LUCK"]))
    if not errors:
        lines.append(render("creation_save_values", lang))
    return discord.Embed(title=render("sw_p_m_preview_title", lang, name=inv.name, method=method_name(method, lang))[:256],
                         description="\n".join(lines)[:4096], color=discord.Color.dark_teal())


async def show_preview(interaction: discord.Interaction, ctx: Ctx, investigator_id: int, method: str, text: str,
                       rev: Optional[int]) -> None:
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
    values, errors, notes, left = judge(inv, method, text)
    embed = preview_embed(inv, method, values, errors, notes, left, ctx.lang)
    view = MethodPreview(ctx, inv, method, text, values, ok=not errors, left=left, rev=rev).attach()
    await replies.update(interaction, content=None, embed=embed, view=view)


class MethodPreview(Question, OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator, method: str, text: str, values: Dict[str, int], ok: bool,
                 left: Optional[int], rev: Optional[int]):
        super().__init__(ctx)
        self.inv, self.method, self.text, self.values, self.left = inv, method, text, values, left
        self.rev = rev
        lang = ctx.lang
        self.save_button = sheet_fields.save_button(label("sw_p_btn_m_save", lang, limits.BUTTON_LABEL), ok)
        self.save_button.callback = self._save
        self.add_item(self.save_button)
        for code, style, cb in (("sw_p_btn_m_edit", discord.ButtonStyle.primary, self._edit),
                                ("sw_p_btn_m_back", discord.ButtonStyle.secondary, self._back)):
            b = discord.ui.Button(label=label(code, lang, limits.BUTTON_LABEL), style=style)
            b.callback = cb
            self.add_item(b)
        self.declare(ctx.db_path, "sheet.method", "opener", user=ctx.owner_id, investigator=inv.id,
                     channel=ctx.channel_id, data=dict(guild=ctx.guild_id, method=method, text=text, values=values,
                     ok=ok, left=left, rev=rev))

    def choices(self):
        return named_values(self.values) if not self.save_button.disabled else discord.utils.escape_markdown(self.text)

    def refusal(self):
        errors = judge(self.inv, self.method, self.text)[1]
        return "\n".join([render("sw_p_m_refused", self.ctx.lang), *(localize(e, self.ctx.lang) for e in errors)])

    async def _save(self, interaction: discord.Interaction) -> None:
        await replies.defer_private(interaction)
        from apps.discord_bot.sheet.editor import refresh_panel
        if self.save_button.disabled:
            return await replies.private(interaction, self.refusal())
        try:
            with self.answering(interaction, "save"), service(self.ctx) as svc:
                check_current(svc.conn, self.inv.id, self.rev)
                inv = svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)
                if inv.status != STATUS_DRAFT:
                    raise InvalidState(Msg("not_draft"))
                if self.method not in M.methods_for(inv.ruleset):
                    raise InvalidState(Msg("sw_p_m_unavailable"))
                svc.set_characteristics(self.ctx.owner_id, self.inv.id, {k: str(v) for k, v in self.values.items()},
                                        expect_rev=self.rev, method="sw_p_m_name_pb" if self.method == M.POINT_BUY
                                        else "sw_p_m_name_qf")
        except StaleScreen:
            return await stale_entries(interaction, self.ctx, self.inv.id, self.choices())
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        lang = self.ctx.lang
        content = (render("sw_p_m_saved_left", lang, left=self.left, total=M.POINT_BUY_TOTAL) if self.left
                   else render("sw_p_m_saved", lang, method=method_name(self.method, lang)))
        if not svc.sheet_changed:
            content = render("sheet_unchanged", lang)
        await refresh_panel(interaction, self.ctx, self.inv.id, content=content)

    async def _edit(self, interaction: discord.Interaction) -> None:
        with service(self.ctx) as svc:
            fresh = svc.get(self.ctx.owner_id, self.inv.id)
        modal = MethodModal(self.ctx, fresh, self.method, self.text)
        modal.rev = self.rev
        await interaction.response.send_modal(modal)

    async def _back(self, interaction: discord.Interaction) -> None:
        await ask_to_leave(interaction, self, self.choices(), self._discard)

    async def _discard(self, interaction: discord.Interaction) -> None:
        await replies.defer_private(interaction)
        from apps.discord_bot.sheet.editor import refresh_panel
        with self.answering(interaction, "discard", withdrawn=True):
            pass
        await refresh_panel(interaction, self.ctx, self.inv.id, content=render("creation_discarded", self.ctx.lang))


__all__ = ["MethodModal", "MethodPreview", "judge", "show_preview"]
