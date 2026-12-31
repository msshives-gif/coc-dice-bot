"""Shared replies and buttons that close after one successful press."""
from __future__ import annotations

from dataclasses import replace
from typing import Optional
import logging

import discord

from engine.discord import announcer, replies
from apps.discord_bot.posts.panels import Ctx, OwnedView
from apps.discord_bot.play.post_gate import refused
from engine.discord.post_views import drop_buttons, shown_view
from apps.discord_bot.posts.questions import Question

from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import label, render
from cocbot.pulp.service import PulpService
from engine.table import audience

log = logging.getLogger(__name__)


class PlayFollowupView(Question, OwnedView):
    """The owner's buttons on a posted result; the first press of any of them that acts closes them all. A refused
    press uses nothing up. ``about``: (investigator id, name) the result was about; a press while the owner acts
    with another investigator is refused."""

    def __init__(self, ctx: Ctx, about: Optional[tuple] = None):
        super().__init__(ctx)
        self.used = False
        self.about = about
        self.refusal_name = about[1] if about else None     # the hero on the posted result: who can press
        self.message = None
        self.keeper_campaign: Optional[int] = None     # a Keeper of this campaign may press for the player

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    def by_keeper(self, interaction: discord.Interaction) -> bool:
        """The presser is not the player but a Keeper or assistant of the campaign the buttons allow (as read once
        at this press, when the button read it)."""
        read = getattr(self, "_read", None)
        if read is not None and read[0] == getattr(interaction, "id", None):
            return read[1]
        if self.keeper_campaign is None or str(interaction.user.id) == str(self.ctx.owner_id):
            return False
        with get_conn(self.ctx.db_path) as conn:
            return audience.is_gm(conn, self.keeper_campaign, interaction.user.id)

    def refresh_player(self):
        if getattr(self, "waiting_kind", "") and self.waiting_kind.startswith("con."):
            player = self.current_player(self.ctx.owner_id)
            if player != str(self.ctx.owner_id):
                self.ctx = replace(self.ctx, owner_id=int(player))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:  # type: ignore[override]
        if self.keeper_campaign is None:
            self.refresh_player()
            return await super().interaction_check(interaction)
        return True                             # the button itself answers who may press (run)

    def precheck(self) -> Optional[str]:
        """Why the buttons no longer apply at all, read before anything else (None: they may)."""
        return None

    def _switched(self, interaction: discord.Interaction) -> Optional[str]:
        if self.about is None:
            return None
        try:
            with get_conn(self.ctx.db_path) as conn:
                hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                      getattr(interaction, "channel_id", None), bound=self.about[0])
            if hero.inv.id == self.about[0]:
                return None
        except CharacterError:
            pass
        return render("nb_switched", self.ctx.lang, name=self.about[1])

    def close_on(self, message):
        """A ``then`` for a confirmation opened by one of these buttons: once it is confirmed, the buttons are used up
        (a Cancel leaves them live)."""
        async def then(_result) -> None:
            self.used = True
            for item in self.children:
                if hasattr(item, "disabled"):
                    item.disabled = True        # type: ignore[attr-defined]
            self.stop()
            if message is not None:
                try:
                    await message.edit(view=shown_view(self))
                except discord.HTTPException:
                    log.warning("Could not disable a next-step button")
        return then

    def button(self, code: str, emoji: str, cb, *, who: str = audience.ACTOR_OR_GM, **params) -> discord.ui.Button:
        """``who``: the button's audience where a Keeper may press the post (``actor``: the player's alone)."""
        b = discord.ui.Button(label=label(code, self.ctx.lang, 80, **params), emoji=emoji,
                              style=discord.ButtonStyle.primary)

        async def run(interaction: discord.Interaction) -> None:
            self.refresh_player()
            keeper = False
            if self.keeper_campaign is not None:        # the player, or a Keeper or assistant: one read of the role
                about = audience.About(campaign=self.keeper_campaign, actor=self.ctx.owner_id, name=self.refusal_name)
                why = audience.refusal(self.ctx.db_path, who, about, interaction.user.id)
                if why is not None:
                    hidden = replies.on_private_control(interaction)
                    await replies.refuse(interaction, why, self.ctx.db_path, audience=who,
                                         name=None if hidden else about.name, hidden=hidden)
                    return
                keeper = str(interaction.user.id) != str(self.ctx.owner_id)
            self._read = (getattr(interaction, "id", None), keeper)     # by_keeper answers from this read
            if self.used:
                await replies.refuse(interaction, "used", self.ctx.db_path)
                return
            # The campaign may have ended or the hero left.
            closed = refused(self.ctx.db_path, interaction, lambda: (
                getattr(self, "campaign_id", None) or self.keeper_campaign, self.about[0] if self.about else None))
            if closed is not None:
                await replies.private(interaction, closed)
                return
            why = self.precheck()               # the reason for the button, read now
            pinned_roll = getattr(self, "roll_subject", None) and b is getattr(self, "con_button", None)
            if why is None and not keeper and not pinned_roll:
                why = self._switched(interaction)
            if why is not None:
                await replies.private(interaction, f"⚠️ {why}")
                return
            self.used = True                    # taken now: a second press while this one runs is refused
            message = getattr(interaction, "message", None)
            if message is not None and self.message is None:
                self.message = message
            from cocbot.characters.acting import chosen
            subject = self.about[0] if self.about and not keeper else None
            with chosen(interaction.user.id, subject, resume=True):
                if await cb(interaction) is False:  # refused: nothing used up
                    self.used = False
                    return
            for item in self.children:
                if hasattr(item, "disabled"):
                    item.disabled = True        # type: ignore[attr-defined]
            self.stop()
            if message is not None:
                try:
                    await message.edit(view=shown_view(self))      # the whole joined view, if any
                except discord.HTTPException:
                    log.warning("Could not disable a next-step button")
        b.callback = run  # type: ignore[assignment]
        self.add_item(b)
        return b


async def post_followup(interaction: discord.Interaction, text: str, view=None) -> None:
    """A public line after a button's own answer (its view held, so its buttons go when it times out)."""
    await announcer.post(interaction, text, view)
