"""A talent that needs a choice asks for it when it is taken (docs/PULP.md "Talent choices").

Which talents ask, and for what, is data (data/pulp/talents.json "choice"): a skill (a menu: Psychic Power's power,
Fast Load's firearm), a Lore specialization (a menu of the names the naming screen offers, and **Type it…**) or a
short free text (Gadget, Animal Companion: a one-line form). The choice is stored by
``PulpService.set_talent_choice`` in the talent's note.

* ``ask_choice`` asks after a grant during play. CreationChoice gathers answers before the single
  replacement write. A restart discards the entire proposal, including any answers already given.
* ``ChooseTalentView``: where talents are listed (/pulp talents, the Talents step), a menu of the held talents that
  take a choice, those still without one first: picking one asks for it, or changes it.

Presentation only.
"""
from __future__ import annotations

import logging
from contextlib import nullcontext
from typing import List, Optional, Sequence

from engine.storage import builds
from cocbot.campaigns.creation import draft_notice
from cocbot.characters.models import STATUS_READY
from cocbot.characters.service import InvestigatorService
from engine.discord import announcer, delivery, menu_reset, replies, tick_menu
import discord

from apps.discord_bot.posts.panels import Ctx, PANEL_TIMEOUT
from apps.discord_bot.creation.places import tag_step
from engine.errors import CharacterError, StaleScreen
from engine.storage.connection import get_conn
from engine.text.i18n import label, localize, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.pulp import data
from cocbot.pulp.service import PulpService
from cocbot.pulp import talents as talent_rules
from cocbot.pulp.talents import CHOICE_TEXT_MAX, text_choice_example
from cocbot.specializations import name_options, LABEL_MAX
from cocbot.ui.talent_text import talent_display
from engine.discord.screen_tags import tag, tag_form
from engine.table import audience

log = logging.getLogger(__name__)
OPTIONS_MAX = 25


class Redraw:
    """A private child belongs to one parent edition, even when its ticks haven't touched the database."""

    def __init__(self, parent, source, edition, step, **state):
        self.parent, self.source, self.edition = parent, source, edition
        self.revision = parent.rev
        self.step, self.state = step, state

    async def __call__(self, it=None, text=""):
        parent = self.parent
        if it is not None:
            return await parent.show(it, self.step, content=text, rev=None, **self.state)
        from apps.discord_bot.creation.creation_views import render_step
        try:
            embed, view = render_step(parent.ctx, parent.investigator_id, self.step, **self.state)
            fields = replies.quote_edit(getattr(self.source, "message", None))
            if getattr(view, "lead", None) or fields:
                fields["content"] = getattr(view, "lead", None) or None
            await self.source.edit_original_response(embed=embed, view=view, **fields)
        except (CharacterError, discord.HTTPException):
            return
        parent.stop()


def choosable(talents: Sequence[str]) -> List[str]:
    """The held talents that take a choice, those without one first, otherwise in holding order."""
    keys = [k for k in talents if talent_rules.choice_kind(k)]
    return [k for k in keys if talent_rules.needs_choice(k)] + [k for k in keys if not talent_rules.needs_choice(k)]


def _dl(lang: str) -> str:
    return "en" if lang == "both" else lang          # talent names are English data


def prompt_text(key: str, lang: str) -> str:
    return render("hc_prompt", _dl(lang), talent=data.talent(str(key)).name,
                  what=render(f"hc_what_{talent_rules.choice_kind(key)}", lang))


class _Owned(announcer.View):
    def __init__(self, db_path: str, lang: str, owner_id: int, investigator_id: int,
                 redraw: Redraw = None):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.owner_id, self.investigator_id = (
            db_path, lang, owner_id, investigator_id)
        self.redraw = redraw
        self.revision = redraw.revision if redraw else None
        if builds.current.get():
            if self.revision is None:
                with get_conn(db_path) as tx:
                    self.revision = InvestigatorService(tx).get(owner_id, investigator_id).rev
            if redraw is None:
                return
            back = discord.ui.Button(label=label("browse_back", lang, 80), row=2)
            back.callback = self._back
            self.add_item(back)

    def with_notice(self, text):
        if self.redraw is None:  # an award outside creation
            return text
        with get_conn(self.db_path) as tx:
            inv = InvestigatorService(tx).get(self.owner_id, self.investigator_id)
            notice = draft_notice(tx, inv, self.lang)
        return "\n".join(filter(None, (notice, text)))

    def tag(self):
        # Recovery can be unbound. The write still belongs to the originating revision.
        self.ctx = Ctx(self.db_path, self.owner_id, None, self.lang)
        self.rev = self.revision
        if self.rev is None:
            with get_conn(self.db_path) as tx:
                inv = InvestigatorService(tx).get(self.owner_id, self.investigator_id)
                if inv.status == STATUS_READY:
                    return tag(self, "award", inv.id, getattr(self, "talent_key", ""))
                self.rev = inv.rev
        tag_step(self, self.investigator_id, "talents", {})

    async def _back(self, it):
        await self.redraw(it)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.owner_id), self.db_path)


class TalentChoiceView(_Owned):
    """One talent's choice: a menu (a skill; a Lore name) and, for a Lore name or a free text, **Type it…**."""

    def __init__(self, db_path: str, lang: str, owner_id: int, investigator_id: int, talent_key: str,
                 public: bool = False, redraw: Redraw = None):
        super().__init__(db_path, lang, owner_id, investigator_id, redraw)
        self.talent_key = str(talent_key)
        kind = talent_rules.choice_kind(talent_key)
        options: List[discord.SelectOption] = []
        with get_conn(db_path) as conn:
            if kind == "skill":
                names = skill_names(conn, lang)
                options = [discord.SelectOption(label=names.get(k, k)[:100], value=k)
                           for k in PulpService(conn).choice_options(self.talent_key, investigator_id)]
            elif kind == "lore":
                options = [discord.SelectOption(label=text[:100], value=text[:100])
                           for text, _ in name_options(conn, "lore", investigator_id)]
        if options:
            sel = discord.ui.Select(placeholder=label("hc_ph_pick", lang, 150), options=options[:OPTIONS_MAX], row=0)
            sel.callback = self._picked(sel)  # type: ignore[assignment]
            self.add_item(sel)
        if kind in ("lore", "text"):
            b = discord.ui.Button(label=label("hc_btn_type", lang, 80), emoji="✏️", row=1,
                                  style=discord.ButtonStyle.secondary)
            b.callback = self._type  # type: ignore[assignment]
            self.add_item(b)
        if not public:
            self.tag()
        elif not isinstance(self, CreationChoice):
            tag(self, "award", investigator_id, self.talent_key)

    def _picked(self, sel: discord.ui.Select):
        async def cb(interaction: discord.Interaction) -> None:
            await self.choose(interaction, sel.values[0])
        return cb

    async def _type(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(TalentChoiceModal(self))

    async def choose(self, interaction: discord.Interaction, value: str) -> None:
        origin = self.redraw
        # A shared build already owns the dispatcher lock. Private answers lock the parent post.
        lock = replies.host_lock(origin.source) if origin and not builds.current.get() else nullcontext()
        async with lock:
            if origin and (origin.edition.claimed or origin.parent.is_finished()):
                return await replies.private(interaction, render("pc_choice_changed", self.lang))
            await set_choice(interaction, self.db_path, self.lang, self.investigator_id, self.talent_key, value,
                             origin, revision=self.revision, expect_note=getattr(self, "expect_note", ...))


class CreationChoice(TalentChoiceView):
    """Only the answered proposal can grant a new creation talent."""

    def __init__(self, step, proposal, content):
        self.step, self.proposal, self.content = step, proposal, content
        self.edition = tick_menu.Edition()
        ctx = step.ctx
        super().__init__(ctx.db_path, ctx.lang, ctx.owner_id, step.investigator_id, proposal.waiting[0], public=True)
        self.ctx, self.rev = ctx, step.rev
        skip = discord.ui.Button(label=label("pc_tal_skip", ctx.lang, 80, name=data.talent(self.talent_key).name),
                                 row=2, style=discord.ButtonStyle.secondary)
        skip.callback = self.skip
        self.add_item(skip)
        cancel = discord.ui.Button(label=label("btn_cancel", ctx.lang, 80), row=2, style=discord.ButtonStyle.secondary)
        cancel.callback = self.cancel
        self.add_item(cancel)
        tag_step(self, self.investigator_id, "talents", {"window": step.window}, preview=True)

    async def interaction_check(self, interaction):
        return await self.step.interaction_check(interaction)

    async def skip(self, it):
        await self.choose(it, None)

    async def cancel(self, it):
        if not self.edition.claim():
            return await self.edition.old(it, self.db_path)
        await replies.defer_private(it)
        # The original drafts retain their revision. A newer save invalidates them on read.
        await self.step.show(it, "talents", window=self.step.window, ticks=(self.step.selection.drafts,),
                             rev=None, content=self.step.t("pc_tal_cancelled"))

    async def choose(self, interaction, value):
        if not self.edition.claim():
            return await self.edition.old(interaction, self.db_path)
        await replies.defer_private(interaction)
        if value is not None:
            try:
                with get_conn(self.db_path) as conn:
                    svc, inv, _ = self.step.checked(conn, self.proposal.keys)
                    validation = ""
                    try:
                        svc.validate_choice(inv, data.talent(self.talent_key), value)
                    except CharacterError as error:
                        validation = localize(error.args[0], self.lang)
            except StaleScreen:
                return await self.step.show_stale(interaction)
            except CharacterError as error:
                return await self.step.refused(interaction, self.proposal, self.content, error)
            if validation:
                return await self.step.advance(interaction, self.proposal, self.content, validation=validation)
        await self.step.advance(interaction, self.proposal.answer(value), self.content)


class TalentChoiceModal(announcer.Modal):
    """The one-line form for a Lore name or a free-text choice."""

    def __init__(self, parent: TalentChoiceView):
        super().__init__(title=data.talent(parent.talent_key).name[:45], timeout=PANEL_TIMEOUT)
        tag_form(self, parent, marker="d" if isinstance(parent, CreationChoice) else "")
        self.parent = parent
        lore = talent_rules.choice_kind(parent.talent_key) == "lore"
        ph = text_choice_example(parent.talent_key, parent.lang)
        self.value_input = self.add_text(label("hc_modal_label", parent.lang, 45),
                                         getattr(parent, "unsaved", None), required=True,
                                         max_length=LABEL_MAX if lore else CHOICE_TEXT_MAX, placeholder=ph[:100])
        self.value_input.custom_id = "again:talent:" + parent.talent_key

    async def interaction_check(self, interaction):
        return await self.parent.interaction_check(interaction)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.choose(interaction, self.value_input.value)


async def set_choice(interaction: discord.Interaction, db_path: str, lang: str, investigator_id: int,
                     talent_key: str, value: str, redraw: Redraw = None, *, revision=None, expect_note=...) -> None:
    """Save the choice and reply privately. ``redraw``:
    the screen that asked for it (the creation Talents step) is drawn again, with the choice and the revision it now
    has, so it stays usable."""
    try:
        with get_conn(db_path) as conn:
            owner = builds.owner(interaction.user.id, investigator_id)
            inv, key, _, _, changed = PulpService(conn).set_talent_choice(
                owner, investigator_id, talent_key, value, expect_rev=revision, expect_note=expect_note)
    except talent_rules.ChoiceChanged:
        ctx = Ctx(db_path, owner, interaction.guild_id, lang, interaction.channel_id)
        text, controls = restore_award(ctx, investigator_id, talent_key, None, pending=value)
        return await replies.private(interaction, text, **controls)
    except StaleScreen:
        if redraw:
            return await replies.private(interaction, render("pc_choice_changed", lang))
        raise
    except CharacterError as e:
        await replies.reply_error(interaction, e, db_path)
        return
    if redraw:
        redraw.edition.claim()
    if inv.status == STATUS_READY:
        await replies.private(interaction, render("kp_applied" if changed else "hc_already_saved", lang))
    else:
        now = next(k for k in inv.talents if k == key)
        text = render("hc_set", _dl(lang), name=inv.name, talent=talent_display(now))
        if builds.current.get():
            return await redraw(interaction, text)
        await replies.private(interaction, text)
    if redraw is not None:
        await redraw()


async def ask_choice(interaction: discord.Interaction, db_path: str, lang: str, investigator_id: int,
                     talent_key: str, public: bool = False, redraw: Redraw = None) -> None:
    """After a talent is added (the interaction already answered): a private prompt for its choice, when it asks for
    one. ``redraw``: see set_choice."""
    if not talent_rules.choice_kind(talent_key):
        return
    view = TalentChoiceView(db_path, lang, interaction.user.id, investigator_id, talent_key, public, redraw)
    await replies.private(interaction, prompt_text(talent_key, lang), view=view)


class ChooseTalentView(_Owned):
    """Where talents are listed: a menu of the held talents that take a choice (each with its choice now, or "Not
    chosen yet"); picking one asks for its choice (a free text opens its form at once)."""

    def __init__(self, db_path: str, lang: str, owner_id: int, investigator_id: int, talents: Sequence[str],
                 public: bool = False, redraw: Redraw = None):
        super().__init__(db_path, lang, owner_id, investigator_id, redraw)
        self.public = public
        keys = choosable(talents)[:OPTIONS_MAX]
        options = [discord.SelectOption(
            label=data.talent(str(k)).name[:100], value=str(k),
            description=(label("hc_opt_missing", lang, 100) if talent_rules.needs_choice(k)
                         else label("hc_opt_current", _dl(lang), 100, value=getattr(k, "shown", "") or "")))
            for k in keys]
        self.pick = discord.ui.Select(placeholder=label("hc_choose_ph", lang, 150), options=options, row=0)
        self.pick.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.pick)
        if not public:
            self.tag()
        else:
            tag(self, "award", investigator_id)

    async def _picked(self, interaction: discord.Interaction) -> None:
        key = self.pick.values[0]
        if getattr(self, "recovered", False):
            ctx = Ctx(self.db_path, self.owner_id, interaction.guild_id, self.lang, interaction.channel_id)
            text, controls = restore_award(ctx, self.investigator_id, key, None)
            return await replies.private(interaction, text, **controls)
        view = TalentChoiceView(self.db_path, self.lang, self.owner_id, self.investigator_id, key, self.public,
                                self.redraw)
        if talent_rules.choice_kind(key) == "text":
            await interaction.response.send_modal(TalentChoiceModal(view))
            return
        text = self.with_notice(prompt_text(key, self.lang))
        if builds.current.get():
            return await replies.screen(interaction, text, view=view)
        if replies.on_private_screen(interaction):     # never a public post (/pulp talents is private everywhere)
            # The prompt is a new message, so this one would keep the pick under the same ID, and a client sends
            # nothing when that talent is picked again to change its choice: the menu is drawn again as new first.
            # Best effort: on a failed edit the IDs stay as the message shows them, and the prompt still goes.
            try:
                async with replies.host_lock(interaction):
                    with menu_reset.renewed(self):
                        await replies.update(interaction, view=self)
                delivery.not_an_answer(interaction)
            except (discord.HTTPException, discord.InteractionResponded, OSError):
                log.warning("Interaction %s: the talent menu could not be drawn again", interaction.id, exc_info=True)
        await replies.private(interaction, text, view=view)


def restore_award(ctx, iid, key, submission, *, pending=None):
    """Show the current answer and retain unsaved text on an authorized retry."""
    from engine.discord.form_drafts import incoming
    from engine.text.post_text import escape_lines
    with get_conn(ctx.db_path) as tx:
        inv = InvestigatorService(tx).get(ctx.owner_id, iid, include_archived=False)
    keys = choosable(inv.talents)
    lang = ctx.lang
    lines = [render("old_screen", lang)]
    if inv.status != STATUS_READY:
        return "\n".join(lines + [render("action_gone", lang)]), {}
    if not key:
        if not keys:
            return "\n".join(lines + [render("hc_none_left", lang)]), {}
        view = ChooseTalentView(ctx.db_path, lang, ctx.owner_id, iid, keys, public=True)
        view.recovered = True
        return "\n".join(lines + [render("hc_choose_ph", lang)]), {"view": view}
    talent = data.talent(key)
    if key not in keys or not talent:
        gone = render("talent_not_held", lang, key=talent.name) if talent else render("action_gone", lang)
        return "\n".join(lines + [gone]), {}
    held = next(k for k in keys if k == key)
    view = TalentChoiceView(ctx.db_path, lang, ctx.owner_id, iid, key, public=True)
    view.expect_note = held.note
    if held.note:
        lines.append(render("hc_saved_choice", lang, talent=talent.name, value=escape_lines(held.shown)))
    if submission and (values := incoming(submission)):
        pending = values[0]
    if pending is not None:
        if talent_rules.choice_kind(key) == "skill":
            pending = next((o.label for item in view.children for o in getattr(item, "options", ())
                            if o.value == pending), None)
        else:
            view.unsaved = pending
    if pending:
        lines.append(render("hc_pending", lang, value=escape_lines(pending)))
    elif held.note:
        lines.append(render("hc_replace", lang))
    return "\n".join(lines + [prompt_text(key, lang)]), {"view": view}


def choose_view(db_path: str, lang: str, owner_id: int, investigator_id: int, talents: Sequence[str],
                public: bool = False) -> Optional[ChooseTalentView]:
    """The "choose" menu, or None when no held talent takes a choice."""
    if not choosable(talents):
        return None
    return ChooseTalentView(db_path, lang, owner_id, investigator_id, talents, public)


__all__ = ["ChooseTalentView", "TalentChoiceModal", "TalentChoiceView", "ask_choice", "choosable",
           "choose_view", "prompt_text", "set_choice"]
