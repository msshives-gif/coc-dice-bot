"""The Skill points overview, entry form and preview shared with /character allocate.

Submitting a box opens the preview. Save uses the revision the player saw."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.creation.creation_display import EMBED_ROOM, PANEL_FIELDS, balance, fit, unsaved_entries
from apps.discord_bot.creation.creation_views import StepContext, StepView, base_embed, creation, show_join_notice, with_pending
from apps.discord_bot.creation.point_forms import (
    carry_specializations, set_show_all_skills, show_all_skills, skill_receipt_names, submit_batch,
)
from apps.discord_bot.creation.points_box import (
    BOTH, BOX_MAX, Change, Outcome, Reading, _apply_totals, _proposals, box_language, box_text, evaluate,
    interest_rows, occupation_rows, pool_code, pool_left, pool_points, pools_for, read_box, resolve_name, save,
)
from engine.discord import open_build, picker, pick_controls
from apps.discord_bot.creation.skill_picker_views import page_labels, position
from engine.storage import builds
from engine.discord import announcer, delivery, replies, sheet_fields, step_preview
from engine.table.contracts import FormField
from engine.table.steps import Control, Pending, Preview
from apps.discord_bot.posts.panels import Ctx, PANEL_TIMEOUT
from engine.discord.screen_tags import tag_form
from apps.discord_bot.creation.places import tag_step
from engine.text import limits

from cocbot import specializations as specs
from cocbot.campaigns import modern
from cocbot.characters.models import STATUS_DRAFT
from engine.errors import CharacterError, InvalidState, ValidationError
from engine.text.i18n import Msg, label, localize, localized_names, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations.point_batches import MODE_SET
from cocbot.occupations.rules import alternative_stats, suggested_stat
from cocbot.occupations.choices import ChoicesChanged, all_skill_keys
from cocbot.characters.skill_bases import skill_bases
from cocbot.pulp import quick_skills

PREVIEW_FIELDS = 6                  # fields a preview may run on into after its description


# --- the preview ----------------------------------------------------------------------------------------------------

def _delta_text(lang: str, deltas: Sequence[Tuple[str, int]]) -> str:
    sep = "，" if lang == "zh" else ", "
    return sep.join(f"{d:+d} {render(pool_code('word', p), lang)}" for p, d in deltas)


def change_lines(lang: str, names: Dict[str, str], changes: Sequence[Change]) -> List[str]:
    """"Listen 20 → 60 (+40 occupation)" for each skill that changes."""
    lang = box_language(lang)
    out = []
    for ch in changes:
        total = "?" if ch.old_total is None else ch.old_total
        if ch.given is not None and not ch.deltas:      # a value held without points
            before, after = ch.given
            out.append("• " + (render("fx16d_change_held", lang, skill=names.get(ch.key, ch.key), total=total, value=after)
                               if after else
                               render("fx16d_change_unheld", lang, skill=names.get(ch.key, ch.key), total=total, value=before)))
            continue
        out.append("• " + render("pts_change", lang, skill=names.get(ch.key, ch.key), old=total,
                                 new="?" if ch.new_total is None else ch.new_total, delta=_delta_text(lang, ch.deltas)))
    return out


def balance_lines(lang: str, outcome: Outcome) -> List[str]:
    lang = box_language(lang)
    return [render("pts_balance", lang, pool=render(pool_code("label", p), lang), total=total, before=before,
                   bleft=total - before, after=after, aleft=total - after)
            for p, total, before, after in outcome.balances]


def preview_text(r: StepContext, outcome: Outcome, unread: Sequence[Tuple[int, str, object]], nbl,
                 source: str = "screen") -> Tuple[str, str]:
    """(the preview's text, what blocks Save, or an empty string when ready)."""
    if outcome.pool == BOTH:
        pool_name = r.t("pts_label_occupation") + " · " + r.t("pts_label_interest")
    else:
        pool_name = r.t(pool_code("label", outcome.pool))
    parts = [r.t("pts_preview_head", pool=pool_name)]
    lines = change_lines(r.lang, r.names, outcome.changes)
    parts.append("\n".join(lines) if lines else r.t("pts_no_change"))
    if outcome.notes:                   # said here, where the box's help is, not inside the box
        parts.append("\n".join(f"ℹ️ {localize(n, r.lang, nbl)}" for n in outcome.notes))
    if outcome.balances:
        parts.append("\n".join(balance_lines(r.lang, outcome)))
    if outcome.errors:
        parts.append(r.t("pts_refused_head") + "\n"
                     + "\n".join(f"❌ {localize(e, r.lang, nbl)}" for e in outcome.errors))
    if unread:
        parts.append(r.t("pts_unread_head") + "\n" + "\n".join(
            "⚠️ " + r.t("pts_unread_line", n=n, text=limits.fit(text, 80, separators=()), reason=localize(why, r.lang, nbl))
            for n, text, why in unread))
    reason = ""
    if outcome.errors or unread:
        reason = r.t("pts_blocked_command" if source == "command" else "pts_blocked")
        parts.append(reason)
    elif not outcome.changes:
        reason = r.t("pts_no_change")
    else:
        parts.append(r.t("pts_ready"))
    return "\n\n".join(parts), reason


def _r(ctx: Ctx, svc, inv, pending: Sequence[tuple] = ()) -> StepContext:
    return with_pending(StepContext(ctx, svc, inv, skill_names(svc.conn, ctx.lang), localized_names(svc.conn)),
                         tuple(pending))


def preview_screen(ctx: Ctx, investigator_id: int, pool: str, *, text: Optional[str] = None,
                   rev: Optional[int] = None, source: str = "screen", reading: Optional[Reading] = None,
                   outcome: Optional[Outcome] = None) -> Tuple[discord.Embed, "PointsPreviewView"]:
    """The preview of a box's text (or of a reading already made: the typed command). rev: the revision the
    box was filled from, sent with the save (None: the one read now)."""
    with creation(ctx) as (inv_svc, svc):
        inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        if reading is None:
            reading = read_box(svc.conn, inv, text or "")
            # A prefilled zero is not an edit. Neither is a legacy quick-fire value at or below base.
            have = pool_points(svc.conn, inv, pool)
            _apply_totals(svc.conn, inv, pool, have, reading)
            reading.entries = {k: v for k, v in reading.entries.items() if v != have.get(k, 0)}
            reading.pending = [p for p in reading.pending if p[0] in reading.entries]
        if outcome is None:
            outcome = evaluate(svc, inv, pool, _proposals(pool, reading.entries), reading.pending)
        carry = carry_specializations(svc.conn, list(outcome.proposals), outcome.pending)
        r = _r(ctx, svc, inv, carry)
        _, nbl = skill_receipt_names(svc.conn, ctx.lang, carry)
        body, reason = preview_text(r, outcome, reading.unread, nbl, source)
        e = base_embed(r, "allocation", "pts_footer_preview")
        head = balance(r, svc.check_for(inv))
        if head:
            head += "\n\n"
        more = limits.fit(r.t("sp_continued"), limits.FIELD_NAME, separators=())
        rooms = (limits.DESCRIPTION - len(head),) + (limits.FIELD_VALUE,) * PREVIEW_FIELDS
        room = EMBED_ROOM - len(e) - len(head) - PREVIEW_FIELDS * len(more)
        blocks, left = fit(body.split("\n"), rooms, room)
        if left:        # every change, refusal and unread line Save depends on is shown, or Save is off
            reason = r.t("pts_too_long")
            body = reason + "\n\n" + body
            blocks, _ = fit(body.split("\n"), rooms, room, render("pts_more", r.lang, n="{n}"))
        e.description = limits.fit(head + blocks[0], limits.DESCRIPTION)
        for extra in blocks[1:]:
            e.add_field(name=more, value=extra, inline=False)
        origin = inv.rev if rev is None else rev
        view = PointsPreviewView(ctx, investigator_id, pool, text, outcome, reading, reason, source, origin)
        show_join_notice(e, view, svc.conn, inv, ctx)
        tag_step(view, investigator_id, "allocation", {}, preview=True)
        return e, view


class PointsPreviewView(StepView):
    """Keep the reading live. A command has no box to reopen and exits without an overview."""

    def __init__(self, ctx, investigator_id, pool, text, outcome, reading, reason, source, origin):
        super().__init__(ctx, investigator_id, "allocation")
        self.pool, self.outcome, self.reading, self.source = pool, outcome, reading, source
        self.drawn = ("allocation", {})
        self.naming = None
        self.claim = step_preview.Claim()
        self.preview = Preview(Control("save", Msg("pts_btn_save")),
                               Control("edit", Msg("pts_btn_edit")) if text is not None else None,
                               Control("cancel", Msg("action_cancel")), pending=Pending(origin, text or ""),
                               back=False, exit="close", reason=reason)
        self.rev = self.preview.pending.revision
        self.text = self.preview.pending.value if self.preview.edit else None
        step_preview.strip(self, self.preview, ctx.lang, save=self._save, edit=self._edit, cancel=self._cancel,
                           embedded=True, icons=True)

    async def private_control(self, it, callback, args, kwargs):
        if self.claim.refusal and args and isinstance(args[0], PointsBoxModal):
            lang = replies.presser_language(self.ctx.db_path, it)
            return await replies.private(it, unsaved_entries(lang, self.claim.refusal, args[0].box.value or ""),
                                         allowed_mentions=discord.AllowedMentions.none())
        if self.claim.closed == "action_already" and callback == self._save:
            # A repeated Save keeps the stale redraw with the saved balances, without entering the writer.
            await replies.defer_private(it)
            self.compare_first()
        return await self.claim.private(it, callback, args, kwargs, lang=self.ctx.lang)

    async def _edit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(PointsBoxModal(self, self.pool, self.text))

    async def open_preview(self, interaction: discord.Interaction, pool: str, text: str) -> None:
        await show_preview(self, interaction, pool, text)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        if self.naming:
            await self.naming.move(interaction, dict(self.naming.question_data["state"]),
                                   self.t("pts_cancelled"), reuse=True)
            delivered = delivery.seen(interaction)
        elif self.source == "command" and not builds.current.get():
            await replies.update(interaction, content=self.t("pts_cancelled"), embed=None, view=None)
            delivered = delivery.seen(interaction)
        else:
            delivered = await self.show(interaction, "allocation", content=self.t("pts_cancelled"))
        if delivered:
            self.claim.finish(cancelled=True)

    async def _save(self, interaction: discord.Interaction) -> None:
        if self.preview.reason:
            return await replies.private(interaction, self.preview.reason)
        await replies.defer_private(interaction)
        try:
            names = receipt_names(self.ctx, self.investigator_id, self.outcome)    # before: a save may remove one
            if self.naming:
                saved, fresh = self.naming.spend(interaction, self.outcome)
            else:
                saved, fresh = save(self.ctx, self.investigator_id, self.rev, self.outcome)
        except ChoicesChanged as e:                 # the points shown changed: the same text, judged again
            await show_preview(self, interaction, self.pool, self.text, content=replies.error_text(e, self.ctx.lang, self.ctx.db_path),
                               reading=self.reading, rev=None)
            return
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        if not saved:                               # refused now: the same values, judged again
            await show_preview(self, interaction, self.pool, self.text, reading=self.reading, outcome=fresh,
                               rev=None)
            return
        self.claim.finish()
        content = receipt(self.ctx, self.investigator_id, self.outcome, names, standalone=self.source == "command")
        if fresh:
            embed, successor = fresh
            await replies.edit_private(interaction, content, successor, embed=embed, fallback=True)
            return
        if self.source == "command" and not builds.current.get():
            await replies.edit_private(interaction, content, clear_embed=True, fallback=True)
            return
        await self.show(interaction, "allocation", content=content, rev=None, saved=True)


def receipt_names(ctx: Ctx, investigator_id: int, outcome: Outcome) -> Dict[str, str]:
    """The names a receipt gives the skills of a save, read before it: the save may remove a specialization's
    definition (its last points), and the receipt still names it as it was."""
    with creation(ctx) as (inv_svc, svc):
        inv = inv_svc.get(ctx.owner_id, investigator_id)
        names, _ = skill_receipt_names(svc.conn, ctx.lang, carry_specializations(svc.conn, list(outcome.proposals), outcome.pending))
        names.update(specs.own_language_names(svc.conn, inv, ctx.lang))
    return names


def receipt(ctx: Ctx, investigator_id: int, outcome: Outcome, names: Dict[str, str], *, standalone=False) -> str:
    """Only standalone receipts need balances. The points card already shows them."""
    head = render("pts_saved", ctx.lang)
    block = ""
    if standalone:
        with creation(ctx) as (inv_svc, svc):
            inv = inv_svc.get(ctx.owner_id, investigator_id)
            block = balance(_r(ctx, svc, inv), svc.check_for(inv))
        head = f"**{inv.name}** · " + head
    room = limits.MESSAGE - len(head) - len(block) - 2
    shown, _ = fit(change_lines(ctx.lang, names, outcome.changes), (room,), room,
                   render("pts_more", ctx.lang, n="{n}"))
    return limits.fit("\n".join(x for x in (head, *shown, block) if x), limits.MESSAGE)


_KEEP = object()


async def show_preview(view, interaction: discord.Interaction, pool: str, text: Optional[str],
                       content: Optional[str] = None, reading: Optional[Reading] = None,
                       outcome: Optional[Outcome] = None, rev: object = _KEEP, decision=None) -> None:
    """Draw the preview in the message of the screen or form it came from."""
    try:
        embed, preview = preview_screen(view.ctx, view.investigator_id, pool, text=text,
                                        rev=getattr(view, "rev", None) if rev is _KEEP else rev,   # type: ignore[arg-type]
                                        reading=None if text is not None and outcome is None else reading,
                                        outcome=outcome, source=getattr(view, "source", "screen"))
    except CharacterError as e:
        await replies.reply_error(interaction, e, view.ctx.db_path)
        return
    decision = decision or getattr(view, "naming", None)
    if (decision or pool == "package") and text is not None and builds.current.get() and preview.preview.reason:
        # Rejected entries are personal. Leave the shared menu and any naming question usable.
        lang = view.ctx.lang
        issues = [localize(err, lang) for err in preview.outcome.errors]
        issues.extend(localize(why, lang) for _, _, why in preview.reading.unread)
        reason = "\n".join(issues) or preview.preview.reason
        return await replies.private(interaction, unsaved_entries(lang, "", text, host=reason),
                                     allowed_mentions=discord.AllowedMentions.none())
    if decision:
        preview.naming = decision
        preview.recovery_prefix = f"question:{decision.question_id}:"
        for item in preview.children:
            item.question = decision
            item.custom_id = preview.recovery_prefix + item.custom_id.split(":")[-1]
    await replies.edit_private(interaction, content, preview, embed=embed, fallback=True)


class PointsBoxModal(announcer.Modal):
    """One large box: a pool's skills one a line, already filled in (or with what was typed last)."""

    def __init__(self, parent, pool: str, text: Optional[str] = None, *, found=(), pending=()):
        lang = parent.ctx.lang
        with creation(parent.ctx) as (inv_svc, svc):
            inv = inv_svc.get(parent.ctx.owner_id, parent.investigator_id, include_archived=False)
            check = svc.check_for(inv)
            left = pool_left(check, pool)
            if text is None:
                text = box_text(_r(parent.ctx, svc, inv), check, pool, found, pending)
        super().__init__(title=label(pool_code("title", pool), lang, 45, left="—" if left is None else left),
                         timeout=PANEL_TIMEOUT)
        self.parent, self.pool = parent, pool
        tag_form(self, parent)
        field = "tr3_values" if pool == "quick" else "pts_box_label"
        example = label("points_quick_example" if pool == "quick" else "pts_box_ph", box_language(lang), 100)
        spec = FormField(pool, "", style="paragraph", initial=text, caption=label(field, lang, limits.FORM_LABEL),
                         maximum=BOX_MAX, placeholder=example or "")
        self.box = sheet_fields.add_field(self, spec, lang)
        self.box.custom_id = "again:pool:" + pool

    def refused_submission(self, tx, lang, host=""):
        status = "" if host else "action_busy"
        if isinstance(self.parent, PointsPreviewView) and (tx is not None or not host):
            status = self.parent.claim.closed or status
        return unsaved_entries(lang, status, self.box.value or "", host=host)

    async def interaction_check(self, interaction):
        return await self.parent.interaction_check(interaction)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # out of date before what was typed is judged
        await self.parent.open_preview(interaction, self.pool, self.box.value or "")

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


# --- /character allocate ------------------------------------------------------------------------------------------

async def command_preview(interaction: discord.Interaction, ctx: Ctx, investigator_id: int, skill: str,
                          occupation_points: Optional[int], interest_points: Optional[int]) -> None:
    """/character allocate: the same preview, of one skill's occupation and/or interest points."""
    try:
        with creation(ctx) as (inv_svc, svc):
            inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
            key, pend, why = resolve_name(svc.conn, inv, str(skill).strip())
        if key is None:
            if getattr(why, "code", None) == "pts_r_unknown":
                why = Msg("allocate_unknown_skill", text=repr(str(skill)))
            elif getattr(why, "code", None) == "points_base_needed":
                why = Msg("allocate_base_needed", name=why.params["name"])
            raise ValidationError(why)
        reading = Reading({key: (occupation_points, interest_points)}, [pend] if pend else [])
        def draw():
            return "", *preview_screen(ctx, investigator_id, BOTH, reading=reading, source="command")
        if await open_build.resume(interaction, investigator_id, draw, path=ctx.db_path):
            return
        _, embed, view = draw()
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


# --- the overview -----------------------------------------------------------------------------------------------------

def _t1(r: StepContext, code: str, **kw) -> str:
    """A line repeated for every skill, in one language (English when the player reads both)."""
    return render(code, box_language(r.lang), r.nbl, **kw)


def _row_line(r: StepContext, row, bases, credit) -> str:
    unknown = row.key in bases and bases[row.key] is None
    parts = "".join(_t1(r, "pts_part", n=n, pool=_t1(r, "pts_word_" + p))
                    for n, p in ((row.archetype_points, "archetype"), (row.occupation_points, "occupation"),
                                 (row.interest_points, "interest"), (row.package_points, "package")) if n)
    text = _t1(r, "pts_line", skill=r.names.get(row.key, row.key), total="?" if unknown else row.total,
               base="?" if unknown else row.base, parts=parts)
    if row.key == "credit_rating" and credit:
        text += _t1(r, "pts_credit", lo=credit[0], hi=credit[1])
    return text


def overview_lines(r: StepContext, check, occ, full: bool) -> List[str]:
    """Occupation skills (total, base and the points from each pool), then the other skills with interest
    points, then any other skill holding points; with Show all on, every other skill at its value."""
    bases = skill_bases(r.svc.conn, r.inv)
    credit = (occ.credit_min, occ.credit_max) if occ is not None else None
    occ_rows = occupation_rows(check)
    int_rows = [row for row in interest_rows(r, check) if not row.is_occupation_skill]
    shown = {row.key for row in occ_rows + int_rows}
    others = sorted((row for row in check.rows if row.key not in shown and not specs.needs_name(row.key)
                     and (row.occupation_points or row.archetype_points or row.package_points)),
                    key=lambda row: r.names.get(row.key, row.key))
    lines = [r.t("pts_head_occ")] + [_row_line(r, row, bases, credit) for row in occ_rows]
    if int_rows:
        lines += [r.t("pts_head_int")] + [_row_line(r, row, bases, credit) for row in int_rows]
    if others:
        lines += [r.t("pts_head_other")] + [_row_line(r, row, bases, credit) for row in others]
    if full:
        listed = shown | {row.key for row in others}
        # Omit modern-only skills when the campaign turns them off.
        rest = [k for k in dict.fromkeys(modern.offered(r.svc.conn, r.inv, all_skill_keys(r.svc.conn, r.inv.ruleset))
                                         + specs.held(r.svc.conn, r.inv.id))
                if k not in listed]
        rest.sort(key=lambda k: r.names.get(k, k))
        lines.append(r.t("pts_head_rest"))
        for k in rest:
            base = bases.get(k)
            value = r.inv.skills.get(k, base)
            lines.append(_t1(r, "pts_line", skill=r.names.get(k, k), total="?" if value is None else value,
                             base="?" if base is None else base, parts=""))
    return lines


def _pack(lines: Sequence[str], rooms: Sequence[int], total: int, more: str) -> List[str]:
    """Lines in order into blocks within limits (one block each) and total together; what does not fit is
    counted at the end ("… N more"), never dropped silently."""
    return fit(lines, rooms, total, more)[0] or ["—"]


def overview(r: StepContext, check, page=0) -> Tuple[discord.Embed, "AllocationStepView"]:
    """The Skill points overview: the balance block, the skills that matter with where their points came from,
    and one box per pool."""
    e = base_embed(r, "allocation", "pts_footer_overview")
    pulp = r.inv.is_pulp
    occ = r.svc.occupation_of(r.inv)
    cap = r.svc.creation_cap(r.inv)     # the campaign's cap in force says itself (7e: within 99)
    common = (r.t("ha_alloc_how_common_cap", cap=cap.value, campaign=cap.campaign)
              if cap is not None and (pulp or cap.value < 99)
              else r.t("alloc_how_common_pulp" if pulp else "alloc_how_common"))
    e.add_field(name=limits.fit(r.t("alloc_how_field"), limits.FIELD_NAME, separators=()),
                value=limits.fit(r.t("pts_how") + "\n" + common, limits.FIELD_VALUE), inline=False)
    if getattr(check, "quick", None) is not None:      # the quick-fire skill step
        m = quick_skills.method(r.inv)      # the draft's book's numbers
        how = [r.t("b15c_how_text", array=m.array, **m.params())]
        if m.archetype:
            how.append(r.t("b16p2_qf_archetype"))
        modern = [k for k in check.quick.left_out if k not in check.quick.high_bases]
        if modern:
            how.append(r.t("fx16d_quick_modern", skills=", ".join(r.names.get(k, k) for k in modern), n=len(modern)))
        how += [r.t("fx17a3_high", skill=r.names.get(row.key, row.key), base=row.base)
                for row in check.rows if row.key in check.quick.high_bases]
        how += [localize(w, r.lang, r.nbl) for w in check.warnings if getattr(w, "code", None) == "fx17a3_move"]
        e.add_field(name=limits.fit(r.t("b15c_how_field"), limits.FIELD_NAME, separators=()), inline=False,
                    value=limits.fit("\n".join(how), limits.FIELD_VALUE))
    switch = getattr(check, "quick", None) is None and quick_skills.array(r.inv)    # points held keep the budgets
    if switch:
        e.add_field(name=limits.fit(r.t("fx15c_switch_field"), limits.FIELD_NAME, separators=()), inline=False,
                    value=limits.fit(r.t("fx15c_switch_text", **quick_skills.method(r.inv).params()), limits.FIELD_VALUE))
    alts = alternative_stats(occ) if getattr(check, "quick", None) is None else ()    # no formula to choose
    stat_options = []
    if alts:
        suggested = suggested_stat(occ, r.inv.characteristics)
        chosen = r.inv.skill_point_stat if r.inv.skill_point_stat in alts else None
        mult = next(t["mult"] for t in occ.skill_points if len(t["stats"]) > 1)
        for s in alts:
            v = r.inv.characteristics.get(s)
            text = r.t("stat_option", stat=s, mult=mult, value=v * mult if v is not None else "?")
            if s == suggested:
                text += render("stat_suggested", r.lang if r.lang != "both" else "en")
            stat_options.append((s, text, s == (chosen or suggested)))
        e.add_field(name=limits.fit(r.t("formula_field"), limits.FIELD_NAME, separators=()), value=limits.fit(
            r.t("formula_choose", formula=occ.formula_text())
            + (r.t("formula_chosen", stat=chosen) if chosen else r.t("formula_suggested", stat=suggested)),
            limits.FIELD_VALUE), inline=False)
    budgets = balance(r, check)
    full = show_all_skills(r.ctx)
    more = limits.fit(r.t("sp_continued"), limits.FIELD_NAME, separators=())
    blocks = _pack(overview_lines(r, check, occ, full),
                   (limits.DESCRIPTION - len(budgets) - 2,) + (limits.FIELD_VALUE,) * PANEL_FIELDS,
                   EMBED_ROOM - len(e) - len(budgets) - 2 - PANEL_FIELDS * len(more),
                   render("pts_more", r.lang, n="{n}"))
    e.description = limits.fit(budgets + "\n\n" + blocks[0], limits.DESCRIPTION)
    for n, extra in enumerate(blocks[1:]):
        e.insert_field_at(n, name=more, value=extra, inline=False)
    editable = occupation_rows(check) + [row for row in interest_rows(r, check) if not row.is_occupation_skill]
    unknown = {k for k, v in skill_bases(r.svc.conn, r.inv).items() if v is None}
    pools = pools_for(r.inv, check)
    left = {p: pool_left(check, p) for p in pools}
    focus = None
    if None not in left.values() and (not pulp or "archetype" in left):
        focus = next((p for p, n in left.items() if n > 0), None)
        if check.quick and check.quick.spare and check.quick.extra != check.quick.spare and focus != "archetype":
            focus = "quick"
        if not focus and not any(left.values()):
            focus = "review"
    return e, AllocationStepView(
        r.ctx, r.inv.id, r.names, {row.key: (row.base, row.occupation_points, row.interest_points) for row in check.rows},
        pools, stat_options, [(row.key, row.is_occupation_skill) for row in editable], page=page,
        pulp=pulp, archetype_points={row.key: row.archetype_points for row in check.rows},
        package_points={row.key: row.package_points for row in check.rows}, show_all=full, unknown=unknown,
        switch=switch, focus=focus)


class AllocationStepView(StepView):
    """The Skill points overview. Row 0: one Type ... points box per pool. Row 1: the skill finders,
    Show all, the experience package. Row 2: the formula's characteristic when
    it offers a choice. Row 3: one skill's form (set mode). Pulp Review fits on row 0 or 1."""

    def __init__(self, ctx: Ctx, investigator_id: int, names: dict, values: dict, pools: Sequence[str],
                 stat_options: Optional[list] = None, editable: Optional[List[Tuple[str, bool]]] = None,
                 pulp: bool = False, archetype_points: Optional[dict] = None,
                 package_points: Optional[dict] = None, show_all: bool = False, unknown=(), switch: bool = False,
                 focus: Optional[str] = None, page: int = 0):
        super().__init__(ctx, investigator_id, "allocation")
        lang = ctx.lang
        self.names, self.values, self.mode, self.pools = names, values, MODE_SET, tuple(pools)
        self.page = page
        self.unknown = set(unknown)             # skills whose base cannot be worked out: value shown as ?
        self.show_all = show_all
        self.archetype_points = dict(archetype_points or {}) if pulp else {}
        self.package_points = dict(package_points or {})
        self.occupation_keys = {k for k, occ in (editable or []) if occ}
        self.box_buttons: Dict[str, discord.ui.Button] = {}
        for pool in self.pools:
            b = discord.ui.Button(label=label(pool_code("btn", pool), lang, 80), emoji="📝", row=0,
                                  style=discord.ButtonStyle.secondary)
            self.forward(b, pool == focus)
            b.callback = self._open(pool)  # type: ignore[assignment]
            self.box_buttons[pool] = b
            self.add_item(b)
        if switch:                          # the quick-fire step, by the player's press only
            sw = discord.ui.Button(label=label("fx15c_btn_switch", lang, 80), emoji="⚡", row=0,
                                   style=discord.ButtonStyle.secondary)
            self.kinds[sw] = "discard"
            sw.callback = self._switch_quick  # type: ignore[assignment]
            self.switch_button = sw
            self.add_item(sw)
        for pool, code, icon in (("interest", "btn_interest_skills", "🎯"), ("archetype", "find_arch", "🔎")):
            if pool in self.pools:
                b = discord.ui.Button(label=label(code, lang, 80), emoji=icon, row=1, style=discord.ButtonStyle.secondary)
                b.callback = self._find(pool)
                self.add_item(b)
        self.all_button = discord.ui.Button(label=label("sp_show_fewer" if show_all else "sp_show_all", lang, 80),
                                            emoji="📋", row=1, style=discord.ButtonStyle.secondary)
        self.all_button.callback = self._toggle_all  # type: ignore[assignment]
        self.add_item(self.all_button)
        package = discord.ui.Button(label=label("xp_btn", lang, 80), emoji="🎖️", row=1,
                                    style=discord.ButtonStyle.secondary)
        package.callback = self._package  # type: ignore[assignment]
        self.add_item(package)
        self.review_focus = focus == "review"
        self.unfinished = not self.review_focus
        if ctx.fixing is None:
            review = discord.ui.Button(label=label("nav_review", lang, 80), emoji="▶️", row=1 if len(self.pools) + switch >= 5 else 0,
                                       style=discord.ButtonStyle.secondary)
            self.onward(review)
            review.callback = self._goto("review")
            self.add_item(review)
        if stat_options:
            sel = discord.ui.Select(placeholder=label("stat_placeholder", lang, 150), row=2, options=[
                discord.SelectOption(label=limits.fit(text, limits.OPTION_TEXT, separators=()), value=stat, default=default)
                for stat, text, default in stat_options])
            sel.callback = self._on_stat  # type: ignore[assignment]
            self.stat_select = sel
            self.add_item(sel)
        if editable:
            opts = []
            for key, _ in editable:
                base, o, i = values.get(key, (0, 0, 0))
                a = self.archetype_points.get(key, 0)
                p = self.package_points.get(key, 0)
                total = "?" if key in self.unknown else (base or 0) + o + i + a + p
                code = ("edit_one_desc_pulp" if pulp else "edit_one_desc") + ("_xp" if p else "")
                text = label(code, lang, 100, occ=o, interest=i, arch=a, pkg=p, total=total)
                opts.append((key, names.get(key, key), text))
            self.edit_select = pick_controls.page_menu(
                self, opts, label("edit_one_ph", lang, 110), self._on_edit_one, row=3, spot=picker.Spot(page=page),
                move=self._edit_page, labels=page_labels(lang), position=lambda p, n: position(lang, p, n))

    async def _edit_page(self, interaction, there):
        await self.show(interaction, "allocation", page=there.page)

    def _open(self, pool: str):
        async def cb(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(PointsBoxModal(self, pool))
        return cb

    async def open_preview(self, interaction: discord.Interaction, pool: str, text: str) -> None:
        await show_preview(self, interaction, pool, text)

    def _find(self, pool):
        async def find(interaction):
            await self.show(interaction, "allocation", screen=pool)
        return find

    async def _package(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", mode=MODE_SET, screen="package")

    async def _toggle_all(self, interaction: discord.Interaction) -> None:
        set_show_all_skills(self.ctx, not self.show_all)
        await self.show(interaction, "allocation")

    async def _switch_quick(self, interaction: discord.Interaction) -> None:
        try:
            with creation(self.ctx) as (_, svc):
                svc.switch_to_quick(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "allocation", content=self.t("fx15c_switched"), saved=True)

    async def _on_stat(self, interaction: discord.Interaction) -> None:
        await self.choose_stat(interaction, self.stat_select.values[0])

    async def choose_stat(self, interaction: discord.Interaction, stat: str) -> None:
        try:
            with creation(self.ctx) as (_, svc):
                svc.set_formula_stat(self.ctx.owner_id, self.investigator_id, stat, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "allocation", content=self.t("stat_set", stat=stat), saved=True)

    def extra(self, key: str) -> int:
        """Points on a skill besides occupation and interest: archetype (Pulp) and experience package."""
        return self.archetype_points.get(key, 0) + self.package_points.get(key, 0)

    async def _on_edit_one(self, interaction: discord.Interaction, key: str) -> None:
        from apps.discord_bot.creation.point_forms import SkillEditModal
        await interaction.response.send_modal(SkillEditModal(self, key, key in self.occupation_keys))

    async def submit_batch(self, interaction: discord.Interaction, proposals: dict, parse_errors: list) -> None:
        await submit_batch(self, interaction, proposals, parse_errors, self.page, MODE_SET)


__all__ = ["AllocationStepView", "PointsBoxModal", "PointsPreviewView", "command_preview", "overview",
           "preview_screen"]
