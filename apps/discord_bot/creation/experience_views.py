"""The experience package screen inside the skill-point step (cocbot.characters.experience).

Pick a package or none (War: rank and file or officer; Mythos: a form for the agreed Cthulhu Mythos and "believer"),
see its Sanity roll, note and backstory reminder, and spend its points on its skills a page at a time. Presentation
only: every rule is in cocbot.characters.experience.
"""
from __future__ import annotations

from engine.discord.screen_tags import tag_form
from apps.discord_bot.creation.places import tag_step

from typing import Dict, List, Optional, Sequence, Tuple

from engine.discord import announcer, replies
from engine.text import limits
import discord

from apps.discord_bot.creation.creation_display import balance
from apps.discord_bot.posts.questions import Question

from apps.discord_bot.creation.creation_views import StepContext, StepView, base_embed, creation, render_step
from apps.discord_bot.creation.specialization_views import SpecNameView, Suggestions, merge_pending, spec_lines, spec_options
from apps.discord_bot.creation.point_forms import carry_specializations, skill_receipt_names, points_field_labels, signed_in_set
from apps.discord_bot.posts.panels import Ctx, OwnedModal
from cocbot import specializations as specs
from cocbot.characters import experience as xp
from engine.errors import CharacterError
from engine.text.i18n import Msg, label, localize, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations.rules import MODE_SET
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
                   named_specs: Sequence[Tuple[str, str, str]] = ()) -> Tuple[discord.Embed, "PackageView"]:
    inv = r.inv
    t = xp.taken(r.svc.conn, inv)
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
    return e, PackageView(r.ctx, inv.id, current, keys, ppage, pages, r.names, values, left, alloc_page, mode,
                          families, named, named_specs, allowed)


class PackageView(Question, StepView):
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

        self.waiting = self

    def _state(self, **kw) -> dict:
        state = dict(screen="package", apage=self.ppage, page=self.alloc_page, mode=self.mode, named=self.named,
                     named_specs=self.named_specs)
        state.update(kw)
        return state

    def _page(self, delta: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "allocation", **self._state(apage=self.ppage + delta))
        return cb

    def _add(self, family: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "allocation", **self._state(naming=family))
        return cb

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode)

    async def _edit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(PackagePointsModal(self))

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, self.pick.values[0])

    async def choose(self, interaction: discord.Interaction, value: str, confirmed: bool = False) -> None:
        if not confirmed and value != self.current and not (value == xp.MYTHOS and self.current == xp.MYTHOS):
            text = self.discard_text(value)          # spent package points are not lost without asking
            if text:
                await replies.update(interaction, content=text, view=DiscardConfirmView(self, value))
                return
        if value == xp.MYTHOS:
            self.compare_first()
            with creation(self.ctx) as (inv_svc, _):        # the Scholar is never asked "believer"
                self.never_believer = xp.never_believer(inv_svc.get(self.ctx.owner_id, self.investigator_id))
            await interaction.response.send_modal(MythosModal(self))
            return
        await replies.defer_private(interaction)
        try:
            with self.answering(interaction, value), creation(self.ctx) as (_, svc):
                service = xp.ExperienceService(svc.conn)
                if value == NONE:
                    service.drop(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev)
                    content = self.t("xp_dropped")
                else:
                    inv = service.take(self.ctx.owner_id, self.investigator_id, value, expect_rev=self.rev)
                    t = xp.taken(svc.conn, inv)
                    content = self.t("xp_taken", package=t.label) if t else None
                content = restored_text(self.ctx.lang, svc.conn, service.restored, content)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "allocation", screen="package", page=self.alloc_page, mode=self.mode,
                        content=content, rev=None, saved=True)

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
        return self.t("sw_p_discard_change", package=package, n=n, skills=skills)

    async def submit(self, interaction: discord.Interaction, proposals: Dict[str, Optional[int]],
                     parse_errors: List[Msg]) -> None:
        await replies.defer_private(interaction)
        lang = self.ctx.lang
        with creation(self.ctx) as (_, svc):
            carry = carry_specializations(svc.conn, [*self.keys, *self.named, *proposals], self.named_specs)
            names, nbl = skill_receipt_names(svc.conn, lang, carry)
            names = {**self.names, **names}
            named_specs = tuple(p for p in carry if p[0] in proposals)
            read = {}
            errors: List[Msg] = list(parse_errors)
            result = None
            if not errors:
                read = {"rev": None}
                try:
                    _, result = xp.ExperienceService(svc.conn).allocate(
                        self.ctx.owner_id, self.investigator_id, proposals, MODE_SET, pending=named_specs,
                        expect_rev=self.rev)
                    read["saved"] = True
                except xp.PackageRejected as e:
                    errors = list(e.result.errors)
                except CharacterError as e:
                    await replies.reply_error(interaction, e, self.ctx.db_path)
                    return
        if errors:
            content = render("result_nothing_saved", lang) + "\n" + "\n".join(f"❌ {localize(e, lang, nbl)}"
                                                                            for e in errors)
        elif not result.changes:
            content = render("result_nothing_changed", lang)
        else:
            content = render("result_saved", lang) + "\n" + "\n".join(
                render("xp_change", lang, skill=names.get(ch.key, ch.key), old=ch.old, new=ch.new, total=ch.new_total)
                for ch in result.changes) + "\n" + render("xp_left", lang, left=result.remaining_after)
        await self.show(interaction, "allocation", **self._state(named_specs=carry), content=limits.fit(content, limits.MESSAGE),
                        **read)

    async def mythos(self, interaction: discord.Interaction, value: str, believer: bool) -> None:
        await replies.defer_private(interaction)
        try:
            with self.answering(interaction, value), creation(self.ctx) as (_, svc):
                inv = xp.ExperienceService(svc.conn).take_mythos(self.ctx.owner_id, self.investigator_id, value,
                                                                 believer, expect_rev=self.rev)
                t = xp.taken(svc.conn, inv)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "allocation", screen="package", page=self.alloc_page, mode=self.mode,
                        content=self.t("xp_taken", package=t.label) if t else None, rev=None, saved=True)


def restored_text(lang: str, conn, restored: Dict[str, int], content: Optional[str]) -> Optional[str]:
    """The package's reply, with a line for each hand-entered value put back (conn: for the skill names)."""
    if not restored:
        return content
    names = skill_names(conn, lang) if conn is not None else {}
    lines = [render("sw_p_restored", lang, skill=names.get(k, k), value=v) for k, v in restored.items()]
    return "\n".join(x for x in (content, *lines) if x)


class DiscardConfirmView(announcer.View):
    """Changing or dropping a package with points spent: go on (the points go) or keep it."""

    def __init__(self, parent: "PackageView", value: str):
        super().__init__(timeout=parent.timeout)
        self.parent, self.value = parent, value
        lang = parent.ctx.lang
        go = discord.ui.Button(label=label("sw_p_btn_discard", lang, 80), style=discord.ButtonStyle.danger)
        go.callback = self._go  # type: ignore[assignment]
        keep = discord.ui.Button(label=label("sw_p_btn_keep", lang, 80), style=discord.ButtonStyle.secondary)
        keep.callback = self._keep  # type: ignore[assignment]
        self.add_item(go)
        self.add_item(keep)
        tag_step(self, parent.investigator_id, "allocation", {"screen": "package"}, source=parent)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await self.parent.interaction_check(interaction)

    async def _go(self, interaction: discord.Interaction) -> None:
        await self.parent.choose(interaction, self.value, confirmed=True)

    async def _keep(self, interaction: discord.Interaction) -> None:
        p = self.parent
        await p.show(interaction, "allocation", screen="package", page=p.alloc_page, mode=p.mode)


YES = {"yes", "y", "是", "信", "true"}
NO = {"no", "n", "否", "不", "false", ""}


class MythosModal(OwnedModal):
    def __init__(self, parent: PackageView):
        lang = parent.ctx.lang
        super().__init__(parent.ctx, label("xp_mythos_title", lang, 45), parent.investigator_id, rev=parent.rev)
        self.parent = parent
        tag_form(self, parent)
        self.value = self.add_text(label("xp_mythos_value", lang, 45), max_length=2,
                                   placeholder=label("xp_mythos_ph", lang, 100, roll=xp.MYTHOS_SUGGESTED),
                                   description=label("hint_mythos_value", lang, 100))
        if getattr(parent, "never_believer", False):     # the Scholar is never a believer, so the answer is not asked
            self.believer = None
            self.add_text(label("sw_o_scholar_field", lang, 45), max_length=1,
                          placeholder=label("sw_o_scholar_ph", lang, 100))
        else:
            self.believer = self.add_text(label("xp_believer", lang, 45), max_length=5,
                                          placeholder=label("xp_believer_ph", lang, 100))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.compare_first()
        answer = "" if self.believer is None else (self.believer.value or "").strip().lower()
        if answer not in YES | NO:
            await replies.reply_error(interaction, CharacterError(Msg("xp_believer_bad", text=answer)), self.parent.ctx.db_path)
            return
        await self.parent.mythos(interaction, self.value.value, answer in YES)

    def redraw(self):
        return self.parent.redraw()


class PackagePointsModal(OwnedModal):
    """Package points for the skills of one page (at most 5), saved as one atomic batch."""

    def __init__(self, parent: PackageView):
        lang = parent.ctx.lang
        super().__init__(parent.ctx, label("xp_modal", lang, 45, left="—" if parent.left is None else parent.left),
                         parent.investigator_id, rev=parent.rev)
        self.parent = parent
        tag_form(self, parent)
        self.inputs: Dict[str, Tuple[discord.ui.TextInput, int]] = {}
        values = [parent.values.get(key, (0, 0, 0)) for key in parent.keys]
        fields = points_field_labels(lang, [(parent.names.get(key, key), total, current)
                                            for key, (_, current, total) in zip(parent.keys, values)], "package")
        for key, (_, current, total), field in zip(parent.keys, values, fields):   # the package points it is to hold
            ti = self.add_text(field, current, max_length=3, placeholder=label("xp_ph", lang, 100),
                               description=label("hint_package_points", lang, 100))
            self.inputs[key] = (ti, current)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.compare_first()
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
        await self.parent.submit(interaction, out, errors)

    def redraw(self):
        return self.parent.redraw()


class PackageSpecView(SpecNameView):
    """Package points on a family (Language, Survival): the specialization named is listed on the package screen
    until points are saved on it."""

    def __init__(self, ctx: Ctx, investigator_id: int, family: str, options: Suggestions, ppage: int,
                 alloc_page: int, mode: str, named: Sequence[str], named_specs=()):
        super().__init__(ctx, investigator_id, "allocation", family, options)
        self.ppage, self.alloc_page, self.mode, self.named_keys = ppage, alloc_page, mode, tuple(named)
        self.named_specs = tuple(named_specs)
        self.add_back(self._back)

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", screen="package", apage=self.ppage, page=self.alloc_page,
                        mode=self.mode, named=self.named_keys, named_specs=self.named_specs)

    async def use(self, interaction: discord.Interaction, key: str, points: Optional[str], pend) -> None:
        named = tuple(dict.fromkeys((*self.named_keys, key)))
        name = self.pending_name
        await self.show(interaction, "allocation", screen="package", page=self.alloc_page, mode=self.mode,
                        named=named, named_specs=merge_pending(self.named_specs, pend, named), focus=key,
                        content=self.t("pts_named", skill={"en": name, "zh": name}))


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
