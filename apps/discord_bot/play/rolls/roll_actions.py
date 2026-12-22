"""Check who can act on a roll, whether the action was taken, and redraw the post."""
from __future__ import annotations

from typing import Optional
import logging

import discord

from apps.discord_bot.posts.post_views import drop_buttons, hold

from cocbot.characters.collection import playing_campaign
from cocbot.errors import CharacterError
from cocbot.db.connection import get_conn
from cocbot.pulp.service import PulpService
from cocbot.rolls.service import RollService
from cocbot.rulesets import PULP

log = logging.getLogger(__name__)


def pulp_action_recorded(conn, key: str) -> bool:
    return conn.execute("SELECT 1 FROM pulp_events WHERE request_id=?", (key,)).fetchone() is not None


def hero_owns_roll(conn, roll, sides: bool = False) -> bool:
    """A Pulp hero's own roll whose Luck is the hero's (not a Keeper's or an outsider's roll in a campaign channel, nor
    a campaign participant's roll outside the campaign's channels, where its numbers cannot change). ``sides``:
    a side of an opposed roll counts too."""
    return (roll.rules.ruleset == PULP and roll.investigator_id is not None and roll.luck_scope != "none"
            and roll.replaced_by is None and (sides or roll.opposed_of is None)
            and not (roll.luck_scope == "personal" and playing_campaign(conn, roll.investigator_id)))


def hero_refusal(db_path: str, interaction: discord.Interaction, roll) -> Optional[str]:
    """None when the presser is the roller and still acts here with the roll's investigator, else the refusal code."""
    if roll is None or str(interaction.user.id) != str(roll.user_id):
        return "nb_not_yours"
    try:
        with get_conn(db_path) as conn:
            hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                  getattr(interaction, "channel_id", None))
    except CharacterError:
        return "nb_other_hero"
    return None if hero.inv.id == roll.investigator_id else "nb_other_hero"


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
