"""Pulp p. 77. Resume an opposed side or a shooting set after a Keeper approves the use of looks."""
from dataclasses import replace
from functools import partial

import discord

from apps.discord_bot.posts import replies
from cocbot.rolls.check_run import args_pick, verify_request
from engine.storage.connection import get_conn
from engine.text.i18n import render
from engine.storage.one_tx import one_tx
from cocbot.pulp.roll_talents import KeeperPicks
from cocbot.rolls.service import RollService
from cocbot.campaigns.questions import revise
from cocbot.rolls.opposed import answer, start
from cocbot.combat_sets import auto_fire_roll, shots_roll


async def ask_appearance(db_path, interaction, args, lang, pending: KeeperPicks, modal=None):
    from apps.discord_bot.play.rolls.keeper_pick_views import keeper_request
    text, view = keeper_request(db_path, pending.plan, pending.ask, args, roller=interaction.user.id,
                                display_name=interaction.user.display_name, lang=lang, guild_id=interaction.guild_id,
                                channel_id=interaction.channel_id, request_id=interaction.id)
    with get_conn(db_path) as conn:
        revise(conn, view.question_id, appearance=modal.parent.roll_id if modal else None)
    view.resume = partial(resume_appearance, modal)
    await interaction.response.send_message(text, view=view)
    view.sent()


def resume_appearance(modal, view, interaction, declare):
    """Return the post to send once the transaction commits and the question closes."""
    from apps.discord_bot.play.rolls.opposed_views import opposed_check_plan
    from apps.discord_bot.play.rolls.keeper_pick_views import post_request_roll
    db, lang, uid = view.db_path, view.lang, interaction.user.id
    guild, channel = view.guild_id, view.channel_id
    args = replace(view.args, declare=declare)
    with get_conn(db) as conn, one_tx(conn) as tx:
        plan = opposed_check_plan(uid, guild, channel, args.target_or_skill, lang)(tx)
        verify_request(tx, plan, (view.campaign_id, view.investigator_id), view.picked_by_id if declare else None)
        if args.bullets or args.shots > 1:
            roll = auto_fire_roll if args.bullets else shots_roll
            dmg, plan, new = roll(tx, uid, guild, channel, args, lang, view.request_id, keeper_picked=bool(declare))
            return _post_set(db, interaction, dmg, plan, new, lang)
        options = dict(guild_id=guild, channel_id=channel, bonus_penalty=args.bonus_penalty,
                       pick=args_pick(tx, plan, args, lang), declare=declare, keeper_picked=bool(declare))
        if modal is None:
            first = start(RollService(tx), plan, uid, talents=args.talents, **options)
            return _post_start(db, interaction, first, lang)
        out = answer(RollService(tx), modal.parent.roll_id, uid, lambda _: plan, **options)
        if out.already:
            return interaction.edit_original_response(content=render("po_already", lang), view=None)
        return modal.post_answer(interaction, args, out, partial(post_request_roll, interaction, lang))


async def _post_start(db, interaction, first, lang):
    from apps.discord_bot.play.rolls.opposed_views import OpposedView
    from apps.discord_bot.posts.post_views import hold
    from apps.discord_bot.play.rolls.keeper_pick_views import post_request_roll
    view = OpposedView(db, first, interaction.user.display_name, lang)
    hold(view, await post_request_roll(interaction, lang, None, view, embed=view.embed(first, started=True)))


async def _post_set(db, interaction, dmg, plan, new, lang):
    from apps.discord_bot.play.combat.damage_text import damage_text
    from apps.discord_bot.play.combat.damage_views import damage_view
    from apps.discord_bot.play.combat.combat_views import luck_on
    from apps.discord_bot.play.rolls.keeper_pick_views import post_request_roll
    view = damage_view(db, dmg, lang, plan.private) if new else None
    text = damage_text(dmg, lang, luck=new and luck_on(view), db_path=db)
    await replies.send_parts(partial(post_request_roll, interaction, lang), interaction.followup.send, text, view,
                     allowed_mentions=discord.AllowedMentions.none())
