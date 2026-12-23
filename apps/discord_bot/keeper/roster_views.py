"""Show the campaign roster and let the Keeper review join requests."""
from __future__ import annotations

from typing import List, Optional, Tuple

import discord

from engine.discord import replies
from apps.discord_bot.keeper.console_history import render_history
from apps.discord_bot.keeper.keeper_views import ask_confirmation, render_detail
from apps.discord_bot.keeper.console_panels import ROSTER_COLOR, with_waiting, campaigns, show, panel_text
from apps.discord_bot.posts.panels import Ctx, OwnedView, btn
from apps.discord_bot.campaigns.rejoin import announce_join
from apps.discord_bot.posts.questions import Question
from cocbot.campaigns.questions import keeper_waiting
from cocbot.campaigns.records import RESOURCES, resource_max, resource_value
from cocbot.campaigns.roster import RosterEntry
from engine.errors import CharacterError, InvalidState, NotFound
from engine.text.i18n import Msg, label, render
from cocbot.ui.keeper_text import roster_screen
from engine.table.console_text import mention
from engine.text.variant_text import notes_text


def render_roster(ctx: Ctx, campaign_id: int, start: int = 0) -> Tuple[discord.Embed, "RosterView"]:
    with campaigns(ctx) as svc:
        camp, member = svc.get(ctx.owner_id, campaign_id)
        entries = svc.roster(ctx.owner_id, campaign_id)          # Keeper roles only
        pending = svc.pending(ctx.owner_id, campaign_id)
        version, rules = svc.rules(ctx.owner_id, campaign_id)
        waiting = keeper_waiting(svc.conn, campaign_id, keeper=ctx.owner_id)
    screen = roster_screen(camp.name, entries, len(pending), version, rules, member.role, ctx.lang,
                           ended=camp.status != "active")
    return with_waiting(screen, RosterView(ctx, campaign_id, entries, pending), waiting, start,
                         lambda offset: render_roster(ctx, campaign_id, offset))


# --- roster --------------------------------------------------------------------------------

class RosterView(OwnedView):
    def __init__(self, ctx: Ctx, campaign_id: int, entries: List[RosterEntry], pending):
        super().__init__(ctx)
        self.campaign_id = campaign_id
        if entries:
            self.pick = discord.ui.Select(placeholder=label("kp_pick_investigator", ctx.lang, 150), row=0, options=[
                discord.SelectOption(label=e.investigator.name[:100], value=str(e.investigator.id),
                                     description=_resources_short(e)[:100])
                for e in entries[:25]])
            self.pick.callback = self._pick  # type: ignore[assignment]
            self.add_item(self.pick)
        if pending:
            options = []
            for m, inv in pending[:25]:
                text = (render("kp_request_line", ctx.lang, user=m.user_id, name=inv.name) if inv
                        else render("kp_request_gone", ctx.lang, user=m.user_id)).replace("**", "")
                options.append(discord.SelectOption(label=(inv.name if inv else m.user_id)[:100], value=m.user_id,
                                                    description=text[:100]))
            self.requests = discord.ui.Select(placeholder=label("kp_pick_request", ctx.lang, 150), row=1,
                                              options=options)
            self.requests.callback = self._request  # type: ignore[assignment]
            self.add_item(self.requests)
        refresh = btn(ctx, "kp_btn_refresh", emoji="🔄", row=2)
        refresh.callback = self._refresh  # type: ignore[assignment]
        history = btn(ctx, "kp_btn_campaign_history", emoji="📜", row=2)
        history.callback = self._history  # type: ignore[assignment]
        self.add_item(refresh)
        self.add_item(history)

    async def _pick(self, interaction: discord.Interaction) -> None:
        inv_id = int(self.pick.values[0])
        await show(interaction, self.ctx, lambda: render_detail(self.ctx, self.campaign_id, inv_id))

    async def _request(self, interaction: discord.Interaction) -> None:
        user_id = self.requests.values[0]
        await show(interaction, self.ctx, lambda: render_request(self.ctx, self.campaign_id, user_id))

    async def _refresh(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, lambda: render_roster(self.ctx, self.campaign_id))

    async def _history(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, lambda: render_history(self.ctx, self.campaign_id, None))


def _resources_short(entry: RosterEntry) -> str:
    inv = entry.investigator
    parts = []
    for f in RESOURCES:
        v, m = resource_value(inv, f), resource_max(inv, f)
        parts.append(f"{f.upper()} {'—' if v is None else v}" + (f"/{m}" if m is not None and f != "luck" else ""))
    return " · ".join(parts)


# --- join requests -------------------------------------------------------------------------

def render_request(ctx: Ctx, campaign_id: int, user_id: str) -> Tuple[discord.Embed, "RequestView"]:
    with campaigns(ctx) as svc:
        pending = {m.user_id: inv for m, inv in svc.pending(ctx.owner_id, campaign_id)}
        inv = pending.get(user_id)
        notes = svc.join_warnings(campaign_id, inv) if inv is not None else ()
    if user_id not in pending:
        raise NotFound(Msg("no_request"))
    text = (panel_text(ctx, "kp_request_line", user=mention(user_id), name=inv.name) if inv
            else panel_text(ctx, "kp_request_gone", user=mention(user_id)))
    if inv and not inv.imported_sheet:
        text += "\n" + panel_text(ctx, "tr3_checked" if inv.creation_validated else "tr3_unchecked")
    if notes:          # shown before the Keeper approves; they never block
        text += "\n" + notes_text(notes, ctx.lang)
    return (discord.Embed(description=text, color=ROSTER_COLOR),
            RequestView(ctx, campaign_id, user_id, inv.id if inv is not None else None))


class RequestView(Question, OwnedView):
    def __init__(self, ctx: Ctx, campaign_id: int, user_id: str, investigator_id: Optional[int] = None):
        super().__init__(ctx)
        self.campaign_id, self.user_id = campaign_id, user_id
        self.investigator_id = investigator_id          # the investigator this screen showed
        for code, style, cb in (("kp_btn_approve", discord.ButtonStyle.success, self._approve),
                                ("kp_btn_deny", discord.ButtonStyle.danger, self._deny),
                                ("kp_btn_back", discord.ButtonStyle.secondary, self._back)):
            b = btn(ctx, code, style)
            b.callback = cb  # type: ignore[assignment]
            self.add_item(b)

        data = dict(guild=ctx.guild_id, user=user_id)
        with campaigns(ctx) as svc:
            revision = svc.membership_revision(campaign_id, user_id, request=True)
            if revision is not None:
                data["request_event"] = revision
        self.ask(ctx.db_path, "join", "opener_keeper", user=ctx.owner_id, campaign=campaign_id,
                 investigator=investigator_id, channel=ctx.channel_id, data=data)

    def _roster(self):
        return render_roster(self.ctx, self.campaign_id)

    async def _approve(self, interaction: discord.Interaction) -> None:
        try:
            from apps.discord_bot.campaigns.campaign_confirmations import press
            from cocbot.campaigns.service import CampaignService

            def approve(tx):
                svc = CampaignService(tx)
                inv = {m.user_id: i for m, i in svc.pending(interaction.user.id, self.campaign_id)}.get(self.user_id)
                revision = svc.membership_revision(self.campaign_id, self.user_id, request=True)
                if (revision != self.question_data.get("request_event")
                        or (inv.id if inv is not None else None) != self.investigator_id):
                    raise InvalidState(Msg("un_request_changed"))
                svc.approve(interaction.user.id, self.campaign_id, self.user_id)
                notes = svc.join_warnings(self.campaign_id, inv) if inv is not None else ()
                return inv, notes, svc._campaign(self.campaign_id), svc.last_rejoin

            inv, notes, camp, offers = press(self.ctx, interaction, self.campaign_id, "approve", approve,
                                     target=self.user_id, question=self, answer="approve")
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        content = panel_text(self.ctx, "cs_k_approved", name=inv.name) if inv else panel_text(self.ctx, "kp_approved")
        if notes:
            content += "\n" + notes_text(notes, self.ctx.lang)
        await show(interaction, self.ctx, self._roster, content=content[:2000])
        post = panel_text(self.ctx, "un_post_approved", user=mention(self.user_id), name=inv.name if inv else "?",
                 campaign=camp.name)
        low = [n for n in notes if getattr(n, "code", None) in ("cs_k_join_low_hp", "b14m_join_note")]
        if low:
            post += "\n" + notes_text(low, self.ctx.lang)
        await announce_join(interaction, self.ctx, self.campaign_id, post, offers)

    async def _deny(self, interaction: discord.Interaction) -> None:
        def action():
            with campaigns(self.ctx) as svc:
                inv = {m.user_id: i for m, i in svc.pending(interaction.user.id, self.campaign_id)}.get(self.user_id)
                if (inv.id if inv else None) != self.investigator_id:
                    raise InvalidState(Msg("un_request_changed"))
                svc.deny(interaction.user.id, self.campaign_id, self.user_id)
                camp = svc._campaign(self.campaign_id)
            post = panel_text(self.ctx, "un_post_denied", user=mention(self.user_id), name=inv.name if inv else "?",
                     campaign=camp.name)
            return panel_text(self.ctx, "kp_denied"), (self.campaign_id, post)
        data = dict(deny=self.user_id, guild=self.ctx.guild_id)
        if self.question_data.get("request_event"):
            data["request_event"] = self.question_data["request_event"]
        await ask_confirmation(interaction, self.ctx, panel_text(self.ctx, "kp_btn_deny") + f" — {mention(self.user_id)}?",
                               action, self._roster, campaign=self.campaign_id, investigator=self.investigator_id,
                               data=data)

    async def _back(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, self._roster)
