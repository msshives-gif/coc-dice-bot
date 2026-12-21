"""Context, timeouts, database access and error replies for private panels."""
from __future__ import annotations

import logging
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Awaitable, Callable, Iterator, Optional, Tuple

import discord

from apps.discord_bot.posts import announcer
from apps.discord_bot.posts.questions import Question
from apps.discord_bot.posts.screen_tags import tag
from cocbot.campaigns.keeper_sheet import follow_lines
from cocbot.characters.models import Investigator
from cocbot.characters.service import CharacterError, InvestigatorService, StaleScreen, check_current
from cocbot.db.connection import get_conn, using_connection
from cocbot.i18n import Msg, label, localized_names, localize, render
from cocbot.preferences import get_language      # in the reader's language, not the panel owner's
from cocbot.pulp.one_tx import one_tx
from cocbot.ui.pulp_text import readable_rulesets

log = logging.getLogger(__name__)

PANEL_TIMEOUT = 15 * 60  # ephemeral interaction tokens live 15 minutes


@dataclass(frozen=True)
class Ctx:
    db_path: str
    owner_id: int
    guild_id: Optional[int]
    lang: str = "en"          # display language: 'en' | 'zh' | 'both'
    channel_id: Optional[int] = None   # a campaign channel: the editor points to /adjust there


@contextmanager
def service(ctx: Ctx, *, atomic: bool = False) -> Iterator[InvestigatorService]:
    with get_conn(ctx.db_path) as conn, (one_tx(conn) if atomic else nullcontext(conn)) as tx:
        yield InvestigatorService(tx)


def error_text(err: Exception, ctx: Optional[Ctx] = None) -> str:
    """User-facing text for an error, localized when it carries a Msg and the language is known."""
    if not isinstance(err, CharacterError):
        return "⚠️ Something went wrong. Please try again."
    payload = err.args[0] if err.args else str(err)
    if isinstance(payload, Msg):
        readable = readable_rulesets(payload)          # ruleset codes shown as names
        if ctx is not None and ctx.lang != "en":
            with get_conn(ctx.db_path) as conn:
                return f"⚠️ {localize(readable, ctx.lang, localized_names(conn))}"
        if readable is not payload:
            return f"⚠️ {readable}"
    return f"⚠️ {err}"


async def reply_error(interaction: discord.Interaction, err: Exception, ctx: Optional[Ctx] = None) -> None:
    msg = error_text(err, ctx)
    if not isinstance(err, CharacterError):
        log.exception("Unhandled error in character UI", exc_info=err)
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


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
        return interaction.user.id == self.ctx.owner_id

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        from apps.discord_bot.sheet.editor_views import render_panel
        return render_panel(self.ctx, self.investigator_id)    # type: ignore[arg-type]

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        from apps.discord_bot.sheet.editor_views import show_stale
        if isinstance(error, StaleScreen):
            await show_stale(interaction, self.ctx, error.investigator_id, self.redraw)
            return
        await reply_error(interaction, error, self.ctx)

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
            await reply_error(interaction, e, self.ctx)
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

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.owner_id:
            with get_conn(self.ctx.db_path) as conn:
                lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
            await interaction.response.send_message(render("panel_not_yours", lang), ephemeral=True)
            return False
        return True

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        """The current version of this screen (after StaleScreen). Screens override it; by default the
        sheet editor of the investigator is drawn (show_stale)."""
        raise CharacterError("no screen of its own to redraw")

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:  # type: ignore[override]
        from apps.discord_bot.sheet.editor_views import show_stale
        if isinstance(error, StaleScreen):
            await show_stale(interaction, self.ctx, error.investigator_id, self.redraw)
            return
        await reply_error(interaction, error, self.ctx)


def btn(ctx: Ctx, code: str, style=discord.ButtonStyle.secondary, emoji: Optional[str] = None,
        row: int = 0, disabled: bool = False) -> discord.ui.Button:
    return discord.ui.Button(label=label(code, ctx.lang, 80), style=style, emoji=emoji, row=row, disabled=disabled)


class ConfirmView(Question, OwnedView):
    """Two-step confirmation: the action runs only on Confirm, and is re-authorized then."""

    def __init__(self, ctx: Ctx, on_confirm: Callable[[discord.Interaction], Awaitable[None]],
                 on_cancel: Callable[[discord.Interaction], Awaitable[None]]):
        super().__init__(ctx)
        self._on_confirm, self._on_cancel = on_confirm, on_cancel
        self.confirm_button = btn(ctx, "kp_btn_confirm", discord.ButtonStyle.danger, "✔️")
        self.cancel_button = btn(ctx, "kp_btn_cancel")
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
                await reply_error(interaction, exc, self.ctx)
                return
        await self._on_cancel(interaction)
