"""The sheet editor's other pages in Discord: Backstory and Story & gear with their forms. What
the pages show is apps/discord_bot/sheet/sheet_view.py's, drawn as the shared sheet draws it; reading them
(/character view, the Keeper's sheet) is the shared sheet's (engine/discord/sheets.py).

Nothing here changes HP, MP, Sanity or Luck, so a participant edits all of it from any channel.
"""
from __future__ import annotations

from engine.discord.screen_tags import tag
from engine.discord.sheet_page import card

from typing import Dict, Optional, Tuple

from engine.discord import replies, sections, sheets
import discord

from apps.discord_bot.posts.panels import Ctx, service, OwnedModal, OwnedView
from apps.discord_bot.sheet.editor_views import render_panel
from apps.discord_bot.sheet import weapon_list_views
from apps.discord_bot.sheet.sheet_view import LABEL_MAX, TABS as PAGES, story_page
from cocbot.characters import sheet_edit, sheet_values
from cocbot.characters.models import STATUS_DRAFT, Investigator
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import label, render, Msg
from cocbot.sheet.sections import key_loss_reminded


# --- editing (the sheet editor's Story & gear button) ---------------------------------------------------------------

def render_story(ctx: Ctx, investigator_id: int, page: str = "backstory") -> Tuple[discord.Embed, "StoryView"]:
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
        shown = story_page(svc.conn, inv, page, ctx.lang)
    return card(shown, shown.lines), tag(StoryView(ctx, inv, page), page, inv.id)


async def open_story(interaction: discord.Interaction, ctx: Ctx, investigator_id: int, page: str = "backstory") -> None:
    try:
        embed, view = render_story(ctx, investigator_id, page)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.edit_message(content=None, embed=embed, view=view)


def _button(ctx: Ctx, code: str, row: int, emoji: Optional[str] = None, disabled: bool = False,
            style=discord.ButtonStyle.secondary) -> discord.ui.Button:
    return discord.ui.Button(label=label(code, ctx.lang, LABEL_MAX), row=row, emoji=emoji, disabled=disabled,
                             style=style)


class StoryView(OwnedView):
    """The Backstory and Story & gear pages with their editors; Sheet goes back to the sheet editor."""

    def __init__(self, ctx: Ctx, inv: Investigator, page: str = "backstory"):
        super().__init__(ctx)
        self.inv, self.rev, self.page = inv, inv.rev, page
        for key, code, emoji in PAGES:
            b = _button(ctx, code, 0, emoji, disabled=key == page,
                        style=discord.ButtonStyle.primary if key == page else discord.ButtonStyle.secondary)
            b.callback = self._page(key)  # type: ignore[assignment]
            self.add_item(b)
        if page == "backstory":
            for i, _ in enumerate(sheet_edit.BACKSTORY_FORMS):
                b = _button(ctx, f"b1_btn_form_{i}", 1, style=discord.ButtonStyle.primary)
                b.callback = self._form(lambda fresh, i=i: BackstoryModal(ctx, fresh, i))  # type: ignore[assignment]
                self.add_item(b)
            self._add_key_select(ctx, inv)
        else:
            for code, emoji, row, make in (
                    ("b1_btn_my_story", "📝", 1, lambda fresh: TextModal(ctx, fresh, "story")),
                    ("section_gear", "🎒", 1, None),
                    ("b1_btn_look", "🖼️", 2, lambda fresh: LookModal(ctx, fresh)),
                    ("b1_btn_money", "💰", 2, lambda fresh: MoneyModal(ctx, fresh))):
                b = _button(ctx, code, row, emoji, style=discord.ButtonStyle.primary)
                b.callback = self._form(make) if make else self._gear  # type: ignore[assignment]
                self.add_item(b)
            weapons = _button(ctx, "b1_btn_weapons", 1, "🔫", style=discord.ButtonStyle.primary)
            weapons.callback = self._weapons  # type: ignore[assignment]
            self.add_item(weapons)

    def _add_key_select(self, ctx: Ctx, inv: Investigator) -> None:
        """The key connection, one of the filled boxes (Keeper Rulebook p. 45); listed once a box is filled."""
        with get_conn(ctx.db_path) as conn:
            rest = sheet_values.load(conn, inv.id)
        filled = [k for k in sheet_values.BACKSTORY_KEYS if rest.backstory.get(k)]
        if not filled:
            return
        opts = [discord.SelectOption(label=label(f"b1_box_{k}", ctx.lang, 100), value=k, emoji="⭐",
                                     default=k == rest.key_connection) for k in filled]
        opts.append(discord.SelectOption(label=label("sw_p_key_none", ctx.lang, 100), value="none",
                                         default=rest.key_connection is None))
        self.key_select = discord.ui.Select(placeholder=label("sw_p_key_ph", ctx.lang, 150), row=2, options=opts)
        self.key_select.callback = self._on_key  # type: ignore[assignment]
        self.add_item(self.key_select)

    async def _on_key(self, interaction: discord.Interaction) -> None:
        value = self.key_select.values[0]
        box = None if value == "none" else value
        try:
            with get_conn(self.ctx.db_path) as conn:
                had = sheet_values.load(conn, self.inv.id).key_connection
                sheet_edit.SheetRestService(conn).set_key_connection(self.ctx.owner_id, self.inv.id, box, expect_rev=self.rev)
                # a mark taken off a finished investigator in a campaign may be a loss in play
                remind = box is None and had is not None and key_loss_reminded(conn, self.inv.id)
                # a new mark on a standard 7e investigator in play: how the book replaces a lost one
                new_key = box is not None and had is None and self.inv.ruleset != "pulp" \
                    and key_loss_reminded(conn, self.inv.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        content = render("kp_applied", self.ctx.lang)
        if remind:
            content += "\n" + render("cs_p_key_lost_play", self.ctx.lang)
        if new_key:
            content += "\n" + render("b14d_key_new_7e", self.ctx.lang)
        embed, view = render_story(self.ctx, self.inv.id, self.page)
        await interaction.response.edit_message(content=content, embed=embed, view=view)

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        return render_story(self.ctx, self.inv.id, self.page)

    def _fresh(self) -> Investigator:
        with service(self.ctx) as svc:
            return svc.get(self.ctx.owner_id, self.inv.id)

    def _page(self, page: str):
        async def go(interaction: discord.Interaction) -> None:
            if page == "sheet":
                embed, view = render_panel(self.ctx, self.inv.id)
            else:
                embed, view = render_story(self.ctx, self.inv.id, page)
            await interaction.response.edit_message(content=None, embed=embed, view=view)
        return go

    def _form(self, make):
        async def open_form(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(make(self._fresh()))
        return open_form

    async def _weapons(self, interaction):
        if not await sheets._allowed(interaction, self.ctx.owner_id, self.ctx.channel_id):
            return
        await sheets.show(interaction, self.inv.id, key="rows", place=weapon_list_views.PLACE)

    async def _gear(self, interaction):
        if not await sheets._allowed(interaction, self.ctx.owner_id, self.ctx.channel_id):
            return
        await sheets.show(interaction, self.inv.id, key="rows", place=sheets.Place("story", "gear"))


async def _story(interaction, *, character, **_):
    await open_story(interaction, weapon_list_views.context(interaction), character, "story")


sections.link("story", _story)


class RestModal(OwnedModal):
    """A form of the rest of the sheet: saved through SheetRestService, then the page it was opened from is drawn
    again in place. An out-of-date form is redrawn by OwnedModal.on_error (StaleScreen)."""

    page = "backstory"

    def __init__(self, ctx: Ctx, title: str, inv: Investigator):
        super().__init__(ctx, title[:45], inv.id, rev=inv.rev)

    def save(self, svc: sheet_edit.SheetRestService) -> None:          # pragma: no cover - overridden
        raise NotImplementedError

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        return render_story(self.ctx, self.investigator_id, self.page)    # type: ignore[arg-type]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.compare_first()
        self.notice: Optional[str] = None
        try:
            with get_conn(self.ctx.db_path) as conn:
                self.save(sheet_edit.SheetRestService(conn))
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        embed, view = self.redraw()
        await interaction.response.edit_message(content=self.notice, embed=embed, view=view)


class BackstoryModal(RestModal):
    page = "backstory"

    def __init__(self, ctx: Ctx, inv: Investigator, form: int):
        super().__init__(ctx, render("b1_form_backstory", ctx.lang, name=inv.name), inv)
        with get_conn(ctx.db_path) as conn:
            boxes = sheet_values.load(conn, inv.id).backstory
        self.inputs: Dict[str, discord.ui.TextInput] = {}
        for key in sheet_edit.BACKSTORY_FORMS[form]:
            ti = self.add_text(label(f"b1_box_{key}", ctx.lang, 45), boxes.get(key), max_length=sheet_edit.BOX_MAX,
                               style=discord.TextStyle.paragraph)
            self.inputs[key] = ti

    def save(self, svc: sheet_edit.SheetRestService) -> None:
        svc.set_backstory(self.ctx.owner_id, self.investigator_id, {k: ti.value for k, ti in self.inputs.items()},
                          expect_rev=self.rev)
        if svc.key_emptied:                 # the emptied box held the mark: it is cleared
            lines = [render("cs_p_key_emptied", self.ctx.lang, box=label(f"b1_box_{svc.key_emptied}", self.ctx.lang, 100))]
            if key_loss_reminded(svc.conn, self.investigator_id):
                lines.append(render("cs_p_key_lost_play", self.ctx.lang))
            self.notice = "\n".join(lines)


class TextModal(RestModal):
    """"My story" or the gear list: one paragraph each."""

    page = "story"

    def __init__(self, ctx: Ctx, inv: Investigator, what: str):
        code, cap = ("b1_form_story", sheet_edit.STORY_MAX) if what == "story" else ("b1_form_gear", sheet_edit.GEAR_MAX)
        super().__init__(ctx, render(code, ctx.lang, name=inv.name), inv)
        self.what = what
        with get_conn(ctx.db_path) as conn:
            rest = sheet_values.load(conn, inv.id)
        current = rest.my_story if what == "story" else rest.gear
        self.text_input = self.add_text(label("b1_story" if what == "story" else "b1_gear", ctx.lang, 45), current,
                                        max_length=cap, style=discord.TextStyle.paragraph)

    def save(self, svc: sheet_edit.SheetRestService) -> None:
        writer = svc.set_story if self.what == "story" else svc.set_gear
        writer(self.ctx.owner_id, self.investigator_id, self.text_input.value, expect_rev=self.rev)


class LookModal(RestModal):
    page = "story"

    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, render("b1_form_look", ctx.lang, name=inv.name), inv)
        with get_conn(ctx.db_path) as conn:
            rest = sheet_values.load(conn, inv.id)
        self.portrait_input = self.add_text(label("b1_portrait_label", ctx.lang, 45), rest.portrait_url,
                                            max_length=sheet_edit.URL_MAX)
        self.pronouns_input = self.add_text(label("b1_pronouns", ctx.lang, 45), inv.pronouns,
                                            max_length=sheet_edit.PRONOUNS_MAX)
        # starting Luck, set at Finish; a draft gets it then, so its form does not ask
        self.luck_input = None
        if inv.status != STATUS_DRAFT:
            self.luck_input = self.add_text(label("lp2_luck_label", ctx.lang, 45), inv.luck_starting, max_length=2,
                                            placeholder=label("lp2_luck_ph", ctx.lang, 100, luck=inv.luck))

    def save(self, svc: sheet_edit.SheetRestService) -> None:
        extra = {} if self.luck_input is None else {"luck_starting": self.luck_input.value}
        svc.set_look(self.ctx.owner_id, self.investigator_id, self.portrait_input.value, self.pronouns_input.value,
                     expect_rev=self.rev, **extra)


class MoneyModal(RestModal):
    page = "story"

    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, render("b1_form_money", ctx.lang, name=inv.name), inv)
        with get_conn(ctx.db_path) as conn:
            rest = sheet_values.load(conn, inv.id)
            m = sheet_values.money_for(sheet_values.credit_rating(conn, inv))
        self.cash_input = self.add_text(label("b1_cash_label", ctx.lang, 45), rest.cash, max_length=sheet_edit.MONEY_MAX,
                                        placeholder=m.cash)
        self.assets_input = self.add_text(label("b1_assets_label", ctx.lang, 45), rest.assets, max_length=sheet_edit.MONEY_MAX,
                                          placeholder=m.assets or render("b1_money_none", ctx.lang))

    def save(self, svc: sheet_edit.SheetRestService) -> None:
        svc.set_money(self.ctx.owner_id, self.investigator_id, self.cash_input.value, self.assets_input.value,
                      expect_rev=self.rev)


__all__ = ["StoryView", "open_story", "render_story", "BackstoryModal", "PAGES", "TextModal"]
