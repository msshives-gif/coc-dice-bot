"""The Age step of a standard 7e investigator's creation, and the question asked before an age change undoes
an applied band. Presentation only: the rules are cocbot.characters.age, the writes InvestigatorService's
(apply_age, skip_age, undo_age, update_bio).

The step comes after the characteristics and before the occupation (CreationService.next_step): the occupation's
points come from EDU. It says what the band does to this investigator; a band that takes points opens one form with a
box per characteristic it names (prefilled with an even split), then a preview, then the save, which rolls the EDU
checks (and the second Luck for 15-19) and shows each roll.
"""
from __future__ import annotations

from engine.discord.screen_tags import tag_form
from engine.storage import builds

from contextlib import nullcontext
from typing import Callable, Dict, Mapping, Optional, Sequence, Tuple

from engine.discord import announcer, confirm, replies
import discord

from apps.discord_bot.posts.questions import Question

from apps.discord_bot.creation.creation_views import (StepContext, StepView, answers, base_embed, creation,
                                                      render_step, same_channel)
from apps.discord_bot.posts.panels import PANEL_TIMEOUT, Ctx, service, OwnedView
from cocbot.characters import age as age_rules
from cocbot.occupations import creation_steps
from cocbot.characters.draft_rules import AGE_MAX, AGE_MIN
from cocbot.characters.characteristics import parse_int
from engine.errors import CharacterError, InvalidState
from engine.text.i18n import Msg, label, localize, render
from cocbot.mechanics.derived import CHARACTERISTICS, movement_rate


def _split_of(pairs: Optional[Sequence[Tuple[str, int]]]) -> Dict[str, int]:
    return {k: int(v) for k, v in (pairs or ())}


def _put_back_lines(r: StepContext) -> list:
    """Before the press, on a stale application: what Apply puts back first, and what it keeps as typed."""
    back, typed = age_rules.put_back(r.inv)
    if not back:
        return []
    lines = [r.t("ag_restore_first", parts=age_rules.moves_text(back))]
    if typed:
        lines.append(r.t("ag_restore_typed", parts=age_rules.moves_text(typed)))
    return [*lines, ""]


def _pending_lines(r: StepContext, band: age_rules.Band, split: Dict[str, int]) -> list:
    inv = age_rules.before_age(r.inv)            # judged on the numbers after a stale application is put back
    chars = {k: int(inv.characteristics[k]) for k in CHARACTERISTICS}

    def shown(code: str, *keys: str) -> str:
        """The line's text key: its "after putting back" form when a number it shows is not the sheet's."""
        differs = (any(chars[k] != r.inv.characteristics.get(k) for k in keys if k in chars)
                   or ("Luck" in keys and inv.luck != r.inv.luck)
                   or ("MOV" in keys and inv.derived().mov != r.inv.derived().mov))
        return code + "_back" if differs else code
    lines = [*_put_back_lines(r), r.t("ag_head", age=inv.age, band=band.key)]
    if band.take:
        lines.append(r.t(shown("ag_take", *band.split), n=band.take, keys="/".join(band.split),
                         now=", ".join(f"{k} {chars[k]}" for k in band.split)))
    else:
        lines.append(r.t("ag_take_none"))
    if band.app:
        lines.append(r.t("ag_app", before=chars["APP"], after=max(0, chars["APP"] - band.app), n=band.app))
    if band.edu_minus:
        lines.append(r.t("ag_edu_minus", before=chars["EDU"], after=max(0, chars["EDU"] - band.edu_minus),
                         n=band.edu_minus))
    reuse = age_rules.has_rolls(inv, band)
    if band.checks:
        lines.append(r.t(shown("ag_checks_1" if band.checks == 1 else "ag_checks", "EDU"), n=band.checks,
                         edu=chars["EDU"]))
        if reuse:
            lines.append(r.t("ag_checks_kept"))
    elif reuse and band.luck_twice:
        lines.append(r.t(shown("ag_luck_kept", "Luck"), luck=inv.luck))
    elif band.luck_twice:
        lines.append(r.t(shown("ag_luck_twice", "Luck"), luck=inv.luck))
    if band.mov:
        lines.append(r.t(shown("ag_mov", "MOV"), n=band.mov, mov=inv.derived().mov))
    if age_rules.room(band, chars) < band.take:
        lines.append("❌ " + r.t("ag_cannot", keys="/".join(band.split), need=band.take, floor=age_rules.FLOOR))
    if age_rules.hand_typed(r.inv):
        lines.append(r.t("ag_typed"))
    if inv.occupation_id:
        lines.append(r.t("ag_points_follow"))
    if split:
        new = age_rules.after_fixed(band, chars, split)
        lines += ["", r.t("ag_preview_head")]
        lines += [r.t("ag_preview_line", stat=k, before=chars[k], after=new[k], n=chars[k] - new[k])
                  for k in CHARACTERISTICS if new[k] != chars[k]]
        if reuse:
            lines.append(r.t("ag_preview_kept"))
        elif band.checks:
            lines.append(r.t("ag_preview_checks"))
        elif band.luck_twice:
            lines.append(r.t("ag_preview_luck"))
        lines.append(r.t("ag_preview_mov", mov=movement_rate(new["STR"], new["DEX"], new["SIZ"], inv.age)))
    return lines


def _applied_lines(r: StepContext, rec: Mapping[str, object]) -> list:
    band = age_rules.band_by_key(rec.get("band"))           # type: ignore[arg-type]
    lines = [r.t("ag_applied_head", age=rec.get("age"), band=rec.get("band"))]
    kept = age_rules.rolls_line(rec)
    if kept is not None:
        lines.append(localize(kept, r.lang, r.nbl))
    if rec.get("restored"):
        lines.append(r.t("ag_applied_restored", parts=age_rules.moves_text(rec["restored"])))    # type: ignore[arg-type]
    taken = {k: n for k, n in dict(rec.get("taken") or {}).items() if n}
    if taken:
        lines.append(r.t("ag_applied_taken", parts=", ".join(f"{k} −{n}" for k, n in taken.items())))
    if rec.get("app"):
        lines.append(r.t("ag_applied_app", n=rec["app"]))
    if rec.get("edu_minus"):
        lines.append(r.t("ag_applied_edu", n=rec["edu_minus"]))
    for i, (roll, against, d10, gain) in enumerate(rec.get("edu") or (), 1):     # type: ignore[misc]
        if d10 is None:
            lines.append(r.t("ag_check_none", i=i, roll=roll, edu=against))
        elif gain < d10:
            lines.append(r.t("ag_check_cap", i=i, roll=roll, edu=against, d10=d10, after=against + gain))
        else:
            lines.append(r.t("ag_check_gain", i=i, roll=roll, edu=against, gain=gain, after=against + gain))
    luck = rec.get("luck")
    if luck and r.inv.luck != luck[2]:                       # typed since: the result, and the Luck now
        lines.append(r.t("ag_luck_result_now", first=luck[0], second=luck[1], kept=luck[2],     # type: ignore[index]
                         now="—" if r.inv.luck is None else r.inv.luck))
    elif luck:
        lines.append(r.t("ag_luck_result", first=luck[0], second=luck[1], kept=luck[2]))     # type: ignore[index]
    if band is not None and band.mov:
        mov = r.inv.derived().mov
        lines.append(r.t("ag_mov_now", n=band.mov, mov="—" if mov is None else mov))     # a blank SIZ/STR/DEX
    lines.append(r.t("ag_applied_once"))
    return lines


def age_step(r: StepContext, ag_split: Optional[Sequence[Tuple[str, int]]] = None,
             ag_sent: Optional[Sequence[Tuple[str, str]]] = None, ag_undo: bool = False,
             **_) -> Tuple[discord.Embed, "AgeStepView"]:
    """The Age step (drawn for creation_views.render_step)."""
    inv = r.inv
    s = age_rules.status(r.svc.conn, inv)
    if s == age_rules.PULP:
        raise InvalidState(Msg("ag_err_pulp"))
    rec = age_rules.record(inv)
    band = age_rules.band_for(inv.age) if s == age_rules.PENDING else None
    split = _split_of(ag_split) if band is not None else {}
    blank = [k for k in CHARACTERISTICS if inv.characteristics.get(k) is None] if band is not None else []
    if s == age_rules.APPLIED:
        lines = _applied_lines(r, rec)                       # type: ignore[arg-type]
        if ag_undo:
            lines += ["", r.t("ag_undo_ask", undo=age_rules.undo_lines(inv, rec) or "—")]   # type: ignore[arg-type]
    elif s == age_rules.SKIPPED:
        lines = [r.t("ag_skipped_body", age=inv.age if inv.age is not None else "—")]
        if ag_undo:
            lines += ["", r.t("ag_unskip_ask")]
    elif s == age_rules.OFF:
        lines = [r.t("ag_off_body")]
    elif s == age_rules.UNSET:
        lines = [r.t("ag_unset_body")]
    elif s == age_rules.OUTSIDE:
        lines = [r.t("ag_outside_body", age=inv.age)]
    elif blank:                                              # a band cannot be judged on a blank number
        lines = [r.t("fx_z_age_blank", age=inv.age, band=band.key, keys=", ".join(blank))]   # type: ignore[union-attr]
        band, split = None, {}
    else:
        lines = _pending_lines(r, band, split)               # type: ignore[arg-type]
    was = age_rules.stale_of(inv)
    if was is not None and s not in (age_rules.APPLIED, age_rules.SKIPPED, age_rules.OFF):
        lines = [localize(Msg("ag_stale_body", was=age_rules.stale_what(was)), r.lang, r.nbl), "", *lines]
    e = base_embed(r, "age")
    e.description = "\n".join(lines)[:4096]
    can = band is not None and age_rules.room(band, age_rules.before_age(inv).characteristics) >= band.take
    view = AgeStepView(r.ctx, inv.id, s, band if can else None, split, dict(ag_sent or ()), ag_undo,
                       s == age_rules.PENDING and not blank and age_rules.hand_typed(inv))
    if s != age_rules.PENDING:
        destination = creation_steps.next_step(r.svc, inv)
        if destination != "occupation":
            view.age_buttons["ag_btn_next"].label = r.lbl("u5_why_next", 80, what=Msg("u1_step_" + destination))
    return e, view


class AgeStepView(Question, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, status: str, band: Optional[age_rules.Band],
                 split: Dict[str, int], sent: Dict[str, str], undo: bool, skippable: bool):
        super().__init__(ctx, investigator_id, "age")
        self.status, self.band, self.split, self.sent, self.undo = status, band, split, sent, undo
        lang = ctx.lang
        self.age_buttons: Dict[str, discord.ui.Button] = {}

        def add(code: str, cb, row: int, kind="plain") -> None:
            b = discord.ui.Button(label=label(code, lang, 80), row=row)
            if kind == "step":
                self.forward(b, status == age_rules.PENDING)
            else:
                self.kinds[b] = kind
            b.callback = cb  # type: ignore[assignment]
            self.age_buttons[code] = b
            self.add_item(b)
        if band is not None:
            if not band.take:
                add("ag_btn_apply", self._save, 0, "commit")
            elif split:
                add("ag_btn_save", self._save, 0, "commit")
                add("ag_btn_resplit", self._open_split, 0)
            else:
                add("ag_btn_split", self._open_split, 0, "step")
        if skippable:
            add("ag_btn_skip", self._skip, 0)
        cancel = None
        if status in (age_rules.APPLIED, age_rules.SKIPPED) and undo:
            # The shared confirmation's pair, side by side on the first row: Cancel closes the decision on every
            # copy. Cancel is added last, so the controls before it keep their places.
            yes, cancel = confirm.buttons(label("ag_btn_undo_confirm", lang, 80), label("action_cancel", lang, 80),
                                          danger=True, row=0)
            for code, b, cb in (("ag_btn_undo_confirm", yes, self._undo), ("action_cancel", cancel, self._cancel_undo)):
                b.callback = cb  # type: ignore[assignment]
                self.age_buttons[code] = b
            self.kinds[yes] = "discard"
            self.add_item(yes)
        elif status in (age_rules.APPLIED, age_rules.SKIPPED):
            add("ag_btn_undo", self._undo, 0)
        add("ag_btn_age", self._open_age, 1)
        if status == age_rules.PENDING:
            add("ag_btn_later", self._next, 1)
        else:
            self.unfinished = undo
            self.forward(self.age_buttons["ag_btn_age"], status in (age_rules.UNSET, age_rules.OUTSIDE))
            add("ag_btn_next", self._next, 1)
            self.onward(self.age_buttons["ag_btn_next"])
        if cancel is not None:
            self.add_item(cancel)

        if (split or sent) and band is not None or cancel is not None:
            # Only terms not saved yet wait on a stored decision: a split to save, a refused one to correct, an
            # undo to confirm. Every other press is judged against the sheet as it is (the revision it was drawn at).
            # Stored kinds (never renamed) are written as literals where they are declared: this one is "sheet.age";
            # the Bio form's undo is "sheet.undo_age" (AgeChangeView).
            self.waiting, self.waiting_kind = self, "sheet.age"

    async def _open_split(self, interaction: discord.Interaction) -> None:
        with creation(self.ctx) as (inv_svc, _):
            sheet = inv_svc.get(self.ctx.owner_id, self.investigator_id)
        inv = age_rules.before_age(sheet)
        await interaction.response.send_modal(AgeSplitModal(self, self.band, inv.characteristics,
                                                            sheet.characteristics))

    async def _write(self, interaction: discord.Interaction, fn, content_code: str, **kw) -> None:
        await replies.defer_private(interaction)
        self.compare_first()
        try:
            if not answers(self):
                same_channel(self, interaction)
            with (self.answering(interaction, content_code) if answers(self) else nullcontext()), \
                    creation(self.ctx) as (inv_svc, _):
                fn(inv_svc)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "age", content=self.t(content_code, **kw), rev=None)

    async def _save(self, interaction: discord.Interaction) -> None:
        await self._write(interaction, lambda s: s.apply_age(self.ctx.owner_id, self.investigator_id, self.split,
                                                             expect_rev=self.rev), "ag_saved")

    async def _skip(self, interaction: discord.Interaction) -> None:
        await self._write(interaction, lambda s: s.skip_age(self.ctx.owner_id, self.investigator_id,
                                                            expect_rev=self.rev), "ag_skipped_done")

    async def _undo(self, interaction: discord.Interaction) -> None:
        if not self.undo:
            await self.show(interaction, "age", ag_undo=True)
            return
        self.compare_first()
        with creation(self.ctx) as (inv_svc, _):
            inv = inv_svc.get(self.ctx.owner_id, self.investigator_id)
            rec = age_rules.record(inv)
        undo = age_rules.undo_lines(inv, rec) if rec else ""
        code = "ag_undone" if rec and rec.get("state") == age_rules.APPLIED else "ag_unskipped"
        await self._write(interaction, lambda s: s.undo_age(self.ctx.owner_id, self.investigator_id,
                                                            expect_rev=self.rev), code, undo=undo or "—")

    async def _cancel_undo(self, interaction: discord.Interaction) -> None:
        """Close the undo for good (any copy then hears it was cancelled); the sheet is left as it is."""
        try:
            if answers(self):
                with self.answering(interaction, "cancel", withdrawn=True):
                    pass
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "age", content=render("action_cancelled", self.ctx.lang))

    async def _open_age(self, interaction: discord.Interaction) -> None:
        with creation(self.ctx) as (inv_svc, _):
            inv = inv_svc.get(self.ctx.owner_id, self.investigator_id)
        await interaction.response.send_modal(AgeModal(self, inv.age))

    async def _next(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "occupation" if self.status == age_rules.PENDING else None)


class AgeSplitModal(announcer.Modal):
    """One box per characteristic the band takes from, prefilled with what was sent or an even split. Each box names
    the number it is judged on, and says so when that is the number after putting back, not the sheet's."""

    def __init__(self, parent: AgeStepView, band: age_rules.Band, chars: Mapping[str, Optional[int]],
                 sheet: Optional[Mapping[str, Optional[int]]] = None):
        lang = parent.ctx.lang
        super().__init__(title=label("ag_modal_title", lang, 45, n=band.take), timeout=PANEL_TIMEOUT)
        self.parent, self.band, self.chars = parent, band, dict(chars)
        tag_form(self, parent)
        prefill = parent.sent or parent.split or age_rules.even_split(band, chars)
        self.inputs: Dict[str, discord.ui.TextInput] = {}
        for k in band.split:
            code = "ag_modal_field_back" if sheet is not None and sheet.get(k) != chars.get(k) else "ag_modal_field"
            ti = self.add_text(label(code, lang, 45, stat=k, value=chars.get(k)), prefill.get(k),
                               required=True, max_length=3)
            self.inputs[k] = ti
        next(iter(self.inputs.values())).custom_id = "again:split"

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()
        raw = {k: ti.value for k, ti in self.inputs.items()}
        split, errors = age_rules.parse_split(self.band, self.chars, raw)
        if errors:
            if builds.current.get():
                lang = replies.presser_language(None, interaction)
                return await replies.private(interaction, render("ag_err_split", lang, errors=errors))
            content = render("ag_err_split", self.parent.ctx.lang, errors=errors)
            await self.parent.show(interaction, "age", content=content, ag_sent=tuple(raw.items()))
            return
        await self.parent.show(interaction, "age", ag_split=tuple(split.items()))

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


class AgeModal(announcer.Modal):
    """The age alone, from the Age step."""

    def __init__(self, parent: AgeStepView, age: Optional[int]):
        lang = parent.ctx.lang
        super().__init__(title=label("ag_age_modal_title", lang, 45), timeout=PANEL_TIMEOUT)
        tag_form(self, parent)
        self.parent = parent
        self.age_input = self.add_text(label("ag_age_field", lang, 45), age, max_length=3)
        self.age_input.custom_id = "again:age"

    async def on_submit(self, interaction: discord.Interaction) -> None:
        p = self.parent
        p.compare_first()
        bio = {"age": self.age_input.value}
        if await asks_first(interaction, p.ctx, p.investigator_id, p.rev, bio,
                            lambda: render_step(p.ctx, p.investigator_id, "age")):
            return
        try:
            with service(p.ctx) as svc:
                svc.update_bio(p.ctx.owner_id, p.investigator_id, expect_rev=p.rev, **bio)
        except CharacterError as e:
            await replies.reply_error(interaction, e, p.ctx.db_path)
            return
        await p.show(interaction, "age", content=p.t("ag_age_saved" if svc.sheet_changed else "sheet_unchanged"), rev=None)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


async def asks_first(interaction: discord.Interaction, ctx: Ctx, investigator_id: Optional[int], rev: Optional[int],
                     bio: Mapping[str, object], back: Callable[[], Tuple[discord.Embed, discord.ui.View]]) -> bool:
    """Before a form saves an age: when the age typed leaves the band a draft's Age step applied, the message
    becomes the question (what is undone, what is done again) with its two buttons, and True; else False (an age the
    save refuses is left to the save's own words)."""
    if investigator_id is None or "age" not in bio:
        return False
    try:
        new_age = parse_int(bio["age"], "Age", AGE_MIN, AGE_MAX)
    except CharacterError:
        return False
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
    ask = age_rules.change_question(inv, new_age)
    if ask is None:
        return False
    view = AgeChangeView(ctx, investigator_id, rev, dict(bio), back).attach()
    await replies.edit_private(interaction, localize(ask, ctx.lang), view, fallback=True)
    return True


class AgeChangeView(Question, OwnedView):
    """Undo the applied band and save the age (with the rest of the form that asked), or keep the age: the shared
    confirmation's pair on a stored sheet.undo_age decision. Keep closes it for good, so no copy can undo after it.
    After a restart the same decision comes back through apps/discord_bot/recovery/step_questions.py::age_change."""

    def __init__(self, ctx: Ctx, investigator_id: int, rev: Optional[int], bio: Dict[str, object],
                 back: Callable[[], Tuple[discord.Embed, discord.ui.View]]):
        super().__init__(ctx)
        self.investigator_id, self.rev, self.bio, self.back = investigator_id, rev, bio, back
        for b, cb in zip(confirm.buttons(label("ag_btn_change", ctx.lang, 80), label("ag_btn_keep", ctx.lang, 80),
                                         danger=True, row=0), (self._change, self._keep)):
            b.callback = cb  # type: ignore[assignment]
            self.add_item(b)

        self.declare(ctx.db_path, "sheet.undo_age", "opener", user=ctx.owner_id, channel=ctx.channel_id,
                     investigator=investigator_id, data=dict(guild=ctx.guild_id, bio=bio, rev=rev))

    def redraw(self):
        return self.back()

    async def _change(self, interaction: discord.Interaction) -> None:
        await replies.defer_private(interaction)
        try:
            with self.answering(interaction, "age"), service(self.ctx) as svc:
                before = age_rules.record(svc.get(self.ctx.owner_id, self.investigator_id)) or {}
                svc.update_bio(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev, undo_age=True,
                               **self.bio)
            embed, view = render_step(self.ctx, self.investigator_id, "age")
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        content = render("ag_changed", self.ctx.lang, band=before.get("band") or "—")
        await replies.edit_private(interaction, content, view, embed=embed, fallback=True)

    async def _keep(self, interaction: discord.Interaction) -> None:
        try:
            with self.answering(interaction, "cancel", withdrawn=True):
                pass
            embed, view = self.back()
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await replies.update(interaction, content=render("ag_kept", self.ctx.lang), embed=embed, view=view)


__all__ = ["AgeChangeView", "AgeModal", "AgeSplitModal", "AgeStepView", "age_step", "asks_first"]
