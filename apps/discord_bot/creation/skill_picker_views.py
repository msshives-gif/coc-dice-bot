"""Skill menus, search and paging shared by occupation choices and personal interests."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.creation.creation_views import StepContext
from engine.discord import announcer
from apps.discord_bot.posts.panels import PANEL_TIMEOUT, Ctx
from engine.discord.screen_tags import tag_form
from engine.text.i18n import label, render
from cocbot.ui.skill_picker import PickerPage, group_label

OPTIONS_PER_PAGE = 25          # Discord select-menu limit


# --- shared skill picker ---------------------------------------------------------------------

class PickerMixin:
    """Adds category select, skill select, search and paging to a StepView.

    Subclasses implement ``picker_navigate(interaction, category, query, page)``
    and ``picker_selected(interaction, skill_key)``.
    """

    ctx: Ctx

    def add_picker(self, pp: PickerPage, names: Dict[str, str], bases: Dict[str, Optional[int]],
                   placeholder: str, current: Optional[str] = None,
                   extra_desc: Optional[Dict[str, str]] = None, nav_row: int = 2,
                   multi: Optional[Tuple[Sequence[str], int]] = None) -> None:
        """``multi=(selected keys, max)`` turns the skill menu into a multi-select (grouped choices)."""
        lang = self.ctx.lang
        self.picker = pp
        self.multi = multi
        if pp.available > OPTIONS_PER_PAGE and pp.categories:
            cat = discord.ui.Select(
                placeholder=label("picker_category_ph", lang, 150, n=pp.available), row=0,
                options=[discord.SelectOption(label=f"{group_label(g, lang)} ({n})"[:100], value=g,
                                              default=g == pp.category) for g, n in pp.categories[:25]])
            cat.callback = self._on_category  # type: ignore[assignment]
            self.category_select = cat
            self.add_item(cat)  # type: ignore[attr-defined]
        if pp.keys:
            ph = placeholder + (render("picker_page_suffix", lang, p=pp.page + 1, pages=pp.pages)
                                if pp.pages > 1 else "")
            opts = []
            for k in pp.keys:
                desc = render("picker_option_desc", lang, base=bases.get(k) if bases.get(k) is not None else "?")
                if extra_desc and extra_desc.get(k):
                    desc += f" · {extra_desc[k]}"
                chosen = (k in multi[0]) if multi else k == current
                opts.append(discord.SelectOption(label=names.get(k, k)[:100], value=k, description=desc[:100],
                                                 default=chosen))
            if multi:
                sel = discord.ui.Select(placeholder=ph[:150], row=1, options=opts, min_values=0,
                                        max_values=max(1, min(len(opts), multi[1])))
            else:
                sel = discord.ui.Select(placeholder=ph[:150], row=1, options=opts)
            sel.callback = self._on_skill  # type: ignore[assignment]
            self.skill_select = sel
            self.add_item(sel)  # type: ignore[attr-defined]
        search = discord.ui.Button(label=label("btn_search", lang, 80), emoji="🔎", row=nav_row,
                                   style=discord.ButtonStyle.secondary)
        search.callback = self._on_search  # type: ignore[assignment]
        self.add_item(search)  # type: ignore[attr-defined]
        if pp.mode in ("category", "search"):
            clear = discord.ui.Button(label=label("btn_all_categories", lang, 80), row=nav_row,
                                      style=discord.ButtonStyle.secondary)
            clear.callback = self._on_clear  # type: ignore[assignment]
            self.add_item(clear)  # type: ignore[attr-defined]
        if pp.pages > 1:
            for code, delta in (("btn_prev_page", -1), ("btn_next_page", 1)):
                b = discord.ui.Button(label=label(code, lang, 80), row=3, style=discord.ButtonStyle.secondary,
                                      disabled=not (0 <= pp.page + delta < pp.pages))
                b.callback = self._on_page(delta)  # type: ignore[assignment]
                self.add_item(b)  # type: ignore[attr-defined]

    async def _on_category(self, interaction: discord.Interaction) -> None:
        await self.picker_navigate(interaction, category=self.category_select.values[0], query="", page=0)

    async def _on_skill(self, interaction: discord.Interaction) -> None:
        if getattr(self, "multi", None):
            await self.picker_selected_many(interaction, list(self.skill_select.values))
            return
        await self.picker_selected(interaction, self.skill_select.values[0])

    async def _on_search(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(SkillSearchModal(self))

    async def _on_clear(self, interaction: discord.Interaction) -> None:
        await self.picker_navigate(interaction, category=None, query="", page=0)

    def _on_page(self, delta: int):
        async def cb(interaction: discord.Interaction) -> None:
            pp = self.picker
            await self.picker_navigate(interaction, category=pp.category, query=pp.query, page=pp.page + delta)
        return cb

    async def picker_navigate(self, interaction: discord.Interaction, category: Optional[str], query: str,
                              page: int) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    async def picker_selected(self, interaction: discord.Interaction, skill_key: str) -> None:  # pragma: no cover
        raise NotImplementedError

    async def picker_selected_many(self, interaction: discord.Interaction,
                                   keys: List[str]) -> None:  # pragma: no cover
        raise NotImplementedError


class SkillSearchModal(announcer.Modal):
    def __init__(self, parent: PickerMixin):
        lang = parent.ctx.lang
        super().__init__(title=label("picker_search_title", lang, 45), timeout=PANEL_TIMEOUT)
        tag_form(self, parent)
        self.parent = parent
        self.query_input = self.add_text(label("picker_search_label", lang, 45),
                                         getattr(parent.picker, "query", "") or None, required=True, max_length=40,
                                         placeholder=getattr(parent, "search_example", None) or
                                         label("survival_label", "zh" if lang == "zh" else "en", 100))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.picker_navigate(interaction, category=None, query=self.query_input.value.strip(), page=0)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


def picker_status(r: StepContext, pp: PickerPage) -> str:
    if pp.mode == "search":
        return r.t("picker_results", query=pp.query, n=pp.total) if pp.total else \
            r.t("picker_no_results", query=pp.query)
    if pp.mode == "category":
        return r.t("picker_category_shown", name=group_label(pp.category, r.lang), n=pp.total)
    if pp.mode == "categories":
        return r.t("picker_hint_categories")
    return ""
