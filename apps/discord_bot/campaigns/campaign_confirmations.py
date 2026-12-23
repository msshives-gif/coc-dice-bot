"""Confirm leaving a campaign, removing a player or ending the campaign."""
from __future__ import annotations

import logging
from uuid import uuid4

from cocbot.campaigns.journal import perform

import discord

from engine.discord import delivery, replies
from apps.discord_bot.posts.panels import Ctx
from engine.discord.channels import destination, gm_mention, post_channels
from engine.discord.post_views import announce
from cocbot.campaigns.carried import leave_line
from cocbot.campaigns.lifecycle import end as end_campaign, closing
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from engine.errors import CharacterError
from cocbot.db import repo_investigators as repo
from engine.storage.connection import get_conn
from engine.text.i18n import render
from cocbot.rolls.improvement import ticks as held_ticks
from engine.table.console_text import mention


def press(ctx, interaction, cid, kind, writer, *, question=None, **kwargs):
    return perform(ctx.db_path, getattr(interaction, "id", None) or uuid4(), interaction.user.id,
                   getattr(interaction, "channel_id", ctx.channel_id), cid, kind, writer,
                   question=question.question_id if question else None, **kwargs)


async def _post_to(interaction: discord.Interaction, targets: list[str], text: str, lang: str) -> None:
    """One public line in a channel found before the action (a campaign that has ended has no channel
    left to look up); the actor is told privately when it could not be posted, as announce tells them.
    A text past 2,000 characters goes in parts split at line ends (engine.text.post_text.split_message)."""
    try:
        channel = await destination(interaction, targets)
        if channel is None:
            send = interaction.followup.send
            first = send if interaction.response.is_done() else interaction.response.send_message
        else:
            first = send = channel.send
        await replies.send_parts(first, send, text, None, allowed_mentions=discord.AllowedMentions.none())
        delivery.shown(interaction)
        return
    except Exception:                                   # noqa: BLE001 - the action stands; say so
        logging.getLogger(__name__).info("public line not posted", exc_info=True)
    try:
        await replies.private(interaction, render("un_not_notified", lang))
    except Exception:                                   # noqa: BLE001
        logging.getLogger(__name__).warning("could not tell the actor either")


async def _confirm_command(interaction: discord.Interaction, ctx: Ctx, prompt: str, action, cid, kind, target, reason=None) -> None:
    """Slash-command confirmation: post a private prompt whose Confirm runs ``action`` (its reply, or (reply,
    (campaign, public line)) to post once it has answered)."""
    from apps.discord_bot.posts.panels import ConfirmView

    async def confirm(it: discord.Interaction) -> None:
        try:
            text = press(ctx, it, cid, kind, lambda tx: action(), target=target, question=view, answer=kind)
        except CharacterError as e:
            await replies.reply_error(it, e, ctx.db_path)
            return
        text, post = text if isinstance(text, tuple) else (text, None)
        await replies.edit_private(it, text, clear_embed=True, fallback=True)   # done: say so, even anew
        if post is not None:
            await announce(it, ctx.db_path, post[0], post[1], ctx.lang)

    async def cancel(it: discord.Interaction) -> None:
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    view = ConfirmView(ctx, confirm, cancel)
    view.ask(ctx.db_path, "campaign." + kind, "opener" if kind == "leave" else "opener_keeper",
             campaign=cid, user=ctx.owner_id, channel=ctx.channel_id, prompt=prompt,
             data=dict(guild=ctx.guild_id, target=target, reason=reason))
    await replies.private(interaction, prompt, view=view)


async def confirm_leave(interaction, ctx, camp):
    def action():
        with get_conn(ctx.db_path) as conn:
            svc = CampaignService(conn)
            p = svc._active_participant_of_user(camp.id, interaction.user.id)
            name = InvestigatorService(conn).get(interaction.user.id, p.investigator_id).name if p else None
            svc.leave(interaction.user.id, camp.id)
            keeper = gm_mention(conn, camp.id)
            # Show the marks the investigator carries away.
            carries = leave_line(conn, p.investigator_id, camp.id, ctx.lang) if p else None
        user = mention(interaction.user.id)
        post = (render("un_post_left", ctx.lang, name=name, user=user, campaign=camp.name, keeper=keeper) if name
                else render("un_post_left_none", ctx.lang, user=user, campaign=camp.name, keeper=keeper))
        reply = render("camp_left", ctx.lang, campaign=camp.name)
        if carries:
            post, reply = f"{post}\n{carries}", f"{reply}\n{carries}"
        return reply[:2000], (camp.id, post[:2000])
    await _confirm_command(interaction, ctx, render("camp_leave_confirm", ctx.lang, campaign=camp.name),
                           action, camp.id, "leave", interaction.user.id)


async def confirm_remove(interaction, ctx, camp, user, reason):
    def action():
        with get_conn(ctx.db_path) as conn:
            svc = CampaignService(conn)
            p = svc._active_participant_of_user(camp.id, user.id)
            inv = repo.get(conn, p.investigator_id) if p else None
            svc.remove_player(interaction.user.id, camp.id, user.id, reason=reason)
            # Show the marks the investigator carries away.
            carries = leave_line(conn, inv.id, camp.id, ctx.lang) if inv else None
        named = {c: render("un_post_removed_name", c, name=inv.name) if inv else "" for c in ("en", "zh")}
        post = render("un_post_removed", ctx.lang, user=mention(user.id), campaign=camp.name, name=named)
        if carries:
            post = f"{post}\n{carries}"[:2000]
        return render("kp_removed", ctx.lang, user=mention(user.id), campaign=camp.name), (camp.id, post)
    await _confirm_command(interaction, ctx, render("kp_confirm_remove_player", ctx.lang, user=mention(user.id),
                                                    campaign=camp.name), action, camp.id, "remove", user.id, reason)


async def confirm_end(interaction, ctx, camp, names):
    listed = ", ".join(f"**{n}**" for n in names) if names else "—"
    prompt = render("sw_k_end_confirm", ctx.lang, campaign=camp.name, n=len(names), who=listed, id=camp.id)
    with get_conn(ctx.db_path) as conn:            # unrolled improvement ticks
        ticking = [name for iid, name in conn.execute(
            "SELECT i.investigator_id, i.name FROM campaign_investigators ci JOIN investigators i ON "
            "i.investigator_id = ci.investigator_id WHERE ci.campaign_id=? AND ci.status='active' "
            "ORDER BY utc_epoch(ci.joined_at) NULLS LAST, ci.user_id", (camp.id,)).fetchall() if held_ticks(conn, iid)]
    if ticking:
        prompt += "\n" + render("cs_k_end_ticks", ctx.lang, who=", ".join(f"**{n}**" for n in ticking))

    async def confirm(it: discord.Interaction) -> None:
        targets = post_channels(ctx.db_path, camp.id, getattr(it, "channel_id", None))   # before it is unlinked
        try:
            def release(conn):
                closed = closing(conn, camp.id)         # said in the end post
                done, freed, _ = end_campaign(conn, it.user.id, camp.id)
                from cocbot.campaigns.carried import end_lines
                # Show what each investigator carries away.
                return done, freed, closed, end_lines(conn, camp.id, ctx.lang)
            done, freed, closed, carries = press(ctx, it, camp.id, "end", release, question=view, answer="end")
        except CharacterError as e:
            await replies.reply_error(it, e, ctx.db_path)
            return
        await replies.edit_private(it, render("sw_k_ended", ctx.lang, campaign=done.name, n=len(freed),
                                              id=done.id), clear_embed=True, fallback=True)
        post = render("sw_k_ended_post", ctx.lang, keeper=mention(it.user.id), campaign=done.name, n=len(freed))
        post += "\n" + render("fx13k_ended_post_more", ctx.lang, closed=closed)
        if carries:                                 # sent in parts (_post_to), nothing cut
            post = "\n".join([post, *carries])
        await _post_to(it, targets, post, ctx.lang)

    async def cancel(it: discord.Interaction) -> None:
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    from apps.discord_bot.posts.panels import ConfirmView
    view = ConfirmView(ctx, confirm, cancel)
    view.ask(ctx.db_path, "campaign.end", "opener_keeper", campaign=camp.id, user=ctx.owner_id,
             channel=ctx.channel_id, prompt=prompt, data=dict(guild=ctx.guild_id))
    await replies.private(interaction, prompt, view)
