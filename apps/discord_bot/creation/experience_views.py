"""The experience package screen inside the skill-point step (cocbot.characters.experience).

Pick a package or none (War: rank and file or officer; Mythos: a form for the agreed Cthulhu Mythos and "believer"),
see its Sanity roll, note and backstory reminder, and spend its points on its skills a page at a time. Presentation
only: every rule is in cocbot.characters.experience.
"""
from __future__ import annotations

from copy import copy

from engine.discord.screen_tags import tag_form
from apps.discord_bot.creation.package_decisions import PackageDecision, entries

from typing import Dict, List, Optional, Sequence, Tuple

from engine.discord import confirm, replies, sheet_fields
from engine.text import limits
import discord

from apps.discord_bot.creation.creation_display import balance, unsaved_entries
from apps.discord_bot.posts.questions import posted, restoring_question
from cocbot.campaigns import questions as store

from apps.discord_bot.creation.creation_views import StepContext, StepView, answers, base_embed, creation, render_step
from apps.discord_bot.creation.specialization_views import (
    SpecNameModal, SpecNameView, Suggestions, merge_pending, spec_lines, spec_options,
)
from apps.discord_bot.creation.point_forms import carry_specializations, skill_receipt_names, points_field_labels, signed_in_set
from apps.discord_bot.posts.panels import Ctx, OwnedModal, OwnedView
from cocbot import specializations as specs
from cocbot.characters import experience as xp
from engine.errors import CharacterError, StaleScreen
from engine.text.i18n import Msg, label, localize, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations.point_batches import MODE_SET
from cocbot.occupations.choices import load_package_points
from cocbot.characters.skill_bases import skill_bases
from cocbot.ui.creation_text import ALLOC_PAGE, parse_points
from cocbot.pulp.data import GROUP_TOKENS
from cocbot.specializations import names_for

NONE = "none"


def _name(r: StepContext, tokens: Sequence[str]) -> str:
    out = []
    for tok in tokens:
        if tok.startswith("@"):
            out.append(r.t(f"pc_group_{GROUP_TOKENS[tok]}"))
        else:
            out.append(r.names.get(tok, tok))
    return ", ".join(out)


def _choice_line(r: StepContext, p: xp.Package, v: Optional[xp.Variant]) -> str:
    name = xp.choice_label(p, v)
    if p.mythos:
        return r.t("xp_line_mythos", package=name, roll=xp.MYTHOS_SUGGESTED)
    age = r.t("xp_age_war") if p.age_war else r.t("xp_age_min", min=p.age_min) if p.age_min else r.t("xp_age_any")
    return r.t("xp_line", package=name, age=age, sanity=p.sanity, points=p.points)


def roll_text(r: StepContext, t: xp.Taken) -> str:
    if t.package.mythos:
        how = (r.t("xp_mythos_rolled", expr=t.mythos_roll["expr"], dice=", ".join(map(str, t.mythos_roll["dice"])),
                   total=t.mythos_roll["total"]) if t.mythos_roll else r.t("xp_mythos_agreed"))
        return r.t("xp_mythos_set" if not t.believer else "xp_mythos_set_believer", n=t.mythos, how=how)
    if not t.roll:
        return ""
    return r.t("xp_san_roll", expr=t.roll["expr"], dice=", ".join(map(str, t.roll["dice"])), total=t.roll["total"])


def reminder_text(r: StepContext, t: xp.Taken) -> str:
    boxes = ", ".join(r.t(f"b1_box_{b}") for b in t.package.backstory_of)
    code = "xp_story_one" if t.package.backstory_count == 1 else "xp_story_two"
    text = r.t(code, boxes=boxes)
    if t.package.how_known:
        text += " " + r.t("xp_story_how_known")
    return text


def permission_text(r: StepContext, ok: bool, camp: Optional[str]) -> str:
    if camp is None:
        return r.t("xp_keeper_agrees")
    return r.t("xp_campaign_on" if ok else "xp_campaign_off", campaign=camp)


def summary_field(r: StepContext) -> Optional[dict]:
    """Review: the package taken, its roll and note, and what it still asks of the backstory; or, with none, the
    line about the Keeper's agreement."""
    t = xp.taken(r.svc.conn, r.inv)
    if t is None:
        permission = permission_text(r, *xp.campaign_allows(r.svc.conn, r.inv))
        return {"name": r.t("xp_review_title")[:256], "value": limits.fit(r.t("xp_review_none") + "\n" + permission,
                                                                     limits.FIELD_VALUE), "inline": False}
    lines = [f"**{localize(Msg('xp_name', package=t.label), r.lang)}**", roll_text(r, t)]
    if t.package.note:
        lines.append(r.t("xp_note_line", note=t.package.note))
    if t.package.mythos:
        lines.append(r.t("xp_spells"))
    lines.append("📖 " + reminder_text(r, t))
    if not xp.campaign_allows(r.svc.conn, r.inv)[1]:
        lines.append(r.t("xp_keeper_agrees"))
    return {"name": r.t("xp_review_title")[:256], "value": limits.fit("\n".join(x for x in lines if x), limits.FIELD_VALUE),
            "inline": False}


def package_screen(r: StepContext, check, ppage: int = 0, alloc_page: int = 0, mode: str = MODE_SET,
                   named: Sequence[str] = (), focus: Optional[str] = None,
                   named_specs: Sequence[Tuple[str, str, str]] = (), target=None):
    inv = r.inv
    t = xp.taken(r.svc.conn, inv)
    held = set(specs.held(r.svc.conn, inv.id))
    named_specs = tuple(p for p in named_specs if p[0] not in held)
    named = tuple(dict.fromkeys([*(k for k in named if k not in held and specs.family_of(k)),
                                 *(p[0] for p in named_specs)]))
    e = base_embed(r, "allocation")
    allowed, campaign = xp.campaign_allows(r.svc.conn, inv)
    lines = [balance(r, check), "", r.t("xp_intro"), permission_text(r, allowed, campaign)]
    keys: List[str] = []
    families: List[str] = []
    pages = 1
    values: Dict[str, Tuple[int, int, Optional[int]]] = {}
    if t is None:
        lines.append("")
        lines += [_choice_line(r, p, v) for _, p, v in xp.choices()]
    else:
        lines += ["", f"**{localize(Msg('xp_name', package=t.label), r.lang)}**", roll_text(r, t)]
        if t.package.note:
            lines.append(r.t("xp_note_line", note=t.package.note))
        if t.package.mythos:
            lines.append(r.t("xp_spells"))
        lines.append("📖 " + reminder_text(r, t))
        if t.package.points:
            lines += ["", r.t("u1_xp_rule"), r.t("xp_skills", skills=_name(r, xp.fixed_tokens(t)))]
            lines += [r.t("xp_group_line", n=g.pick, skills=_name(r, g.of)) for g in xp.groups(t)]
            listed = xp.allowed_keys(r.svc.conn, inv, named)
            families = [k for k in listed if specs.is_family(k)]
            keys = [k for k in listed if not specs.is_family(k)] + [k for k in families if not specs.needs_name(k)]
    e.description = limits.fit("\n".join(lines), limits.DESCRIPTION)
    if keys:
        chunks = [keys[i:i + ALLOC_PAGE] for i in range(0, len(keys), ALLOC_PAGE)]
        pages = len(chunks)
        if focus in keys:
            ppage = keys.index(focus) // ALLOC_PAGE
        ppage = min(max(0, ppage), pages - 1)
        keys = chunks[ppage]
        pkg = load_package_points(r.svc.conn, inv.id)
        bases = skill_bases(r.svc.conn, inv)
        for key, family, _, *base in named_specs:      # named, not saved yet: the base given, else the family's
            bases.setdefault(key, base[0] if base else bases.get(family))
        rows = {row.key: row for row in check.rows}
        out = []
        for k in keys:
            base = bases.get(k)
            p = pkg.get(k, 0)
            total = rows[k].total if k in rows else (base or 0) + p
            out.append(r.t("u1_xp_row", skill=r.names.get(k, k), base="?" if base is None else base,
                           other=(total - (base or 0) - p) if base is not None else "?", pkg=p,
                           total="?" if base is None else total))
            values[k] = (0 if base is None else base, p, None if base is None else total)
        e.add_field(name=r.t("xp_page_field", p=ppage + 1, pages=pages)[:256], value=limits.fit("\n".join(out), limits.FIELD_VALUE),
                    inline=False)
    if families:
        e.add_field(name=r.t("spec_btn_add")[:256],
                    value=limits.fit("\n".join(r.t("spec_ap_entry" if specs.needs_name(f) else "survival_points", skill=f) for f in families), limits.FIELD_VALUE), inline=False)
    left = None if check.package_budget is None else check.package_budget - check.package_spent
    current = None
    if t is not None:
        current = t.package.key if not t.variant else f"{t.package.key}:{t.variant.key}"
    view = PackageView(r.ctx, inv.id, current, keys, ppage, pages, r.names, values, left, alloc_page, mode,
                       families, named, named_specs, allowed)
    view.focus, view.target = focus, target
    if target and (warning := view.discard_text(target)):
        blocked = None if allowed or target == NONE else permission_text(r, False, campaign)
        return e, DiscardConfirmView(view, target, warning, blocked)
    return e, view


class PackageView(PackageDecision, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, current: Optional[str], keys: List[str], ppage: int, pages: int,
                 names: Dict[str, str], values, left: Optional[int], alloc_page: int, mode: str,
                 families: Sequence[str], named: Sequence[str], named_specs: Sequence[Tuple[str, str, str]],
                 allowed: bool):
        super().__init__(ctx, investigator_id, "allocation")
        lang = ctx.lang
        self.current, self.keys, self.ppage, self.names, self.values, self.left = current, keys, ppage, names, values, left
        self.alloc_page, self.mode, self.named, self.named_specs = alloc_page, mode, tuple(named), tuple(named_specs)
        opts = []
        for value, p, v in (xp.choices() if allowed or not current else ()):
            opts.append(discord.SelectOption(label=localize(Msg("xp_name", package=xp.choice_label(p, v)), lang)[:100],
                                             value=value, default=value == current or (p.mythos and current == p.key)))
        if current:
            opts.append(discord.SelectOption(label=label("xp_opt_none", lang, 100), value=NONE))
        placeholder = "xp_change_ph" if current else "xp_pick_ph"
        self.pick = discord.ui.Select(placeholder=label(placeholder, lang, 150), row=0, options=opts,
                                      disabled=not allowed and not current)
        self.pick.callback = self._on_pick  # type: ignore[assignment]
        self.add_item(self.pick)
        if current == xp.MYTHOS:
            # Discord may suppress picking the already selected package.
            change = discord.ui.Button(label=label("xp_edit_mythos", lang, 80), row=1, disabled=not allowed)
            change.callback = self._edit_mythos
            self.add_item(change)
        if keys:
            edit = discord.ui.Button(label=label("pc_btn_ap_edit", lang, 80), emoji="✏️", row=1,
                                     style=discord.ButtonStyle.primary)
            edit.callback = self._edit  # type: ignore[assignment]
            self.edit_button = edit
            self.add_item(edit)
            for code, delta in (("btn_prev_page", -1), ("btn_next_page", 1)):
                b = discord.ui.Button(label=label(code, lang, 80), row=1, style=discord.ButtonStyle.secondary,
                                      disabled=not (0 <= ppage + delta < pages))
                b.callback = self._page(delta)  # type: ignore[assignment]
                self.add_item(b)
        back = discord.ui.Button(label=label("btn_back", lang, 80), emoji="↩️", row=1,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._back  # type: ignore[assignment]
        self.add_item(back)
        self.add_buttons = []
        for family in list(families)[:3]:
            text = label("spec_btn_add", lang, 80) if len(families) == 1 else label("spec_btn_add_family", lang, 80,
                                                                                     skill=names.get(family, family))
            b = discord.ui.Button(label=text[:80], emoji="➕", row=2, style=discord.ButtonStyle.success)
            b.callback = self._add(family)  # type: ignore[assignment]
            self.add_buttons.append(b)
            self.add_item(b)

    def decision(self, state):
        state.update(self._state())
        if self.named or self.target or restoring_question.get():
            self.waiting = self
            if q := restoring_question.get():
                self.waiting_kind = q["kind"]
            if self.target:
                self.pending_prompt = self.t("xp_mythos_title")

    def _state(self, **kw) -> dict:
        state = dict(screen="package", apage=self.ppage, page=self.alloc_page, mode=self.mode, named=self.named,
                     named_specs=self.named_specs, focus=self.focus)
        state.update(kw)
        return state

    def _page(self, delta: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.move(interaction, self._state(apage=self.ppage + delta, focus=None))
        return cb

    def _add(self, family: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.move(interaction, self._state(naming=family), reuse=True)
        return cb

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.leave(interaction, "allocation", page=self.alloc_page, mode=self.mode)

    async def _edit(self, interaction: discord.Interaction) -> None:
        if not await self.ready(interaction):
            return
        defaults = {}
        if answers(self):
            with creation(self.ctx) as (_, svc):
                data = store.get(svc.conn, self.question_id)["snapshot"]["data"]
                defaults = data.get("points_by_actor", {}).get(str(interaction.user.id), {})
        await interaction.response.send_modal(PackagePointsModal(self, defaults))

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, self.pick.values[0])

    async def _edit_mythos(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, xp.MYTHOS)

    async def choose(self, interaction, value, decision=None):
        source = decision or self
        if not await source.ready(interaction):
            return
        if value != NONE:
            with creation(self.ctx) as (svc, _):
                inv = svc.get(self.ctx.owner_id, self.investigator_id)
                allowed, campaign = xp.campaign_allows(svc.conn, inv)
                self.never_believer = xp.never_believer(inv)
                saved = xp.taken(svc.conn, inv) if value == self.current == xp.MYTHOS else None
            if not allowed:
                return await replies.private(interaction, "⚠️ " + self.t("xp_campaign_off", campaign=campaign))
        if not decision and value != self.current and self.discard_text(value):
            _, prompt = self.replace(interaction, self._state(target=value))
            return await replies.update(interaction, content=prompt.pending_prompt, view=prompt)
        if value == xp.MYTHOS:
            if not decision and self.target != value:
                _, source = self.replace(interaction, self._state(target=value))
                # A modal leaves the issuing post in place, including on a shared card.
                posted(source, getattr(interaction, "message", None))
                self.question_id, self.question_db, self.target = source.question_id, source.question_db, value
                self.question_data = source.question_data
            return await interaction.response.send_modal(MythosModal(self, source, saved))
        await replies.defer_private(interaction)
        try:
            unchanged = value == self.current
            with source.claim(interaction, "unchanged" if unchanged else value), creation(self.ctx) as (_, svc):
                service = xp.ExperienceService(svc.conn)
                if value == NONE:
                    service.drop(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev)
                    content = (self.t("xp_dropped", cost=service.drop_cost) if service.drop_cost is not None
                               else self.t("result_nothing_changed"))
                else:
                    inv = service.take(self.ctx.owner_id, self.investigator_id, value, expect_rev=self.rev)
                    t = xp.taken(svc.conn, inv)
                    content = self.t("xp_taken", package=t.label) if t else None
                content = restored_text(self.ctx.lang, svc.conn, service.restored, content)
                if unchanged:
                    embed, view = render_step(self.ctx, self.investigator_id, "allocation", **self._state())
        except CharacterError as e:
            if getattr(self, "age_nav", None) and e.args and getattr(e.args[0], "code", None) == "xp_age_unset":
                e = CharacterError(Msg("xp_age_unset_step", **e.args[0].params))
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        if unchanged:
            return await replies.edit_private(interaction, self.t("result_nothing_changed"), view, embed=embed)
        await self.show(interaction, "allocation", screen="package", page=self.alloc_page, mode=self.mode,
                        content="\n".join(filter(None, (content, self.abandoned()))), rev=None, saved=True)

    def discard_text(self, value: str) -> Optional[str]:
        """What changing to the choice value (NONE: dropping) would discard; None when no package points are
        spent."""
        with creation(self.ctx) as (_, svc):
            spent = {k: v for k, v in load_package_points(svc.conn, self.investigator_id).items() if v}
            if not spent:
                return None
            names = skill_names(svc.conn, self.ctx.lang)
            names.update(names_for(svc.conn, list(spent), self.ctx.lang))
        skills = ", ".join(f"{names.get(k, k)} {v}" for k, v in spent.items())
        n = sum(spent.values())
        if value == NONE:
            return self.t("sw_p_discard_drop", n=n, skills=skills)
        p, v = next(((p, v) for c, p, v in xp.choices() if c == value), (None, None))
        package = localize(Msg("xp_name", package=xp.choice_label(p, v)), self.ctx.lang) if p else value
        with creation(self.ctx) as (svc, _):
            sanity = localize(xp.swap_sanity(svc.conn, svc.get(self.ctx.owner_id, self.investigator_id),
                                             value.partition(":")[0]), self.ctx.lang)
        return self.t("sw_p_discard_change", package=package, n=n, skills=skills) + " " + sanity

    async def submit(self, interaction, proposals, parse_errors, fields):
        typed = unsaved_entries(self.ctx.lang, "", "\n".join(f"{self.names.get(k, k)}: {v}" for k, v in fields.items()))
        if not await self.ready(interaction, typed):
            return
        await replies.defer_private(interaction)
        lang = self.ctx.lang
        with creation(self.ctx) as (_, svc):
            carry = carry_specializations(svc.conn, [*self.keys, *self.named, *proposals], self.named_specs)
            names, nbl = skill_receipt_names(svc.conn, lang, carry)
            names = {**self.names, **names}
        errors = parse_errors
        if not errors:
            try:
                with self.claim(interaction, "spent") as tx, creation(self.ctx) as (_, svc):
                    _, result = xp.ExperienceService(svc.conn).allocate(
                        self.ctx.owner_id, self.investigator_id, proposals, MODE_SET,
                        pending=tuple(p for p in carry if p[0] in proposals), expect_rev=self.rev)
                    embed, view = render_step(self.ctx, self.investigator_id, "allocation",
                                              **self._state(named_specs=carry))
                    if tx and answers(view):
                        tx.receipt = f"next:{view.question_id}"
                        # Another person's Spend can leave the same name pending on this page.
                        drafts = store.get(svc.conn, self.question_id)["snapshot"]["data"].get("points_by_actor", {})
                        drafts.pop(str(interaction.user.id), None)
                        if drafts:
                            store.revise(svc.conn, view.question_id, points_by_actor=drafts)
                    elif tx and not result.changes:
                        tx.receipt = "unchanged"
            except xp.PackageRejected as e:
                errors = list(e.result.errors)
            except (CharacterError, StaleScreen) as e:
                return await self.refuse(interaction, e, typed)
        if errors:
            content = render("result_nothing_saved", lang) + "\n" + "\n".join(f"❌ {localize(e, lang, nbl)}"
                                                                            for e in errors)
            if answers(self):
                with creation(self.ctx) as (_, svc):
                    data = store.get(svc.conn, self.question_id)["snapshot"]["data"]
                    drafts = data.get("points_by_actor", {})
                    drafts[str(interaction.user.id)] = fields
                    store.revise(svc.conn, self.question_id, points_by_actor=drafts)
                return await replies.private(interaction, content + typed)
            return await self.show(interaction, "allocation", **self._state(), content=content)
        elif not result.changes:
            content = render("result_nothing_changed", lang)
        else:
            content = render("result_saved", lang) + "\n" + "\n".join(
                render("xp_change", lang, skill=names.get(ch.key, ch.key), old=ch.old, new=ch.new, total=ch.new_total)
                for ch in result.changes) + "\n" + render("xp_left", lang, left=result.remaining_after)
        await replies.edit_private(interaction, limits.fit(content, limits.MESSAGE), view, embed=embed, fallback=True)

    async def mythos(self, interaction, value, answer, decision, typed):
        if not await decision.ready(interaction, typed):
            return
        await replies.defer_private(interaction)
        try:
            with decision.claim(interaction, value), creation(self.ctx) as (_, svc):
                if answer not in YES | NO:
                    raise CharacterError(Msg("xp_believer_bad", text=answer))
                inv = xp.ExperienceService(svc.conn).take_mythos(self.ctx.owner_id, self.investigator_id, value,
                                                                 answer in YES, expect_rev=self.rev)
                t = xp.taken(svc.conn, inv)
        except (CharacterError, StaleScreen) as e:
            return await self.refuse(interaction, e, typed)
        content = "\n".join(filter(None, (self.t("xp_taken", package=t.label), self.abandoned())))
        await self.show(interaction, "allocation", screen="package", page=self.alloc_page, mode=self.mode,
                        content=content, rev=None, saved=True)


def restored_text(lang: str, conn, restored: Dict[str, int], content: Optional[str]) -> Optional[str]:
    """The package's reply, with a line for each hand-entered value put back (conn: for the skill names)."""
    if not restored:
        return content
    names = skill_names(conn, lang) if conn is not None else {}
    lines = [render("sw_p_restored", lang, skill=names.get(k, k), value=v) for k, v in restored.items()]
    return "\n".join(x for x in (content, *lines) if x)


class DiscardConfirmView(PackageDecision, OwnedView):
    def __init__(self, parent, value, warning, blocked):
        super().__init__(parent.ctx)
        self.parent, self.value, self.investigator_id = parent, value, parent.investigator_id
        self.waiting = self
        self.pending_prompt = "\n".join(filter(None, (warning, blocked)))
        lang = parent.ctx.lang
        go, keep = confirm.buttons(label("sw_p_btn_discard", lang, 80), label("sw_p_btn_keep", lang, 80), danger=True)
        go.disabled = bool(blocked)
        go.callback, keep.callback = self._go, self._keep
        self.add_item(go)
        self.add_item(keep)

    async def _go(self, interaction):
        self.parent.rev, self.parent.drawn = self.rev, self.drawn
        await self.parent.choose(interaction, self.value, self)

    async def _keep(self, interaction):
        await self.move(interaction, self.parent._state(), keep=True)


YES = {"yes", "y", "是", "信", "true"}
NO = {"no", "n", "否", "不", "false", ""}


class MythosModal(OwnedModal):
    def __init__(self, parent: PackageView, decision=None, saved=None):
        lang = parent.ctx.lang
        super().__init__(parent.ctx, label("xp_mythos_title", lang, 45), parent.investigator_id, rev=parent.rev)
        self.parent, self.decision = parent, decision or parent
        tag_form(self, self.decision)
        if decision:
            self.custom_id = f"question:{decision.question_id}:{self.custom_id.split(':')[-1]}"
        self.kept_roll = str(saved.mythos) if saved and saved.mythos_roll else None
        self.value = self.add_text(label("xp_mythos_value", lang, 45), saved.mythos if saved else None, max_length=2,
                                   placeholder=label("xp_mythos_ph", lang, 100, roll=xp.MYTHOS_SUGGESTED),
                                   description=label("hint_mythos_value", lang, 100))
        if getattr(parent, "never_believer", False):     # the Scholar is never a believer, so the answer is not asked
            self.believer = None
            self.add_text(label("sw_o_scholar_field", lang, 45), max_length=1,
                          placeholder=label("sw_o_scholar_ph", lang, 100))
        else:
            answer = None
            if saved:
                answer = render("con1d_on" if saved.believer else "con1d_off", "zh" if lang == "zh" else "en")
            self.believer = self.add_text(label("xp_believer", lang, 45), answer, max_length=5,
                                          placeholder=label("xp_believer_ph", lang, 100))

    def typed(self):
        return "\n".join(c.value or "" for c in self.walk_children() if isinstance(c, discord.ui.TextInput))

    def refused_submission(self, tx, lang, host=""):
        return self.unsaved(lang, host or render("action_busy", lang))

    def unsaved(self, lang, host=""):
        text = self.typed()
        if not text.strip():
            return host + "\n" + render("creation_press_no_save", lang)
        return unsaved_entries(lang, "", text, host=host)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        value, answer = self.value.value or "", self.believer.value if self.believer is not None else ""
        if value.strip() == self.kept_roll:
            value = ""  # Keep the saved roll when only the belief answer changes.
        typed = self.unsaved(self.ctx.lang)
        await self.parent.mythos(interaction, value, (answer or "").strip().lower(), self.decision, typed)

    def redraw(self):
        return self.parent.redraw()


class PackagePointsModal(OwnedModal):
    """Package points for the skills of one page (at most 5), saved as one atomic batch."""

    def __init__(self, parent: PackageView, defaults=None):
        lang = parent.ctx.lang
        super().__init__(parent.ctx, label("xp_modal", lang, 45, left="—" if parent.left is None else parent.left),
                         parent.investigator_id, rev=parent.rev)
        # The menu may adopt a Mythos successor while this form is open. Keep the issuing claim.
        self.parent = copy(parent)
        tag_form(self, parent)
        if answers(parent):
            self.custom_id = f"question:{parent.question_id}:{self.custom_id.split(':')[-1]}"
        self.inputs: Dict[str, Tuple[discord.ui.TextInput, int]] = {}
        values = [parent.values.get(key, (0, 0, 0)) for key in parent.keys]
        fields = points_field_labels(lang, [(parent.names.get(key, key), total, current)
                                            for key, (_, current, total) in zip(parent.keys, values)], "package")
        for key, (_, current, total), field in zip(parent.keys, values, fields):   # the package points it is to hold
            default = (defaults or {}).get(key, current)
            ti = self.add_text(field, default, max_length=3, placeholder=label("xp_ph", lang, 100),
                               description=label("hint_package_points", lang, 100))
            self.inputs[key] = (ti, current)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        fields = {k: sheet_fields.submitted(interaction, ti) or "" for k, (ti, _) in self.inputs.items()}
        out: Dict[str, Optional[int]] = {}
        errors: List[Msg] = []
        for key, (ti, current) in self.inputs.items():
            if signed_in_set(ti.value, MODE_SET):
                errors.append(Msg("batch_signed_in_set", {}, skill=key, text=ti.value.strip()))
                continue
            try:
                value = parse_points(ti.value, MODE_SET, current)
            except ValueError as e:
                errors.append(Msg("batch_bad_number", {}, skill=key, text=str(e)))
                continue
            if value is not None:
                out[key] = value
        await self.parent.submit(interaction, out, errors, fields)

    def redraw(self):
        return self.parent.redraw()


class PackageNameModal(SpecNameModal):
    """Return this submission even when another press has already moved the shared card."""

    def capture_submission(self, it):
        sheet_fields.capture(self, it)
        self.captured = self.raw(it)

    def raw(self, it=None):
        return tuple(sheet_fields.submitted(it, field) or "" if field is not None else ""
                     for field in (self.name_input, self.base_input))

    def refused_submission(self, tx, lang, host=""):
        fields = getattr(self, "captured", None) or self.raw()
        return unsaved_entries(lang, "" if host else "action_busy", "\n".join(filter(None, fields)), host=host)

    async def on_submit(self, interaction):
        name, base = self.raw(interaction)
        typed = unsaved_entries(self.parent.ctx.lang, "", "\n".join(filter(None, (name, base))))
        if not await self.parent.ready(interaction, typed):
            return
        if terms := entries({"named_specs": self.parent.named_specs}):
            typed = "\n" + terms + typed
        await self.parent.named(interaction, name, base=base, typed=typed)


class PackageSpecView(PackageDecision, SpecNameView):
    """Package points on a family (Language, Survival): the specialization named is listed on the package screen
    until points are saved on it."""

    def __init__(self, ctx: Ctx, investigator_id: int, family: str, options: Suggestions, ppage: int,
                 alloc_page: int, mode: str, named: Sequence[str], named_specs=()):
        super().__init__(ctx, investigator_id, "allocation", family, options)
        self.ppage, self.alloc_page, self.mode, self.named_keys = ppage, alloc_page, mode, tuple(named)
        self.named_specs = tuple(named_specs)
        self.add_back(self._back)
        if q := restoring_question.get():
            self.waiting, self.waiting_kind = self, q["kind"]

    def compare_first(self):
        """Picker navigation is revision-free. Check inputs in ready, after capturing typed fields."""

    async def _on_select(self, interaction, value):
        if not await self.ready(interaction):
            return
        await super()._on_select(interaction, value)

    async def _on_type(self, interaction):
        if await self.ready(interaction):
            if answers(self):
                self.recovery_prefix = f"question:{self.question_id}:"
            await interaction.response.send_modal(PackageNameModal(self))

    async def _turn(self, interaction, there):
        await self.move(interaction, dict(self.drawn[1], suggestion_page=there.page), reuse=True)

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.move(interaction, dict(screen="package", apage=self.ppage, page=self.alloc_page,
                                         mode=self.mode, named=self.named_keys, named_specs=self.named_specs), reuse=True)

    async def use(self, interaction: discord.Interaction, key: str, points: Optional[str], pend) -> None:
        named = tuple(dict.fromkeys((*self.named_keys, key)))
        name = self.pending_name
        state = dict(screen="package", page=self.alloc_page, mode=self.mode, named=named,
                     named_specs=merge_pending(self.named_specs, pend, named), focus=key)
        await self.move(interaction, state, self.t("pts_named", skill={"en": name, "zh": name}), navigation=False)


def naming_screen(r: StepContext, check, family: str, ppage: int, alloc_page: int, mode: str, named, named_specs):
    e = base_embed(r, "allocation")
    e.description = (balance(r, check) + "\n\n" + "\n".join(spec_lines(r, family, "xp_spec_intro")))[:4096]
    return e, PackageSpecView(r.ctx, r.inv.id, family, spec_options(r, family), ppage, alloc_page, mode, named,
                              named_specs)


class BackstoryReminderModal:
    """Built on demand (BackstoryModal), drawing the Review step again after saving."""

    @staticmethod
    def make(ctx: Ctx, inv, form: int, pages: Optional[dict] = None):
        from apps.discord_bot.sheet.editor import modal
        return modal(ctx, inv, f"backstory{form}", review=True, pages=pages)


__all__ = ["BackstoryReminderModal", "PackageView", "naming_screen", "package_screen", "summary_field",
           "PackagePointsModal", "reminder_text"]
