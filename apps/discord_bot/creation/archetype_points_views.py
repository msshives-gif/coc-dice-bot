"""Spend a hero's archetype points from Skill points, one page of skills at a time."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.creation.creation_views import StepContext, StepView, base_embed, creation
from apps.discord_bot.creation.point_forms import points_field_labels, signed_in_set
from engine.discord import replies
from engine.text import limits
from apps.discord_bot.posts.panels import Ctx, OwnedModal
from engine.discord.screen_tags import tag_form

from cocbot import specializations as specs
from engine.errors import CharacterError, InvalidState
from engine.text.i18n import Msg, label
from cocbot.occupations.point_batches import ArchetypeBatchResult, MODE_SET
from cocbot.occupations.allocation import ArchetypeRejected
from cocbot.occupations.choices import archetype_skill_keys, load_archetype_points, load_points
from cocbot.characters.skill_bases import skill_bases
from cocbot.pulp import data as pulp_data
from cocbot.ui.creation_text import ALLOC_PAGE, archetype_result_text, parse_points


# --- allocation: archetype points (docs/PULP.md 1.13) --------------------------------------------

def archetype_points_screen(r: StepContext, check, apage: int = 0, alloc_page: int = 0, mode: str = MODE_SET,
                            named: Sequence[str] = (), focus: Optional[str] = None,
                            named_specs: Sequence[Tuple[str, str, str]] = (),
                            ) -> Tuple[discord.Embed, "ArchetypePointsView"]:
    """``named``: specializations just named on this screen, listed until points are saved on them
    (``named_specs``: the (key, family, label) of those not defined yet: the save that gives one points
    defines it); ``focus``: open the page holding that skill."""
    inv = r.inv
    if not inv.is_pulp:
        raise InvalidState(Msg("pulp_only"))
    arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    if arch is None:
        raise InvalidState(Msg("archetype_required"))
    listed = archetype_skill_keys(r.svc.conn, inv, named)
    families = [k for k in listed if specs.is_family(k)]
    keys = [k for k in listed if not specs.is_family(k)] + [k for k in families if not specs.needs_name(k)]
    pages = [keys[i:i + ALLOC_PAGE] for i in range(0, len(keys), ALLOC_PAGE)] or [[]]
    if focus in keys:
        apage = keys.index(focus) // ALLOC_PAGE
    apage = min(max(0, apage), len(pages) - 1)
    arch_points = load_archetype_points(r.svc.conn, inv.id)
    points = load_points(r.svc.conn, inv.id)
    bases = skill_bases(r.svc.conn, inv)
    for key, family, _, *base in named_specs:             # named, not saved yet: the base given, else the family's
        bases.setdefault(key, base[0] if base else bases.get(family))
    rows = {row.key: row for row in check.rows}
    e = base_embed(r, "allocation")
    # the forms here follow the mode too
    how = r.t("alloc_how_set" if mode == MODE_SET else "alloc_how_add") + " " + r.t("alloc_how_together")
    from apps.discord_bot.creation.creation_display import balance, once
    e.description = limits.fit(balance(r, check) + "\n\n" + once("pc_ap_intro", r.lang, name=arch.name)
                          + "\n" + how, 4096)
    lines = []
    values: Dict[str, Tuple[int, int, Optional[int]]] = {}
    for k in pages[apage]:
        base = bases.get(k)
        occ, interest = points.get(k, (0, 0))
        a = arch_points.get(k, 0)
        total = rows[k].total if k in rows else (base or 0) + occ + interest + a
        pkg = rows[k].package_points if k in rows else 0          # every pool the total has points from
        lines.append(once("u1_ap_row_pkg" if pkg else "u1_ap_row", r.lang, skill=r.names.get(k, k),   # name: both
                          base="?" if base is None else base, occ=occ, int=interest, arch=a, pkg=pkg,
                          total="?" if base is None else total))      # total first
        values[k] = (0 if base is None else base, a, None if base is None else total)
    e.add_field(name=r.t("pc_ap_page_field", p=apage + 1, pages=len(pages))[:256],
                value=limits.fit("\n".join(lines) or "—", limits.FIELD_VALUE), inline=False)
    if families:
        e.add_field(name=r.t("spec_btn_add")[:256],
                    value=limits.fit("\n".join(r.t("spec_ap_entry" if specs.needs_name(f) else "survival_points", skill=f) for f in families), limits.FIELD_VALUE), inline=False)
    adds = [(f, r.lbl("spec_btn_add", 80) if len(families) == 1 else r.lbl("spec_btn_add_family", 80, skill=f))
            for f in families]
    return e, ArchetypePointsView(r.ctx, inv.id, pages[apage], apage, len(pages), r.names, values,
                                  check.archetype_remaining, alloc_page, mode, adds=adds, named=named,
                                  named_specs=named_specs)


class ArchetypePointsView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, keys: List[str], apage: int, pages: int,
                 names: Dict[str, str], values: Dict[str, Tuple[int, int, Optional[int]]], left: Optional[int],
                 alloc_page: int = 0, mode: str = MODE_SET, adds: Sequence[Tuple[str, str]] = (),
                 named: Sequence[str] = (), named_specs: Sequence[Tuple[str, str, str]] = ()):
        super().__init__(ctx, investigator_id, "allocation")
        lang = ctx.lang
        self.keys, self.apage, self.names, self.values, self.left = keys, apage, names, values, left
        self.alloc_page, self.mode, self.named, self.named_specs = alloc_page, mode, tuple(named), tuple(named_specs)
        self.add_buttons = []
        for family, text in list(adds)[:5]:      # "Add a specialization…" (docs/PULP.md "Specializations")
            b = discord.ui.Button(label=text[:80], emoji="➕", row=1, style=discord.ButtonStyle.success)
            b.callback = self._add(family)  # type: ignore[assignment]
            self.add_buttons.append(b)
            self.add_item(b)
        edit = discord.ui.Button(label=label("pc_btn_ap_edit", lang, 80), emoji="✏️", row=0,
                                 style=discord.ButtonStyle.primary, disabled=not keys)
        edit.callback = self._edit  # type: ignore[assignment]
        self.edit_button = edit
        self.add_item(edit)
        for code, delta in (("btn_prev_page", -1), ("btn_next_page", 1)):
            b = discord.ui.Button(label=label(code, lang, 80), row=0, style=discord.ButtonStyle.secondary,
                                  disabled=not (0 <= apage + delta < pages))
            b.callback = self._page(delta)  # type: ignore[assignment]
            self.add_item(b)
        back = discord.ui.Button(label=label("btn_back", lang, 80), emoji="↩️", row=0,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._back  # type: ignore[assignment]
        self.add_item(back)

    def _page(self, delta: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "allocation", screen="archetype", apage=self.apage + delta,
                            page=self.alloc_page, mode=self.mode, named=self.named, named_specs=self.named_specs)
        return cb

    def _add(self, family: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "allocation", screen="archetype", apage=self.apage, page=self.alloc_page,
                            mode=self.mode, named=self.named, naming=family, named_specs=self.named_specs)
        return cb

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode)

    async def _edit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(ArchetypePointsModal(self))

    async def submit(self, interaction: discord.Interaction, proposals: Dict[str, Optional[int]],
                     parse_errors: List[Msg]) -> None:
        await replies.defer_private(interaction)
        lang = self.ctx.lang
        from apps.discord_bot.creation.point_forms import carry_specializations, skill_receipt_names
        with creation(self.ctx) as (_, svc):
            # the page's specializations, and their names, read before the save: it may remove a definition
            # (its last use), which a later save on the screen makes again
            carry = carry_specializations(svc.conn, [*self.keys, *self.named, *proposals], self.named_specs)
            names, nbl = skill_receipt_names(svc.conn, lang, carry)
            names = {**self.names, **names}
            # only the names given points are defined by this save; the others stay named on the screen
            named_specs = tuple(p for p in carry if p[0] in proposals)
            read = {}                    # after the service call the next screen is read again (its revision too)
            if parse_errors:
                result = ArchetypeBatchResult([], list(parse_errors), 0, 0, 0, {})
            else:
                read = {"rev": None}
                try:
                    _, result = svc.allocate_archetype(self.ctx.owner_id, self.investigator_id, proposals, self.mode,
                                                       pending=named_specs, expect_rev=self.rev)
                    read["saved"] = True
                except ArchetypeRejected as e:
                    result = e.result
                except CharacterError as e:
                    await replies.reply_error(interaction, e, self.ctx.db_path)
                    return
        await self.show(interaction, "allocation", screen="archetype", apage=self.apage, page=self.alloc_page,
                        mode=self.mode, named=self.named, named_specs=carry,
                        content=archetype_result_text(result, names, lang, nbl), **read)


class ArchetypePointsModal(OwnedModal):
    """Archetype points for the skills of one page (at most 5), saved as one atomic batch."""

    def __init__(self, parent: ArchetypePointsView):
        lang = parent.ctx.lang
        super().__init__(parent.ctx, label("pc_ap_modal" if parent.mode == MODE_SET else "pc_ap_modal_add", lang, 45,
                                           left="—" if parent.left is None else parent.left),
                         parent.investigator_id, rev=parent.rev)
        self.parent = parent
        tag_form(self, parent)
        self.inputs: Dict[str, Tuple[discord.ui.TextInput, int]] = {}
        set_mode = parent.mode == MODE_SET
        values = [parent.values.get(key, (0, 0, 0)) for key in parent.keys]
        fields = points_field_labels(lang, [(parent.names.get(key, key), total, current)
                                            for key, (_, current, total) in zip(parent.keys, values)], "archetype")
        for key, (_, current, total), field in zip(parent.keys, values, fields):
            if set_mode:
                ti = self.add_text(field, current, max_length=3, placeholder=label("pc_ap_ph", lang, 100))
            else:                                  # adding and removing, as on the other point forms
                ti = self.add_text(field, max_length=4, placeholder=label("field_ph_add", lang, 100))
            self.inputs[key] = (ti, current)

    def proposals(self) -> Tuple[Dict[str, Optional[int]], List[Msg]]:
        out: Dict[str, Optional[int]] = {}
        errors: List[Msg] = []
        for key, (ti, current) in self.inputs.items():
            if signed_in_set(ti.value, self.parent.mode):
                errors.append(Msg("batch_signed_in_set", {}, skill=key, text=ti.value.strip()))
                continue
            try:
                value = parse_points(ti.value, self.parent.mode, current)
            except ValueError as e:
                errors.append(Msg("batch_bad_number", {}, skill=key, text=str(e)))
                continue
            if value is not None:
                out[key] = value
        return out, errors

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.compare_first()                              # out of date before what was typed is judged
        proposals, errors = self.proposals()
        await self.parent.submit(interaction, proposals, errors)

    def redraw(self):
        return self.parent.redraw()          # the archetype points screen the form was opened from
