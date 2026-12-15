"""Discord UI for Pulp Cthulhu heroes (docs/PULP.md section 1).

Screens: the archetype and talent creation steps, the archetype-point screen inside the skill-point
step, the step navigation for Pulp heroes, the "Pulp options" panel (low-pulp hit points) and the
ruleset switch with its confirmation. Presentation only: every rule and number comes from
cocbot.pulp (data, rules, service), cocbot.occupations.service, cocbot.characters.service and
cocbot.mechanics.generation. Text follows the player's display language (Ctx.lang).
"""
from __future__ import annotations

import dataclasses
import random
from typing import Dict, List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.creation_views import R, StepView, _base_embed, creation
from apps.discord_bot.views import Ctx, OwnedModal, OwnedView, _text, reply_error, service
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db import repo_investigators as repo
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localized_names, render, skill_names
from cocbot.mechanics import generation
from cocbot.occupations.rules import MODE_SET, ArchetypeBatchResult
from cocbot.occupations.service import (
    ArchetypeRejected, archetype_skill_keys, load_archetype_points, load_points, skill_bases,
)
from cocbot.pulp import data as pulp_data
from cocbot.pulp import rules as pulp_rules
from cocbot.pulp.service import PulpService, random_talents
from cocbot.rulesets import COC7E, PULP
from cocbot.ui.creation_text import ALLOC_PAGE, archetype_result_text, budget_line, parse_points
from cocbot.ui.sheet_text import hp_rule_text

CONTENT_LIMIT = 2000           # Discord message content
FIELD_LIMIT = 1024             # embed field value
NAV_STEPS = ("archetype", "talents", "occupation", "choices", "allocation", "review")
NAV_CODES = {"archetype": "pc_nav_archetype", "talents": "pc_nav_talents", "occupation": "nav_occupation",
             "choices": "nav_choices", "allocation": "nav_allocation", "review": "nav_review"}


def make_rng() -> random.Random:
    """Dice for "Roll randomly" and "Re-roll the core characteristic" (tests replace this)."""
    return random.Random()


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def rules_name(ruleset: str, lang: str) -> str:
    return render("pc_rules_pulp" if ruleset == PULP else "pc_rules_coc7e", lang)


def creation_talents(conn, investigator_id: int) -> List[str]:
    """The hero's creation talents, in the order chosen."""
    return [k for k, kind, source, _ in repo.load_talents(conn, investigator_id)
            if kind == "pulp" and source == "creation"]


def talents_number(inv: Investigator) -> int:
    """Talents in force at creation: the archetype's number, or the default (docs/PULP.md 1.8)."""
    arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    return arch.talent_count if arch is not None else pulp_rules.DEFAULT_TALENTS


def pulp_next_step(svc, inv: Investigator) -> str:
    """Where a Pulp hero resumes, in the book's order (docs/PULP.md 1.1): archetype, characteristics,
    talents, then the occupation steps as for any investigator."""
    if not inv.archetype_key or not inv.core_characteristic:
        return "archetype"
    if inv.missing_characteristics:
        return "characteristics"
    arch = pulp_data.archetype(inv.archetype_key)
    errors, _ = pulp_rules.talent_problems(creation_talents(svc.conn, inv.id), arch)
    if errors:
        return "talents"
    return svc.next_step(inv)


def _skill_list(r: R, tokens: Sequence[str]) -> str:
    """An archetype's skills in the player's language; a group token reads as "Fighting (any)"."""
    out = []
    for tok in tokens:
        if tok.startswith("@"):
            out.append(r.t(f"pc_group_{pulp_data.GROUP_TOKENS[tok]}"))
        else:
            out.append(r.names.get(tok, tok))
    return ", ".join(out)


def _talent_names(keys: Sequence[str]) -> str:
    return ", ".join(pulp_data.talent(k).name if pulp_data.talent(k) else k for k in keys)


# --- step navigation for Pulp heroes -------------------------------------------------------------

def apply_pulp_nav(view: discord.ui.View, step: str) -> None:
    """Replace the row of step buttons (five fit; a Pulp hero has six steps plus the sheet) with one
    select. The talents step uses row 4 for its own buttons."""
    if not isinstance(view, StepView):
        return
    for item in view.nav_items:
        view.remove_item(item)
    view.nav_items = []
    if step == "talents":
        return
    lang = view.ctx.lang
    options = [discord.SelectOption(label=label(NAV_CODES[s], lang, 100), value=s, default=s == step)
               for s in NAV_STEPS]
    options.append(discord.SelectOption(label=label("nav_sheet", lang, 100), value="sheet", emoji="📄"))
    sel = discord.ui.Select(placeholder=label("pc_nav_ph", lang, 150), row=4, options=options)

    async def cb(interaction: discord.Interaction) -> None:
        target = sel.values[0]
        if target == "sheet":
            await view._to_sheet(interaction)
            return
        await view.show(interaction, target)
    sel.callback = cb  # type: ignore[assignment]
    view.pulp_nav = sel  # type: ignore[attr-defined]
    view.add_item(sel)
    view.nav_items = [sel]


# --- step: archetype (docs/PULP.md 1.2, 1.3) -----------------------------------------------------

def archetype_step(r: R, preview: Optional[str] = None, reroll: bool = False
                   ) -> Tuple[discord.Embed, "ArchetypeStepView"]:
    e = _base_embed(r, "archetype")
    inv = r.inv
    current = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    lines = [r.t("pc_arch_intro", formula=generation.CORE_FORMULA), ""]
    lines.append(r.t("pc_arch_current", name=current.name, core=inv.core_characteristic)
                 if current is not None and inv.core_characteristic else r.t("pc_arch_none"))
    shown = pulp_data.archetype(preview) if preview else None
    core_value = inv.characteristics.get(inv.core_characteristic) if inv.core_characteristic else None
    if shown is not None:
        lines += ["", f"**{shown.name}** (p. {shown.page})"]
        if len(shown.core) == 1:
            core_text = r.t("pc_core_one", core=shown.core[0], formula=generation.CORE_FORMULA)
        else:
            core_text = r.t("pc_core_two", options=r.t("pc_or").join(shown.core), formula=generation.CORE_FORMULA)
        e.add_field(name=r.t("pc_f_core"), value=core_text[:FIELD_LIMIT], inline=False)
        e.add_field(name=r.t("pc_f_arch_skills", points=shown.bonus_points)[:256],
                    value=_clip(_skill_list(r, shown.skills), FIELD_LIMIT), inline=False)
        rule = [r.t("pc_talent_rule", n=shown.talent_count)]
        if shown.required_talents:
            rule.append(r.t("pc_talent_required", list=_talent_names(shown.required_talents)))
        if shown.recommended_talents:
            rule.append(r.t("pc_talent_recommended", list=_talent_names(shown.recommended_talents)))
        e.add_field(name=r.t("pc_f_talent_rule"), value=_clip(" ".join(rule), FIELD_LIMIT), inline=False)
        if shown.suggested_occupations:
            e.add_field(name=r.t("pc_f_suggested"), value=_clip(", ".join(shown.suggested_occupations), FIELD_LIMIT),
                        inline=False)
        if shown.special:
            e.add_field(name=r.t("pc_f_special"), value=_clip(shown.special, FIELD_LIMIT), inline=False)
        lines += ["", r.t("pc_arch_confirm_hint", core_hint=r.t("pc_arch_core_hint") if len(shown.core) > 1 else "")]
    elif reroll and core_value is not None:
        lines += ["", r.t("pc_arch_reroll_prompt", core=inv.core_characteristic, value=core_value,
                          formula=generation.CORE_FORMULA)]
    if shown is None:
        if current is None or not inv.core_characteristic:
            lines += ["", r.t("pc_next_choose_arch")]
        elif inv.missing_characteristics:
            lines += ["", r.t("pc_next_chars")]
        elif not reroll:
            lines += ["", r.t("pc_next_talents")]
    e.description = _clip("\n".join(lines), 4096)
    return e, ArchetypeStepView(r.ctx, inv.id, preview=shown, current=current, core=inv.core_characteristic,
                                missing=bool(inv.missing_characteristics),
                                reroll=(reroll and core_value is not None), core_value=core_value)


class ArchetypeStepView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, preview: Optional[pulp_data.Archetype],
                 current: Optional[pulp_data.Archetype], core: Optional[str], missing: bool, reroll: bool,
                 core_value: Optional[int]):
        super().__init__(ctx, investigator_id, "archetype")
        lang = ctx.lang
        self.preview = preview
        shown_key = preview.key if preview else (current.key if current else None)
        options = [discord.SelectOption(
            label=a.name[:100], value=a.key, default=a.key == shown_key,
            description=render("pc_arch_option_desc", lang, core=render("pc_or", lang).join(a.core))[:100])
            for a in pulp_data.archetypes().values()]
        self.arch_select = discord.ui.Select(placeholder=label("pc_arch_ph", lang, 150), row=0, options=options[:25])
        self.arch_select.callback = self._on_pick  # type: ignore[assignment]
        self.add_item(self.arch_select)
        self.core_buttons: List[discord.ui.Button] = []
        if preview is not None:
            for c in preview.core:
                text = (label("pc_btn_take_arch", lang, 80, name=preview.name, core=c) if len(preview.core) == 1
                        else label("pc_btn_core", lang, 80, name=preview.name, core=c))
                b = discord.ui.Button(label=text, row=1, style=discord.ButtonStyle.success)
                b.callback = self._take(preview.key, c)  # type: ignore[assignment]
                self.core_buttons.append(b)
                self.add_item(b)
            return
        if reroll and core:
            b = discord.ui.Button(label=label("pc_btn_reroll_core", lang, 80, core=core), emoji="🎲", row=2,
                                  style=discord.ButtonStyle.primary)
            b.callback = self._reroll  # type: ignore[assignment]
            self.reroll_button = b
            self.add_item(b)
            keep = discord.ui.Button(label=label("pc_btn_keep_core", lang, 80, core=core, value=core_value), row=2,
                                     style=discord.ButtonStyle.secondary)
            keep.callback = self._goto("talents")  # type: ignore[assignment]
            self.keep_button = keep
            self.add_item(keep)
        elif current is not None and core:
            if missing:
                b = discord.ui.Button(label=label("pc_btn_roll_now", lang, 80), emoji="🎲", row=2,
                                      style=discord.ButtonStyle.primary)
                b.callback = self._roll  # type: ignore[assignment]
                self.roll_button = b
                self.add_item(b)
            else:
                b = discord.ui.Button(label=label("pc_btn_next_talents", lang, 80), emoji="▶️", row=2,
                                      style=discord.ButtonStyle.primary)
                b.callback = self._goto("talents")  # type: ignore[assignment]
                self.next_button = b
                self.add_item(b)

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "archetype", preview=self.arch_select.values[0])

    def _take(self, key: str, core: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.take(interaction, key, core)
        return cb

    async def take(self, interaction: discord.Interaction, key: str, core: str) -> None:
        lang = self.ctx.lang
        try:
            with get_conn(self.ctx.db_path) as conn:
                result = PulpService(conn).set_archetype(self.ctx.owner_id, self.investigator_id, key, core)
                names = skill_names(conn, lang)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        arch = pulp_data.archetype(result.archetype_key)
        content = render("pc_arch_saved", lang, name=arch.name if arch else key, core=result.core)
        if result.dropped:
            content += "\n" + render("pc_arch_dropped", lang,
                                     list=", ".join(f"{names.get(k, k)} {v}" for k, v in result.dropped))
        reroll = result.investigator.characteristics.get(result.core) is not None
        await self.show(interaction, "archetype", content=_clip(content, CONTENT_LIMIT), reroll=reroll)

    async def _reroll(self, interaction: discord.Interaction) -> None:
        """Lane B2 finding F3: roll just the core characteristic, with the core dice."""
        lang = self.ctx.lang
        try:
            with service(self.ctx) as svc:
                inv = svc.get(self.ctx.owner_id, self.investigator_id, include_archived=False)
                if inv.status != STATUS_DRAFT:
                    raise InvalidState(Msg("not_draft"))
                if not inv.is_pulp or not inv.core_characteristic:
                    raise InvalidState(Msg("archetype_required"))
                core = inv.core_characteristic
                old = inv.characteristics.get(core)
                new = generation.roll_characteristic(core, make_rng(), ruleset=inv.ruleset, core=True)
                svc.set_characteristics(self.ctx.owner_id, inv.id, {core: new})
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        content = render("pc_rerolled_core", lang, core=core, formula=generation.CORE_FORMULA,
                         old="—" if old is None else old, new=new)
        await self.show(interaction, "talents", content=content)

    async def _roll(self, interaction: discord.Interaction) -> None:
        try:
            with service(self.ctx) as svc:
                inv = svc.roll_characteristics(self.ctx.owner_id, self.investigator_id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await self.show(interaction, "talents", content=rolled_text(inv, self.ctx.lang))


def rolled_text(inv: Investigator, lang: str) -> str:
    """What was rolled, with each characteristic's dice (docs/PULP.md 1.3, 1.5)."""
    core = inv.core_characteristic if inv.is_pulp else None
    f = generation.formulas(inv.ruleset, core)
    parts = []
    for key, formula in f.items():
        value = inv.luck if key == "LUCK" else inv.characteristics.get(key)
        name = "Luck" if key == "LUCK" else key
        tag = f" ({render('pc_core_tag', lang)})" if key == core else ""
        parts.append(f"**{name}** {value} = {formula}{tag}")
    return _clip(render("pc_rolled", lang, list=" · ".join(parts)), CONTENT_LIMIT)


# --- step: talents (docs/PULP.md 1.8, 1.9) -------------------------------------------------------

def _tables() -> List[Tuple[str, int]]:
    """(table key, its 1D4 roll), in the order of the 1D4."""
    return [(t["key"], int(t["d4"])) for t in sorted(pulp_data._raw("talents.json")["tables"], key=lambda t: t["d4"])]


def talents_step(r: R, confirm_random: bool = False) -> Tuple[discord.Embed, "TalentsStepView"]:
    e = _base_embed(r, "talents")
    inv = r.inv
    arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    n = talents_number(inv)
    chosen = creation_talents(r.svc.conn, inv.id)
    errors, warnings = pulp_rules.talent_problems(chosen, arch)
    lines = [r.t("pc_tal_intro", n=n), "", r.t("pc_tal_count", have=len(chosen), n=n)]
    if arch is not None and arch.required_talents:
        lines.append(r.t("pc_talent_required", list=_talent_names(arch.required_talents)))
    if arch is not None and arch.recommended_talents:
        lines.append(r.t("pc_talent_recommended", list=_talent_names(arch.recommended_talents)))
    if chosen:
        lines.append("")
        line_lang = "en" if r.lang == "both" else r.lang      # English data: no doubled lines
        for k in chosen:
            t = pulp_data.talent(k)
            lines.append("• " + render("pc_tal_line", line_lang, name=t.name if t else k,
                                       summary=t.summary if t else ""))
    else:
        lines.append(r.t("pc_tal_none"))
    if errors or warnings:
        lines += ["", r.t("pc_tal_problems")]
        lines += [f"❌ {r.t(m.code, **m.params)}" for m in errors] + [f"• {r.t(m.code, **m.params)}" for m in warnings]
    confirm = confirm_random and bool(chosen)
    if confirm:
        lines += ["", r.t("pc_random_confirm", list=_talent_names(chosen))]
    elif not errors:
        lines += ["", "**" + r.t("pc_btn_next_occupation") + "** ▶"]
    e.description = _clip("\n".join(lines), 4096)
    return e, TalentsStepView(r.ctx, inv.id, chosen, n, confirm)


class TalentsStepView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, chosen: List[str], n: int, confirm_random: bool = False):
        super().__init__(ctx, investigator_id, "talents")
        for item in self.nav_items:          # row 4 holds this step's own buttons
            self.remove_item(item)
        self.nav_items = []
        lang = ctx.lang
        self.chosen, self.n, self.confirm_random = list(chosen), n, confirm_random
        talents = pulp_data.talents().values()
        self.table_selects: Dict[str, discord.ui.Select] = {}
        for row, (table, _) in enumerate(_tables()):
            entries = sorted((t for t in talents if t.table == table), key=lambda t: t.roll)
            options = [discord.SelectOption(label=t.name[:100], value=t.key, description=_clip(t.summary, 100),
                                            default=t.key in self.chosen) for t in entries]
            sel = discord.ui.Select(
                placeholder=label("pc_tal_ph", lang, 150, table=render(f"pc_table_{table}", lang)), row=row,
                options=options[:25], min_values=0, max_values=max(1, min(len(options), n)))
            sel.callback = self._on_table(table)  # type: ignore[assignment]
            self.table_selects[table] = sel
            self.add_item(sel)
        rnd = discord.ui.Button(
            label=label("pc_btn_random_confirm" if confirm_random else "pc_btn_random", lang, 80), emoji="🎲", row=4,
            style=discord.ButtonStyle.danger if confirm_random else discord.ButtonStyle.secondary)
        rnd.callback = self._random  # type: ignore[assignment]
        self.random_button = rnd
        self.add_item(rnd)
        back = discord.ui.Button(label=label("pc_nav_archetype", lang, 80), emoji="◀️", row=4,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._goto("archetype")  # type: ignore[assignment]
        self.add_item(back)
        nxt = discord.ui.Button(label=label("pc_btn_next_occupation", lang, 80), emoji="▶️", row=4,
                                style=discord.ButtonStyle.primary)
        nxt.callback = self._goto("occupation")  # type: ignore[assignment]
        self.next_button = nxt
        self.add_item(nxt)
        sheet = discord.ui.Button(label=label("nav_sheet", lang, 80), emoji="📄", row=4,
                                  style=discord.ButtonStyle.secondary)
        sheet.callback = self._to_sheet  # type: ignore[assignment]
        self.add_item(sheet)

    def _on_table(self, table: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.save_table(interaction, table, list(self.table_selects[table].values))
        return cb

    async def save_table(self, interaction: discord.Interaction, table: str, picked: Sequence[str]) -> None:
        """The talents of one table become picked; the other tables' talents stay as they were."""
        keep = [k for k in self.chosen if pulp_data.talent(k) is None or pulp_data.talent(k).table != table]
        await self.save(interaction, keep + [k for k in picked if k not in keep])

    async def save(self, interaction: discord.Interaction, keys: Sequence[str], content: Optional[str] = None) -> None:
        lang = self.ctx.lang
        try:
            with get_conn(self.ctx.db_path) as conn:
                result = PulpService(conn).set_creation_talents(self.ctx.owner_id, self.investigator_id, list(keys),
                                                                allowed=self.n)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        saved = (render("pc_tal_saved", lang, list=_talent_names(result.talents)) if result.talents
                 else render("pc_tal_cleared", lang))
        await self.show(interaction, "talents", content=_clip((content + "\n" if content else "") + saved,
                                                             CONTENT_LIMIT))

    async def _random(self, interaction: discord.Interaction) -> None:
        if self.chosen and not self.confirm_random:
            await self.show(interaction, "talents", confirm_random=True)
            return
        lang = self.ctx.lang
        rolled = random_talents(self.n, make_rng())
        by_d4 = {d4: key for key, d4 in _tables()}
        lines = [render("pc_random_roll", lang, table_roll=x.table_roll,
                        table=render(f"pc_table_{by_d4[x.table_roll]}", lang), entry_roll=x.entry_roll,
                        name=pulp_data.talent(x.key).name) for x in rolled]
        await self.save(interaction, [x.key for x in rolled],
                        content=render("pc_random_done", lang, rolls="; ".join(lines)))


# --- allocation: archetype points (docs/PULP.md 1.13) --------------------------------------------

def archetype_points_screen(r: R, check, apage: int = 0, alloc_page: int = 0, mode: str = MODE_SET
                            ) -> Tuple[discord.Embed, "ArchetypePointsView"]:
    inv = r.inv
    if not inv.is_pulp:
        raise InvalidState(Msg("pulp_only"))
    arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    if arch is None:
        raise InvalidState(Msg("archetype_required"))
    keys = archetype_skill_keys(r.svc.conn, inv)
    pages = [keys[i:i + ALLOC_PAGE] for i in range(0, len(keys), ALLOC_PAGE)] or [[]]
    apage = min(max(0, apage), len(pages) - 1)
    arch_points = load_archetype_points(r.svc.conn, inv.id)
    points = load_points(r.svc.conn, inv.id)
    bases = skill_bases(r.svc.conn, inv)
    rows = {row.key: row for row in check.rows}
    e = _base_embed(r, "allocation")
    e.description = _clip(budget_line(check, r.lang, True, arch.name) + "\n\n" + r.t("pc_ap_intro", name=arch.name),
                          4096)
    lines = []
    values: Dict[str, Tuple[int, int]] = {}
    for k in pages[apage]:
        base = bases.get(k)
        occ, interest = points.get(k, (0, 0))
        a = arch_points.get(k, 0)
        total = rows[k].total if k in rows else (base or 0) + occ + interest + a
        lines.append(r.t("pc_ap_row", skill=r.names.get(k, k), base="?" if base is None else base, occ=occ,
                         int=interest, arch=a, total=total))
        values[k] = (0 if base is None else base, a)
    e.add_field(name=r.t("pc_ap_page_field", p=apage + 1, pages=len(pages))[:256],
                value=_clip("\n".join(lines) or "—", FIELD_LIMIT), inline=False)
    return e, ArchetypePointsView(r.ctx, inv.id, pages[apage], apage, len(pages), r.names, values,
                                  check.archetype_remaining, alloc_page, mode)


class ArchetypePointsView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, keys: List[str], apage: int, pages: int,
                 names: Dict[str, str], values: Dict[str, Tuple[int, int]], left: Optional[int],
                 alloc_page: int = 0, mode: str = MODE_SET):
        super().__init__(ctx, investigator_id, "allocation")
        lang = ctx.lang
        self.keys, self.apage, self.names, self.values, self.left = keys, apage, names, values, left
        self.alloc_page, self.mode = alloc_page, mode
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
                            page=self.alloc_page, mode=self.mode)
        return cb

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode)

    async def _edit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(ArchetypePointsModal(self))

    async def submit(self, interaction: discord.Interaction, proposals: Dict[str, Optional[int]],
                     parse_errors: List[Msg]) -> None:
        lang = self.ctx.lang
        with creation(self.ctx) as (_, svc):
            nbl = localized_names(svc.conn)
            names = skill_names(svc.conn, lang)
            if parse_errors:
                result = ArchetypeBatchResult([], list(parse_errors), 0, 0, 0, {})
            else:
                try:
                    _, result = svc.allocate_archetype(self.ctx.owner_id, self.investigator_id, proposals, MODE_SET)
                except ArchetypeRejected as e:
                    result = e.result
                except CharacterError as e:
                    await reply_error(interaction, e, self.ctx)
                    return
        await self.show(interaction, "allocation", screen="archetype", apage=self.apage, page=self.alloc_page,
                        mode=self.mode, content=archetype_result_text(result, names, lang, nbl))


class ArchetypePointsModal(OwnedModal):
    """Archetype points for the skills of one page (at most 5), saved as one atomic batch."""

    def __init__(self, parent: ArchetypePointsView):
        lang = parent.ctx.lang
        super().__init__(parent.ctx, label("pc_ap_modal", lang, 45, left="—" if parent.left is None else parent.left),
                         parent.investigator_id)
        self.parent = parent
        self.inputs: Dict[str, Tuple[discord.ui.TextInput, int]] = {}
        for key in parent.keys:
            base, current = parent.values.get(key, (0, 0))
            ti = _text(label("field_label", lang, 45, skill=parent.names.get(key, key), current=current, base=base),
                       current, max_length=3, placeholder=label("pc_ap_ph", lang, 100))
            self.inputs[key] = (ti, current)
            self.add_item(ti)

    def proposals(self) -> Tuple[Dict[str, Optional[int]], List[Msg]]:
        out: Dict[str, Optional[int]] = {}
        errors: List[Msg] = []
        for key, (ti, current) in self.inputs.items():
            try:
                value = parse_points(ti.value, MODE_SET, current)
            except ValueError as e:
                errors.append(Msg("batch_bad_number", {}, skill=key, text=str(e)))
                continue
            if value is not None:
                out[key] = value
        return out, errors

    async def on_submit(self, interaction: discord.Interaction) -> None:
        proposals, errors = self.proposals()
        await self.parent.submit(interaction, proposals, errors)


# --- review: the hero summary --------------------------------------------------------------------

def hero_summary_field(r: R) -> dict:
    arch = pulp_data.archetype(r.inv.archetype_key) if r.inv.archetype_key else None
    arch_text = f"{arch.name} ({r.inv.core_characteristic})" if arch and r.inv.core_characteristic else "—"
    talents = _talent_names(creation_talents(r.svc.conn, r.inv.id)) or "—"
    return {"name": r.t("pc_review_hero"),
            "value": _clip(r.t("pc_review_hero_value", arch=arch_text, talents=talents), FIELD_LIMIT),
            "inline": False}


PULP_STEPS = {"archetype": archetype_step, "talents": talents_step}


# --- editor panels: Pulp options and the ruleset switch -----------------------------------------

def _hp_max_under(inv: Investigator, **changes) -> Optional[int]:
    """The model's own hit point maximum with a field changed (no rule computed here)."""
    return dataclasses.replace(inv, **changes).derived().hp_max


def render_options(ctx: Ctx, investigator_id: int, in_campaign: bool = False
                   ) -> Tuple[discord.Embed, "PulpOptionsView"]:
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
    if not inv.is_pulp:
        raise InvalidState(Msg("pulp_only"))
    lang = ctx.lang
    e = discord.Embed(title=f"{inv.name} — {render('pc_btn_options', lang)}"[:256], color=discord.Color.dark_gold())
    body = render("pc_options_body", lang, hp=hp_rule_text(inv, lang))
    if inv.status == STATUS_DRAFT:
        body += "\n\n" + render("pc_options_switch_note", lang)
    if in_campaign:
        body += "\n\n" + render("pc_options_campaign", lang)
    e.description = _clip(body, 4096)
    return e, PulpOptionsView(ctx, inv, in_campaign)


class PulpOptionsView(OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator, in_campaign: bool = False):
        super().__init__(ctx)
        lang = ctx.lang
        self.inv, self.in_campaign = inv, in_campaign
        low = discord.ui.Button(label=label("pc_btn_low_off" if inv.low_pulp_hp else "pc_btn_low_on", lang, 80),
                                emoji="❤️", row=0, style=discord.ButtonStyle.primary, disabled=in_campaign)
        low.callback = self._toggle_low  # type: ignore[assignment]
        self.low_button = low
        self.add_item(low)
        self.switch_button = None
        if inv.status == STATUS_DRAFT:
            sw = discord.ui.Button(label=label("pc_btn_switch_coc7e", lang, 80), row=0,
                                   style=discord.ButtonStyle.secondary)
            sw.callback = self._switch  # type: ignore[assignment]
            self.switch_button = sw
            self.add_item(sw)
        back = discord.ui.Button(label=label("nav_sheet", lang, 80), emoji="📄", row=1,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._back  # type: ignore[assignment]
        self.add_item(back)

    async def _toggle_low(self, interaction: discord.Interaction) -> None:
        try:
            with service(self.ctx) as svc:
                before = svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)
                if not before.is_pulp:
                    raise InvalidState(Msg("pulp_only"))
                after = svc.set_low_pulp_hp(self.ctx.owner_id, self.inv.id, not before.low_pulp_hp)
            embed, view = render_options(self.ctx, self.inv.id, self.in_campaign)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        old, new = before.derived().hp_max, after.derived().hp_max
        content = render("pc_low_done", self.ctx.lang, old="—" if old is None else old, new="—" if new is None else new)
        await interaction.response.edit_message(content=content, embed=embed, view=view)

    async def _switch(self, interaction: discord.Interaction) -> None:
        await show_ruleset(interaction, self.ctx, self.inv.id)

    async def _back(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.views import refresh_panel
        await refresh_panel(interaction, self.ctx, self.inv.id)


async def show_options(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                       in_campaign: bool = False) -> None:
    try:
        embed, view = render_options(ctx, investigator_id, in_campaign)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    await interaction.response.edit_message(content=None, embed=embed, view=view)


def render_ruleset(ctx: Ctx, investigator_id: int) -> Tuple[discord.Embed, "RulesetView"]:
    """The switch confirmation: what changes, with the hero's own numbers (docs/PULP.md 1.3-1.7)."""
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
    if inv.status != STATUS_DRAFT:
        raise InvalidState(Msg("ruleset_draft_only"))
    lang = ctx.lang
    target = COC7E if inv.is_pulp else PULP
    old_max, new_max = inv.derived().hp_max, _hp_max_under(inv, ruleset=target)
    e = discord.Embed(title=f"{inv.name} — {render('pc_btn_rules', lang, rules=rules_name(target, lang))}"[:256],
                      color=discord.Color.dark_gold())
    e.description = render("pc_ruleset_to_pulp" if target == PULP else "pc_ruleset_to_coc7e", lang, name=inv.name,
                           hp_old="—" if old_max is None else old_max, hp_new="—" if new_max is None else new_max,
                           luck_old=generation.formulas(inv.ruleset)["LUCK"],
                           luck_new=generation.formulas(target)["LUCK"],
                           luck="—" if inv.luck is None else inv.luck)[:4096]
    return e, RulesetView(ctx, inv, target)


class RulesetView(OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator, target: str):
        super().__init__(ctx)
        lang = ctx.lang
        self.inv, self.target = inv, target
        ok = discord.ui.Button(label=label("pc_btn_switch_pulp" if target == PULP else "pc_btn_switch_coc7e", lang, 80),
                               row=0, style=discord.ButtonStyle.danger)
        ok.callback = self._confirm  # type: ignore[assignment]
        self.confirm_button = ok
        self.add_item(ok)
        cancel = discord.ui.Button(label=label("btn_cancel", lang, 80), row=0, style=discord.ButtonStyle.secondary)
        cancel.callback = self._cancel  # type: ignore[assignment]
        self.cancel_button = cancel
        self.add_item(cancel)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.views import refresh_panel
        try:
            with service(self.ctx) as svc:
                inv = svc.set_ruleset(self.ctx.owner_id, self.inv.id, self.target)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await refresh_panel(interaction, self.ctx, inv.id,
                            content=render("pc_ruleset_done", self.ctx.lang, rules=rules_name(inv.ruleset, self.ctx.lang)))

    async def _cancel(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.views import refresh_panel
        await refresh_panel(interaction, self.ctx, self.inv.id, content=render("pc_cancelled", self.ctx.lang))


async def show_ruleset(interaction: discord.Interaction, ctx: Ctx, investigator_id: int) -> None:
    try:
        embed, view = render_ruleset(ctx, investigator_id)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    await interaction.response.edit_message(content=None, embed=embed, view=view)


# --- characteristic entry (docs/PULP.md 1.3, 1.5, 1.18) ------------------------------------------

def characteristic_input(inv: Investigator, key: str, lang: str) -> Tuple[str, str]:
    """(label, placeholder) of a Pulp hero's characteristic field: the Pulp dice and the quick-fire hint."""
    core = inv.core_characteristic
    formula = generation.formulas(inv.ruleset, core)[key]
    name = "Luck" if key == "LUCK" else key
    if key == core:
        return (label("pc_char_core_label", lang, 45, key=name, formula=formula),
                label("pc_quickfire_core", lang, 100, value=generation.QUICK_FIRE_CORE))
    text = label("pc_char_label", lang, 45, key=name, formula=formula)
    if key == "LUCK":
        return text, "0-99"
    others = ", ".join(str(v) for v in generation.QUICK_FIRE_OTHERS)
    return text, label("pc_quickfire_other", lang, 100, values=others)


__all__ = [
    "ArchetypePointsModal", "ArchetypePointsView", "ArchetypeStepView", "PULP_STEPS", "PulpOptionsView",
    "RulesetView", "TalentsStepView", "apply_pulp_nav", "archetype_points_screen", "archetype_step",
    "characteristic_input", "creation_talents", "hero_summary_field", "pulp_next_step", "render_options",
    "render_ruleset", "rolled_text", "show_options", "show_ruleset", "talents_number", "talents_step",
]
