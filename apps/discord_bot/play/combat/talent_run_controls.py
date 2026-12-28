"""Verdict and end buttons for an insane talent run."""
from __future__ import annotations

import discord

from engine.discord import contests, replies
from engine.discord.post_views import hold
from cocbot.rolls.outcome import outcome
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, render
from cocbot.pulp import runs
from cocbot.rolls.service import RollService
from cocbot.combat_luck import set_of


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
        view.run_timeout = runs.QUIET_SECONDS
        if not view.children:
            view.timeout = view.run_timeout

        def button(key, style, hit=None):
            action = label(key, lang, 80)
            title = (label("fx17z_control", lang, 80, action=action, id=roll.shown, hero=roll.investigator_name)
                     if opposed is not None else action)
            b = discord.ui.Button(label=title, style=style)

            question = ending if hit is None else ruling
            question.children += (b,)

            async def callback(interaction):
                from apps.discord_bot.play.rolls.contest import Contest, post_outcome
                from apps.discord_bot.play.rolls.check_post import roll_embed
                from apps.discord_bot.play.rolls.roll_views import roll_view
                actor = interaction.user.id
                try:
                    from apps.discord_bot.play.rolls.comparisons import validate_question
                    with question.answering(interaction, key, validate=validate_question) as tx:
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
                    await replies.reply_error(interaction, e, db_path)
                    return
                from engine.discord import delivery
                from apps.discord_bot.play.rolls.roll_actions import sent_roll

                async def publish():
                    if roll.opposed_of:
                        contests.check_destination(db_path, interaction.channel_id)
                    if hit is None:
                        await interaction.response.send_message(render("fx17b2_over", lang, hero=hero),
                                                                allowed_mentions=discord.AllowedMentions.none())
                        return
                    line = render("fx17b2_ruled", lang, id=now.shown, choice=Msg(key)) + "\n" + status
                    if getattr(view, "recovery", False):
                        # /rolls is private. Send the ruling and next steps back to the table.
                        with get_conn(db_path) as c:
                            group = set_of(c, now.id)
                        if group:
                            from apps.discord_bot.play.combat.damage_text import damage_text
                            from apps.discord_bot.play.combat.damage_views import damage_view
                            from apps.discord_bot.play.combat.combat_views import luck_on
                            damage = group[0]
                            fresh = damage_view(db_path, damage, lang)
                            text = line + "\n" + damage_text(damage, lang, db_path=db_path, luck=luck_on(fresh))
                            await replies.send_parts(interaction.response.send_message, interaction.followup.send,
                                                     text, fresh, allowed_mentions=discord.AllowedMentions.none())
                        elif now.opposed_of is not None:
                            first = comparison.first if comparison else now
                            original = Contest(db_path, first, first.investigator_name, lang, recovery=bool(comparison))
                            if comparison:
                                await post_outcome(original, interaction, comparison, interaction.response.send_message, line)
                            else:
                                sent = await interaction.response.send_message(line, embed=original.embed(now, started=True),
                                                                        view=original)
                                await sent_roll(interaction, db_path, now, original, sent)
                                contests.watch(interaction, original)
                        else:
                            name = getattr(view, "display_name", None) or now.investigator_name   # a host may have none
                            fresh = roll_view(db_path, now, name, lang)
                            sent = await interaction.response.send_message(
                                line, embed=roll_embed(db_path, now, name, lang), view=fresh)
                            await sent_roll(interaction, db_path, now, fresh, sent)
                        return
                    if comparison is not None:
                        await post_outcome(opposed, interaction, comparison, interaction.response.send_message, line)
                    elif hasattr(view, "damage_id"):
                        from apps.discord_bot.play.combat.combat_luck_views import redraw_fresh
                        await interaction.response.send_message(line)
                        await redraw_fresh(view, interaction.message, interaction.followup.send, interaction)
                    else:
                        message = getattr(interaction, "message", None)
                        async with delivery.card_edit(interaction, db_path, now.channel_id) as edit:
                            with get_conn(db_path) as c:
                                latest = RollService(c)._get(roll.id)
                                updated = runs.ruling_status(c, latest, lang)
                            text = render("fx17b2_ruled", lang, id=latest.shown, choice=Msg(key)) + "\n" + updated
                            if opposed is not None:
                                fresh = type(opposed)(db_path, latest, opposed.names[latest.id], lang)
                                embed = opposed.embed(latest, started=not latest.opposed_by)
                                if latest.opposed_by:
                                    fresh = None
                            else:
                                from apps.discord_bot.play.rolls.roll_actions import current_card
                                name = getattr(view, "display_name", None) or latest.investigator_name
                                embed, fresh = current_card(db_path, latest.id, name, lang)
                            if latest.opposed_of:
                                contests.check_destination(db_path, interaction.channel_id)
                            await edit(content=text, embed=embed, view=fresh)
                            hold(fresh, message)
                            if opposed and fresh:
                                contests.watch(interaction, fresh)
                await replies.committed(interaction, publish(), number=roll.id, path=db_path)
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
