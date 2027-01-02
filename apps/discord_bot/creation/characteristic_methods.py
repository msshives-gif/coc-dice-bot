"""Point buy and quick fire on the characteristics step (cocbot.mechanics.methods; docs/ROLLS.md).

The sheet editor of a draft offers them beside Roll and the typing forms: one form with all eight characteristics
in one box, then a preview (each value, the points left, what is refused) with Save, Change and Back. Only the decision is
stored before Save, and Save writes through InvestigatorService.set_characteristics with the revision the preview
was drawn from. Presentation only.
"""
from __future__ import annotations

from contextlib import nullcontext
from typing import Dict, List, Optional

import discord

from engine.discord import replies, sheet_fields, step_layout, step_preview
from engine.table.steps import Control, Pending, Preview, Question as Stored
from engine.table.contracts import FormField
from engine.text import limits
from apps.discord_bot.creation.arrange_views import named_values
from apps.discord_bot.creation.creation_display import unsaved_entries
from apps.discord_bot.posts.questions import Question

from apps.discord_bot.posts.panels import Ctx, service, OwnedModal, OwnedView
from cocbot.campaigns import questions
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
    original = None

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
        self.box.custom_id = "again:" + method

    def refused_submission(self, tx, lang, host=""):
        status = "" if host else "action_busy"
        if tx is not None and self.original:
            row = questions.get(tx, self.original.question_id)
            if row and row["status"] in ("withdrawn", "answered"):
                status = closed_code(row)
        return unsaved_entries(lang, status, self.box.value or "", host=host)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        text = self.box.value or ""
        if self.original:
            if not await self.original.current(interaction, submitted=text):
                return
        try:
            self.compare_first()
        except StaleScreen:
            return await stale_entries(interaction, self.ctx, self.inv.id, text)
        await show_preview(interaction, self.ctx, self.investigator_id, self.method, text, self.rev,
                           original=self.original)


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
                       rev: Optional[int], *, original=None) -> None:
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
    with original.forwarding(interaction, "sheet.method", withdrawn=True) if original else nullcontext():
        view = MethodPreview(ctx, inv, method, text, rev).attach()
    await replies.update(interaction, content=None, embed=view.card, view=view)


class MethodPreview(Question, OwnedView):
    """One submitted box. Every display of it, including the leave prompt, answers the same row."""

    def __init__(self, ctx, inv, method, text, rev, *, existing=None, leaving=False):
        super().__init__(ctx)
        self.inv, self.method, self.text = inv, method, text
        self.rev = inv.rev if rev is None else rev
        self.leaving = self.defer_update = leaving
        self.recovery_hint = None
        self.title = method_name(method, ctx.lang)
        self.values, errors, notes, self.left = judge(inv, method, text)
        self.card = preview_embed(inv, method, self.values, errors, notes, self.left, ctx.lang)
        if inv.status == STATUS_DRAFT and inv.creation_campaign_id:
            from apps.discord_bot.creation.creation_views import show_join_notice
            with service(ctx) as svc:
                show_join_notice(self.card, self, svc.conn, inv, ctx)
        self.reason = ("\n".join([render("sw_p_m_refused", ctx.lang), *(localize(e, ctx.lang) for e in errors)])
                       if errors else "")
        self.terms = dict(guild=ctx.guild_id, method=method, text=text, values=self.values,
                          ok=not errors, left=self.left, rev=self.rev)
        if existing and existing["snapshot"]["data"] != self.terms:
            raise InvalidState(Msg("action_changed"))
        _, prompt = step_layout.pending(self, self.title, ctx.lang)
        self.declare(ctx.db_path, "sheet.method", "opener", user=ctx.owner_id, investigator=inv.id,
                     channel=ctx.channel_id, data=self.terms, prompt=prompt, existing=existing)

    def attach(self):
        if self.children:
            return self
        super().attach()
        lang = self.ctx.lang
        preview = Preview(Control("save", Msg("sw_p_btn_m_save")), Control("edit", Msg("sw_p_btn_m_edit")),
                          pending=Pending(self.rev, Stored(self.question_id)), reason=self.reason,
                          dirty=True, discard="creation_discard_values")
        lines = step_preview.strip(self, preview, lang, save=self._save, edit=self._edit,
                                   back=render("chars_back", lang), turn=self._turn, discard=self._discard,
                                   leaving=self.leaving, embedded=True)
        self.notice = lines[-1] + "\n" + self.choices() if self.leaving else None
        return self.tag()

    def choices(self):
        return discord.utils.escape_markdown(self.text) if self.reason else named_values(self.values)

    def recovered(self, hint):
        self.recovery_hint = hint
        lang = self.ctx.lang
        notice = self.reason or render("creation_recovered_values", lang)
        view, body = step_layout.pending(self, self.title, lang, prompt=notice + "\n" + self.choices(), hint=hint)
        return view, render("old_screen", lang) + "\n" + body

    async def current(self, interaction, *, submitted=None):
        with service(self.ctx) as svc:
            q = questions.get(svc.conn, self.question_id)
        if q and q["status"] == "open" and q["snapshot"]["data"] == self.terms:
            return q
        code = closed_code(q) if q else "action_gone"
        if submitted is not None:
            lang = replies.presser_language(self.ctx.db_path, interaction)
            await replies.private(interaction, unsaved_entries(lang, code, submitted),
                                  allowed_mentions=discord.AllowedMentions.none())
            return
        await replies.private(interaction, render(code, self.ctx.lang))

    async def _save(self, interaction: discord.Interaction) -> None:
        await replies.defer_private(interaction)
        from apps.discord_bot.creation.characteristic_views import return_to_values
        if self.reason:
            return await replies.private(interaction, self.reason)
        try:
            with self.answering(interaction, "save"), service(self.ctx) as svc:
                check_current(svc.conn, self.inv.id, self.rev)
                inv = svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)
                if inv.status != STATUS_DRAFT:
                    raise InvalidState(Msg("not_draft"))
                if self.method not in M.methods_for(inv.ruleset):
                    raise InvalidState(Msg("sw_p_m_unavailable"))
                values, errors, _, left = judge(inv, self.method, self.text)
                row = questions.get(svc.conn, self.question_id)
                if errors or values != self.values or left != self.left or row["snapshot"]["data"] != self.terms:
                    raise InvalidState(Msg("action_changed"))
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
        await return_to_values(interaction, self.ctx, self.inv.id, content=content)

    async def _edit(self, interaction: discord.Interaction) -> None:
        if not await self.current(interaction):
            return
        modal = MethodModal(self.ctx, self.inv, self.method, self.text)
        modal.rev, modal.original = self.rev, self
        await interaction.response.send_modal(modal)

    async def _turn(self, interaction, *, leaving):
        if not (row := await self.current(interaction)):
            return
        view = MethodPreview(self.ctx, self.inv, self.method, self.text, self.rev, existing=row, leaving=leaving).attach()
        view.recovery_hint = self.recovery_hint
        if not leaving and self.recovery_hint is not None:
            _, view.notice = view.recovered(self.recovery_hint)
        await replies.update(interaction, content=view.notice, embed=view.card, view=view)

    async def _discard(self, interaction: discord.Interaction) -> None:
        await replies.defer_private(interaction)
        from apps.discord_bot.creation.characteristic_views import return_to_values
        try:
            with self.answering(interaction, "discard", withdrawn=True) as tx:
                if questions.get(tx, self.question_id)["snapshot"]["data"] != self.terms:
                    raise InvalidState(Msg("action_changed"))
        except CharacterError as e:
            return await replies.reply_error(interaction, e, self.ctx.db_path)
        await return_to_values(interaction, self.ctx, self.inv.id, content=render("creation_discarded", self.ctx.lang))


def closed_code(q):
    if q["status"] == "withdrawn":
        return questions.method_withdrawal(q)
    return {"answered": "nb_used",
            "open": "action_changed"}.get(q["status"], "action_expired")


__all__ = ["MethodModal", "MethodPreview", "judge", "show_preview"]
