"""A talent that needs a choice asks for it when it is taken (docs/PULP.md "Talent choices").

Which talents ask, and for what, is data (data/pulp/talents.json "choice"): a skill (a menu: Psychic Power's power,
Fast Load's firearm), a Lore specialization (a menu of the names the naming screen offers, and **Type it…**) or a
short free text (Gadget, Animal Companion: a one-line form). The choice is stored by
``PulpService.set_talent_choice`` in the talent's note.

* ``ask_choice``: after a talent is added (/pulp talent_add, a table result's "Add" button, the creation Talents
  step), a private prompt for the talent's choice.
* ``ChooseTalentView``: where talents are listed (/pulp talents, the Talents step), a menu of the held talents that
  take a choice, those still without one first: picking one asks for it, or changes it.

Presentation only.
"""
from __future__ import annotations

from typing import Awaitable, Callable, List, Optional, Sequence

from apps.discord_bot import announcer
import discord

from apps.discord_bot.views import PANEL_TIMEOUT, reply_error
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, render, skill_names
from cocbot.pulp import data

OPTIONS_MAX = 25
Redraw = Optional[Callable[[], Awaitable[None]]]     # the screen that asked for the choice, drawn again after it


def choice_kind(key: str) -> Optional[str]:
    """The kind of choice a talent asks for (data.CHOICE_KINDS), None when it asks for none."""
    t = data.talent(str(key))
    return t.choice.get("kind") if t is not None and t.choice else None


def needs_choice(key: str) -> bool:
    """A held talent (characters.models.HeldTalent) that asks for a choice not made yet."""
    return choice_kind(key) is not None and not getattr(key, "note", None)


def choosable(talents: Sequence[str]) -> List[str]:
    """The held talents that take a choice, those without one first, otherwise in holding order."""
    keys = [k for k in talents if choice_kind(k)]
    return [k for k in keys if needs_choice(k)] + [k for k in keys if not needs_choice(k)]


def _dl(lang: str) -> str:
    return "en" if lang == "both" else lang          # talent names are English data


def prompt_text(key: str, lang: str) -> str:
    return render("hc_prompt", _dl(lang), talent=data.talent(str(key)).name,
                  what=render(f"hc_what_{choice_kind(key)}", lang))


class _Owned(announcer.View):
    def __init__(self, db_path: str, lang: str, owner_id: int, investigator_id: int, public: bool,
                 redraw: Redraw = None):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.owner_id, self.investigator_id, self.public = (
            db_path, lang, owner_id, investigator_id, public)
        self.redraw = redraw

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            from apps.discord_bot.roll_views import _lang      # the presser's language
            lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
            await interaction.response.send_message(render("panel_not_yours", lang), ephemeral=True)
            return False
        return True


class TalentChoiceView(_Owned):
    """One talent's choice: a menu (a skill; a Lore name) and, for a Lore name or a free text, **Type it…**."""

    def __init__(self, db_path: str, lang: str, owner_id: int, investigator_id: int, talent_key: str,
                 public: bool = False, redraw: Redraw = None):
        super().__init__(db_path, lang, owner_id, investigator_id, public, redraw)
        self.talent_key = str(talent_key)
        kind = choice_kind(talent_key)
        options: List[discord.SelectOption] = []
        with get_conn(db_path) as conn:
            if kind == "skill":
                from cocbot.pulp.service import PulpService
                names = skill_names(conn, lang)
                options = [discord.SelectOption(label=names.get(k, k)[:100], value=k)
                           for k in PulpService(conn).choice_options(self.talent_key, investigator_id)]
            elif kind == "lore":
                from cocbot.specializations import name_options
                options = [discord.SelectOption(label=text[:100], value=text[:100])
                           for text, _ in name_options(conn, "lore", investigator_id)]
        if options:
            sel = discord.ui.Select(placeholder=label("hc_ph_pick", lang, 150), options=options[:OPTIONS_MAX], row=0)
            sel.callback = self._picked(sel)  # type: ignore[assignment]
            self.add_item(sel)
        if kind in ("lore", "text"):
            b = discord.ui.Button(label=label("hc_btn_type", lang, 80), emoji="✏️", row=1,
                                  style=discord.ButtonStyle.primary)
            b.callback = self._type  # type: ignore[assignment]
            self.add_item(b)
        if not public:
            from apps.discord_bot.screen_recovery import tag
            tag(self, "talents", investigator_id)

    def _picked(self, sel: discord.ui.Select):
        async def cb(interaction: discord.Interaction) -> None:
            await self.choose(interaction, sel.values[0])
        return cb

    async def _type(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(TalentChoiceModal(self))

    async def choose(self, interaction: discord.Interaction, value: str) -> None:
        await set_choice(interaction, self.db_path, self.lang, self.investigator_id, self.talent_key, value,
                         self.public, self.redraw)


class TalentChoiceModal(announcer.Modal):
    """The one-line form for a Lore name or a free-text choice."""

    def __init__(self, parent: TalentChoiceView):
        super().__init__(title=data.talent(parent.talent_key).name[:45], timeout=PANEL_TIMEOUT)
        from apps.discord_bot.screen_recovery import tag_form
        tag_form(self, parent)
        from cocbot.pulp.service import CHOICE_TEXT_MAX
        from cocbot.specializations import LABEL_MAX, suggestions
        self.parent = parent
        lore = choice_kind(parent.talent_key) == "lore"
        ph = ", ".join(suggestions("lore")) if lore else label("hc_text_ph", _dl(parent.lang), 100)
        self.value_input = self.add_text(label("hc_modal_label", parent.lang, 45), required=True,
                                         max_length=LABEL_MAX if lore else CHOICE_TEXT_MAX, placeholder=ph[:100])

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.choose(interaction, self.value_input.value)


async def set_choice(interaction: discord.Interaction, db_path: str, lang: str, investigator_id: int,
                     talent_key: str, value: str, public: bool, redraw: Redraw = None) -> None:
    """Store the choice and say so: posted where talent changes are posted (``public``), else privately. ``redraw``:
    the screen that asked for it (the creation Talents step) is drawn again, with the choice and the revision it now
    has, so it stays usable."""
    from apps.discord_bot.views import Ctx
    from cocbot.pulp.service import PulpService
    from cocbot.ui.pulp_text import talent_display
    try:
        with get_conn(db_path) as conn:
            inv, key, before, _ = PulpService(conn).set_talent_choice(interaction.user.id, investigator_id,
                                                                      talent_key, value)
    except CharacterError as e:
        await reply_error(interaction, e, Ctx(db_path=db_path, owner_id=interaction.user.id,
                                              guild_id=getattr(interaction, "guild_id", None), lang=lang))
        return
    if inv.status == "ready":
        await interaction.response.send_message(render("kp_applied", lang), ephemeral=True)
    else:
        now = next(k for k in inv.talents if k == key)
        text = render("hc_set", _dl(lang), name=inv.name, talent=talent_display(now))
        await interaction.response.send_message(text[:2000], ephemeral=True)
    if redraw is not None:
        await redraw()


async def ask_choice(interaction: discord.Interaction, db_path: str, lang: str, investigator_id: int,
                     talent_key: str, public: bool = False, redraw: Redraw = None) -> None:
    """After a talent is added (the interaction already answered): a private prompt for its choice, when it asks for
    one. ``redraw``: see set_choice."""
    if not choice_kind(talent_key):
        return
    view = TalentChoiceView(db_path, lang, interaction.user.id, investigator_id, talent_key, public, redraw)
    await interaction.followup.send(prompt_text(talent_key, lang), view=view, ephemeral=True)


class ChooseTalentView(_Owned):
    """Where talents are listed: a menu of the held talents that take a choice (each with its choice now, or "Not
    chosen yet"); picking one asks for its choice (a free text opens its form at once)."""

    def __init__(self, db_path: str, lang: str, owner_id: int, investigator_id: int, talents: Sequence[str],
                 public: bool = False, redraw: Redraw = None):
        super().__init__(db_path, lang, owner_id, investigator_id, public, redraw)
        keys = choosable(talents)[:OPTIONS_MAX]
        options = [discord.SelectOption(
            label=data.talent(str(k)).name[:100], value=str(k),
            description=(label("hc_opt_missing", lang, 100) if needs_choice(k)
                         else label("hc_opt_current", _dl(lang), 100, value=getattr(k, "shown", "") or "")))
            for k in keys]
        self.pick = discord.ui.Select(placeholder=label("hc_choose_ph", lang, 150), options=options, row=0)
        self.pick.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.pick)
        if not public:
            from apps.discord_bot.screen_recovery import tag
            tag(self, "talents", investigator_id)

    async def _picked(self, interaction: discord.Interaction) -> None:
        key = self.pick.values[0]
        view = TalentChoiceView(self.db_path, self.lang, self.owner_id, self.investigator_id, key, self.public,
                                self.redraw)
        if choice_kind(key) == "text":
            await interaction.response.send_modal(TalentChoiceModal(view))
            return
        await interaction.response.send_message(prompt_text(key, self.lang), view=view, ephemeral=True)


def choose_view(db_path: str, lang: str, owner_id: int, investigator_id: int, talents: Sequence[str],
                public: bool = False) -> Optional[ChooseTalentView]:
    """The "choose" menu, or None when no held talent takes a choice."""
    if not choosable(talents):
        return None
    return ChooseTalentView(db_path, lang, owner_id, investigator_id, talents, public)


__all__ = ["ChooseTalentView", "TalentChoiceModal", "TalentChoiceView", "ask_choice", "choice_kind", "choosable",
           "choose_view", "needs_choice", "prompt_text", "set_choice"]
