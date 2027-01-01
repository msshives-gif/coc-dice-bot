"""Check the acting hero and redraw the roll post."""
from __future__ import annotations

from typing import Optional
import logging

import discord

from engine.table import shown_ids
from engine.discord import sheet_receipts, delivery, replies
from engine.discord.roll_address import remember
from engine.discord.post_views import JoinedView, current_view, hold

from engine.errors import CharacterError
from engine.text.i18n import Msg, render
from engine.storage.connection import get_conn
from engine.table import audience, results
from engine.text import refusals
from cocbot.pulp.service import PulpService
from cocbot.rolls.service import RollService

log = logging.getLogger(__name__)


def roll_number(message):
    """Use the roll footer, never a sheet or campaign number. Only a hint, not authorization."""
    for embed in getattr(message, "embeds", ()):
        footer = getattr(getattr(embed, "footer", None), "text", None) or ""
        number = footer.rsplit("#", 1)[-1]
        if shown_ids.normalise(number) is not None and any(footer.endswith(render("b16p1_w_roll_no", lang).format(id=number))
                                      for lang in ("en", "zh")):
            return number.strip().lower()
    return None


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
                                                  getattr(interaction, "channel_id", None), bound=roll.investigator_id)
    except CharacterError:
        return Msg("nb_other_hero")
    return None if hero.inv.id == roll.investigator_id else Msg("nb_other_hero")


async def sent_roll(it, path, roll, view, sent, *, context=None, replaces=None):
    """Bookkeeping is independent of what follows a committed roll."""
    try:
        message = getattr(sent, "resource", sent)
        if message is None and hasattr(it, "original_response"):
            message = await it.original_response()
        if view is not None or replaces is not None:
            hold(view, message)
        if (roll.private or roll.visibility == "concealed" or not hasattr(message, "id")
                or getattr(getattr(message, "flags", None), "ephemeral", False)):
            return
        if context is None and getattr(view, "display_name", None):
            context = dict(name=view.display_name)
        remember(path, roll.channel_id, roll.id, message, roll.opposed_of,
                 context=context, replaces=replaces)
    except Exception:
        log.exception("Could not track roll %s for request %s", roll.id, it.id)
        stage = "lookup" if roll.private or roll.visibility == "concealed" else "address"
        await replies.delivery_problem(it, roll.id, stage=stage, partial=True, path=path)


def current_card(path, number, name, lang, extra=(), *, original=False):
    """Read after taking the message lock. The original presenter can differ from the player."""
    from apps.discord_bot.play.rolls.check_post import roll_embed
    from apps.discord_bot.play.rolls.roll_views import roll_view
    with get_conn(path) as conn:
        roll = RollService(conn)._get(number)
        context = results.post_context(conn, number, roll.channel_id) if roll and not roll.private else {}
    if not roll or roll.replaced_by:
        raise LookupError("The message now holds a different roll")
    if original or "keeper" in context:
        name = context.get("name", name)
    view = roll_view(path, roll, name, lang)
    if "keeper" in context:
        from apps.discord_bot.play.rolls.followup_checks import delegation
        extra = [delegation(roll, view, lang, context)]
    return roll_embed(path, roll, name, lang, extra), view


async def remove_spent(view: discord.ui.View, path, number, interaction, button, message) -> None:
    """Retire one control on a host that keeps its own presentation."""
    if message is not None:
        try:
            async with delivery.edit_lock(path, interaction.channel_id, getattr(message, "id", None)):
                if not current_view(view, message):
                    return
                paid = getattr(view, "spent_fumble", None)
                changes = {"content": paid} if paid else {}
                if isinstance(view, JoinedView):
                    with view.without(button):
                        await message.edit(view=view if view.children else None, **changes)
                else:
                    view.remove_item(button)
                    await message.edit(view=view if view.children else None, **changes)
                delivery.shown(interaction)
                hold(view if view.children else None, message)
        except Exception:
            log.exception("Could not remove a spent button on roll %s", number)
            await replies.delivery_problem(interaction, number, partial=delivery.seen(interaction), path=path,
                                           stage="private" if replies.on_private_control(interaction) else "update")


async def redraw_roll(parent, message, interaction, *, check=None, ruled_push=None) -> None:
    """The roll's message drawn again (its line and buttons as they now stand)."""
    if message is None:
        return
    try:
        async with delivery.edit_lock(parent.db_path, interaction.channel_id, getattr(message, "id", None)):
            if check:
                check()
            if getattr(parent, "recovery", False):
                from engine.discord.post_views import drop_current
                await drop_current(parent, message, interaction=interaction)
                return
            embed, view = current_card(parent.db_path, parent.roll_id, parent.display_name,
                                       parent.lang, parent.extra_lines)
            from apps.discord_bot.posts.waiting import redrawn_roll, treatment_ruling
            changes = (treatment_ruling(message, embed, parent, ruled_push) if ruled_push
                       else redrawn_roll(message, parent, view))
            await message.edit(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none(), **changes)
            delivery.shown(interaction)
            hold(view, message)
    except sheet_receipts.DestinationChanged:
        return
    except Exception:
        log.exception("Could not redraw roll %s after its next step", parent.roll_id)
        await replies.delivery_problem(interaction, parent.roll_id, partial=delivery.seen(interaction), path=parent.db_path)
