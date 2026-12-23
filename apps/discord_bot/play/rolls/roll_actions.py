"""Check the acting hero and redraw the roll post."""
from __future__ import annotations

from typing import Optional
import logging

import discord

from engine.discord import replies
from engine.discord.post_views import drop_buttons, hold

from engine.errors import CharacterError
from engine.text.i18n import Msg
from engine.storage.connection import get_conn
from engine.table import audience
from engine.text import refusals
from cocbot.pulp.service import PulpService
from cocbot.rolls.service import RollService

log = logging.getLogger(__name__)


def hero_refusal(db_path: str, interaction: discord.Interaction, roll) -> Optional[Msg]:
    """None when the presser is the roller and still acts here with the roll's investigator, else the refusal (for
    replies.reply_error). A missing roll says only who can use such a control."""
    if roll is None:
        return refusals.message(audience.NOT_YOURS, private=True)
    if why := audience.refusal(db_path, audience.ACTOR, audience.About(actor=roll.user_id), interaction.user.id):
        hidden = roll.private or roll.visibility == "concealed" or replies.on_private_control(interaction)
        return refusals.message(why, audience.ACTOR, name=None if hidden else roll.investigator_name, private=hidden)
    try:
        with get_conn(db_path) as conn:
            hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                  getattr(interaction, "channel_id", None))
    except CharacterError:
        return Msg("nb_other_hero")
    return None if hero.inv.id == roll.investigator_id else Msg("nb_other_hero")


async def redraw_roll(parent, message) -> None:
    """The roll's message drawn again (its line and buttons as they now stand)."""
    if message is None:
        return
    from apps.discord_bot.play.rolls.check_post import roll_embed
    from apps.discord_bot.play.rolls.roll_views import roll_view
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    if roll is None:
        return
    if getattr(parent, "recovery", False):
        parent.message = message
        await drop_buttons(parent)
        return
    view = roll_view(parent.db_path, roll, parent.display_name, parent.lang)
    try:
        await message.edit(embed=roll_embed(parent.db_path, roll, parent.display_name, parent.lang, parent.extra_lines),
                           view=view)
        hold(view, message)
    except discord.HTTPException:
        log.warning("Could not redraw roll %s after its next step", parent.roll_id)
