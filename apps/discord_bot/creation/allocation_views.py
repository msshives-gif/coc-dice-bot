"""Route skill allocation and let players pick, edit and remove personal interest skills."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.creation import creation_display
from apps.discord_bot.creation.creation_views import Pending, StepContext, StepView, base_embed, with_pending, creation
from apps.discord_bot.creation.point_forms import (
    carry_specializations, skill_receipt_names, point_mode, signed_in_set, skill_value, submit_batch,
)
from apps.discord_bot.creation.skill_picker_views import PickerMixin, picker_status
from apps.discord_bot.creation.specialization_views import SpecNameView, merge_pending, spec_lines, spec_options
from engine.discord import announcer, replies
from engine.text import limits
from apps.discord_bot.posts.panels import PANEL_TIMEOUT, Ctx
from engine.discord.screen_tags import tag_form
from cocbot import specializations as specs
from engine.errors import CharacterError
from engine.text.i18n import Msg, label, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations.rules import CTHULHU_MYTHOS, MODE_SET, BatchResult
from cocbot.occupations.allocation import BatchRejected
from cocbot.occupations.choices import ChoicesChanged, all_skill_keys, load_points
from cocbot.characters.skill_bases import skill_bases
from cocbot.ui.creation_text import batch_result_text, parse_points
from cocbot.ui.skill_picker import PickerPage, build_search_index, picker_page
from cocbot.campaigns import modern

class InterestSpecView(SpecNameView):
    """Interest picker: a listed specialization opens the interest-points form for it; a typed one is
    named and given its points in one form."""

    two_fields = True

    def __init__(self, ctx: Ctx, investigator_id: int, family: str, options: Sequence[Tuple[str, str]],
                 alloc_page: int, mode: str, left: Tuple[Optional[int], Optional[int]],
                 points: Dict[str, Tuple[int, int]], names: Dict[str, str], origin: str = "overview",
                 last: Optional[str] = None, picker_state: Optional[dict] = None):
        super().__init__(ctx, investigator_id, "allocation", family, options)
        self.alloc_page, self.mode, self.left, self.points, self.names = alloc_page, mode, left, points, names
        self.origin, self.last, self.picker_state = origin, last, dict(picker_state or {})
        self.named_specs: Pending = ()
        self.add_back(self._back)

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, picking=True,
                        origin=self.origin, last=self.last, **self.picker_state)

    async def use(self, interaction: discord.Interaction, key: str, points: Optional[str], pend: Pending) -> None:
        with creation(self.ctx) as (_, svc):
            self.names = skill_names(svc.conn, self.ctx.lang)
        self.names.setdefault(key, self.pending_name)
        self.named_specs = tuple(pend)          # defined by the save that gives it points, not before
        if points is None:
            await interaction.response.send_modal(InterestPointsModal(self, key))   # type: ignore[arg-type]
            return
        current = self.points.get(key, (0, 0))[1]
        if signed_in_set(points, self.mode):
            await self.submit_batch(interaction, {}, [Msg("batch_signed_in_set", skill=key, text=points.strip())],
                                    skill_key=key)
            return
        try:
            value = parse_points(points, self.mode, current)
        except ValueError as e:
            await self.submit_batch(interaction, {}, [Msg("batch_bad_number", skill=key, text=str(e))], skill_key=key)
            return
        await self.submit_batch(interaction, {} if value is None else {key: (None, value)}, [], skill_key=key)

    async def submit_batch(self, interaction: discord.Interaction,
                           proposals: Dict[str, Tuple[Optional[int], Optional[int]]],
                           parse_errors: List[Msg], skill_key: Optional[str] = None) -> None:
        await submit_batch(self, interaction, proposals, parse_errors, self.alloc_page, self.mode,
                           screen="interest", selected=skill_key, last=skill_key or self.last,
                           named_specs=self.named_specs)


class ArchetypeSpecView(SpecNameView):
    """Archetype points: the specialization named is listed on the archetype points screen (carried in
    that screen's state) until points are saved on it."""

    def __init__(self, ctx: Ctx, investigator_id: int, family: str, options: Sequence[Tuple[str, str]],
                 apage: int, alloc_page: int, mode: str, named: Sequence[str], named_specs: Pending = ()):
        super().__init__(ctx, investigator_id, "allocation", family, options)
        self.apage, self.alloc_page, self.mode, self.named_keys = apage, alloc_page, mode, tuple(named)
        self.named_specs = tuple(named_specs)
        self.add_back(self._back)

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", screen="archetype", apage=self.apage, page=self.alloc_page,
                        mode=self.mode, named=self.named_keys, named_specs=self.named_specs)

    async def use(self, interaction: discord.Interaction, key: str, points: Optional[str], pend: Pending) -> None:
        named = tuple(dict.fromkeys((*self.named_keys, key)))
        name = self.pending_name
        await self.show(interaction, "allocation", screen="archetype", page=self.alloc_page, mode=self.mode,
                        named=named, named_specs=merge_pending(self.named_specs, pend, named), focus=key,
                        content=self.t("pts_named", skill={"en": name, "zh": name}))


# --- step: allocation -----------------------------------------------------------------

def allocation_step(r: StepContext, page: int = 0, mode: Optional[str] = None, picking: bool = False,
                     category: Optional[str] = None, query: str = "", ppage: int = 0,
                     screen: str = "overview", selected: Optional[str] = None, last: Optional[str] = None,
                     confirm_remove: bool = False, origin: str = "overview", apage: int = 0,
                     naming: Optional[str] = None, named: Sequence[str] = (), focus: Optional[str] = None,
                     named_specs: Pending = (), ipage: int = 0,
                     ) -> Tuple[discord.Embed, discord.ui.View]:
    """``ipage``: the page of the interest screen's skills (more than one menu holds)."""
    check = r.svc.check_for(r.inv)
    mode = point_mode(r.ctx, mode)            # the player's mode, also after going to another step and back
    if screen == "package":                   # the experience package and its points
        from apps.discord_bot.creation import experience_views
        if naming:
            return experience_views.naming_screen(r, check, naming, apage, page, mode, named, named_specs)
        return experience_views.package_screen(r, check, apage, page, mode, named=named, focus=focus,
                                               named_specs=named_specs)
    if screen == "archetype":                 # Pulp archetype points (docs/PULP.md 1.13)
        from apps.discord_bot.creation.archetype_points_views import archetype_points_screen
        if naming:
            e = base_embed(r, "allocation")
            e.description = limits.fit(creation_display.balance(r, check) + "\n\n"
                                       + "\n".join(spec_lines(r, naming, "spec_intro_arch")), limits.DESCRIPTION)
            return e, ArchetypeSpecView(r.ctx, r.inv.id, naming, spec_options(r, naming), apage, page, mode, named,
                                        named_specs)
        return archetype_points_screen(r, check, apage, page, mode, named=named, focus=focus, named_specs=named_specs)
    left = (check.occupation_remaining, check.interest_remaining)
    if picking and naming:                    # a family's own skill picked for interest points: name it
        e = base_embed(r, "allocation")
        # Include the Credit Rating range in the balance.
        e.description = limits.fit(creation_display.balance(r, check) + "\n\n"
                                   + "\n".join(spec_lines(r, naming, "spec_intro_interest")), limits.DESCRIPTION)
        return e, InterestSpecView(r.ctx, r.inv.id, naming, spec_options(r, naming), page, mode, left,
                                   load_points(r.svc.conn, r.inv.id), r.names, origin, last,
                                   {"category": category, "query": query, "ppage": ppage, "named_specs": named_specs})
    if picking:                               # these points are typed as the number they should be
        return _interest_picker_step(r, check, MODE_SET, page, category, query, ppage, origin, last, named_specs)
    if screen == "interest":
        return _interest_screen(r, check, MODE_SET, page, selected, last, confirm_remove, named_specs, ipage)
    from apps.discord_bot.creation.points_views import overview
    # Preview one box per pool before saving.
    return overview(r, check)


# --- allocation: personal interest skill picker -------------------------------------------------

def _interest_picker_step(r: StepContext, check, mode: str, page: int, category: Optional[str], query: str,
                          ppage: int, origin: str = "overview", last: Optional[str] = None,
                          named_specs: Pending = ()) -> Tuple[discord.Embed, discord.ui.View]:
    # not the modern-only ones (off)
    offered = set(modern.offered(r.svc.conn, r.inv, all_skill_keys(r.svc.conn, r.inv.ruleset)))   # Pulp-only: Pulp only
    offered.update(specs.held(r.svc.conn, r.inv.id))               # and the hero's own specializations
    keys = [k for k in r.names if k != CTHULHU_MYTHOS and k in offered]
    pp = picker_page(keys, build_search_index(r.svc.conn), category, query, ppage)
    points = load_points(r.svc.conn, r.inv.id)
    e = base_embed(r, "allocation")
    status = picker_status(r, pp)
    e.description = limits.fit(r.t("interest_pick_header") + "\n" + creation_display.balance(r, check)
                               + (f"\n\n{status}" if status else ""), limits.DESCRIPTION)
    extra = {k: f"+{points[k][1]}" for k in pp.keys if points.get(k, (0, 0))[1]}
    return e, InterestPickerView(r.ctx, r.inv.id, pp, r.names, skill_bases(r.svc.conn, r.inv), extra, page, mode,
                                 (check.occupation_remaining, check.interest_remaining), points, origin, last,
                                 named_specs)


class InterestPickerView(PickerMixin, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, pp: PickerPage, names: Dict[str, str],
                 bases: Dict[str, Optional[int]], extra: Dict[str, str], alloc_page: int, mode: str,
                 left: Tuple[Optional[int], Optional[int]], points: Dict[str, Tuple[int, int]],
                 origin: str = "overview", last: Optional[str] = None, named_specs: Pending = ()):
        StepView.__init__(self, ctx, investigator_id, "allocation")
        self.alloc_page, self.mode, self.left, self.points, self.names = alloc_page, mode, left, points, names
        self.origin, self.last = origin, last
        self.named_specs: Pending = tuple(named_specs)   # carried from the screen it came from (Edit ... again)
        self.bases = bases
        self.add_picker(pp, names, bases, label("picker_skill_ph_any", ctx.lang, 120), extra_desc=extra)
        back = discord.ui.Button(label=label("btn_back", ctx.lang, 80), emoji="↩️", row=2,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._back  # type: ignore[assignment]
        self.add_item(back)

    async def _back(self, interaction: discord.Interaction) -> None:
        if self.origin == "interest":
            await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, screen="interest",
                            last=self.last, named_specs=self.named_specs)
            return
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode)

    async def picker_navigate(self, interaction: discord.Interaction, category: Optional[str], query: str,
                              page: int) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, picking=True,
                        category=category, query=query, ppage=page, origin=self.origin, last=self.last,
                        named_specs=self.named_specs)

    async def picker_selected(self, interaction: discord.Interaction, skill_key: str) -> None:
        if specs.is_family(skill_key):              # name the specialization first (docs/PULP.md)
            pp = self.picker
            await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, picking=True,
                            naming=skill_key, category=pp.category, query=pp.query, ppage=pp.page,
                            origin=self.origin, last=self.last, named_specs=self.named_specs)
            return
        await interaction.response.send_modal(InterestPointsModal(self, skill_key))

    async def submit_batch(self, interaction: discord.Interaction,
                           proposals: Dict[str, Tuple[Optional[int], Optional[int]]],
                           parse_errors: List[Msg], skill_key: Optional[str] = None) -> None:
        # after an edit, stay in personal-interest management with that skill selected
        await submit_batch(self, interaction, proposals, parse_errors, self.alloc_page, self.mode,
                           screen="interest", selected=skill_key, last=skill_key or self.last,
                           named_specs=self.named_specs)


class InterestPointsModal(announcer.Modal):
    def __init__(self, parent: InterestPickerView, skill_key: str):
        lang = parent.ctx.lang
        name = parent.names.get(skill_key, skill_key)
        current = parent.points.get(skill_key, (0, 0))[1]
        left = parent.left[1]
        value = skill_value(parent.ctx, parent.investigator_id, skill_key)
        tail = f" = {'?' if value is None else value}"       # the skill's value, not only its interest points
        super().__init__(title=name[:45 - len(tail)] + tail, timeout=PANEL_TIMEOUT)
        tag_form(self, parent)
        self.parent, self.key, self.current = parent, skill_key, current
        code = "interest_modal_label_set" if parent.mode == MODE_SET else "interest_modal_label_add"
        field = label(code, lang, 45, current=current, left="—" if left is None else left)
        if parent.mode == MODE_SET:
            self.points_input = self.add_text(field, current, max_length=3,
                                              placeholder=label("field_ph_set", lang, 100))
        else:
            self.points_input = self.add_text(field, max_length=4, placeholder=label("field_ph_add", lang, 100))

    async def interaction_check(self, interaction):
        return await self.parent.interaction_check(interaction)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # out of date before what was typed is judged
        if signed_in_set(self.points_input.value, self.parent.mode):
            await self.parent.submit_batch(interaction, {}, [Msg("batch_signed_in_set", skill=self.key,
                                                                 text=self.points_input.value.strip())],
                                           skill_key=self.key)
            return
        try:
            value = parse_points(self.points_input.value, self.parent.mode, self.current)
        except ValueError as e:
            await self.parent.submit_batch(interaction, {}, [Msg("batch_bad_number", skill=self.key, text=str(e))],
                                           skill_key=self.key)
            return
        proposals = {} if value is None else {self.key: (None, value)}
        await self.parent.submit_batch(interaction, proposals, [], skill_key=self.key)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


# --- allocation: personal interest management --------------------------------------------------

def _interest_screen(r: StepContext, check, mode: str, page: int, selected: Optional[str], last: Optional[str],
                     confirm_remove: bool, named_specs: Pending = (), ipage: int = 0,
                     ) -> Tuple[discord.Embed, discord.ui.View]:
    rows = sorted((row for row in check.rows if row.interest_points),
                  key=lambda row: r.names.get(row.key, row.key))
    by_key = {row.key: row for row in rows}
    if selected not in by_key:
        selected = None
        confirm_remove = False
    e = base_embed(r, "allocation")
    e.description = limits.fit(creation_display.balance(r, check), limits.DESCRIPTION)
    bases = skill_bases(r.svc.conn, r.inv)

    def value(row) -> object:               # "?" when the base cannot be worked out, as on the skills list
        return "?" if row.key in bases and bases[row.key] is None else row.total

    def line(row) -> str:
        return r.t("interest_row", skill=r.names.get(row.key, row.key), interest=row.interest_points, total=value(row))
    # A page is what one menu and one field hold; the selected skill's page is the one shown.
    windows = limits.pages(rows, limits.OPTIONS, measure=lambda row: len(line(row)) + 3, limit=limits.FIELD_VALUE)
    ipage = limits.page_of(windows, by_key[selected]) if selected else min(max(0, ipage), len(windows) - 1)
    listing = [("👉 " if row.key == selected else "• ") + line(row) for row in windows[ipage]] or [r.t("interest_none")]
    e.add_field(name=limits.fit(r.t("interest_screen_field"), limits.FIELD_NAME, separators=()), value=limits.fit("\n".join(listing), limits.FIELD_VALUE),
                inline=False)
    if selected:
        row = by_key[selected]
        text = r.t("interest_selected", skill=r.names.get(selected, selected), interest=row.interest_points,
                   total=value(row))
        if confirm_remove:
            text += "\n" + r.t("interest_remove_confirm", skill=r.names.get(selected, selected),
                                points=row.interest_points)
        e.add_field(name="🎯", value=limits.fit(text, limits.FIELD_VALUE), inline=False)
    how = r.t("alloc_how_set" if mode == MODE_SET else "alloc_how_add")
    e.add_field(name=limits.fit(r.t("alloc_how_field"), limits.FIELD_NAME, separators=()),
                value=limits.fit(how, limits.FIELD_VALUE), inline=False)
    points = load_points(r.svc.conn, r.inv.id)
    keys = [row.key for row in windows[ipage]]
    carry = carry_specializations(r.svc.conn, [*keys, *[k for k in (selected, last) if k]], named_specs)   # Edit again
    # Edit ... again is offered only when pressing it can save: the skill is defined in storage now, or the
    # screen carries its family and label to make it with the save; otherwise the key is not kept either
    if last and last not in {p[0] for p in carry} and r.svc.conn.execute(
            "SELECT 1 FROM skill_defs WHERE key = ?", (last,)).fetchone() is None:
        last = None
    with_pending(r, carry)                  # every key it may offer has its display name, never the key itself
    return e, InterestScreenView(r.ctx, r.inv.id, keys, selected, last, confirm_remove,
                                 page, mode, r.names, points, (check.occupation_remaining, check.interest_remaining),
                                 named_specs=carry, ipage=ipage, ipages=len(windows))


class InterestScreenView(StepView):
    """Browse the skills that have interest points; edit, remove or add one, then come back here."""

    def __init__(self, ctx: Ctx, investigator_id: int, keys: List[str], selected: Optional[str],
                 last: Optional[str], confirm_remove: bool, alloc_page: int, mode: str, names: Dict[str, str],
                 points: Dict[str, Tuple[int, int]], left: Tuple[Optional[int], Optional[int]],
                 named_specs: Pending = (), ipage: int = 0, ipages: int = 1):
        StepView.__init__(self, ctx, investigator_id, "allocation")
        self.ipage = ipage
        self.keys, self.selected, self.last, self.confirm_remove = keys, selected, last, confirm_remove
        self.named_specs: Pending = tuple(named_specs)   # (key, family, label) of the ones it may save
        self.alloc_page, self.mode, self.names, self.points, self.left = alloc_page, mode, names, points, left
        lang = ctx.lang
        if keys:
            suffix = render("picker_page_suffix", lang, p=ipage + 1, pages=ipages) if ipages > 1 else ""
            self.skill_select = discord.ui.Select(
                placeholder=label("interest_pick_ph", lang, limits.PLACEHOLDER - len(suffix)) + suffix, row=0,
                options=[discord.SelectOption(label=limits.fit(names.get(k, k), limits.OPTION_TEXT, separators=()), value=k,
                                              default=k == selected,
                                              description=f"+{points.get(k, (0, 0))[1]}") for k in keys])
            self.skill_select.callback = self._on_select  # type: ignore[assignment]
            self.add_item(self.skill_select)
        self.edit_button = discord.ui.Button(label=label("btn_edit_skill", lang, 80), emoji="✏️", row=1,
                                             style=discord.ButtonStyle.primary, disabled=selected is None)
        self.edit_button.callback = self._edit  # type: ignore[assignment]
        self.remove_button = discord.ui.Button(
            label=label("btn_confirm_remove" if confirm_remove else "btn_remove_skill", lang, 80), emoji="🗑️", row=1,
            style=discord.ButtonStyle.danger, disabled=selected is None)
        self.remove_button.callback = self._remove  # type: ignore[assignment]
        self.add_button = discord.ui.Button(label=label("btn_add_skill", lang, 80), emoji="➕", row=1,
                                            style=discord.ButtonStyle.success)
        self.add_button.callback = self._add  # type: ignore[assignment]
        for b in (self.edit_button, self.remove_button, self.add_button):
            self.add_item(b)
        if last and last != selected:
            self.previous_button = discord.ui.Button(
                label=label("btn_edit_previous", lang, 80, skill=names.get(last, last)), emoji="↩️", row=2,
                style=discord.ButtonStyle.secondary)
            self.previous_button.callback = self._edit_previous  # type: ignore[assignment]
            self.add_item(self.previous_button)
        self.overview_button = discord.ui.Button(label=label("btn_overview", lang, 80), emoji="📊", row=2,
                                                 style=discord.ButtonStyle.secondary)
        self.overview_button.callback = self._overview  # type: ignore[assignment]
        self.add_item(self.overview_button)
        creation_display.page_buttons(self, lang, ipage, ipages, self._to_page)

    def _here(self, **kw):
        state = {"page": self.alloc_page, "mode": self.mode, "screen": "interest", "selected": self.selected,
                 "last": self.last, "named_specs": self.named_specs, "ipage": self.ipage}
        state.update(kw)
        return state

    async def _on_select(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", **self._here(selected=self.skill_select.values[0]))

    def _to_page(self, ipage: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "allocation", **self._here(ipage=ipage, selected=None, confirm_remove=False))
        return cb

    async def _edit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(InterestPointsModal(self, self.selected))

    async def _edit_previous(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(InterestPointsModal(self, self.last))

    async def _remove(self, interaction: discord.Interaction) -> None:
        if not self.confirm_remove:
            await self.show(interaction, "allocation", **self._here(confirm_remove=True))
            return
        shown = self.points.get(self.selected, (0, 0))[1]        # the number the confirmation showed
        await self.submit_batch(interaction, {self.selected: (None, 0)}, [], skill_key=self.selected,
                                mode=MODE_SET, keep_selection=False, expect={self.selected: (None, shown)})

    async def _add(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, picking=True,
                        origin="interest", last=self.last or self.selected, named_specs=self.named_specs)

    async def _overview(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode)

    async def submit_batch(self, interaction: discord.Interaction,
                           proposals: Dict[str, Tuple[Optional[int], Optional[int]]],
                           parse_errors: List[Msg], skill_key: Optional[str] = None, mode: Optional[str] = None,
                           keep_selection: bool = True,
                           expect: Optional[Dict[str, Tuple[Optional[int], Optional[int]]]] = None) -> None:
        """``expect``: the points a confirmation showed; when they changed, nothing is saved and the
        confirmation is shown again with the numbers as they are now."""
        await replies.defer_private(interaction)
        mode = mode or self.mode
        with creation(self.ctx) as (_, svc):
            carry = carry_specializations(svc.conn, [*proposals, *[k for k in (skill_key, self.selected, self.last) if k]],
                           self.named_specs)
            names, nbl = skill_receipt_names(svc.conn, self.ctx.lang, carry)     # before the save
            read = {}                    # after the service call the next screen is read again (its revision too)
            if parse_errors:
                result = BatchResult([], list(parse_errors), (None, None), (0, 0), (0, 0), {})
            else:
                read = {"rev": None}
                try:
                    _, result = svc.allocate_batch(self.ctx.owner_id, self.investigator_id, proposals, mode,
                                                   pending=tuple(p for p in carry if p[0] in proposals),
                                                   expect=expect, expect_rev=self.rev)
                except ChoicesChanged as e:
                    await self.show(interaction, "allocation", content=replies.error_text(e, self.ctx.lang, self.ctx.db_path),
                                    **self._here(confirm_remove=True, named_specs=carry))
                    return
                except BatchRejected as e:
                    result = e.result
                except CharacterError as e:
                    await replies.reply_error(interaction, e, self.ctx.db_path)
                    return
        await self.show(interaction, "allocation", content=batch_result_text(result, names, self.ctx.lang, nbl),
                        **self._here(selected=skill_key if keep_selection else None, last=skill_key or self.last,
                                     confirm_remove=False, named_specs=carry), **read)
