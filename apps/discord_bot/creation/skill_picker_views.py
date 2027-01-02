"""Skill menus, search and paging shared by occupation choices and personal interests."""
from __future__ import annotations

from functools import partial

import discord

from apps.discord_bot.creation.creation_views import StepContext, StepView
from apps.discord_bot.posts.panels import PANEL_TIMEOUT
from cocbot.ui.skill_picker import PickerPage, group_label
from engine.discord import announcer, delivery, picker, pick_controls, pick_listing, tick_menu
from engine.errors import StaleScreen
from engine.discord.screen_tags import tag_form
from engine.text.i18n import label, render


class PickerStep(StepView):
    """Private transitions are claimed here. A shared card already has a dispatcher."""

    def __init__(self, ctx, investigator_id, step):
        super().__init__(ctx, investigator_id, step)
        self.renew()

    def renew(self):
        self.edition = tick_menu.Edition()
        self.private_control = partial(self._press, self.edition)

    async def _press(self, edition, it, callback, args, kwargs):
        reserved = getattr(it, "extras", {}).get("picker_claim") is edition
        if not reserved and not edition.claim():
            return await edition.old(it, self.ctx.db_path)
        try:
            self.compare_first()
            return await callback(*args, **kwargs)
        except StaleScreen as error:
            await self.on_error(it, error, None)
        finally:
            # If a save reached storage but neither send worked, the next press redraws at compare_first.
            if not reserved and not delivery.record(it).replaced:
                edition.claimed = False


def page_labels(lang):
    return tuple(label(code, lang, 80) for code in ("btn_prev_page", "btn_next_page"))


def position(lang, page, pages):
    return render("picker_page_suffix", lang, p=page, pages=pages) if pages > 1 else ""


def add_picker(view, pp, names, bases, placeholder, *, extra_desc=None, many=None):
    """The game supplies ranked matches, localized names, and the form's example."""
    lang = view.ctx.lang
    view.picker = pp
    categories = [(g, f"{group_label(g, lang)} ({n})", "") for g, n in pp.categories
                  if pp.available > pick_listing.PAGE]
    options = []
    for key in pp.keys:
        base = bases.get(key)
        desc = render("picker_option_desc", lang, base=base if base is not None else "?")
        if extra_desc and extra_desc.get(key):
            desc += f" · {extra_desc[key]}"
        options.append((key, names.get(key, key), desc))

    async def search(it):
        await it.response.send_modal(SkillSearchModal(view))

    async def move(it, there):
        await view.picker_navigate(it, category=there.category or None, query=there.words, page=there.page)

    category, entries = pick_controls.embedded(
        view, picker.Spot(category=pp.category or "", words=pp.query, page=pp.page),
        options, placeholder + position(lang, pp.page + 1, pp.pages),
        view.picker_selected_many if many else view.picker_selected, row=1,
        many=many, ticked=many.ticked if many else (), move=move, pages=pp.pages,
        labels=page_labels(lang), turns_row=3, categories=categories,
        category_title=label("picker_category_ph", lang, 150, n=pp.available),
        search=search, search_label=label("btn_search", lang, 80), clear_label=label("btn_all_categories", lang, 80))
    if category:
        view.category_select = category
    if entries:
        view.skill_select = entries


class SkillSearchModal(announcer.Modal):
    def __init__(self, parent):
        lang = parent.ctx.lang
        super().__init__(title=label("picker_search_title", lang, 45), timeout=PANEL_TIMEOUT)
        tag_form(self, parent)
        self.parent = parent
        self.query_input = self.add_text(label("picker_search_label", lang, 45),
                                         getattr(parent.picker, "query", "") or None, required=True, max_length=40,
                                         placeholder=getattr(parent, "search_example", None) or
                                         label("survival_label", "zh" if lang == "zh" else "en", 100))
        self.query_input.custom_id = "again:search"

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
