"""Confirm leaving a campaign, removing a player or ending the campaign."""
from __future__ import annotations

import logging
from typing import Optional

import discord

from apps.discord_bot.posts.panels import Ctx, reply_error
from cocbot.campaigns.carried import leave_line     # the marks it carries
from cocbot.campaigns.lifecycle import end as end_campaign, closing
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, InvestigatorService
from cocbot.db import repo_investigators as repo
from cocbot.db.connection import get_conn
from cocbot.i18n import render
from cocbot.rolls.improvement import ticks as held_ticks
from cocbot.ui.keeper_text import mention
from cocbot.ui.pulp_text import split_message


async def _post_to(interaction: discord.Interaction, target: Optional[str], text: str, lang: str) -> None:
    """One public line in a channel found before the action (a campaign that has ended has no channel
    left to look up); the actor is told privately when it could not be posted, as announce tells them.
    A text past 2,000 characters goes in parts split at line ends (cocbot.ui.pulp_text.split_message)."""
    try:
        if target is None:
            raise LookupError("no linked channel")
        here = getattr(interaction, "channel_id", None)
        if here is not None and str(here) == str(target):
            send = interaction.followup.send
        else:
            client = interaction.client
            channel = client.get_channel(int(target)) or await client.fetch_channel(int(target))
            send = channel.send
        for part in split_message(text) or [""]:
            await send(part, allowed_mentions=discord.AllowedMentions.none())
        return
    except Exception:                                   # noqa: BLE001 - the action stands; say so
        logging.getLogger(__name__).info("public line not posted", exc_info=True)
    try:
        await interaction.followup.send(render("un_not_notified", lang), ephemeral=True)
    except Exception:                                   # noqa: BLE001
        logging.getLogger(__name__).warning("could not tell the actor either")


async def _confirm_command(interaction: discord.Interaction, ctx: Ctx, prompt: str, action, cid, kind, target, reason=None) -> None:
    """Slash-command confirmation: post a private prompt whose Confirm runs ``action`` (its reply, or (reply,
    (campaign, public line)) to post once it has answered)."""
    from apps.discord_bot.posts.panels import ConfirmView

    async def confirm(it: discord.Interaction) -> None:
        from apps.discord_bot.keeper.keeper_views import announce
        try:
            with view.answering(it, kind):
                text = action()
        except CharacterError as e:
            await reply_error(it, e, ctx)
            return
        text, post = text if isinstance(text, tuple) else (text, None)
        await it.response.edit_message(content=text, embed=None, view=None)
        if post is not None:
            await announce(it, ctx.db_path, post[0], post[1], ctx.lang)

    async def cancel(it: discord.Interaction) -> None:
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    view = ConfirmView(ctx, confirm, cancel)
    view.ask(ctx.db_path, "campaign." + kind, "opener" if kind == "leave" else "opener_keeper",
             campaign=cid, user=ctx.owner_id, channel=ctx.channel_id, prompt=prompt,
             data=dict(guild=ctx.guild_id, target=target, reason=reason))
    await interaction.response.send_message(prompt, view=view, ephemeral=True)


async def confirm_leave(interaction, ctx, camp):
    def action():
        from apps.discord_bot.keeper.keeper_views import keeper_mention
        with get_conn(ctx.db_path) as conn:
            svc = CampaignService(conn)
            p = svc._active_participant_of_user(camp.id, interaction.user.id)
            name = InvestigatorService(conn).get(interaction.user.id, p.investigator_id).name if p else None
            svc.leave(interaction.user.id, camp.id)
            keeper = keeper_mention(conn, camp.id)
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
            from cocbot.campaigns.carried import leave_line     # the marks it carries
            carries = leave_line(conn, inv.id, camp.id, ctx.lang) if inv else None
        named = {c: render("un_post_removed_name", c, name=inv.name) if inv else "" for c in ("en", "zh")}
        post = render("un_post_removed", ctx.lang, user=mention(user.id), campaign=camp.name, name=named)
        if carries:
            post = f"{post}\n{carries}"[:2000]
        return render("kp_removed", ctx.lang, user=mention(user.id), campaign=camp.name), (camp.id, post)
    await _confirm_command(interaction, ctx, render("kp_confirm_remove_player", ctx.lang, user=mention(user.id),
                                                    campaign=camp.name), action, camp.id, "remove", user.id, reason)


async def confirm_end(interaction, ctx, camp, names):
    from apps.discord_bot.posts.announcer import post_channel
    listed = ", ".join(f"**{n}**" for n in names) if names else "—"
    prompt = render("sw_k_end_confirm", ctx.lang, campaign=camp.name, n=len(names), who=listed, id=camp.id)
    with get_conn(ctx.db_path) as conn:            # unrolled improvement ticks
        ticking = [name for iid, name in conn.execute(
            "SELECT i.investigator_id, i.name FROM campaign_investigators ci JOIN investigators i ON "
            "i.investigator_id = ci.investigator_id WHERE ci.campaign_id=? AND ci.status='active' "
            "ORDER BY ci.joined_at", (camp.id,)).fetchall() if held_ticks(conn, iid)]
    if ticking:
        prompt += "\n" + render("cs_k_end_ticks", ctx.lang, who=", ".join(f"**{n}**" for n in ticking))

    async def confirm(it: discord.Interaction) -> None:
        target = post_channel(ctx.db_path, camp.id, getattr(it, "channel_id", None))   # before it is unlinked
        try:
            with view.answering(it, "end") as conn:
                closed = closing(conn, camp.id)         # said in the end post
                done, freed, _ = end_campaign(conn, it.user.id, camp.id)
                from cocbot.campaigns.carried import end_lines      # the marks each carries
                carries = end_lines(conn, camp.id, ctx.lang)
        except CharacterError as e:
            await reply_error(it, e, ctx)
            return
        await it.response.edit_message(content=render("sw_k_ended", ctx.lang, campaign=done.name, n=len(freed),
                                                      id=done.id)[:2000], embed=None, view=None)
        post = render("sw_k_ended_post", ctx.lang, keeper=mention(it.user.id), campaign=done.name, n=len(freed))
        post += "\n" + render("fx13k_ended_post_more", ctx.lang, closed=closed)
        if carries:                                 # sent in parts (_post_to), nothing cut
            post = "\n".join([post, *carries])
        await _post_to(it, target, post, ctx.lang)

    async def cancel(it: discord.Interaction) -> None:
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    from apps.discord_bot.posts.panels import ConfirmView
    parts = split_message(prompt) or [""]       # in parts at line ends, nothing cut; the buttons last
    view = ConfirmView(ctx, confirm, cancel)
    view.ask(ctx.db_path, "campaign.end", "opener_keeper", campaign=camp.id, user=ctx.owner_id,
             channel=ctx.channel_id, prompt=prompt, data=dict(guild=ctx.guild_id))
    for n, part in enumerate(parts):
        last = {"view": view} if n == len(parts) - 1 else {}
        if n == 0:
            await interaction.response.send_message(part, ephemeral=True, **last)
        else:
            await interaction.followup.send(part, ephemeral=True, **last)
