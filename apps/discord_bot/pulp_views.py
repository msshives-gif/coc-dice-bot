"""Discord flows for Pulp table actions: confirm privately, then post the outcome publicly.

Presentation only: every rule and number comes from PulpService / cocbot.pulp.rules, and the
texts from cocbot.ui.pulp_text. The Confirm press's interaction ID is the service request_id,
so a replayed press returns the stored result and changes nothing twice.
"""
from __future__ import annotations

import logging
from typing import Callable

import discord

from apps.discord_bot.keeper_views import ConfirmView
from apps.discord_bot.views import Ctx, reply_error
from cocbot.campaigns.service import Campaign, CampaignService
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import render
from cocbot.mechanics import dice
from cocbot.pulp.service import PulpService
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import recovery_table

log = logging.getLogger(__name__)


def rng():
    """The bot's dice source (tests feed it through cocbot.mechanics.dice.set_rng)."""
    return dice._rng


async def post_public(interaction: discord.Interaction, text: str) -> None:
    """A table event: a non-ephemeral follow-up in the channel."""
    try:
        await interaction.followup.send(text[:2000])
    except discord.HTTPException:   # pragma: no cover - channel gone or no permission
        log.warning("Could not post a Pulp outcome publicly")


async def confirm_then_post(interaction: discord.Interaction, ctx: Ctx, prompt: str,
                            run: Callable[[PulpService, discord.Interaction], object],
                            outcome: Callable[[object], str]) -> None:
    """Ephemeral prompt with Confirm/Cancel. Confirm runs ``run`` with the pressing interaction
    (its id is the request_id); the private prompt becomes "done" and the outcome is posted
    publicly. A replay shows the stored outcome privately and posts nothing new."""

    async def confirm(it: discord.Interaction) -> None:
        try:
            with get_conn(ctx.db_path) as conn:
                result = run(PulpService(conn), it)
        except CharacterError as e:
            await reply_error(it, e, ctx)
            return
        text = outcome(result)
        if getattr(result, "replayed", False):
            await it.response.edit_message(content=f"{render('pp_replayed', ctx.lang)}\n{text}"[:2000], embed=None,
                                           view=None)
            return
        await it.response.edit_message(content=render("pp_posted", ctx.lang), embed=None, view=None)
        await post_public(it, text)

    async def cancel(it: discord.Interaction) -> None:
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    embed = discord.Embed(description=prompt[:4000], color=discord.Color.gold())
    await interaction.response.send_message(embed=embed, view=ConfirmView(ctx, confirm, cancel), ephemeral=True)


async def keeper_luck_recovery(interaction: discord.Interaction, ctx: Ctx, camp: Campaign) -> None:
    """/keeper luck_recovery: Keeper roles only (checked before the prompt, and by the service
    again on Confirm); one table of results posted in the channel (docs/PULP.md 2.9)."""
    try:
        with get_conn(ctx.db_path) as conn:
            svc = CampaignService(conn)
            svc.require_keeper(interaction.user.id, camp.id)
            _, rules = svc.channel_rules(camp.id)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if rules.ruleset != PULP:
        await interaction.response.send_message(render("pp_needs_pulp_campaign", ctx.lang, campaign=camp.name),
                                                ephemeral=True)
        return

    def run(svc: PulpService, it: discord.Interaction):
        return svc.recover_luck_campaign(it.user.id, camp.id, rng(), request_id=it.id)

    await confirm_then_post(interaction, ctx, render("pp_kp_recover_confirm", ctx.lang, campaign=camp.name), run,
                            lambda rec: recovery_table(rec, camp.name, ctx.lang))


__all__ = ["confirm_then_post", "keeper_luck_recovery", "post_public", "rng"]
