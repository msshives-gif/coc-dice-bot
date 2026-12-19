"""Lane B1: the rest of the sheet in Discord: the pages (Sheet, Backstory, Story & gear), their editors and the
weapon list. The sheet's first page gains money, the first three weapons, the fellow investigators and the portrait
(add_main_parts); the other two pages hold what does not fit beside the skills (cocbot.ui.sheet_rest_text).

Nothing here changes HP, MP, Sanity or Luck, so a participant edits all of it from any channel.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

import discord

from apps.discord_bot.views import (PANEL_TIMEOUT, Ctx, OwnedModal, OwnedView, _text, render_panel, reply_error,
                                    service)
from cocbot.characters import sheet_rest as sr
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, render
from cocbot.ui import sheet_rest_text as txt

PAGES = (("sheet", "b1_btn_sheet", "📄"), ("backstory", "b1_btn_backstory", "📖"), ("story", "b1_btn_story", "🎒"))
LABEL_MAX = 20


# --- what the pages show ---------------------------------------------------------------------------------------

def _names(conn, keys, lang: str) -> Dict[str, str]:
    from cocbot.i18n import skill_names
    from cocbot.specializations import names_for
    names = skill_names(conn, lang)
    names.update(names_for(conn, list(keys), lang))
    return names


def weapon_texts(conn, inv: Investigator, rest: sr.SheetRest, lang: str) -> List[str]:
    keys = [w.skill_key for w in rest.weapons]
    return txt.weapon_lines(rest, _names(conn, keys, lang), sr.skill_values(conn, inv, keys), lang)


def _add_fitting(embed: discord.Embed, fields, lang: str) -> None:
    """Add fields while the embed stays within Discord's total; past that, one line saying where the rest is."""
    for name, value in fields:
        if not txt.fits(len(embed), (name, value or "—")):
            note = (label("b1_more_title", lang, 256), render("b1_more_pages", lang))
            if txt.fits(len(embed), note):
                embed.add_field(name=note[0], value=note[1], inline=False)
            return
        embed.add_field(name=name, value=value or "—", inline=False)


def add_main_parts(conn, embed: discord.Embed, inv: Investigator, lang: str) -> discord.Embed:
    """The sheet's first page: money, the first weapons, the fellow investigators, and the portrait."""
    rest = sr.load(conn, inv.id)
    from cocbot.ui.experience_text import sheet_fields         # lane X: the experience package and its note
    _add_fitting(embed, [*sheet_fields(conn, inv, lang),
                         *txt.main_fields(inv, rest, sr.credit_rating(conn, inv), weapon_texts(conn, inv, rest, lang),
                                          sr.fellows(conn, inv.id), lang)], lang)
    if rest.portrait_url:
        embed.set_thumbnail(url=rest.portrait_url)
    return embed


def page_embed(conn, inv: Investigator, page: str, lang: str) -> discord.Embed:
    """The Backstory or the Story & gear page."""
    rest = sr.load(conn, inv.id)
    if page == "backstory":
        title, desc, fields, footer = txt.backstory_page(inv, rest, lang)
    else:
        title, desc, fields, footer = txt.story_page(inv, rest, weapon_texts(conn, inv, rest, lang), lang)
    e = discord.Embed(title=title, description=desc, color=discord.Color.dark_teal())
    e.set_footer(text=footer)
    for name, value in fields:
        if not txt.fits(len(e), (name, value)):
            cut = (label("b1_more_title", lang, 256), render("b1_cut", lang))
            if txt.fits(len(e), cut):
                e.add_field(name=cut[0], value=cut[1], inline=False)
            break
        e.add_field(name=name, value=value, inline=False)
    if rest.portrait_url:
        e.set_thumbnail(url=rest.portrait_url)
    return e


def weapons_embed(conn, inv: Investigator, lang: str) -> discord.Embed:
    rest = sr.load(conn, inv.id)
    lines = weapon_texts(conn, inv, rest, lang)
    desc = "\n".join(f"{i}. {line}" for i, line in enumerate(lines, 1)) or render("b1_weapons_none", lang)
    desc = render("cb_sheet_armour_line", lang, armour="—" if rest.armour is None else rest.armour) + "\n" + desc
    e = discord.Embed(title=label("b1_weapons_page_title", lang, 256, name=inv.name), description=desc[:4096],
                      color=discord.Color.dark_teal())
    e.set_footer(text=render("b1_weapons_hint", lang))
    return e


# --- reading the pages (/character view, the Keeper's sheet) -------------------------------------------------------

Loader = Callable[[str], discord.Embed]


def player_loader(ctx: Ctx, investigator_id: int) -> Loader:
    def load(page: str) -> discord.Embed:
        from apps.discord_bot.views import sheet_embed
        with service(ctx) as svc:
            inv = svc.get(ctx.owner_id, investigator_id)
            if page == "sheet":
                return sheet_embed(svc, inv, ctx.guild_id, ctx.channel_id, ctx.lang)
            return page_embed(svc.conn, inv, page, ctx.lang)
    load.db_path = ctx.db_path              # type: ignore[attr-defined]
    return load


def keeper_loader(db_path: str, keeper_id: object, campaign_id: int, investigator_id: int, lang: str) -> Loader:
    """Each page read again with the Keeper's authority (CampaignService.entry), as the Sheet button does."""
    def load(page: str) -> discord.Embed:
        from apps.discord_bot.keeper_check import keeper_sheet_embed
        from cocbot.campaigns.service import CampaignService
        with get_conn(db_path) as conn:
            if page == "sheet":
                return keeper_sheet_embed(conn, keeper_id, campaign_id, investigator_id, lang)
            entry = CampaignService(conn).entry(keeper_id, campaign_id, investigator_id)
            return page_embed(conn, entry.investigator, page, lang)
    load.db_path = db_path                  # type: ignore[attr-defined]
    return load


def _ctx_of(interaction, db_path: Optional[str], lang: str) -> Optional[Ctx]:
    """For reply_error: the refusal in the viewer's language (None without a database to read names from)."""
    if not db_path:
        return None
    return Ctx(db_path=db_path, owner_id=interaction.user.id, guild_id=getattr(interaction, "guild_id", None),
               lang=lang)


class SheetPagesView(discord.ui.View):
    """Read-only page buttons under a sheet: only the person it was shown to turns the pages."""

    def __init__(self, viewer_id: object, lang: str, loader: Loader, page: str = "sheet"):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.viewer_id, self.lang, self.loader, self.page = viewer_id, lang, loader, page
        self.message = None         # a public sheet (pulp_next.hold): the page buttons go when their time is up
        for key, code, emoji in PAGES:
            b = discord.ui.Button(label=label(code, lang, LABEL_MAX), emoji=emoji, disabled=key == page,
                                  style=discord.ButtonStyle.primary if key == page else discord.ButtonStyle.secondary)
            b.callback = self._go(key)  # type: ignore[assignment]
            self.add_item(b)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if str(interaction.user.id) != str(self.viewer_id):
            from apps.discord_bot.roll_views import _lang          # the presser's language, not the viewer's
            lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None)) \
                if self.db_path else self.lang
            await interaction.response.send_message(render("panel_not_yours", lang), ephemeral=True)
            return False
        return True

    @property
    def db_path(self) -> Optional[str]:
        return getattr(self.loader, "db_path", None)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    def _go(self, page: str):
        async def go(interaction: discord.Interaction) -> None:
            from apps.discord_bot.pulp_next import hold
            try:
                embed = self.loader(page)
            except CharacterError as e:
                await reply_error(interaction, e, _ctx_of(interaction, self.db_path, self.lang))
                return
            view = SheetPagesView(self.viewer_id, self.lang, self.loader, page)
            await interaction.response.edit_message(embed=embed, view=view)
            hold(view, getattr(interaction, "message", None))
            self.stop()                             # the new view holds the message from now on
        return go


# --- editing (the sheet editor's Story & gear button) ---------------------------------------------------------------

def render_story(ctx: Ctx, investigator_id: int, page: str = "backstory") -> Tuple[discord.Embed, "StoryView"]:
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
        embed = page_embed(svc.conn, inv, page, ctx.lang)
    return embed, StoryView(ctx, inv, page)


def render_weapons(ctx: Ctx, investigator_id: int, selected: Optional[int] = None) -> Tuple[discord.Embed, "WeaponsView"]:
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
        embed = weapons_embed(svc.conn, inv, ctx.lang)
        weapons = sr.load_weapons(svc.conn, inv.id)
        names = _names(svc.conn, [w.skill_key for w in weapons], ctx.lang)
    return embed, WeaponsView(ctx, inv, weapons, names, selected)


async def open_story(interaction: discord.Interaction, ctx: Ctx, investigator_id: int, page: str = "backstory") -> None:
    try:
        embed, view = render_story(ctx, investigator_id, page)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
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
            for i, _ in enumerate(sr.BACKSTORY_FORMS):
                b = _button(ctx, f"b1_btn_form_{i}", 1, style=discord.ButtonStyle.primary)
                b.callback = self._form(lambda fresh, i=i: BackstoryModal(ctx, fresh, i))  # type: ignore[assignment]
                self.add_item(b)
            self._add_key_select(ctx, inv)
        else:
            for code, emoji, row, make in (
                    ("b1_btn_my_story", "📝", 1, lambda fresh: TextModal(ctx, fresh, "story")),
                    ("b1_btn_gear", "🎒", 1, lambda fresh: TextModal(ctx, fresh, "gear")),
                    ("b1_btn_look", "🖼️", 2, lambda fresh: LookModal(ctx, fresh)),
                    ("b1_btn_money", "💰", 2, lambda fresh: MoneyModal(ctx, fresh))):
                b = _button(ctx, code, row, emoji, style=discord.ButtonStyle.primary)
                b.callback = self._form(make)  # type: ignore[assignment]
                self.add_item(b)
            weapons = _button(ctx, "b1_btn_weapons", 1, "🔫", style=discord.ButtonStyle.primary)
            weapons.callback = self._weapons  # type: ignore[assignment]
            self.add_item(weapons)

    def _add_key_select(self, ctx: Ctx, inv: Investigator) -> None:
        """sweep P: the key connection, one of the filled boxes (Keeper Rulebook p. 45); listed once a box is filled."""
        with get_conn(ctx.db_path) as conn:
            rest = sr.load(conn, inv.id)
        filled = [k for k in sr.BACKSTORY_KEYS if rest.backstory.get(k)]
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
                had = sr.load(conn, self.inv.id).key_connection
                sr.SheetRestService(conn).set_key_connection(self.ctx.owner_id, self.inv.id, box, expect_rev=self.rev)
                # closing sweep P, P-7: a mark taken off a finished investigator in a campaign may be a loss in play
                remind = box is None and had is not None and key_loss_reminded(conn, self.inv.id)
                # batch 14, D-3: a new mark on a standard 7e investigator in play: how the book replaces a lost one
                new_key = box is not None and had is None and self.inv.ruleset != "pulp" \
                    and key_loss_reminded(conn, self.inv.id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        content = (render("sw_p_key_saved", self.ctx.lang, box=label(f"b1_box_{box}", self.ctx.lang, 100)) if box
                   else render("sw_p_key_cleared", self.ctx.lang))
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

    async def _weapons(self, interaction: discord.Interaction) -> None:
        embed, view = render_weapons(self.ctx, self.inv.id)
        await interaction.response.edit_message(content=None, embed=embed, view=view)


class WeaponsView(OwnedView):
    """Every weapon; pick one to edit or remove, or add one."""

    def __init__(self, ctx: Ctx, inv: Investigator, weapons: List[sr.Weapon], names: Dict[str, str],
                 selected: Optional[int] = None):
        super().__init__(ctx)
        self.inv, self.rev = inv, inv.rev
        self.weapons = {w.id: w for w in weapons}
        self.selected = selected if selected in self.weapons else None
        if weapons:
            self.pick = discord.ui.Select(
                placeholder=label("b1_pick_weapon", ctx.lang, 150), row=0,
                options=[discord.SelectOption(label=w.name[:100], value=str(w.id),
                                              description=names.get(w.skill_key, w.skill_key)[:100],
                                              default=w.id == self.selected) for w in weapons[:25]])
            self.pick.callback = self._pick  # type: ignore[assignment]
            self.add_item(self.pick)
        add = _button(ctx, "b1_btn_add_weapon", 1, "➕", disabled=len(weapons) >= sr.WEAPONS_MAX,
                      style=discord.ButtonStyle.success)
        add.callback = self._add  # type: ignore[assignment]
        edit = _button(ctx, "b1_btn_edit", 1, "✏️", disabled=self.selected is None, style=discord.ButtonStyle.primary)
        edit.callback = self._edit  # type: ignore[assignment]
        remove = _button(ctx, "b1_btn_remove", 1, "🗑️", disabled=self.selected is None,
                         style=discord.ButtonStyle.danger)
        remove.callback = self._remove  # type: ignore[assignment]
        back = _button(ctx, "b1_btn_back", 1, "⬅️")
        back.callback = self._back  # type: ignore[assignment]
        armour = _button(ctx, "cb_btn_sheet_armour", 1, "🛡️", style=discord.ButtonStyle.primary)    # lane CB
        armour.callback = self._armour  # type: ignore[assignment]
        for b in (add, edit, remove, armour, back):
            self.add_item(b)
        # sweep D: the weapons tables as a list to pick from (apps/discord_bot/weapon_list_views.py)
        self.list_button = _button(ctx, "sw_d_btn_list", 2, "📋", disabled=len(weapons) >= sr.WEAPONS_MAX,
                                   style=discord.ButtonStyle.success)
        self.list_button.callback = self._list  # type: ignore[assignment]
        self.add_item(self.list_button)
        # batch 15, lane A: Reload the selected weapon (its count set to the magazine's size; the size asked once)
        self.reload_button = _button(ctx, "b15a_btn_sheet_reload", 2, "🔄", disabled=self.selected is None,
                                     style=discord.ButtonStyle.primary)
        self.reload_button.callback = self._reload  # type: ignore[assignment]
        self.add_item(self.reload_button)
        self.armour_button = armour
        self.add_button, self.edit_button, self.remove_button, self.back_button = add, edit, remove, back

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        return render_weapons(self.ctx, self.inv.id, self.selected)

    def _fresh(self) -> Investigator:
        with service(self.ctx) as svc:
            return svc.get(self.ctx.owner_id, self.inv.id)

    async def _pick(self, interaction: discord.Interaction) -> None:
        embed, view = render_weapons(self.ctx, self.inv.id, int(self.pick.values[0]))
        await interaction.response.edit_message(embed=embed, view=view)

    async def _add(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(WeaponModal(self.ctx, self._fresh()))

    async def _list(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.weapon_list_views import render_list
        embed, view = render_list(self.ctx, self.inv.id)
        await interaction.response.edit_message(content=None, embed=embed, view=view)

    async def _edit(self, interaction: discord.Interaction) -> None:
        with get_conn(self.ctx.db_path) as conn:
            current = {w.id: w for w in sr.load_weapons(conn, self.inv.id)}
        weapon = current.get(self.selected)       # type: ignore[arg-type]
        if weapon is None:
            from cocbot.i18n import Msg
            await reply_error(interaction, CharacterError(Msg("b1_weapon_gone")), self.ctx)
            return
        await interaction.response.send_modal(WeaponModal(self.ctx, self._fresh(), weapon))

    async def _remove(self, interaction: discord.Interaction) -> None:
        try:
            with get_conn(self.ctx.db_path) as conn:
                sr.SheetRestService(conn).remove_weapon(self.ctx.owner_id, self.inv.id, self.selected,  # type: ignore[arg-type]
                                                        expect_rev=self.rev)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        embed, view = render_weapons(self.ctx, self.inv.id)
        await interaction.response.edit_message(embed=embed, view=view)

    async def _armour(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(ArmourSheetModal(self.ctx, self._fresh()))

    async def _reload(self, interaction: discord.Interaction) -> None:
        with get_conn(self.ctx.db_path) as conn:
            weapon = {w.id: w for w in sr.load_weapons(conn, self.inv.id)}.get(self.selected)   # type: ignore[arg-type]
        if weapon is None:
            from cocbot.i18n import Msg
            await reply_error(interaction, CharacterError(Msg("b1_weapon_gone")), self.ctx)
            return
        if weapon.ammo_capacity is None:            # batch 15, lane A: the magazine's size, asked once
            await interaction.response.send_modal(ReloadSizeModal(self.ctx, self._fresh(), weapon))
            return
        try:
            with get_conn(self.ctx.db_path) as conn:
                sr.SheetRestService(conn).reload_weapon(self.ctx.owner_id, self.inv.id, weapon.id, expect_rev=self.rev)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        embed, view = render_weapons(self.ctx, self.inv.id, weapon.id)
        await interaction.response.edit_message(embed=embed, view=view)

    async def _back(self, interaction: discord.Interaction) -> None:
        embed, view = render_story(self.ctx, self.inv.id, "story")
        await interaction.response.edit_message(embed=embed, view=view)


# --- forms -------------------------------------------------------------------------------------------------------

def key_loss_reminded(conn, investigator_id: int) -> bool:
    """Closing sweep P, P-7: a cleared key connection gets the reminder of a loss in play (Keeper Rulebook p. 45) on a
    finished investigator playing in a campaign; a draft's or a personal hero's mark is only an edit."""
    from cocbot.campaigns.sheet_log import playing_campaign_id
    r = conn.execute("SELECT status FROM investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    return r is not None and r[0] == "ready" and playing_campaign_id(conn, investigator_id) is not None


class RestModal(OwnedModal):
    """A form of the rest of the sheet: saved through SheetRestService, then the page it was opened from is drawn
    again in place. An out-of-date form is redrawn by OwnedModal.on_error (StaleScreen)."""

    page = "backstory"

    def __init__(self, ctx: Ctx, title: str, inv: Investigator):
        super().__init__(ctx, title[:45], inv.id, rev=inv.rev)

    def save(self, svc: sr.SheetRestService) -> None:          # pragma: no cover - overridden
        raise NotImplementedError

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        return render_story(self.ctx, self.investigator_id, self.page)    # type: ignore[arg-type]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.compare_first()
        self.notice: Optional[str] = None
        try:
            with get_conn(self.ctx.db_path) as conn:
                self.save(sr.SheetRestService(conn))
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        embed, view = self.redraw()
        await interaction.response.edit_message(content=self.notice, embed=embed, view=view)


class BackstoryModal(RestModal):
    page = "backstory"

    def __init__(self, ctx: Ctx, inv: Investigator, form: int):
        super().__init__(ctx, render("b1_form_backstory", ctx.lang, name=inv.name), inv)
        with get_conn(ctx.db_path) as conn:
            boxes = sr.load(conn, inv.id).backstory
        self.inputs: Dict[str, discord.ui.TextInput] = {}
        for key in sr.BACKSTORY_FORMS[form]:
            ti = _text(label(f"b1_box_{key}", ctx.lang, 45), boxes.get(key), max_length=sr.BOX_MAX,
                       style=discord.TextStyle.paragraph)
            self.inputs[key] = ti
            self.add_item(ti)

    def save(self, svc: sr.SheetRestService) -> None:
        svc.set_backstory(self.ctx.owner_id, self.investigator_id, {k: ti.value for k, ti in self.inputs.items()},
                          expect_rev=self.rev)
        if svc.key_emptied:                 # closing sweep P, P-6: the emptied box held the mark: it is cleared
            lines = [render("cs_p_key_emptied", self.ctx.lang, box=label(f"b1_box_{svc.key_emptied}", self.ctx.lang, 100))]
            if key_loss_reminded(svc.conn, self.investigator_id):        # P-7
                lines.append(render("cs_p_key_lost_play", self.ctx.lang))
            self.notice = "\n".join(lines)


class TextModal(RestModal):
    """"My story" or the gear list: one paragraph each."""

    page = "story"

    def __init__(self, ctx: Ctx, inv: Investigator, what: str):
        code, cap = ("b1_form_story", sr.STORY_MAX) if what == "story" else ("b1_form_gear", sr.GEAR_MAX)
        super().__init__(ctx, render(code, ctx.lang, name=inv.name), inv)
        self.what = what
        with get_conn(ctx.db_path) as conn:
            rest = sr.load(conn, inv.id)
        current = rest.my_story if what == "story" else rest.gear
        self.text_input = _text(label("b1_story" if what == "story" else "b1_gear", ctx.lang, 45), current,
                                max_length=cap, style=discord.TextStyle.paragraph)
        self.add_item(self.text_input)

    def save(self, svc: sr.SheetRestService) -> None:
        writer = svc.set_story if self.what == "story" else svc.set_gear
        writer(self.ctx.owner_id, self.investigator_id, self.text_input.value, expect_rev=self.rev)


class LookModal(RestModal):
    page = "story"

    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, render("b1_form_look", ctx.lang, name=inv.name), inv)
        with get_conn(ctx.db_path) as conn:
            rest = sr.load(conn, inv.id)
        self.portrait_input = _text(label("b1_portrait_label", ctx.lang, 45), rest.portrait_url, max_length=sr.URL_MAX)
        self.pronouns_input = _text(label("b1_pronouns", ctx.lang, 45), inv.pronouns, max_length=sr.PRONOUNS_MAX)
        self.add_item(self.portrait_input)
        self.add_item(self.pronouns_input)
        # lane P2: starting Luck, set at Finish; a draft gets it then, so its form does not ask
        self.luck_input = None
        if inv.status != STATUS_DRAFT:
            self.luck_input = _text(label("lp2_luck_label", ctx.lang, 45), inv.luck_starting, max_length=2,
                                    placeholder=label("lp2_luck_ph", ctx.lang, 100, luck=inv.luck))
            self.add_item(self.luck_input)

    def save(self, svc: sr.SheetRestService) -> None:
        extra = {} if self.luck_input is None else {"luck_starting": self.luck_input.value}
        svc.set_look(self.ctx.owner_id, self.investigator_id, self.portrait_input.value, self.pronouns_input.value,
                     expect_rev=self.rev, **extra)


class MoneyModal(RestModal):
    page = "story"

    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, render("b1_form_money", ctx.lang, name=inv.name), inv)
        with get_conn(ctx.db_path) as conn:
            rest = sr.load(conn, inv.id)
            m = sr.money_for(sr.credit_rating(conn, inv))
        self.cash_input = _text(label("b1_cash_label", ctx.lang, 45), rest.cash, max_length=sr.MONEY_MAX,
                                placeholder=m.cash)
        self.assets_input = _text(label("b1_assets_label", ctx.lang, 45), rest.assets, max_length=sr.MONEY_MAX,
                                  placeholder=m.assets or render("b1_money_none", ctx.lang))
        self.add_item(self.cash_input)
        self.add_item(self.assets_input)

    def save(self, svc: sr.SheetRestService) -> None:
        svc.set_money(self.ctx.owner_id, self.investigator_id, self.cash_input.value, self.assets_input.value,
                      expect_rev=self.rev)


class WeaponModal(RestModal):
    """Add a weapon (weapon None) or edit one. Attacks, ammo and malfunction share the last box (five boxes at most)."""

    def __init__(self, ctx: Ctx, inv: Investigator, weapon: Optional[sr.Weapon] = None):
        super().__init__(ctx, render("b1_form_weapon", ctx.lang, name=inv.name), inv)
        self.weapon = weapon
        w = weapon
        skill_shown = None
        if w is not None:
            with get_conn(ctx.db_path) as conn:
                skill_shown = _names(conn, [w.skill_key], "en").get(w.skill_key, w.skill_key)
        tail = None
        imp = None if w is None or w.impales is None else render("cb_yes" if w.impales else "cb_no", "en")
        if w is not None and (w.attacks or w.ammo or w.malfunction is not None or imp or w.ammo_capacity):
            # lane CB: impales; batch 15, lane A: the magazine's size last
            tail = sr.tail_text(w.attacks, w.ammo, w.malfunction, imp, w.ammo_capacity)  # sweep P: as it was saved
        self.name_input = _text(label("b1_w_name", ctx.lang, 45), w.name if w else None, required=True,
                                max_length=sr.WEAPON_NAME_MAX)
        self.skill_input = _text(label("b1_w_skill_label", ctx.lang, 45), skill_shown, required=True, max_length=60,
                                 placeholder=label("b1_w_skill_ph", ctx.lang, 100))
        self.damage_input = _text(label("b1_w_damage_what", ctx.lang, 45), w.damage if w else None,
                                  max_length=sr.WEAPON_TEXT_MAX, placeholder=label("b1_w_damage_ph", ctx.lang, 100))
        self.range_input = _text(label("b1_w_range_what", ctx.lang, 45), w.range if w else None,
                                 max_length=sr.WEAPON_TEXT_MAX)
        self.tail_input = _text(label("b15a_w_tail_label", ctx.lang, 45), tail, max_length=70,
                                placeholder=label("b15a_w_tail_ph", ctx.lang, 100))
        for item in (self.name_input, self.skill_input, self.damage_input, self.range_input, self.tail_input):
            self.add_item(item)

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        return render_weapons(self.ctx, self.investigator_id)    # type: ignore[arg-type]

    def save(self, svc: sr.SheetRestService) -> None:
        attacks, ammo, malf, impales, size = sr.split_weapon_tail5(self.tail_input.value)  # lane A: the magazine last
        fields = dict(name=self.name_input.value, skill=self.skill_input.value, damage=self.damage_input.value,
                      weapon_range=self.range_input.value, attacks=attacks, ammo=ammo, malfunction=malf,
                      impales=impales, ammo_capacity=size)
        if self.weapon is None:
            svc.add_weapon(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev, **fields)
        else:
            # fix run FX15W, W-2: the count and the magazine the player left as the form showed them are not written
            # back over what play wrote since (a shot, a reload)
            def same(a, b) -> bool:
                return str(a if a is not None else "").strip() == str(b if b is not None else "").strip()
            if same(ammo, self.weapon.ammo):
                fields["ammo"] = sr.KEEP
            if same(size, self.weapon.ammo_capacity):
                fields["ammo_capacity"] = sr.KEEP
            svc.update_weapon(self.ctx.owner_id, self.investigator_id, self.weapon.id, expect_rev=self.rev, **fields)


class ReloadSizeModal(RestModal):
    """Batch 15, lane A: the magazine's size of a weapon that has none yet, stored, then the weapon reloaded."""

    def __init__(self, ctx: Ctx, inv: Investigator, weapon: sr.Weapon):
        super().__init__(ctx, label("b15a_size_title", ctx.lang, 45, weapon=weapon.name[:30]), inv)
        self.weapon = weapon
        self.size_input = _text(label("b15a_size_field", ctx.lang, 45), None, required=True, max_length=3,
                                placeholder=label("b15a_size_ph", ctx.lang, 100))
        self.add_item(self.size_input)

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        return render_weapons(self.ctx, self.investigator_id, self.weapon.id)    # type: ignore[arg-type]

    def save(self, svc: sr.SheetRestService) -> None:
        svc.reload_weapon(self.ctx.owner_id, self.investigator_id, self.weapon.id, self.size_input.value,
                          expect_rev=self.rev)


class ArmourSheetModal(RestModal):
    """Lane CB: the investigator's own armour points (blank: none), saved with the weapons."""

    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, render("cb_form_armour", ctx.lang, name=inv.name), inv)
        with get_conn(ctx.db_path) as conn:
            current = sr.load(conn, inv.id).armour
        self.armour_input = _text(label("cb_armour_sheet_label", ctx.lang, 45), None if current is None else str(current),
                                  max_length=2, placeholder=label("cb_armour_sheet_ph", ctx.lang, 100))
        self.add_item(self.armour_input)

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        return render_weapons(self.ctx, self.investigator_id)    # type: ignore[arg-type]

    def save(self, svc: sr.SheetRestService) -> None:
        svc.set_armour(self.ctx.owner_id, self.investigator_id, self.armour_input.value, expect_rev=self.rev)


__all__ = ["SheetPagesView", "StoryView", "WeaponsView", "add_main_parts", "keeper_loader", "open_story",
           "page_embed", "player_loader", "render_story", "render_weapons"]
