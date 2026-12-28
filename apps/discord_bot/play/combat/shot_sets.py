"""Roll several shots or automatic fire and post the whole set."""
from __future__ import annotations

from functools import partial

import discord

from engine.discord import announcer, sheet_receipts, contests, replies
from apps.discord_bot.play.combat.appearance import ask_appearance
from cocbot.pulp.roll_talents import KeeperPicks
from apps.discord_bot.play.combat.combat_views import luck_on
from apps.discord_bot.play.combat.damage_text import damage_text
from apps.discord_bot.play.combat.damage_views import damage_view
from engine.errors import CharacterError
from cocbot.combat_sets import TargetsNeeded, auto_fire_roll, shots_roll
from engine.storage.connection import get_conn
from engine.text.i18n import localize, render
from cocbot.rolls.service import RollService
from cocbot.characters.check_target import CheckTargetError
from engine.storage.one_tx import one_tx


async def _post_set(db_path, interaction, dmg, plan, new, lang):
    if not new:
        await replies.private(interaction, f"{render('cb_replayed', lang)}\n{damage_text(dmg, lang, db_path=db_path, luck=False)}")
        return
    view = damage_view(db_path, dmg, lang, plan.private)
    text = damage_text(dmg, lang, db_path=db_path, luck=luck_on(view))
    if plan.private:
        sent = await replies.private(interaction, sheet_receipts.Receipt().with_text(text), view, track=True,
                                     allowed_mentions=discord.AllowedMentions.none())
        if sent is None:
            return await replies.delivery_problem(interaction, dmg.roll_id, path=db_path, stage="send")
    else:
        await announcer.post(interaction, text, view, attack=f"damage:{dmg.id}", fallback=False,
                             check=partial(contests.check_destination, db_path, interaction.channel_id))
    if any(v.get("aug") for v in dmg.detail["volleys"]):
        from apps.discord_bot.play.rolls.after_roll import after_augment
        with get_conn(db_path) as conn:
            first = RollService(conn)._get(dmg.roll_id)
        await after_augment(db_path, interaction, first, lang)


async def several_shots(db_path: str, interaction: discord.Interaction, args, lang: str) -> int | None:
    """/check shots: the shots, then one post (split when long) with Armour and Apply, as automatic fire."""
    from apps.discord_bot.play.combat.ammo_views import ask_targets, empty_reply
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as db, one_tx(db) as conn:
            dmg, plan, new = shots_roll(conn, interaction.user.id, interaction.guild_id, channel, args, lang,
                                        getattr(interaction, "id", None))
    except KeeperPicks as k:
        await ask_appearance(db_path, interaction, args, lang, k)
        return
    except TargetsNeeded:                                # one target or two, asked first
        await ask_targets(db_path, interaction, args, lang)
        return
    except CheckTargetError as e:
        await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        if not await empty_reply(db_path, interaction, e, lang, hidden=args.hidden):     # an empty gun offers Reload
            await replies.reply_error(interaction, e, db_path)
        return
    await _post_set(db_path, interaction, dmg, plan, new, lang)
    return dmg.roll_id


async def auto_fire(db_path: str, interaction: discord.Interaction, args, lang: str) -> None:
    """/check bullets: the volleys, then one summary post (split when long) with Armour and Apply."""
    from apps.discord_bot.play.combat.ammo_views import empty_reply
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as db, one_tx(db) as conn:
            dmg, plan, new = auto_fire_roll(conn, interaction.user.id, interaction.guild_id, channel, args, lang,
                                            getattr(interaction, "id", None))
    except KeeperPicks as k:
        await ask_appearance(db_path, interaction, args, lang, k)
        return
    except CheckTargetError as e:
        await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        if not await empty_reply(db_path, interaction, e, lang, hidden=args.hidden):     # an empty gun offers Reload
            await replies.reply_error(interaction, e, db_path)
        return
    await _post_set(db_path, interaction, dmg, plan, new, lang)
