"""Review: who the investigator is, what stops Finish, what is only worth knowing, and a button to the screen
that fixes each. What the list holds, in which order and where each fix goes is cocbot.sheet.review's; this
module words it and draws the screen. Presentation only.

A fix button goes to its screen and that screen keeps the way back to this Review page: a step opens "fixing"
(creation_views.Fixing: its Back is Review, to these pages; a save stays on the step), the forms
opened straight from here (age, a talent's choice, the package's backstory form, gear) come back to Review when
saved, and the sheet editor's pages carry "◀️ Review" (ReviewReturn) through their tabs and forms. Fix buttons
are paged ten at a time and the hand-entered values eleven at a time (engine.discord.step_layout's paging and
pick_controls.page_menu); a page past the end is the last one. A Fix pressed on an older copy is checked against the
current list first (cocbot.sheet.review.find): a problem no longer listed says so and shows Review as it is now.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import List, Optional, Sequence, Tuple

import discord

from engine.storage import builds
from engine.discord import confirm as confirmation, picker, pick_controls, replies, step_layout
from engine.text import limits
from apps.discord_bot.creation.creation_views import Fixing, StepContext, StepView, base_embed, creation, creation_finished_text, finish_copy_line, render_step, step_context
from apps.discord_bot.creation import places
from engine.discord import delivery, screen_tags, step_place, tick_menu
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.posts.questions import Decision, restoring, restoring_question
from cocbot import specializations as specs
from cocbot.campaigns import modern, questions
from cocbot.campaigns.creation import creation_rules, join_warning
from cocbot.ui import skills_panel
from engine.errors import CharacterError
from cocbot.characters.models import STATUS_DRAFT
from engine.errors import InvalidState
from engine.text.i18n import label, localize, render, Msg
from cocbot.db.repo_skill_defs import skill_names
from cocbot.sheet import editor, review
from cocbot.occupations.choices import ChoicesChanged, all_skill_keys
from cocbot.characters.skill_bases import skill_bases
from apps.discord_bot.creation.creation_display import EMBED_ROOM, PANEL_FIELDS, fit, summary_lines
from apps.discord_bot.creation.skill_picker_views import page_labels, position
from cocbot.characters import experience as xp
from cocbot.export.sheet_import import kind_label

SKILLS_ROOM = 120            # kept for the skills list at least (its field name and "… N more")
# A menu refresh can add the warning without repacking skills. The longest Finish footer
# uses Standard 7e and a 19-digit campaign ID in both languages (130 + newline + 60).
JOIN_WARNING_ROOM = 191
BUTTON_ROWS = (0, 1, 2, 3)   # row 4 is the navigation row


@dataclass
class Fix:
    """One finding (cocbot.sheet.review.Finding) as Review words it: its line, its button's text (None: the line
    only), where the button goes, whether the screen it opens comes back to Review when saved, and its key."""
    line: str
    button: Optional[str] = None
    go: Optional[tuple] = None
    returns: bool = False
    key: str = ""
    blocking: bool = False


# The sign each kind of line starts with.
SIGNS = {review.STOP: "❌ ", review.NOTE: "• ", review.IMPORTED: "⚠️ ", review.STORY: "📖 ", review.KEY: "⭐ "}


def _both(code: str, **kw) -> dict:
    """A part rendered once per language, for a message that holds it (no doubled parts in both languages)."""
    return {lang: render(code, lang, **kw) for lang in ("en", "zh")}


def _join(names: Sequence[str], most: int = 4) -> str:
    shown = " / ".join(names[:most])
    return shown + (" / …" if len(names) > most else "")


def _params(r: StepContext, params) -> dict:
    """A finding's parameters for the catalogue: a part said in each language, a choice group's skills by name."""
    out = {}
    for key, value in params.items():
        if isinstance(value, review.Each):
            value = _both(value.code)
        elif isinstance(value, review.Slot):
            value = {lang: render("u5_slot_of", lang, n=value.count,
                                  options=_join([r.nbl.get(lang, {}).get(k) or r.names.get(k, k) for k in value.options]))
                     for lang in ("en", "zh")}
        out[key] = value
    return out


def _say(r: StepContext, part) -> str:
    if isinstance(part, review.Words):
        return r.t(part.code, **_params(r, part.params))
    if isinstance(part, review.Reminder):
        from apps.discord_bot.creation.experience_views import reminder_text
        return reminder_text(r, part.taken)
    return localize(part, r.lang, r.nbl)


def _button(r: StepContext, words: review.Words) -> str:
    """A button's text: in both languages when it fits, else English (engine.text.i18n.label)."""
    return label(words.code, r.lang, 80, r.nbl, **_params(r, words.params))


def worded(r: StepContext, x: review.Finding) -> Fix:
    """A finding in the player's language: its sign and what it says, and its button's text (_button)."""
    line = SIGNS[x.mark] + " ".join(_say(r, part) for part in x.says) if x.says else ""
    return Fix(line, _button(r, x.button) if x.button else None, x.go, x.returns, x.key, x.mark == review.STOP)


def _lines(r: StepContext, found: Sequence[review.Finding]) -> List[str]:
    return [line for line in (worded(r, x).line for x in found) if line]


# --- the summary ----------------------------------------------------------------------------------------------

def list_text(r: StepContext, f: review.Findings, room: int = limits.DESCRIPTION, *, mismatch=False) -> str:
    """What stops Finish, then what is worth knowing, then what is optional, in whole lines within room: a list
    cut short ends "… and N more"; the stopping items come first and are given the room first."""
    sections: List[Tuple[str, List[str]]] = []
    if f.stops:
        sections.append((r.t("u5_head_stops_1" if len(f.stops) == 1 else "u5_head_stops", n=len(f.stops)),
                         _lines(r, f.stops)))
    else:
        code = "u5_sheet_ok" if mismatch else "u5_head_ok"
        sections.append((r.t(code + "_notes" if f.keeper_notes else code), []))
    if f.notes:
        sections.append((r.t("u5_head_notes"), _lines(r, f.notes)))
    if f.optional and not f.stops:
        sections.append((r.t("u5_head_optional"), _lines(r, f.optional)))
    more = r.t("u5_more", n="{n}")
    parts: List[str] = []
    for head, lines in sections:
        left = room - sum(len(p) + 2 for p in parts)
        if left < len(head) + len(more) + 8:
            break
        blocks, _ = fit([head, *lines], (left,), left, more)
        parts.append(blocks[0] if blocks else head)
    return "\n\n".join(parts)


def _skills_blocks(r: StepContext, check, occ, full: bool, form_keys: Sequence[str], limits: Sequence[int],
                   total: int) -> List[str]:
    """The skills panel as text blocks (cocbot.ui.skills_panel.pack) for this hero's screen."""
    # Omit modern-only skills when the campaign turns them off.
    offered = modern.offered(r.svc.conn, r.inv, all_skill_keys(r.svc.conn, r.inv.ruleset)) + specs.held(r.svc.conn, r.inv.id)
    rows, unknown = skills_panel.panel_rows(check.rows, skill_bases(r.svc.conn, r.inv), offered, r.names, full,
                                            current=r.inv.skills)
    credit = (occ.credit_min, occ.credit_max) if occ is not None else None
    lines = skills_panel.panel_lines(rows, r.names, r.lang, r.inv.is_pulp, form_keys, credit, unknown, compact=True)
    return skills_panel.pack(lines, r.lang, limits, total, more=render("sp_more", r.lang, n="{n}"), compact=True)


def _read(r):
    """The same Finish quote on every draw and under the answer lock. Never read a warning by count alone."""
    inv, conn = r.inv, r.svc.conn
    check = r.svc.check_for(inv)
    found = review.findings(r.svc, inv, check, lambda words: _button(r, words))
    values = editor.totals(conn, inv, check)
    totals = editor.summary(values, r.lang, review=True)
    if inv.imported_sheet and (line := editor.mark_line(conn, inv, r.lang, values)):
        found.notes.append(review.Finding(review.NOTE, (line,)))
    terms = dict(revision=inv.rev, totals=values, displayed=totals, notes=_lines(r, found.notes), ok=found.finish_ok)
    if inv.creation_campaign_id and (warning := join_warning(inv, creation_rules(conn, inv).campaign,
                                                            finishing=True, plain=True)):
        terms["join"] = localize(warning, r.lang)
    return check, found, terms


def _changes(lang, previous, current):
    """Use the numbers already quoted on these two cards, even if the campaign changes again."""
    if lang == "both":
        return "\n".join(_changes(column, previous, current) for column in ("en", "zh"))
    before, after = previous["totals"], current["totals"]

    def show(key, value):
        if key == "campaign":
            return " ".join(value.split()) or "—"
        if key == "profile":
            return render("cr_pulp" if value == "pulp" else "cr_7e", lang)
        if key == "cap" and value is None:
            return render("sw_k_val_skill_cap_0", lang)
        if key in ("packages", "age", "mixed", "low"):
            return render("cr_on" if value else "cr_off", lang)
        if value is None:
            return "—"
        return value

    lines = []
    for key, code in (("cap", "finish_cap"), ("hp_max", "sw_k_kc_f_hp_max"), ("talents", "sw_k_rule_pulp_talents"),
                      ("profile", "sw_k_rule_ruleset"), ("packages", "sw_k_rule_experience_packages"),
                      ("age", "sw_k_rule_age_modifiers"), ("mixed", "sw_k_rule_allow_other_ruleset"),
                      ("low", "sw_k_rule_pulp_low_hp"), ("campaign", "finish_campaign")):
        if key in before and key in after and before[key] != after[key]:
            if key == "profile" and not (before[key] and after[key]):
                continue
            if key == "low" and before.get("hp_max") != after.get("hp_max"):
                continue  # the change in actual HP is more useful than the switch
            lines.append(f"{render(code, lang)} {show(key, before[key])} → {show(key, after[key])}")
    if previous["revision"] != current["revision"]:
        lines.append(render("finish_sheet_changed", lang))
    return "\n".join(lines) or render("finish_recheck", lang)


def review_step(r: StepContext, confirm: bool = False, page: int = 0, mpage: int = 0,
                quoted: Optional[str] = None, recheck=None) -> Tuple[discord.Embed, "ReviewStepView"]:
    """The Review step (drawn for creation_views.render_step). ``quoted``: the terms an armed Review quoted before
    this redraw; when they differ from these, the screen leads (``view.lead``) with the second press's own recheck
    line and the totals now, from this same read."""
    from apps.discord_bot.creation import experience_views
    occ = r.svc.occupation_of(r.inv)
    check, f, terms = _read(r)
    manual = r.svc.unreconciled(r.inv)
    e = base_embed(r, "review")
    attaching = recheck is not None
    if attaching:
        previous, refused = recheck
        if refused or previous != terms:
            e.set_footer(text=_changes(r.lang, previous, terms))
    room_for_card = EMBED_ROOM - (JOIN_WARNING_ROOM if r.inv.creation_campaign_id else 0)
    fields = []
    if manual:
        bases = skill_bases(r.svc.conn, r.inv)
        lines = [r.t("manual_line", skill=r.names.get(k, k), value=v, base=bases.get(k, "?"))
                 for k, v in sorted(manual.items())]
        blocks, _ = fit([r.t("review_manual_body"), *lines], (1024,), 1024, r.t("u5_more", n="{n}"))
        fields.append({"name": r.t("review_manual_title")[:256], "value": blocks[0], "inline": False})
    if xp.taken(r.svc.conn, r.inv) is not None:        # the package's roll and note (its name: the summary)
        fields.append(experience_views.summary_field(r))
    first, more = r.t("review_skills")[:256], r.t("sp_continued")[:256]
    if r.lang != "zh":
        first += " · " + r.t("tr3_skill_key_pulp" if r.inv.is_pulp else "tr3_skill_key")
    # the room: what Discord takes in one embed, less the title, footer, these fields and the skills' least
    room = min(limits.DESCRIPTION, room_for_card - len(e) - sum(len(x["name"]) + len(x["value"]) for x in fields)
               - len(first) - SKILLS_ROOM)
    summary = "\n".join(summary_lines(r, check))
    if f.imported is not None:          # Review says the draft was imported
        kind = {c: localize(kind_label(r.inv), c) for c in ("en", "zh")}
        summary = (r.t("b16i_review_line", kind=kind, n=f.imported) if f.imported
                   else r.t("b16i_review_clean", kind=kind)) + "\n" + summary
    changed = quoted is not None and quoted != confirmation.digest(terms)
    # An explicit Finish press re-quotes even if the new rules have disabled the button.
    quote = terms["displayed"] if f.finish_ok or changed or attaching else ""
    if changed:
        quote = r.t("editor_recheck") + "\n" + quote
    budget = min(room // 2, room - len(quote) - 240)
    if len(summary) + 2 > budget:
        blocks, _ = fit(summary.split("\n"), (budget,), budget)
        summary = blocks[0] if blocks else ""
    if quote:
        summary += "\n\n" + quote
    # A form can refresh just the join warning. Fit the longer heading up front so
    # that this edit never removes a quoted note or changes the skills fields.
    can_warn = bool(r.inv.creation_campaign_id and not f.stops)
    findings = list_text(r, f, room - len(summary) - 2, mismatch=can_warn)
    overflow = f.finish_ok and "\n".join(terms["notes"]) not in findings
    e.description = summary + "\n\n" + findings
    for x in fields:
        e.add_field(**x)
    review_fields = PANEL_FIELDS + 2
    blocks = _skills_blocks(r, check, occ, False, (), limits=(1024,) * review_fields,
                            total=room_for_card - len(e) - len(first) - (review_fields - 1) * len(more))
    for n, block in enumerate(blocks):
        e.insert_field_at(n, name=first if n == 0 else more, value=block, inline=False)
    unspent = check.unspent if f.finish_ok else (0, 0)
    if r.inv.is_pulp and f.finish_ok:
        unspent = (*check.unspent, check.archetype_unspent)      # three budgets (docs/PULP.md 1.13)
    if f.finish_ok and check.package_budget is not None:           # the experience package's points
        unspent = (*unspent, check.package_unspent)
    if f.imported is not None:          # the button counts the warnings, the guard checks each line
        unspent = (f.imported,) if f.finish_ok else (0,)
    view = ReviewStepView(r.ctx, r.inv.id, f.finish_ok, unspent, confirm,
                         [(k, r.names.get(k, k), v) for k, v in sorted(manual.items())],
                         imported=f.imported is not None, mpage=mpage, terms=terms, overflow=overflow, attaching=attaching)
    view.lead = ""
    if can_warn:
        suffix = "_notes" if f.keeper_notes else ""
        view.join_heading = (r.t("u5_head_ok" + suffix), r.t("u5_sheet_ok" + suffix))
    if changed:
        view.lead = replies.error_text(ChoicesChanged(Msg("editor_recheck")), r.lang, r.ctx.db_path)
        if f.finish_ok:
            view.lead += "\n" + view.current_totals()
    view.add_fixes([worded(r, x) for x in f.buttons()], page)
    return e, view


class ReviewStepView(StepView):
    page = 0        # the page of fix buttons shown (ReviewStepView.add_fixes)

    def __init__(self, ctx: Ctx, investigator_id: int, ok: bool, unspent: Tuple[int, int] = (0, 0),
                 confirm: bool = False, manual: Optional[list] = None, imported: bool = False, mpage: int = 0,
                 *, terms=None, overflow=False, attaching=False):
        super().__init__(ctx, investigator_id, "review")
        self.choice_edition = tick_menu.Edition()
        self.overflow = overflow
        self.unspent, self.confirm = unspent, confirm and ok and bool(sum(unspent)) and (not overflow or attaching)
        self.original = restoring_question.get()
        self.mpage = 0
        self.imported = imported
        self.manual_names = {k: n for k, n, _ in (manual or [])}
        lang, left = ctx.lang, sum(unspent)
        self.terms = terms
        self.guard = None
        if ok and (not left or self.confirm) and (not overflow or attaching):
            if not terms:
                raise ValueError("Finish needs displayed terms")
            code = ("b16i_btn_finish_confirm" if imported else "btn_finish_confirm") if left else "btn_finish"
            self.guard = confirmation.guarded(terms, label(code, lang, 80, n=left), emoji="✅",
                                              cancel=label("kp_btn_cancel", lang, 80) if left else None)
            b = self.guard.accept
        else:
            code = ("b16i_btn_finish" if imported else "btn_finish_unspent") if left else "btn_finish"
            b = discord.ui.Button(label=label(code, lang, 80, n=left), emoji="✅", row=0, disabled=not ok,
                                  style=discord.ButtonStyle.secondary)
        if self.guard:
            self.kinds[b] = "discard" if left else "commit"
        b.callback = self._finish
        self.finish_btn = b
        self.add_item(b)
        if manual:
            # Convert and Discard for each value, eleven values a page beyond twelve (both stay on one page).
            opts = [(f"{action}:{key}", label(f"reconcile_{action}", lang, 100, skill=name, value=value),
                     label(f"reconcile_{action}_desc", lang, 100))
                    for key, name, value in manual for action in ("convert", "discard")]
            self.mpage = pick_controls.window(opts, mpage, size=len(opts) if len(opts) <= limits.OPTIONS
                                                     else (limits.OPTIONS - 2) // 2 * 2)[1]
            self.reconcile_select = pick_controls.page_menu(
                self, opts, label("reconcile_ph", lang, 150), self.apply_reconcile, row=1,
                spot=picker.Spot(page=self.mpage), move=self._manual_page, labels=page_labels(lang),
                position=lambda p, n: position(lang, p, n), group=2)

    def pages(self, **change) -> dict:
        """Which pages this Review shows, as the state that draws it again (none when on the first ones). An armed
        Finish adds the terms it quoted: the Review drawn again is not armed, and leads with "Values changed" and
        the totals now when they differ (review_step ``quoted``)."""
        state = {"page": self.page, "mpage": self.mpage,
                 "quoted": self.guard.quote if self.guard else None, **change}
        return {k: v for k, v in state.items() if v}

    async def private_control(self, it, callback, args, kwargs):
        async with replies.host_lock(it):
            try:
                return await callback(*args, **kwargs)
            finally:
                if delivery.record(it).replaced:
                    self.choice_edition.claim()

    async def _manual_page(self, interaction: discord.Interaction, there) -> None:
        # A turn disarms Finish: its terms are quoted afresh on the next Finish (they may have changed meanwhile).
        await self.show(interaction, "review", **self.pages(mpage=there.page))

    async def apply_reconcile(self, interaction: discord.Interaction, choice: str) -> None:
        await replies.defer_private(interaction)
        action, key = choice.split(":", 1)
        try:
            with creation(self.ctx) as (_, svc):
                name = skill_names(svc.conn, self.ctx.lang).get(key, key)   # before: a discard may remove it
                svc.reconcile(self.ctx.owner_id, self.investigator_id, key, action, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "review", content=self.t(f"reconciled_{action}", skill=name), **self.pages())

    def decision(self, state):
        if not self.guard:
            return None
        buttons = [self.finish_btn]
        if back := self.guard.cancel:
            back.row = next(row for row in BUTTON_ROWS if sum(i.width for i in self.children if i.row == row) < 5)
            back.callback = self._cancel
            self.add_item(back)
            buttons.append(back)
        # Reattach a pre-upgrade row only on recovery. A fresh draw never emits sheet.step.
        return Decision(*buttons).declare(
            self.ctx.db_path, "sheet.step" if restoring("sheet.step") else "sheet.finish", "opener",
            user=self.ctx.owner_id, channel=self.ctx.channel_id,
            investigator=self.investigator_id, data=dict(guild=self.ctx.guild_id, rev=self.rev, step="review",
                state={"confirm": True} if self.confirm else {}, digest=self.guard.quote))

    async def _cancel(self, interaction):
        try:
            with self.finish_btn.question.answering(interaction, "cancel", withdrawn=True):
                pass
        except CharacterError as e:
            return await replies.reply_error(interaction, e, self.ctx.db_path)
        text = self.t("action_cancelled")
        if press := builds.current.get():
            press.receipt = text
        await self.show(interaction, "review", content=text, **self.pages())

    def redraw(self):
        return render_step(self.ctx, self.investigator_id, "review", **self.pages())

    def current_totals(self):
        return self.terms["displayed"]

    async def _confirm_finish(self, interaction, *, changed=False):
        # After a rejected press the transaction has unwound. Keep the same claim
        # so that cancelling the refreshed quote retires every recovered copy.
        try:
            row = self.original
            decision = getattr(self.finish_btn, "question", None)
            if row or decision:
                with creation(self.ctx) as (_, svc):
                    row = questions.get(svc.conn, decision.question_id if decision else row["question_id"])
                if row and questions.cancelled_review(row):
                    raise InvalidState(Msg("action_already_cancelled"))
                if not row or row["status"] != "open":
                    raise InvalidState(Msg("nb_used"))
            token = restoring_question.set(row)
            try:
                embed, view = render_step(self.ctx, self.investigator_id, "review", confirm=True,
                                          recheck=(self.terms, changed), **self.pages(quoted=None))
            finally:
                restoring_question.reset(token)
        except CharacterError as error:
            return await replies.reply_error(interaction, error, self.ctx.db_path)
        lines, fields = [], {}
        if isinstance(view, ReviewStepView):
            if view.confirm:
                lines.append(self.t("b16i_finish_confirm", n=sum(view.unspent)) if view.imported
                             else self.t("unspent_confirm"))
            if view.overflow:
                # A long quote travels on the very edit that enables the button.
                # A navigation redraw or recovery without the file cannot accept it.
                full = "\n".join([view.current_totals(), *view.terms["notes"]])
                fields["quote"] = full
                lines.append("📎 Review.txt")
        else:
            lines.append(self.t("choose_occupation_first"))
        sent = await replies.edit_private(interaction, "\n".join(lines), view, embed=embed, fallback=not fields, **fields)
        if fields and sent is None and not builds.current.get():
            await replies.private(interaction, self.t("control_failed"))

    async def _finish(self, interaction: discord.Interaction) -> None:
        await replies.defer_private(interaction)
        if not self.guard:
            return await self._confirm_finish(interaction)
        try:
            with self.finish_btn.question.answering(interaction, "finish"), creation(self.ctx) as (inv_svc, svc):
                draft = inv_svc.get(self.ctx.owner_id, self.investigator_id, include_archived=False)
                inv_svc.check_current(self.ctx.owner_id, draft.id, self.rev)
                r = step_context(self.ctx, svc, draft)
                self.guard.require(_read(r)[2])
                inv = inv_svc.finalize(self.ctx.owner_id, draft.id, confirm_unspent=self.confirm,
                                       expect_unspent=tuple(self.unspent) if self.confirm else None,
                                       expect_rev=self.rev, activate=True, guild_id=self.ctx.guild_id)
                saved = inv_svc.finish_copy
        except confirmation.TermsChanged:
            return await self._confirm_finish(interaction, changed=True)
        except CharacterError as e:
            return await replies.reply_error(interaction, e, self.ctx.db_path)
        from apps.discord_bot.campaigns.join_views import finish_offer
        from apps.discord_bot.sheet.editor import render_panel
        done = (render("b16i_finished", self.ctx.lang, name=inv.name, n=sum(self.unspent)) if self.imported
                else creation_finished_text(inv.name, self.ctx.lang, inv.is_pulp))   # not "checked"
        if builds.current.get():
            return await replies.update(interaction, content=done + finish_copy_line(inv, saved, self.ctx.lang))
        embed, view = render_panel(self.ctx, inv.id)
        offer = finish_offer(interaction, inv.id, view, ctx=self.ctx)
        content = "\n".join(filter(None, (done + finish_copy_line(inv, saved, self.ctx.lang), offer)))
        await replies.edit_private(interaction, content, view, embed=embed, fallback=True)

    def add_fixes(self, fixes: Sequence[Fix], page: int = 0) -> None:
        room = []
        for row in BUTTON_ROWS:
            used = [i for i in self.children if i.row == row]
            if any(isinstance(i, discord.ui.Select) for i in used):
                continue
            room += [row] * (5 - len(used))
        self.page, start, stop, pages = step_layout.findings_window(len(fixes), page)
        self.fixes = list(fixes)[start:stop]
        if len(self.fixes) + 2 * (pages > 1) > len(room):
            raise ValueError("Review has no room for a page of fixes")
        self.fix_buttons: List[discord.ui.Button] = []
        for fix, row in zip(self.fixes, room):
            b = discord.ui.Button(label=limits.fit(fix.button, limits.BUTTON_LABEL, separators=()), row=row,
                                  style=discord.ButtonStyle.secondary)
            b.callback = self._fix(fix)  # type: ignore[assignment]
            self.fix_buttons.append(b)
            self.add_item(b)
        slots = iter(room[len(self.fixes):])

        def turn(caption, to, key, disabled, _row):
            b = discord.ui.Button(label=caption, row=next(slots), disabled=disabled)
            b.callback = self._turn(to)  # type: ignore[assignment]
            self.add_item(b)
        step_layout.findings_turns(turn, self.page, pages, self.ctx.lang)

    def _turn(self, page: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "review", **self.pages(page=page))        # disarms Finish too
        return cb

    def _fix(self, fix: Fix):
        async def cb(interaction: discord.Interaction) -> None:
            try:
                current = self._recheck(fix)
            except CharacterError as e:
                if getattr(e.args[0], "code", None) == "not_draft":
                    return await self._to_sheet(interaction, content=self.t("draft_finished"))
                return await replies.reply_error(interaction, e, self.ctx.db_path)
            if current is None:          # no longer a problem: say so to the presser, show Review now
                if builds.current.get():    # on a shared card: the card is refreshed, the reason goes privately
                    await self.show(interaction, "review", **self.pages())
                    return await replies.private(interaction, self.t("action_gone"))
                return await self.show(interaction, "review", content=self.t("action_gone"), **self.pages())
            await self.go(interaction, current.go, getattr(current, "key", ""))
        return cb

    def _recheck(self, fix: Fix) -> Optional[Fix]:
        """This fix as the current list has it (None: its problem is no longer listed). A draft finished meanwhile
        (on another copy) is refused before any Fix opens anything (InvalidState not_draft)."""
        with creation(self.ctx) as (inv_svc, svc):
            inv = inv_svc.get(self.ctx.owner_id, self.investigator_id, include_archived=False)
            if inv.status != STATUS_DRAFT:
                raise InvalidState(Msg("not_draft"))
            if not getattr(fix, "key", ""):
                return fix
            r = step_context(self.ctx, svc, inv)
            found = review.find(review.findings(svc, inv, svc.check_for(inv), lambda words: _button(r, words)), fix.key)
            return worded(r, found) if found else None

    def _fresh(self):
        with creation(self.ctx) as (inv_svc, _):
            return inv_svc.get(self.ctx.owner_id, self.investigator_id)

    def fixing(self, key: str = "", step: str = "") -> Ctx:
        """The context a step opened from this Review is drawn with: fixing, back to these pages (Fixing)."""
        return replace(self.ctx, fixing=Fixing(self.page, key, self.mpage, step,
                                               quoted=self.guard.quote if self.guard else None))

    async def go(self, interaction: discord.Interaction, where: tuple, key: str = "") -> None:
        from apps.discord_bot.sheet.editor import modal
        kind = where[0]
        if kind == "step":
            await self.show(interaction, where[1], ctx=self.fixing(key, where[1]), **where[2])
        elif kind == "editor":
            from apps.discord_bot.sheet.editor import refresh_panel
            await refresh_panel(interaction, self.ctx, self.investigator_id, back=ReviewReturn(self.ctx, self.investigator_id, self.pages()))
        elif kind == "imported_alloc":
            await self._imported_alloc(interaction, where[1] if len(where) > 1 else None, key)
        elif kind == "bio":
            await interaction.response.send_modal(modal(self.ctx, self._fresh(), "bio", review=True, pages=self.pages()))
        elif kind == "form":
            await interaction.response.send_modal(modal(self.ctx, self._fresh(), "backstory", keys=where[1],
                                                        review=True, pages=self.pages()))
        elif kind == "gear":
            await interaction.response.send_modal(review_gear_modal(self.ctx, self._fresh(), self.pages()))
        elif kind == "page":
            from apps.discord_bot.sheet.editor import open_story
            await open_story(interaction, self.ctx, self.investigator_id, where[1],
                             back=ReviewReturn(self.ctx, self.investigator_id, self.pages()))
        elif kind == "weapons":
            from engine.discord import sheets, sheet_viewer
            if not await sheet_viewer.allowed(interaction, self.ctx.owner_id, self.ctx.channel_id):
                return
            from apps.discord_bot.sheet.weapon_list_views import REVIEW, from_review
            from_review(interaction, self.investigator_id, self.pages())     # Back returns to these pages
            await sheets.show(interaction, self.investigator_id, key="rows", place=REVIEW)
        elif kind == "choice":
            from apps.discord_bot.creation.pulp_talent_choice import Redraw, TalentChoiceView, prompt_text
            await interaction.response.defer()            # this message stays the one the answer redraws
            send = replies.screen if builds.current.get() else replies.private
            view = TalentChoiceView(self.ctx.db_path, self.ctx.lang, self.ctx.owner_id, self.investigator_id,
                                    where[1], redraw=Redraw(self, interaction, self.choice_edition,
                                                            "review", **self.pages()))
            await send(interaction, view.with_notice(prompt_text(where[1], self.ctx.lang)), view=view)

    async def _imported_alloc(self, interaction: discord.Interaction, convert: Optional[str], key: str = "") -> None:
        """An imported draft's points warning opens Skill points, which shows points; the values typed on
        the sheet are hand-entered values it does not show, so it opens with them listed. The Credit Rating button
        first holds Credit Rating's typed value as points (Review's own Convert), so Skill points shows it and its
        form changes it; a refusal says why, and nothing changes."""
        await replies.defer_private(interaction)
        content: List[str] = []
        try:
            with creation(self.ctx) as (inv_svc, svc):
                inv = inv_svc.get(self.ctx.owner_id, self.investigator_id)
                manual = dict(svc.unreconciled(inv))
                names = skill_names(svc.conn, self.ctx.lang)
                if convert is not None and convert in manual:
                    svc.reconcile(self.ctx.owner_id, self.investigator_id, convert, "convert", expect_rev=self.rev)
                    content.append(self.t("fx15i_converted", skill=names.get(convert, convert), value=manual.pop(convert)))
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        if manual:
            listed = ", ".join(f"{names.get(k, k)} {v}" for k, v in sorted(manual.items(), key=lambda kv: names.get(kv[0], kv[0])))
            content.append(limits.fit(self.t("fx15i_alloc_manual", values=listed), 1500))
        await self.show(interaction, "allocation", content="\n".join(content) or None, ctx=self.fixing(key, "allocation"))


def review_gear_modal(ctx: Ctx, inv, pages: Optional[dict] = None):
    """The shared gear form returns to Review (on its page)."""
    from apps.discord_bot.sheet.editor import modal
    return modal(ctx, inv, "gear", review=True, pages=pages)


class ReviewReturn:
    """"◀️ Review" on the sheet editor's pages a Fix opened, back to the Review page it was on: added on each page
    the editor draws (engine.discord.sheet_editor ``back``) that has no "Review & finish" of its own. Its address is
    that Review page's, so after a restart it reopens Review there."""

    def __init__(self, ctx: Ctx, investigator_id: int, pages: dict):
        self.ctx, self.investigator_id, self.pages = ctx, investigator_id, dict(pages)

    def attach(self, view) -> None:
        own = getattr(view, "finish_button", None)
        if own is not None and not own.disabled:    # the page's own "Review & finish" goes there (a greyed one doesn't)
            return
        b = discord.ui.Button(label=label("nav_review", self.ctx.lang, 80), emoji="◀️", row=4,
                              style=discord.ButtonStyle.secondary)
        b.callback = self.back  # type: ignore[assignment]
        view.add_item(b)
        at = places.location(self.investigator_id, view.rev, "review", self.pages)
        screen_tags.tag_item(b, "jstep", self.investigator_id, step_place.address(at), ctx=self.ctx)
        view.review_button = b

    async def back(self, interaction: discord.Interaction) -> None:
        try:
            embed, view = render_step(self.ctx, self.investigator_id, "review", **self.pages)
        except CharacterError as e:
            return await replies.reply_error(interaction, e, self.ctx.db_path)
        await replies.edit_private(interaction, view.lead, view, embed=embed, fallback=True)


# --- where the editor resumes creation --------------------------------------------

def resume(ctx: Ctx, investigator_id: int) -> Tuple[Optional[str], dict, Optional[str]]:
    """(step, state, why): where Occupation & skills reopens the draft (cocbot.sheet.review.resume) and the line
    saying why the player is there. (None, {}, None): render_step decides alone."""
    with creation(ctx) as (inv_svc, svc):
        inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
        r = step_context(ctx, svc, inv)
        at = review.resume(svc, inv, lambda words: _button(r, words))
        if at is None:
            return None, {}, None
        if at.fix is None:
            if at.why == "u5_why_review" and join_warning(inv, creation_rules(svc.conn, inv).campaign):
                return at.step, at.state, None
            return at.step, at.state, render(at.why, ctx.lang)
        fix = worded(r, at.fix)
    return at.step, at.state, render(at.why, ctx.lang, what=fix.button or fix.line.removeprefix("❌ "))


__all__ = ["Fix", "ReviewReturn", "ReviewStepView", "resume", "review_step", "summary_lines", "worded"]
