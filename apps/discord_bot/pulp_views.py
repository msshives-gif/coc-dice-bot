"""Discord flows for Pulp table actions: confirm privately, then post the outcome publicly.

Presentation only: every rule and number comes from PulpService / cocbot.pulp.rules, and the
texts from cocbot.ui.pulp_text. The Confirm press's interaction ID is the service request_id,
so a replayed press returns the stored result and changes nothing twice.
"""
from __future__ import annotations

import logging
from typing import Callable, Optional

import discord

from apps.discord_bot.keeper_views import ConfirmView
from apps.discord_bot.views import Ctx, OwnedView, reply_error
from cocbot.campaigns.service import Campaign, CampaignService
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, render
from cocbot.mechanics import dice
from cocbot.pulp.service import PulpService
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import confirm_text, needs_pulp_text, outcome_text, recovery_table

log = logging.getLogger(__name__)


def rng():
    """The bot's dice source (tests feed it through cocbot.mechanics.dice.set_rng)."""
    return dice.current_rng()


async def post_public(interaction: discord.Interaction, text: str) -> None:
    """A table event: a non-ephemeral follow-up in the channel."""
    try:
        await interaction.followup.send(text[:2000])
    except discord.HTTPException:   # pragma: no cover - channel gone or no permission
        log.warning("Could not post a Pulp outcome publicly")


async def confirm_then_post(interaction: discord.Interaction, ctx: Ctx, prompt: str,
                            run: Callable[[PulpService, discord.Interaction], object],
                            outcome: Callable[[object], str],
                            after: Optional[Callable[[object], Optional[discord.ui.View]]] = None) -> None:
    """Ephemeral prompt with Confirm/Cancel. Confirm runs ``run`` with the pressing interaction
    (its id is the request_id); the private prompt becomes "done" (with the view ``after`` builds
    from the result, if any) and the outcome is posted publicly. A replay shows the stored outcome
    privately and posts nothing new."""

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
        await it.response.edit_message(content=render("pp_posted", ctx.lang), embed=None,
                                       view=after(result) if after is not None else None)
        await post_public(it, text)

    async def cancel(it: discord.Interaction) -> None:
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    embed = discord.Embed(description=prompt[:4000], color=discord.Color.gold())
    await interaction.response.send_message(embed=embed, view=ConfirmView(ctx, confirm, cancel), ephemeral=True)


# --- Luck spends (docs/PULP.md 2.2-2.6, talents 1.8) ---------------------------------------------

SPEND_KINDS = ("scratch", "avoid_death", "ignore_fumble", "halve_sanity", "stay_conscious", "talent_spend")


async def start_spend(interaction: discord.Interaction, ctx: Ctx, kind: str, *, loss: int = 0, resilient: int = 0,
                      round_number: int = 0, talent_key: str = "") -> None:
    """One Luck action: the private confirmation from ``PulpService.preview`` (refused there when the
    action would be refused), then Confirm runs the action with the press's id as request_id."""
    guild, channel = interaction.guild_id, getattr(interaction, "channel_id", None)
    try:
        with get_conn(ctx.db_path) as conn:
            svc = PulpService(conn)
            hero = svc.acting_hero(interaction.user.id, guild, channel)
            camp = hero.ctx.campaign.name if hero.ctx is not None else None
            if hero.rules.ruleset != PULP:
                await interaction.response.send_message(needs_pulp_text(hero.inv, camp, ctx.lang)[:2000],
                                                        ephemeral=True)
                return
            plan = svc.preview(interaction.user.id, kind, guild, channel, loss=loss, use_resilient=resilient,
                               round_number=round_number, talent_key=talent_key)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    prompt = confirm_text(plan, ctx.lang)

    def run(svc: PulpService, it: discord.Interaction):
        where = dict(guild_id=guild, channel_id=channel, request_id=it.id)
        uid = it.user.id
        if kind == "scratch":
            return svc.scratch(uid, rng(), **where)
        if kind == "avoid_death":
            return svc.avoid_death(uid, rng(), **where)
        if kind == "ignore_fumble":
            return svc.ignore_fumble(uid, **where)
        if kind == "halve_sanity":
            return svc.halve_sanity(uid, loss, resilient, **where)
        if kind == "stay_conscious":
            return svc.stay_conscious(uid, round_number, **where)
        return svc.talent_spend(uid, talent_key, **where)

    after = (lambda res: NextRoundView(ctx, res)) if kind == "stay_conscious" else None
    await confirm_then_post(interaction, ctx, prompt, run, lambda res: outcome_text(res, ctx.lang, camp), after)


class NextRoundView(OwnedView):
    """After staying conscious for round n: one button for round n + 1 at the cost the service
    returned (docs/PULP.md 2.6; fix round FX7). It opens the usual confirmation."""

    def __init__(self, ctx: Ctx, result):
        super().__init__(ctx)
        self.next_round = int(result.round_number) + 1
        b = discord.ui.Button(label=label("pp_btn_next_round", ctx.lang, 80, round=self.next_round,
                                          cost=result.next_round_cost),
                              emoji="💪", style=discord.ButtonStyle.primary)
        b.callback = self._next  # type: ignore[assignment]
        self.next_button = b
        self.add_item(b)

    async def _next(self, interaction: discord.Interaction) -> None:
        await start_spend(interaction, self.ctx, "stay_conscious", round_number=self.next_round)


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


__all__ = ["NextRoundView", "SPEND_KINDS", "confirm_then_post", "keeper_luck_recovery", "post_public", "rng",
           "start_spend"]
