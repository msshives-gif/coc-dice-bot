"""Insane talent consequences on the roll, and Insane constitution before taking a hit."""
from __future__ import annotations

import discord

from cocbot.campaigns.checks import plan_check
from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.pulp import insane_failures as F
from cocbot.pulp.one_tx import one_tx
from cocbot.pulp.roll_talents import RollTalentService
from cocbot.ui.pulp_text import data_lang, talent_display


def result_line(conn, roll, lang):
    from apps.discord_bot.combat_views import hit_text
    from cocbot.pulp.table_effects import halved
    lang = data_lang(lang)
    f = F.current(conn, roll)
    if not f:
        incoming = F.resisted_hit(conn, roll)
        if incoming:
            return render("fx17d2_half", lang, damage=incoming, half=halved(incoming))
        return None
    if f.key not in F.INJURY and f.key not in F.DURATION:
        return None
    if f.key in F.INJURY:
        effect = render("fx17d2_injury", lang, hit=hit_text(f.result, lang))
        if f.result["db_unknown"]:
            effect += " " + render("fx17d2_unknown", lang)
    else:
        effect = render("fx17d2_" + f.key, lang, n=f.result["total"])
        if f.incoming:
            effect += " " + render("fx17d2_full", lang, damage=f.incoming)
    if f.applied:
        effect += " " + render("fx17d2_done", lang)
    return render("fx17d2_result", lang, talent=talent_display(f.key), effect=effect)


def injury_button(parent, roll, damage):
    button = discord.ui.Button(style=discord.ButtonStyle.danger,
                               label=label("fx17d2_apply", parent.lang, 80, damage=damage, hero=roll.investigator_name))

    async def press(interaction):
        from apps.discord_bot.adjust_commands import post_result
        from apps.discord_bot.pulp_next import _redraw_roll
        from apps.discord_bot.roll_views import _err, _reply
        try:
            with get_conn(parent.db_path) as conn, one_tx(conn) as tx:
                res = F.apply(tx, parent.roll_id, interaction.user.id, interaction.id)
        except CharacterError as e:
            await _reply(interaction, _err(e, parent.lang))
            return
        await post_result(parent.db_path, interaction, res, parent.lang, first_hit=True)
        await _redraw_roll(parent, interaction.message)
    button.callback = press
    return button


def con_view(db_path, hero, damage, lang, preview_id):
    """The private wound preview is for one hero and one amount. The check has ordinary Luck and Push."""
    if not damage or F.CON not in hero.inv.talents:
        return None
    cid = hero.ctx.campaign.id if hero.ctx else None
    iid = hero.inv.id
    view = discord.ui.View(timeout=900)
    button = discord.ui.Button(label=label("fx17d2_con", lang, 80), style=discord.ButtonStyle.primary)

    async def press(interaction):
        from apps.discord_bot.pulp_next import hold
        from apps.discord_bot.roll_views import _reply, roll_embed, roll_view
        user, guild, channel = interaction.user.id, interaction.guild_id, interaction.channel_id
        try:
            with get_conn(db_path) as conn, one_tx(conn) as tx:
                from cocbot.campaigns.standing import require_pulp
                require_pulp(tx, cid)
                plan = plan_check(tx, user, guild, channel, "CON")
                inv = plan.target.investigator
                if (not inv or inv.id != iid or (plan.campaign.id if plan.campaign else None) != cid
                        or (cid is not None and not plan.context)):
                    raise InvalidState(Msg("pulp_changed"))
                out = RollTalentService(tx).check(plan, user, guild_id=guild, channel_id=channel, declare=F.CON,
                                                  request_id=f"insane_con:{preview_id}")
                if out.replayed:
                    raise InvalidState(Msg("nb_used"))
                roll = out.roll
                F.remember_hit(tx, roll, damage)
        except (CharacterError, CheckTargetError) as e:
            await _reply(interaction, localize(e.args[0], lang))
            return
        view.stop()
        name = interaction.user.display_name
        after = roll_view(db_path, roll, name, lang)
        kwargs = {"view": after} if after else {}
        hold(after, await interaction.response.send_message(embed=roll_embed(db_path, roll, name, lang), **kwargs))
    button.callback = press
    view.add_item(button)
    return view
