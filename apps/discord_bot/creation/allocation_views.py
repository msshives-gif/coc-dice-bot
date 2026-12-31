"""Pool finders collect skills and names. Only the typed box previews a spend."""
from __future__ import annotations

import discord

from apps.discord_bot.creation import creation_display
from apps.discord_bot.creation.creation_views import base_embed
from apps.discord_bot.creation.points_box import box_keys, pool_code, pools_for
from apps.discord_bot.creation.package_decisions import PackageDecision
from apps.discord_bot.creation.points_views import overview
from apps.discord_bot.creation.skill_picker_views import PickerStep, add_picker, picker_status
from apps.discord_bot.creation.specialization_views import SpecNameView, merge_pending, spec_lines, spec_options
from cocbot import specializations as specs
from cocbot.campaigns import modern
from cocbot.characters.skill_bases import skill_bases
from cocbot.occupations.choices import all_skill_keys, load_points
from cocbot.occupations.rules import CTHULHU_MYTHOS
from cocbot.ui.skill_picker import build_search_index, picker_page
from engine.table import ticks
from engine.text import limits
from engine.text.i18n import label


def allocation_step(r, page=0, mode=None, picking=False, category=None, query="", ppage=0, screen="overview",
                    apage=0, naming=None, named=(), focus=None, named_specs=(), target=None, queue=()):
    """Keep issued package questions and the stable interest and archetype panel addresses readable."""
    check = r.svc.check_for(r.inv)
    if screen == "package":
        from apps.discord_bot.creation import experience_views
        if naming:
            return experience_views.naming_screen(r, check, naming, apage, page, mode, named, named_specs)
        return experience_views.package_screen(r, check, apage, page, mode, named=named, focus=focus,
                                               named_specs=named_specs, target=target)
    pool = "interest" if picking else screen
    if pool not in ("interest", "archetype") or pool not in pools_for(r.inv, check):
        return overview(r, check, page)

    state = dict(screen=pool, page=page, category=category, query=query, ppage=ppage,
                 named=tuple(named), named_specs=tuple(named_specs))
    embed = base_embed(r, "allocation")
    lines = [creation_display.balance(r, check), ""]
    if named:
        lines.append(r.t("find_ready", skills=", ".join(r.names.get(k, k) for k in named)))
    if naming:
        intro = "spec_intro_arch" if pool == "archetype" else "spec_intro_interest"
        lines.extend(spec_lines(r, naming, intro))
        view = FinderSpecView(r, naming, state, queue)
    else:
        conn = r.svc.conn
        if pool == "interest":
            offered = set(modern.offered(conn, r.inv, all_skill_keys(conn, r.inv.ruleset)))
            offered.update(specs.held(conn, r.inv.id))
            keys = [k for k in r.names if k != CTHULHU_MYTHOS and k in offered]
            lines.append(r.t("interest_pick_header"))
        else:
            keys = box_keys(r, check, pool)
            lines.append(r.t("find_arch_intro"))
        pp = picker_page(keys, build_search_index(conn), category, query, ppage)
        if status := picker_status(r, pp):
            lines.append(status)
        view = SkillFinderView(r, pp, state)
    embed.description = limits.fit("\n".join(lines), limits.DESCRIPTION)
    return embed, view


class Finder(PackageDecision):
    review_focus = False  # The box or Type is already primary on the 7e button row.

    def decision(self, state):
        self.named_specs = self.state["named_specs"]
        if self.named_specs:
            self.waiting = self

    async def selected(self, it, keys, pending, queue, *, typed=False):
        state = dict(self.state, named=tuple(dict.fromkeys(keys)), named_specs=pending)
        if queue:
            state.update(naming=queue[0], queue=queue[1:])
        elif not typed and pending == self.named_specs:
            return await self.box(it, state["screen"], state["named"], pending)
        # A new name needs a recoverable post before the box opens.
        await self.move(it, state, navigation=False, reuse=pending == self.named_specs)


class FinderSpecView(Finder, SpecNameView):
    def __init__(self, r, family, state, queue):
        super().__init__(r.ctx, r.inv.id, "allocation", family, spec_options(r, family))
        self.state, self.queue = state, queue
        self.add_back(self._back)

    async def _back(self, it):
        await self.move(it, dict(self.state), reuse=True)

    async def _turn(self, interaction, there):
        await self.move(interaction, dict(self.drawn[1], suggestion_page=there.page), reuse=True)

    async def use(self, interaction, key, points, pend, *, from_form=False):
        keys = (*self.state["named"], key)
        pending = merge_pending(self.state["named_specs"], pend, keys)
        await self.selected(interaction, keys, pending, self.queue,
                            typed=from_form)


class SkillFinderView(Finder, PickerStep):
    def __init__(self, r, pp, state):
        super().__init__(r.ctx, r.inv.id, "allocation")
        self.state = state
        extra = {}
        if state["screen"] == "interest":
            extra = {k: f"+{v}" for k, (_, v) in load_points(r.svc.conn, r.inv.id).items() if v}
        add_picker(self, pp, r.names, skill_bases(r.svc.conn, r.inv), r.lbl("picker_skill_ph_any", 120),
                   extra_desc=extra, many=ticks.Many(limits.OPTIONS))
        self.box_button = discord.ui.Button(label=label(pool_code("btn", state["screen"]), r.lang, 80),
                                            emoji="📝", row=2, style=discord.ButtonStyle.secondary)
        self.forward(self.box_button, bool(state.get("named_specs") or state.get("named")))
        self.box_button.callback = self._open
        self.add_item(self.box_button)
        self.back_button = discord.ui.Button(label=r.lbl("btn_back", 80), emoji="↩️", row=2)
        self.back_button.callback = self._back
        self.add_item(self.back_button)

    async def _open(self, it):
        await self.box(it, self.state["screen"], self.state["named"], self.state["named_specs"])

    async def _back(self, it):
        await self.leave(it, "allocation", page=self.state["page"])

    async def picker_navigate(self, interaction, category, query, page):
        await self.move(interaction, dict(self.state, category=category, query=query, ppage=page), reuse=True)

    async def picker_selected_many(self, interaction, keys):
        chosen = (*self.state["named"], *(k for k in keys if not specs.is_family(k)))
        families = tuple(k for k in keys if specs.is_family(k))
        await self.selected(interaction, chosen, self.state["named_specs"], families)
