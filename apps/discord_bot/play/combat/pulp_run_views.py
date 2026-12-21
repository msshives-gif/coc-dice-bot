"""Fight and Keeper buttons shared by checks, sets and opposed rolls."""
from __future__ import annotations

import discord

from cocbot.rolls.outcome import outcome
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, render
from cocbot.pulp import runs
from cocbot.pulp.one_tx import one_tx
from cocbot.rolls.service import RollService
from cocbot.combat_luck import set_of
from apps.discord_bot.posts.replies import _err, _lang


def controls(conn, roll, db_path, lang, opposed=None):
    """Return a drawer so existing posts with no other buttons can supply a view."""
    if roll is None or roll.investigator_id is None or roll.subject_kind != "skill":
        return None
    run = runs.of_roll(conn, roll.id)
    if run is None:
        return None
    waiting = outcome(roll).waiting
    can_end = run.active or run.end == runs.WAIT
    if not waiting and not can_end:
        return None

    def add(view):
        from apps.discord_bot.posts.questions import Decision
        ruling, ending = Decision(), Decision()
        if not view.children:
            view.timeout = runs.QUIET_SECONDS

        def button(key, style, hit=None):
            action = label(key, lang, 80)
            title = (label("fx17z_control", lang, 80, action=action, id=roll.id, hero=roll.investigator_name)
                     if opposed is not None else action)
            b = discord.ui.Button(label=title, style=style)

            question = ending if hit is None else ruling
            question.children += (b,)

            async def callback(interaction):
                from apps.discord_bot.play.rolls.check_post import roll_embed
                from apps.discord_bot.play.rolls.roll_views import roll_view
                actor = interaction.user.id
                caller = _lang(db_path, actor, getattr(interaction, "locale", None))
                try:
                    with question.answering(interaction, key) as tx:
                        from cocbot.campaigns.standing import require_pulp
                        require_pulp(tx, roll.campaign_id)
                        if hit is None:
                            hero = runs.end_fight(tx, actor, run.run_id)
                        else:
                            now = runs.choose(tx, actor, roll.id, hit)
                            status = runs.ruling_status(tx, now, lang)
                            comparison = None
                            if now.opposed_of is not None:
                                from cocbot.rolls.opposed import answered
                                comparison = answered(RollService(tx), now.opposed_of)
                except CharacterError as e:
                    await interaction.response.send_message(_err(e, caller), ephemeral=True)
                    return
                if hit is None:
                    await interaction.response.send_message(render("fx17b2_over", lang, hero=hero),
                                                            allowed_mentions=discord.AllowedMentions.none())
                    return
                line = render("fx17b2_ruled", lang, id=now.id, choice=Msg(key)) + "\n" + status
                if getattr(view, "recovery", False):
                    # /rolls is private. Send the ruling and next steps back to the table.
                    with get_conn(db_path) as c:
                        group = set_of(c, now.id)
                    if group:
                        from apps.discord_bot.play.combat.damage_text import damage_text
                        from apps.discord_bot.play.combat.damage_views import damage_view
                        from apps.discord_bot.play.combat.combat_views import luck_on
                        from apps.discord_bot.play.sanity.sanity_day_views import send_post
                        damage = group[0]
                        fresh = damage_view(db_path, damage, lang)
                        text = line + "\n" + damage_text(damage, lang, db_path=db_path, luck=luck_on(fresh))
                        await send_post(interaction, text, fresh, allowed_mentions=discord.AllowedMentions.none())
                    elif now.opposed_of is not None:
                        from apps.discord_bot.play.rolls.opposed_views import OpposedView, post_outcome
                        first = comparison.first if comparison else now
                        original = OpposedView(db_path, first, first.investigator_name, lang)
                        if comparison:
                            await post_outcome(original, interaction, comparison, interaction.response.send_message, line)
                        else:
                            await interaction.response.send_message(line, embed=original.embed(now, started=True),
                                                                    view=original)
                    else:
                        from apps.discord_bot.posts.post_views import hold
                        fresh = roll_view(db_path, now, view.display_name, lang)
                        sent = await interaction.response.send_message(
                            line, embed=roll_embed(db_path, now, view.display_name, lang), view=fresh)
                        hold(fresh, sent)
                    return
                if comparison is not None:
                    from apps.discord_bot.play.rolls.opposed_views import post_outcome
                    await post_outcome(opposed, interaction, comparison, interaction.response.send_message, line)
                elif opposed is not None:
                    await interaction.response.edit_message(content=line, embed=opposed.embed(now, started=True),
                                                            view=type(opposed)(db_path, now, opposed.names[now.id], lang))
                elif hasattr(view, "damage_id"):
                    from apps.discord_bot.play.combat.combat_luck_views import redraw_fresh
                    await interaction.response.send_message(line)
                    await redraw_fresh(view, interaction.message, interaction.followup.send)
                else:
                    name = view.display_name
                    from apps.discord_bot.posts.post_views import hold
                    fresh = roll_view(db_path, now, name, lang)
                    hold(fresh, getattr(interaction, "message", None))
                    await interaction.response.edit_message(content=line, embed=roll_embed(db_path, now, name, lang),
                                                            view=fresh)
            b.callback = callback
            view.add_item(b)
            view.__dict__.setdefault("run_buttons", []).append(b)

        if waiting:
            dodge = run.talent_key == runs.HARD_TO_HIT
            button("fx17b2_dodged" if dodge else "fx17b2_hit", discord.ButtonStyle.success, True)
            button("fx17b2_failed" if dodge else "fx17b2_miss", discord.ButtonStyle.danger, False)
        if can_end:
            button("fx17b2_end", discord.ButtonStyle.secondary)
        for part, kind in ((ruling, "verdict"), (ending, "end")):
            if part.children:
                part.ask(db_path, "run." + kind, "keeper" if kind == "verdict" else "either",
                         user=roll.user_id, campaign=roll.campaign_id, investigator=roll.investigator_id,
                         roll=roll.id, data=dict(run=run.run_id))
    return add
