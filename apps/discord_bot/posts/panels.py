"""Context, timeouts, and database access for private panels."""
from __future__ import annotations

import logging
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Awaitable, Callable, Iterator, Optional, Tuple

import discord

from engine.discord import announcer, confirm, replies
from apps.discord_bot.posts.questions import Question
from engine.discord.screen_tags import tag
from cocbot.campaigns.keeper_sheet import follow_lines
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import check_current
from engine.errors import CharacterError, StaleScreen
from engine.storage.connection import get_conn, using_connection
from engine.text.i18n import label, render
from engine.storage.one_tx import one_tx
from engine.table import audience

log = logging.getLogger(__name__)

PANEL_TIMEOUT = 15 * 60  # ephemeral interaction tokens live 15 minutes


@dataclass(frozen=True)
class Ctx:
    db_path: str
    owner_id: int
    guild_id: Optional[int]
    lang: str = "en"          # display language: 'en' | 'zh' | 'both'
    channel_id: Optional[int] = None   # a campaign channel: the editor points to /adjust there


def ctx_for(db_path: str, interaction: discord.Interaction, lang: str) -> Ctx:
    return Ctx(db_path=db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
               channel_id=getattr(interaction, "channel_id", None))


@contextmanager
def service(ctx: Ctx, *, atomic: bool = False) -> Iterator[InvestigatorService]:
    with get_conn(ctx.db_path) as conn, (one_tx(conn) if atomic else nullcontext(conn)) as tx:
        yield InvestigatorService(tx)


class OwnedModal(announcer.Modal):
    def __init__(self, ctx: Ctx, title: str, investigator_id: Optional[int] = None, from_panel: bool = True,
                 rev: Optional[int] = None):
        super().__init__(title=title, timeout=PANEL_TIMEOUT)
        self.ctx = ctx
        self.investigator_id = investigator_id
        self.from_panel = from_panel
        tag(self, getattr(self, "page", "edit") if investigator_id else "create", investigator_id)
        self.rev = rev            # the revision of the values the form was filled with when it opened

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.ctx.owner_id, private=True),
                                   self.ctx.db_path)      # a form is always a private control

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        from apps.discord_bot.sheet.editor_views import render_panel
        return render_panel(self.ctx, self.investigator_id)    # type: ignore[arg-type]

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        from apps.discord_bot.sheet.editor_views import show_stale
        if isinstance(error, StaleScreen):
            await show_stale(interaction, self.ctx, error.character_id, self.redraw)
            return
        await replies.reply_error(interaction, error, self.ctx.db_path)

    async def apply(self, svc: InvestigatorService) -> Investigator:  # pragma: no cover - overridden
        raise NotImplementedError

    def compare_first(self) -> None:
        """StaleScreen when the screen this form was opened from is out of date (check_current): before what was
        typed is judged, so that is what the player hears first. A form with no revision compares nothing."""
        if self.investigator_id is not None:
            with service(self.ctx) as svc:
                check_current(svc.conn, self.investigator_id, self.rev)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor_views import render_panel
        self.compare_first()
        question = hasattr(self, "question_id")
        try:
            with (self.answering(interaction, "save") if question else nullcontext()), \
                    service(self.ctx, atomic=self.from_panel and not question) as svc:
                inv = await self.apply(svc)
                if self.from_panel:
                    # Render against the same transaction, including a Bio edit without a question.
                    with using_connection(self.ctx.db_path, svc.conn):
                        embed, view = render_panel(self.ctx, inv.id)
                    notice = None
                    if not svc.sheet_changed:
                        notice = render("sheet_unchanged", self.ctx.lang)
                        if question:
                            svc.conn.receipt = "unchanged"
                    elif inv.status == "ready":
                        follow = follow_lines(svc.conn, svc.sheet_follow, inv.name, self.ctx.lang)
                        notice = "\n".join([render("kp_applied", self.ctx.lang), *follow])
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        if self.from_panel:
            try:
                await interaction.response.edit_message(content=notice, embed=embed, view=view)
            except discord.HTTPException:
                # The save is committed even if Discord has dropped the original panel.
                send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
                try:
                    await send(content=notice, embed=embed, view=view, ephemeral=True)
                except discord.HTTPException:
                    log.warning("Saved investigator %s but could not refresh the editor", inv.id, exc_info=True)
        else:
            embed, view = self.created_screen(inv)
            await interaction.response.send_message(
                content=self.created_message(inv), embed=embed, view=view, ephemeral=True
            )

    def created_message(self, inv: Investigator) -> Optional[str]:
        return None

    def created_screen(self, inv: Investigator) -> Tuple[discord.Embed, discord.ui.View]:
        from apps.discord_bot.sheet.editor_views import render_panel
        return render_panel(self.ctx, inv.id)


class OwnedView(announcer.View):
    def __init__(self, ctx: Ctx, timeout: float = PANEL_TIMEOUT):
        super().__init__(timeout=timeout)
        self.ctx = ctx
        self.rev: Optional[int] = None       # the investigator's revision this screen was drawn from
        self.refusal_name: Optional[str] = None   # the hero a public post names: said to someone else who presses

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await replies.admit(interaction, audience.ACTOR, audience.About(
            actor=self.ctx.owner_id, name=getattr(self, "refusal_name", None)), self.ctx.db_path)

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        """The current version of this screen (after StaleScreen). Screens override it; by default the
        sheet editor of the investigator is drawn (show_stale)."""
        raise CharacterError("no screen of its own to redraw")

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:  # type: ignore[override]
        from apps.discord_bot.sheet.editor_views import show_stale
        if isinstance(error, StaleScreen):
            await show_stale(interaction, self.ctx, error.character_id, self.redraw)
            return
        await replies.reply_error(interaction, error, self.ctx.db_path)


def btn(ctx: Ctx, code: str, style=discord.ButtonStyle.secondary, emoji: Optional[str] = None,
        row: int = 0, disabled: bool = False) -> discord.ui.Button:
    return discord.ui.Button(label=label(code, ctx.lang, 80), style=style, emoji=emoji, row=row, disabled=disabled)


class ConfirmView(Question, OwnedView):
    """Two-step confirmation: the action runs only on Confirm, and is re-authorized then.

    A thin adapter over the shared confirmation (engine/discord/confirm.py): its two buttons are drawn there, in
    this game's words (red ✔️ Confirm, then Cancel), and a refusal is the shared one (OwnedView). Its callbacks stay
    the caller's until the caller's family moves onto the shared confirmation; the callers, and the update that
    moves each, are listed in docs/code/restart.md ("Confirmations"). With a stored question, Cancel withdraws it
    for good."""

    def __init__(self, ctx: Ctx, on_confirm: Callable[[discord.Interaction], Awaitable[None]],
                 on_cancel: Callable[[discord.Interaction], Awaitable[None]]):
        super().__init__(ctx)
        self._on_confirm, self._on_cancel = on_confirm, on_cancel
        self.confirm_button, self.cancel_button = confirm.buttons(
            label("kp_btn_confirm", ctx.lang, 80), label("kp_btn_cancel", ctx.lang, 80), danger=True, emoji="✔️",
            row=0)
        self.confirm_button.callback = self._confirm  # type: ignore[assignment]
        self.cancel_button.callback = self._cancel    # type: ignore[assignment]
        self.add_item(self.confirm_button)
        self.add_item(self.cancel_button)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        await self._on_confirm(interaction)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        if hasattr(self, "question_id"):
            try:
                with self.answering(interaction, "cancel", withdrawn=True):
                    pass
            except CharacterError as exc:
                await replies.reply_error(interaction, exc, self.ctx.db_path)
                return
        await self._on_cancel(interaction)
