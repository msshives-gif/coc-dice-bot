"""Lane Ut (TEMPORARY): `/uitest`, one test form and one layout message built from Discord's newer parts (Label,
RadioGroup, CheckboxGroup, a Select inside a form, TextDisplay, LayoutView, Container, Section), so the owner can see
what each Discord app shows before the creation screens are rebuilt on them. Answers privately; touches no data (it
only reads the user's display language). Remove this file, its line in main.py and the lane Ut block in i18n.py when
the rebuild lands.
"""
from __future__ import annotations

from typing import List, Optional

import discord
from discord import app_commands, ui

from cocbot.db.connection import get_conn
from cocbot.i18n import render

PARTS = ("all", "radio", "boxes", "select")


def _lang(bot, interaction) -> str:
    from cocbot.preferences import get_language
    try:
        with get_conn(bot.db_path) as conn:
            return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
    except Exception:
        return "en"


def _t(code: str, lang: str, limit: Optional[int] = None, **params) -> str:
    """The catalogue text; bilingual text too long for a Discord limit falls back to English."""
    text = render(code, lang, **params)
    if limit is not None and len(text) > limit:
        text = render(code, "en", **params)
    return text[:limit] if limit is not None else text


def _options(code: str, lang: str) -> List[tuple]:
    """(label, value) per "|"-separated entry; the value is always the English name."""
    en = render(code, "en").split("|")
    zh = render(code, "zh").split("|")
    out = []
    for e, z in zip(en, zh):
        label = z if lang == "zh" else (f"{e} / {z}" if lang == "both" else e)
        out.append((label[:100], e))
    return out


async def _answer(interaction, text: str, **kwargs) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True, **kwargs)
    else:
        await interaction.response.send_message(text, ephemeral=True, **kwargs)


async def _refused(interaction, error: Exception, lang: str) -> None:
    await _answer(interaction, _t("ut_error", lang, error=f"{type(error).__name__}: {error}"[:1800]))


class UiTestModal(ui.Modal):
    def __init__(self, lang: str, part: str = "all") -> None:
        super().__init__(title=_t("ut_title", lang, 45), timeout=600)
        self.lang, self.part = lang, part
        self.radio = self.boxes = self.select = None
        if part in ("all", "radio"):
            self.radio = ui.RadioGroup(options=[discord.RadioGroupOption(label=l, value=v)
                                                for l, v in _options("ut_radio_opts", lang)])
            self.add_item(self._label("ut_radio", self.radio))
        if part in ("all", "boxes"):
            self.boxes = ui.CheckboxGroup(min_values=2, max_values=2,
                                          options=[discord.CheckboxGroupOption(label=l, value=v)
                                                   for l, v in _options("ut_boxes_opts", lang)])
            self.add_item(self._label("ut_boxes", self.boxes))
        if part in ("all", "select"):
            self.select = ui.Select(min_values=1, max_values=3,
                                    options=[discord.SelectOption(label=l, value=v)
                                             for l, v in _options("ut_select_opts", lang)])
            self.add_item(self._label("ut_select", self.select))
        self.text = ui.TextInput(required=False, max_length=100)
        self.add_item(self._label("ut_text", self.text))
        if part == "all":
            self.add_item(ui.TextDisplay(_t("ut_note", lang)))

    def _label(self, prefix: str, component) -> ui.Label:
        return ui.Label(text=_t(prefix + "_label", self.lang, 45), description=_t(prefix + "_desc", self.lang, 100),
                        component=component)

    def _got(self, code: str, value: str) -> str:
        """One line of the answer; an empty value is "(nothing)" in each language shown."""
        langs = ("en", "zh") if self.lang == "both" else (self.lang,)
        return " / ".join(render(code, l, value=value or render("ut_nothing", l)) for l in langs)

    def received(self) -> str:
        lines = [_t("ut_got_head", self.lang)]
        if self.radio is not None:
            lines.append(self._got("ut_got_radio", self.radio.value or ""))
        if self.boxes is not None:
            lines.append(self._got("ut_got_boxes", ", ".join(self.boxes.values)))
        if self.select is not None:
            lines.append(self._got("ut_got_select", ", ".join(self.select.values)))
        lines.append(self._got("ut_got_text", (self.text.value or "").strip()))
        return "\n".join(lines)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _answer(interaction, self.received(), view=ShowLayoutView(self.lang))

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await _refused(interaction, error, self.lang)


class ShowLayoutView(ui.View):
    def __init__(self, lang: str) -> None:
        super().__init__(timeout=600)
        self.lang = lang
        button = ui.Button(label=_t("ut_show_layout", lang, 80), style=discord.ButtonStyle.primary)
        button.callback = self.show
        self.add_item(button)

    async def show(self, interaction: discord.Interaction) -> None:
        try:
            view = UiTestLayout(self.lang)
            await interaction.response.send_message(view=view, ephemeral=True)
        except Exception as e:
            await _refused(interaction, e, self.lang)


class UiTestLayout(ui.LayoutView):
    def __init__(self, lang: str) -> None:
        super().__init__(timeout=600)
        self.lang = lang
        edit = ui.Button(label=_t("ut_layout_edit", lang, 80), style=discord.ButtonStyle.secondary)
        edit.callback = self.on_edit
        self.pick = ui.Select(placeholder=_t("ut_layout_pick", lang, 150),
                              options=[discord.SelectOption(label=l, value=v)
                                       for l, v in _options("ut_layout_opts", lang)])
        self.pick.callback = self.on_pick
        self.add_item(ui.Container(
            ui.TextDisplay(_t("ut_layout_head", lang)),
            ui.TextDisplay(_t("ut_layout_budget", lang)),
            ui.Section(ui.TextDisplay(_t("ut_layout_section", lang)), accessory=edit),
            ui.Separator(),
            ui.ActionRow(self.pick),
        ))

    async def on_edit(self, interaction: discord.Interaction) -> None:
        await _answer(interaction, _t("ut_pressed_edit", self.lang))

    async def on_pick(self, interaction: discord.Interaction) -> None:
        await _answer(interaction, _t("ut_picked", self.lang, value=", ".join(self.pick.values) or
                                      _t("ut_nothing", self.lang)))


def register_uitest(bot) -> None:
    @bot.tree.command(name="uitest", description="Temporary: a test form of Discord's newer form parts (private)")
    @app_commands.describe(part="Which form: all parts (default), or one part with the text box")
    @app_commands.choices(part=[app_commands.Choice(name=p, value=p) for p in PARTS])
    async def uitest(interaction: discord.Interaction, part: Optional[app_commands.Choice[str]] = None) -> None:
        lang = _lang(bot, interaction)
        try:
            await interaction.response.send_modal(UiTestModal(lang, part.value if part is not None else "all"))
        except Exception as e:
            await _refused(interaction, e, lang)
