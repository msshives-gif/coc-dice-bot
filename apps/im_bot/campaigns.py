"""Campaign commands, private GM review and recovery of an unanswered review."""
from functools import partial
import re

import discord
from discord import app_commands

from engine.discord import announcer, campaign_commands, campaign_requests, recovery, replies
from engine.discord.campaign_commands import CampaignCogBase
from engine.discord.campaign_screen import Screen
from engine.discord.channels import LinkTarget, at_channel
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.table import audience
from engine.table.console_text import mention
from engine.table.roster import roster
from engine.text import limits
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot.campaigns import review
from imbot.catalogue_campaigns import CAMPAIGNS
from imbot.subjects import rules_in_force


CAMPAIGN = "Defaults to the linked campaign. In an unlinked place, defaults to your only eligible campaign."


def _reference(value):
    """Accept the displayed #number. An invalid choice must never select the local campaign by default."""
    if value is None:
        return None
    number = value.strip().removeprefix("#")
    if number.isdecimal() and len(number) <= 19 and int(number) < 2**63:
        return number
    return "?"  # the shared resolver's non-numeric refusal


class Campaign(CampaignCogBase, group_name="campaign", group_description="Start a campaign or play a character in one."):
    @announcer.command(name="create", description="Start a campaign here as its GM.")
    @app_commands.describe(name="Campaign name.", link_channel="Link this channel or thread. Defaults to True.")
    async def create(self, interaction, name: str, link_channel: bool = True):
        await campaign_commands.create(self, interaction, name, link_channel)

    @announcer.command(name="info", description="See this campaign’s GM, players and linked places.")
    async def info(self, interaction):
        await campaign_commands.info(self, interaction)

    @announcer.command(name="join", description="Join with an invitation or ask a GM to admit your character.")
    @app_commands.describe(sheet="Your finished sheet number.", campaign="Campaign number. Omit to join here.")
    async def join(self, interaction, sheet: str, campaign: str = None):
        await campaign_commands.join(self, interaction, sheet, _reference(campaign))

    @announcer.command(name="leave", description="Leave a campaign and keep your sheet.")
    @app_commands.describe(campaign="Campaign number. Omit to leave here or your only campaign in an unlinked place.")
    async def leave(self, interaction, campaign: str = None):
        await campaign_commands.leave(self, interaction, _reference(campaign))

    @join.autocomplete("sheet")
    @at_channel(1)
    async def sheets(self, interaction, current: str):
        return await self.join_characters(interaction, current)

    @join.autocomplete("campaign")
    async def invitations(self, interaction, current: str):
        return await self._campaign_choices(interaction, current, ("player",), statuses=("invited", "requested"))

    @leave.autocomplete("campaign")
    async def memberships(self, interaction, current: str):
        return await self._campaign_choices(interaction, current, ("player", "assistant"))


class GM(CampaignCogBase, group_name="gm", group_description="Manage a campaign and its players."):
    linked_refusal = "camp_linked_role"

    def _resolve(self, interaction, campaign, roles=None):
        return super()._resolve(interaction, _reference(campaign), roles)

    @announcer.command(name="panel", description="Review requests to join your campaign.")
    @app_commands.describe(player="Open this player’s request directly.", campaign=CAMPAIGN)
    async def panel(self, interaction, player: discord.User = None, campaign: str = None):
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)
            if player:
                card, view = campaign_requests.render_request(ctx, camp.id, str(player.id))
            else:
                card, view = _panel(ctx, camp.id)
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, self.db_path)
        await replies.private(interaction, "", view, embed=card)

    @announcer.command(name="invite", description="Invite a player. If they’ve already applied, approve their request.")
    @app_commands.describe(player="Who to invite.", campaign=CAMPAIGN)
    async def invite(self, interaction, player: discord.User, campaign: str = None):
        await campaign_commands.invite(self, interaction, player, campaign)

    @announcer.command(name="remove", description="Remove a player, revoke an invitation or close a request.")
    @app_commands.describe(player="Who to remove.", reason="Why you’re removing them.", campaign=CAMPAIGN)
    async def remove(self, interaction, player: discord.User, reason: str = None, campaign: str = None):
        await campaign_commands.remove(self, interaction, player, reason, campaign)

    @announcer.command(name="assistant", description="Grant or revoke the assistant GM role as primary GM.")
    @app_commands.describe(player="Who will help run the game.", enabled="True to grant, False to revoke.",
                           campaign=CAMPAIGN)
    async def assistant(self, interaction, player: discord.User, enabled: bool, campaign: str = None):
        await campaign_commands.assistant(self, interaction, player, enabled, campaign)

    @announcer.command(name="channel", description="Link or unlink a channel, thread or whole forum as primary GM.")
    @app_commands.describe(link="True to link, False to unlink.", campaign=CAMPAIGN,
                           target="A channel, thread or forum on this server. Omit to use this place.")
    async def channel(self, interaction, link: bool = True, campaign: str = None,
                      target: app_commands.Transform[object, LinkTarget] = None):
        await campaign_commands.channel(self, interaction, link, campaign, target)

    @announcer.command(name="rename", description="Rename a campaign as primary GM.")
    @app_commands.describe(name="New campaign name.", campaign=CAMPAIGN)
    async def rename(self, interaction, name: str, campaign: str = None):
        await campaign_commands.rename(self, interaction, name, campaign)

    @announcer.command(name="end", description="Archive a campaign and release its characters as primary GM.")
    @app_commands.describe(campaign=CAMPAIGN)
    async def end(self, interaction, campaign: str = None):
        await campaign_commands.end(self, interaction, campaign)

    for cmd in (panel, invite, remove):
        cmd.autocomplete("campaign")(CampaignCogBase.gm_campaigns)
    for cmd in (assistant, channel, rename, end):
        cmd.autocomplete("campaign")(CampaignCogBase.primary_campaigns)
    del cmd


class CampaignScreen(Screen):
    report_ended_channels = True
    require_request_sheet = True
    words = {key.removeprefix("camp_"): key for key in CAMPAIGNS}
    words.update(channel_unresolved="channel_unresolved", cancel="action_cancel", cancelled="action_cancelled")

    def check_denial(self, tx, original, actor, channel):
        row, data = review(tx, original.question_id, actor, channel)
        if (row["kind"] != "join" or row["campaign_id"] != original.campaign_id
                or row["character_id"] != original.character_id or data != original.question_data):
            raise InvalidState(Msg("camp_replaced"))

    def request_context(self, svc, campaign, character, lang):
        sheet = escape_markdown(character.name) if character else render("camp_missing_sheet", lang)
        return render("camp_review", lang, name=escape_markdown(svc._campaign(campaign).name),
                      id=campaign, sheet=sheet)

    def info(self, svc, campaign, gm, role, lang):
        players = [f"{mention(p.user_id)} · {escape_markdown(svc.sheet_name(p.character_id))}"
                   for p in svc.active_participants(campaign, roster=True)]
        body = render("camp_info_body", lang, gm=gm, id=campaign,
                      version=rules_in_force(svc.conn, campaign, None).version,
                      players=limits.fit("\n".join(players) or "—", 3000))
        return body if role else body + "\n" + render("camp_info_join", lang)

    def find(self, svc, user, ref):
        return svc.find(user, ref)

    def join_choices(self, svc, interaction):
        ref = _reference(interaction.namespace.campaign)
        if ref == "?":
            return []
        here = svc.campaign_for_channel(interaction.channel_id) if ref is None else None
        return svc.choices(interaction.user.id, int(ref) if ref else here.id if here else None)

    def created(self, svc, campaign, lang):
        if not svc.linked_channels(campaign):
            return render("camp_quiet", lang, id=campaign)
        return ""

    async def announce_join(self, interaction, ctx, campaign, post, offers):
        with get_conn(ctx.db_path) as tx:
            linked = roster(tx).linked_channels(campaign)
        if not linked:
            return await replies.private(interaction, render("camp_no_post", ctx.lang))
        await super().announce_join(interaction, ctx, campaign, post, offers)

    def roster(self, ctx, campaign):
        return _panel(ctx, campaign)


def _panel(ctx, cid):
    with get_conn(ctx.db_path) as tx:
        svc = roster(tx)
        camp = svc.require_gm(ctx.owner_id, cid)
        pending = svc.pending(ctx.owner_id, cid)
    lines, options = [], []
    for member, sheet in pending[:25]:
        name = sheet.name if sheet else "—"
        lines.append(f"{mention(member.user_id)} · {escape_markdown(name)}")
        options.append(discord.SelectOption(label=f"{name} · {member.user_id}"[:100], value=member.user_id))
    if len(pending) > 25:
        lines.append(render("camp_panel_more", ctx.lang))
    card = discord.Embed(title=render("camp_panel", ctx.lang, name=camp.name),
                         description=limits.fit("\n".join(lines) or render("camp_panel_none", ctx.lang),
                                                limits.DESCRIPTION),
                         color=discord.Color.dark_purple())
    if not options:
        return card, None
    view = announcer.View(timeout=900)
    menu = discord.ui.Select(placeholder=render("camp_select", ctx.lang), options=options,
                             custom_id=f"panel:{cid}:{ctx.owner_id}:{ctx.channel_id}")
    menu.callback = partial(_pick, ctx=ctx, cid=cid, menu=menu)
    view.add_item(menu)
    return card, view


async def _pick(it, *, ctx, cid, menu):
    about = audience.About(ctx.channel_id, cid, ctx.owner_id, private=True)
    if not await replies.admit(it, audience.ACTOR_IF_GM, about, channel=True):
        return
    try:
        card, view = campaign_requests.render_request(ctx, cid, menu.values[0])
    except CharacterError as exc:
        return await replies.reply_error(it, exc, ctx.db_path)
    await replies.edit_private(it, None, view, embed=card, fallback=True)


def dead_press(bot, it):
    recovery.recover(it, _reopen, it.data.get("custom_id", ""))


async def _reopen(it, custom):
    ctx = CampaignScreen().context(it.client.db_path, it)
    panel = re.fullmatch(r"panel:([0-9]{1,19}):([0-9]+):([0-9]+)", custom)
    if panel and it.data.get("component_type") == 3 and int(panel[1]) < 2**63:
        about = audience.About(panel[3], int(panel[1]), panel[2], private=True)
        if await replies.admit(it, audience.ACTOR_IF_GM, about, channel=True):
            card, view = _panel(ctx, int(panel[1]))
            await replies.private(it, "", view, embed=card)
        return
    match = re.fullmatch(r"(question|resume):([0-9]{1,19}):[0-9a-f]+", custom)
    if not match or int(match[2]) >= 2**63 or it.data.get("component_type") != 2:
        return await replies.private(it, render("action_gone", ctx.lang))
    await _open_review(it, number=int(match[2]), resume=match[1] == "resume")


async def _open_review(it, *, number, resume):
    ctx = CampaignScreen().context(it.client.db_path, it)
    try:
        with get_conn(ctx.db_path) as tx:
            row, data = review(tx, number, it.user.id, ctx.channel_id)
            if data.get("guild") != ctx.guild_id:
                raise InvalidState(Msg("screen_channel"))
            cid, sheet = row["campaign_id"], row["character_id"]
            svc = roster(tx)
            character = svc._character(sheet) if sheet else None
            context = CampaignScreen().request_context(svc, cid, character, ctx.lang)
            view = campaign_requests.restore_request(ctx, cid, sheet, number, data, context=context)
            if row["kind"] == "join":
                card = campaign_requests.request_card(ctx, data["user"], character, context=context)
        if row["kind"] == "join":
            return await replies.private(it, "", view, embed=card)
    except CharacterError as exc:
        return await replies.reply_error(it, exc, ctx.db_path)
    if resume:
        return await view.present(it)
    prompt = announcer.View(timeout=900)
    button = discord.ui.Button(label=render("camp_resume", ctx.lang))
    button.custom_id = f"resume:{number}:{button.custom_id}"
    button.callback = partial(_open_review, number=number, resume=True)
    prompt.add_item(button)
    line = render("camp_resume_prompt", ctx.lang, user=mention(data["deny"]))
    await replies.private(it, context + "\n" + line, prompt)
