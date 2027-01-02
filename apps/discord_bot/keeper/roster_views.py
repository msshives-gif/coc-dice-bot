"""Show the campaign roster and let the Keeper review join requests."""
from __future__ import annotations

from typing import List, Tuple

import discord

from engine.discord import history, waiting
from apps.discord_bot.keeper.keeper_views import render_detail
from apps.discord_bot.keeper.console_panels import to_embed, campaigns, show
from apps.discord_bot.posts.panels import Ctx, OwnedView, btn
from apps.discord_bot.campaigns.campaign_context import campaign_command_context
from engine.discord.campaign_requests import render_request, request_list
from engine.discord.screen_tags import tag
from cocbot.campaigns.records import RESOURCES, resource_max, resource_value
from cocbot.campaigns.roster import RosterEntry
from apps.discord_bot.keeper import party_status
from cocbot.ui.keeper_text import roster_screen, waiting_feed
from engine.text.i18n import label


def waiting_host(interaction, campaign, character, start, *, change=None):
    ctx = campaign_command_context(interaction.client.db_path, interaction)
    return console(ctx, campaign, character, start, change=change)


def console(ctx, campaign, character, start=0, *, change=None):
    if character:
        return render_detail(ctx, campaign, character, start, change=change)
    return render_roster(ctx, campaign, start, change=change)


def render_roster(ctx: Ctx, campaign_id: int, start: int = 0, *, change=None) -> Tuple[discord.Embed, "RosterView"]:
    with campaigns(ctx) as svc:
        camp, member = svc.get(ctx.owner_id, campaign_id)
        entries = svc.roster(ctx.owner_id, campaign_id)          # Keeper roles only
        pending = svc.pending(ctx.owner_id, campaign_id)
        version, rules = svc.rules(ctx.owner_id, campaign_id)
    lines, options = request_list(pending, ctx.lang)
    screen = roster_screen(camp.name, entries, len(pending), version, rules, member.role, ctx.lang,
                           ended=camp.status != "active", requests=lines[:len(options)],
                           requests_after=lines[len(options):])
    view = tag(RosterView(ctx, campaign_id, entries, options), "console", 0, campaign_id)
    from engine.discord import transfer
    return waiting.panel(transfer.panel(ctx, campaign_id, to_embed(screen)), view, path=ctx.db_path, viewer=ctx.owner_id, channel=ctx.channel_id,
                         lang=ctx.lang, campaign=campaign_id, start=start,
                         feed=party_status.feed(ctx.db_path, waiting_feed), row=2, change=change)


# --- roster --------------------------------------------------------------------------------

class RosterView(OwnedView):
    def __init__(self, ctx: Ctx, campaign_id: int, entries: List[RosterEntry], requests):
        super().__init__(ctx)
        self.campaign_id = campaign_id
        if entries:
            self.pick = discord.ui.Select(placeholder=label("kp_pick_investigator", ctx.lang, 150), row=0, options=[
                discord.SelectOption(label=e.investigator.name[:100], value=str(e.investigator.id),
                                     description=_resources_short(e)[:100])
                for e in entries[:25]])
            self.pick.callback = self._pick  # type: ignore[assignment]
            self.add_item(self.pick)
        if requests:      # the applicants are named in the lines above it (engine/discord/campaign_requests.py)
            self.requests = discord.ui.Select(placeholder=label("kp_pick_request", ctx.lang, 150), row=1,
                                              options=requests)
            self.requests.callback = self._request  # type: ignore[assignment]
            self.add_item(self.requests)
        refresh = btn(ctx, "kp_btn_refresh", emoji="🔄", row=2)
        refresh.callback = self._refresh  # type: ignore[assignment]
        history = btn(ctx, "kp_btn_campaign_history", emoji="📜", row=2)
        history.callback = self._history  # type: ignore[assignment]
        self.add_item(refresh)
        self.add_item(history)
        from engine.discord.campaign_rules import entry
        self.add_item(entry(ctx, campaign_id, row=2))

    async def _pick(self, interaction: discord.Interaction) -> None:
        inv_id = int(self.pick.values[0])
        await show(interaction, self.ctx, lambda: render_detail(self.ctx, self.campaign_id, inv_id))

    async def _request(self, interaction: discord.Interaction) -> None:
        user_id = self.requests.values[0]
        await show(interaction, self.ctx, lambda: render_request(self.ctx, self.campaign_id, user_id))

    async def _refresh(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, lambda: render_roster(self.ctx, self.campaign_id))

    async def _history(self, interaction: discord.Interaction) -> None:
        place = history.Place(self.ctx.owner_id, self.ctx.channel_id, self.campaign_id, None)
        await history.open_panel(interaction, self.ctx.db_path, place)


def _resources_short(entry: RosterEntry) -> str:
    inv = entry.investigator
    parts = []
    for f in RESOURCES:
        v, m = resource_value(inv, f), resource_max(inv, f)
        parts.append(f"{f.upper()} {'—' if v is None else v}" + (f"/{m}" if m is not None and f != "luck" else ""))
    return " · ".join(parts)
