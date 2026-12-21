""""Pick from the list" on the weapons page (cocbot.weapon_list; docs/ROLLS.md section 13).

Browse by kind or search by name, see a card of what will be filled in, then add it: the weapon goes on the sheet
with every field filled, and the weapons page is drawn again with it selected (Edit changes any field). The
hand-typed form (Add weapon) stays as it was.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from apps.discord_bot import announcer
import discord

from apps.discord_bot.panels import Ctx, reply_error, service
from apps.discord_bot.views import OwnedView
from cocbot import weapon_list as WL
from cocbot.characters import sheet_rest as sr
from cocbot.campaigns.modern import modern_on
from cocbot.pulp.one_tx import one_tx
from cocbot.characters.models import Investigator
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, render, skill_names


def _name(entry: dict, lang: str) -> str:
    return entry["zh"] if lang == "zh" else entry["en"]


def _book_pages(pages: str, lang: str) -> str:
    out = []
    for p in pages.split():
        out.append(render("sw_d_book_k" if p.startswith("K") else "sw_d_book_p", lang, page=p[1:]))
    return " · ".join(out)


def _each(lang: str, build) -> str:
    """build(l) in the reader's language; for "both" the English text, then the Chinese one."""
    if lang == "both":
        return "\n".join((build("en"), build("zh")))
    return build(lang)


def card_text(conn, entry: dict, ruleset: Optional[str], lang: str) -> str:
    """What adding the weapon fills in, in the reader's language."""
    if lang == "both":
        return _each(lang, lambda l: card_text(conn, entry, ruleset, l))
    v = WL.values(entry, ruleset)
    era = render("fx17b2_modern_era", lang) if v["era"] == "modern" else v["era"]
    other = v["en"] if lang == "zh" else v["zh"]
    lines = [render("sw_d_card_head", lang, name=_name(v, lang), other=other, kind=render(f"sw_d_kind_{v['kind']}", lang),
                    skill=skill_names(conn, lang).get(v["skill"], v["skill"])),
             render("sw_d_card_fields", lang, damage=v["damage"], range=v["range"], attacks=v["attacks"],
                    ammo=v["ammo"] or "—", malf=v["malfunction"] if v["malfunction"] is not None else "—"),
             render("sw_d_card_rules", lang, imp=render("cb_yes" if v["impales"] == "yes" else "cb_no", lang),
                    db=render(f"sw_d_card_db_{v['db']}", lang)),
             *([render("b16c2_card_single_use", lang)] if v["id"] == "shuriken" else []),
             render("sw_d_card_source", lang, books=_book_pages(v["pages"], lang), era=era)
             + (" · " + render("sw_d_card_rare", lang) if v.get("rare") else ""),
             price_line(entry, ruleset, lang)]
    if v.get("single_use") and v["id"] not in ("shuriken", "law"):
        lines.append(render("fx18u_consumed", lang))
    lines.extend(WL.conditions(v, lang))
    if v.get("magazines"):
        lines.append(render("fx17b2_mags", lang, sizes="/".join(map(str, v["magazines"]))))
    if v["ammo"].isdigit() and int(v["ammo"]) > sr.CAPACITY_MAX:
        lines.append(render("fx17b2_hand_count", lang, max=sr.CAPACITY_MAX))
    if entry.get("k"):                                   # the books differ: whose values these are, and where
        pages = entry.get("pages", "").split()
        own = next((p for p in pages if p.startswith("P" if ruleset == "pulp" else "K")), None)
        other = next((p for p in pages if p != own), None)
        if own is not None and other is not None:
            lines.append(render("fx13c_card_values", lang, book=_book_pages(own, lang), other=_book_pages(other, lang),
                                rules=render("fx13c_rules_pulp" if ruleset == "pulp" else "fx13c_rules_7e", lang)))
    lines.append(render("sw_d_card_editable", lang))
    return "\n".join(lines)


def price_line(entry: dict, ruleset: Optional[str], lang: str) -> str:
    """The price in the reader's book (Pulp Cthulhu's 1930s price for a Pulp hero, the Keeper
    Rulebook's 1920s price for a standard 7e investigator), or that its table gives none. Not written to the sheet."""
    pulp = ruleset == "pulp" and entry["era"] != "modern"
    own = next((p for p in entry.get("pages", "").split() if p.startswith("P" if pulp else "K")), None)
    book = _book_pages(own, lang) if own else render("b14d_book_p" if pulp else "b14d_book_k", lang)
    era = "1930s" if pulp else "1920s"
    if not pulp and entry.get("price_k_era"):       # a one-figure price of a later era (K p. 403)
        era = render(f"fx14l_era_{entry['price_k_era']}", lang)
    if entry["era"] == "modern":
        era = render("fx17b2_modern_era", lang)
    rules = render("fx13c_rules_pulp" if ruleset == "pulp" else "fx13c_rules_7e", lang)
    shown = WL.price(entry, ruleset)
    if shown is None:
        return render("b14d_card_no_price", lang, era=era, book=book, rules=rules)
    return render("b14d_card_price", lang, price=shown, era=era, book=book, rules=rules)


def _option(entry: dict, lang: str, ruleset: Optional[str] = None) -> discord.SelectOption:
    v = WL.values(entry, ruleset)                       # the viewer's book's values, as the card shows them
    desc = f"{v['damage']} · {v['range']} · {v['attacks']}"
    if entry.get("rare"):
        desc += " · " + render("sw_d_card_rare", lang)
    return discord.SelectOption(label=_name(entry, lang)[:100], value=entry["id"], description=desc[:100])


def render_list(ctx: Ctx, investigator_id: int, kind: Optional[str] = None, query: Optional[str] = None,
                picked: Optional[str] = None) -> Tuple[discord.Embed, "WeaponListView"]:
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
        found: List[dict] = WL.search(query) if query else (WL.of_kind(kind) if kind else [])
        modern = modern_on(svc.conn, inv)
        raw = found
        found = WL.available(raw, modern, inv.ruleset)
        entry = WL.get(picked) if picked else None
        if entry:
            WL.require(entry, modern, inv.ruleset)
        if entry is not None:
            desc = card_text(svc.conn, entry, inv.ruleset, ctx.lang)
        elif query and raw and not found:
            desc = render("fx17b2_modern", ctx.lang)
        elif query and not found:
            desc = render("sw_d_list_none", ctx.lang, query=query[:60])
        elif query:
            desc = _each(ctx.lang, lambda l: render("sw_d_list_found", l, n=len(found), query=query[:60]) + (
                " " + render("sw_d_list_first", l, n=WL.RESULTS_MAX) if len(found) > WL.RESULTS_MAX else ""))
        elif kind:
            desc = _each(ctx.lang, lambda l: render("sw_d_list_kind", l, n=len(found),
                                                    kind=render(f"sw_d_kind_{kind}", l)))
        else:
            desc = render("sw_d_list_start", ctx.lang, n=len(WL.available(WL.weapons(), modern, inv.ruleset)))
    e = discord.Embed(title=label("sw_d_list_title", ctx.lang, 256, name=inv.name), description=desc[:4096],
                      color=discord.Color.dark_teal())
    e.set_footer(text=render("sw_d_list_footer", ctx.lang))
    from apps.discord_bot.screen_tags import tag
    return e, tag(WeaponListView(ctx, inv, kind, query, found, picked), "catalogue", inv.id)


class WeaponListView(OwnedView):
    """The kinds, the weapons found, and Search / Add to sheet / Back (to the weapons page)."""

    def __init__(self, ctx: Ctx, inv: Investigator, kind: Optional[str], query: Optional[str], found: List[dict],
                 picked: Optional[str]):
        super().__init__(ctx)
        self.inv, self.rev, self.kind, self.query, self.picked = inv, inv.rev, kind, query, picked
        lang = ctx.lang
        self.kind_select = discord.ui.Select(
            placeholder=label("sw_d_pick_kind", lang, 150), row=0,
            options=[discord.SelectOption(label=label(f"sw_d_kind_{k}", lang, 100), value=k, default=k == kind)
                     for k in WL.kinds()])
        self.kind_select.callback = self._kind  # type: ignore[assignment]
        self.add_item(self.kind_select)
        self.weapon_select = None
        if found:
            self.weapon_select = discord.ui.Select(
                placeholder=label("sw_d_pick_weapon", lang, 150), row=1,
                options=[_option(w, lang, inv.ruleset) for w in found[:WL.RESULTS_MAX]])
            for o in self.weapon_select.options:
                o.default = o.value == picked
            self.weapon_select.callback = self._weapon  # type: ignore[assignment]
            self.add_item(self.weapon_select)
        self.search_button = discord.ui.Button(label=label("sw_d_btn_search", lang, 80), emoji="🔎", row=2,
                                               style=discord.ButtonStyle.primary)
        self.search_button.callback = self._search  # type: ignore[assignment]
        self.add_button = discord.ui.Button(label=label("sw_d_btn_add", lang, 80), emoji="✅", row=2,
                                            style=discord.ButtonStyle.success, disabled=picked is None)
        self.add_button.callback = self._add  # type: ignore[assignment]
        self.back_button = discord.ui.Button(label=label("b1_btn_back", lang, 80), emoji="⬅️", row=2,
                                             style=discord.ButtonStyle.secondary)
        self.back_button.callback = self._back  # type: ignore[assignment]
        for b in (self.search_button, self.add_button, self.back_button):
            self.add_item(b)

    def redraw(self):
        return render_list(self.ctx, self.inv.id, self.kind, self.query, self.picked)

    async def _show(self, interaction: discord.Interaction, **kw) -> None:
        try:
            embed, view = render_list(self.ctx, self.inv.id, **kw)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await interaction.response.edit_message(content=None, embed=embed, view=view)

    async def _kind(self, interaction: discord.Interaction) -> None:
        await self._show(interaction, kind=self.kind_select.values[0])

    async def _weapon(self, interaction: discord.Interaction) -> None:
        await self._show(interaction, kind=self.kind, query=self.query, picked=self.weapon_select.values[0])

    async def _search(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(SearchModal(self))

    async def _add(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet_rest_views import render_weapons
        entry = WL.get(self.picked) if self.picked else None
        if entry is None:
            await interaction.response.send_message(render("sw_d_list_gone", self.ctx.lang), ephemeral=True)
            return
        try:
            with get_conn(self.ctx.db_path) as db, one_tx(db) as conn:
                from cocbot.db import repo_investigators
                inv = repo_investigators.get(conn, self.inv.id)
                WL.require(entry, modern_on(conn, inv), getattr(inv, "ruleset", None))
                weapon = sr.SheetRestService(conn).add_weapon(
                    self.ctx.owner_id, self.inv.id, expect_rev=self.rev,
                    **WL.sheet_fields(entry, inv.ruleset if inv is not None else None, self.ctx.lang))
            embed, view = render_weapons(self.ctx, self.inv.id, weapon.id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        text = render("sw_d_list_added", self.ctx.lang, name=weapon.name)
        if weapon.skill_key == "throw" and (weapon.ammo_capacity or 0) > 1:
            text += "\n" + render("fx18p_carried", self.ctx.lang)
        await interaction.response.edit_message(content=text, embed=embed, view=view)

    async def _back(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet_rest_views import render_weapons
        embed, view = render_weapons(self.ctx, self.inv.id)
        await interaction.response.edit_message(content=None, embed=embed, view=view)


class SearchModal(announcer.Modal):
    """A name, or part of one, in English or Chinese."""

    def __init__(self, parent: WeaponListView):
        super().__init__(title=label("sw_d_search_title", parent.ctx.lang, 45))
        from apps.discord_bot.screen_tags import tag_form
        tag_form(self, parent)
        self.parent = parent
        self.text_input = self.add_text(label("sw_d_search_label", parent.ctx.lang, 45), required=True, max_length=60,
                                        placeholder=label("sw_d_search_ph", parent.ctx.lang, 100))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent._show(interaction, query=str(self.text_input.value or "").strip())


__all__ = ["SearchModal", "WeaponListView", "card_text", "render_list"]
