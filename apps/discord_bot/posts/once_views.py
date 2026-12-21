"""Shared replies and buttons that close after one successful press."""
from __future__ import annotations

from typing import Optional
import logging

import discord

from apps.discord_bot.posts import announcer
from apps.discord_bot.posts.panels import Ctx, OwnedView
from apps.discord_bot.posts.post_gate import refused     # an ended campaign, a hero gone
from apps.discord_bot.posts.post_views import drop_buttons, shown_view
from apps.discord_bot.posts.questions import Question

from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, render
from cocbot.pulp.service import PulpService

log = logging.getLogger(__name__)


def ctx_for(db_path: str, interaction: discord.Interaction, lang: str) -> Ctx:
    return Ctx(db_path=db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
               channel_id=getattr(interaction, "channel_id", None))


async def _say(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


class _OnceView(Question, OwnedView):
    """The owner's buttons on a posted result; the first press of any of them that acts closes them all. A refused
    press uses nothing up. ``about``: (investigator id, name) the result was about; a press while the owner acts
    with another investigator is refused."""

    def __init__(self, ctx: Ctx, about: Optional[tuple] = None):
        super().__init__(ctx)
        self.used = False
        self.about = about
        self.message = None
        self.keeper_campaign: Optional[int] = None     # a Keeper of this campaign may press for the player

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    def by_keeper(self, interaction: discord.Interaction) -> bool:
        """The presser is not the player but a Keeper or assistant of the campaign the buttons allow."""
        if self.keeper_campaign is None or str(interaction.user.id) == str(self.ctx.owner_id):
            return False
        with get_conn(self.ctx.db_path) as conn:
            return CampaignService(conn).role_of(self.keeper_campaign, interaction.user.id) in KEEPER_ROLES

    async def interaction_check(self, interaction: discord.Interaction) -> bool:  # type: ignore[override]
        if self.keeper_campaign is None:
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
                                                      getattr(interaction, "channel_id", None))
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

    def button(self, code: str, emoji: str, cb, **params) -> discord.ui.Button:
        b = discord.ui.Button(label=label(code, self.ctx.lang, 80, **params), emoji=emoji,
                              style=discord.ButtonStyle.primary)

        async def run(interaction: discord.Interaction) -> None:
            keeper = self.by_keeper(interaction)
            if (self.keeper_campaign is not None and not keeper
                    and str(interaction.user.id) != str(self.ctx.owner_id)):     # in plain words
                await _say(interaction, f"⚠️ {render('sw_w_not_yours_keeper', self.ctx.lang)}")
                return
            if self.used:
                await _say(interaction, f"⚠️ {render('nb_used', self.ctx.lang)}")
                return
            closed = refused(self.ctx.db_path, interaction, lambda: (
                getattr(self, "campaign_id", None) or self.keeper_campaign, self.about[0] if self.about else None))
            if closed is not None:
                await _say(interaction, closed)
                return
            why = self.precheck()               # the reason for the button, read now
            pinned_roll = getattr(self, "roll_subject", None) and b is getattr(self, "con_button", None)
            if why is None and not keeper and not pinned_roll:
                why = self._switched(interaction)
            if why is not None:
                await _say(interaction, f"⚠️ {why}")
                return
            self.used = True                    # taken now: a second press while this one runs is refused
            message = getattr(interaction, "message", None)
            if message is not None and self.message is None:
                self.message = message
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
    extra = {"view": view} if view is not None else {}
    try:
        await announcer.post(interaction, text, view)
    except discord.HTTPException:
        log.warning("Could not post a state line")
