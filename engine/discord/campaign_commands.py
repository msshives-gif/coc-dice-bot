"""Campaign command bodies. The game registers and describes its own command groups."""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from engine import launch
from engine.table import pings
from engine.discord import announcer, campaign_requests, replies, rolls, sheet_open
from engine.discord.campaign_confirmations import channel_messages, confirm_end, confirm_leave, confirm_remove, confirm_unlink
from engine.discord.campaign_screen import Notes, approved_post, key, press, screen, text
from engine.discord.channels import FORUMS, LINKABLE, THREADS, LinkTarget, at_channel, gm_mention, post_channels, primary_gm_id
from engine.discord.post_views import announce, publish
from engine.errors import CharacterError, InvalidState, NotFound
from engine.storage.channel_links import linked_channel, thread_parent
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience, lifecycle
from engine.table.campaigns import campaign_reference, resolve_campaign
from engine.table.console_text import mention
from engine.table.roster import primary_role, roster
from engine.text import limits, refusals
from engine.text.i18n import Msg, render

CREATE_LINK = "Link this channel or thread and publicly post the campaign name and number here (default yes)."


def _all_roles():
    return (*audience.gm_roles(), launch.current().campaign_player_role)


class CampaignCogBase(commands.GroupCog):
    linked_refusal = None

    def __init__(self, bot: commands.Bot, db_path: str) -> None:
        self.bot = bot
        self.db_path = db_path
        super().__init__()

    def ctx(self, interaction):
        return screen().context(self.db_path, interaction)

    @staticmethod
    def parse_campaign(value: str | None) -> str | None:
        """Receive the raw campaign option for join, leave and GM selection. The default passes it through."""
        return value

    def resolve(self, interaction, campaign, roles=None):
        """Resolve the raw campaign option using this group's parser and the caller's roles."""
        campaign = self.parse_campaign(campaign)
        with get_conn(self.db_path) as conn:
            return resolve_campaign(roster(conn), interaction.user.id, getattr(interaction, "channel_id", None),
                                    campaign, audience.gm_roles() if roles is None else roles,
                                    linked_refusal=self.linked_refusal)

    async def _campaign_choices(self, interaction: discord.Interaction, current: str, roles, *, statuses=("active",)):
        with get_conn(self.db_path) as conn:
            mine = roster(conn).list_for(interaction.user.id, roles, statuses=statuses)
        cur = current.lower().strip()
        return [app_commands.Choice(name=f"{c.name} (#{c.id})"[:100], value=str(c.id))
                for c, _ in mine if not cur or cur in f"{c.name} (#{c.id})".lower() or cur == str(c.id)][:25]

    async def gm_campaigns(self, interaction: discord.Interaction, current: str):
        return await self._campaign_choices(interaction, current, audience.gm_roles())

    async def primary_campaigns(self, interaction: discord.Interaction, current: str):
        return await self._campaign_choices(interaction, current, (primary_role(),))

    async def any_campaigns(self, interaction: discord.Interaction, current: str):
        return await self._campaign_choices(interaction, current, _all_roles())

    async def invited_campaigns(self, interaction: discord.Interaction, current: str):
        """Suggest campaigns with an invitation or a pending request from this player."""
        player = launch.current().campaign_player_role
        return await self._campaign_choices(interaction, current, (player,), statuses=("invited", "requested"))

    async def member_campaigns(self, interaction: discord.Interaction, current: str):
        """Suggest campaigns the caller can leave as a player or assistant."""
        game = launch.current()
        roles = (game.campaign_player_role,)
        if game.campaign_assistant_role:
            roles += (game.campaign_assistant_role,)
        return await self._campaign_choices(interaction, current, roles)

    async def join_characters(self, interaction: discord.Interaction, current: str):
        with get_conn(self.db_path) as conn:
            choices = screen().join_choices(roster(conn), interaction, self.parse_campaign)
        cur = current.lower().strip()
        return [app_commands.Choice(name=f"{c.name} (#{c.id})"[:100], value=str(c.id))
                for c in choices if not cur or cur in f"{c.name} (#{c.id})".lower()][:25]


def gm_sheet_access(tx, user, sheet, cid, *, missing):
    access = audience.sheet_access(tx, user, sheet, cid, gm_page=True)
    if not access:
        # Keep role and archive refusals before the missing-sheet reply.
        roster(tx).require_gm(user, cid)
        raise InvalidState(Msg(missing))
    return access


async def view_sheet(cog, interaction, sheet, campaign, *, missing):
    """Open the GM's private copy. Explicit campaign numbers also resolve archived campaigns."""
    try:
        cid = cog.resolve(interaction, campaign).id
        with get_conn(cog.db_path) as tx:
            gm_sheet_access(tx, interaction.user.id, sheet, cid, missing=missing)
    except CharacterError as exc:
        return await replies.reply_error(interaction, exc, cog.db_path)
    return await sheet_open.open_page(interaction, sheet, campaign=cid)


def campaign_to_leave(svc, user_id, channel_id, ref):
    """An explicit choice, the linked campaign, or the only membership in an unlinked place."""
    roles = _all_roles()
    if ref:
        camp = resolve_campaign(svc, user_id, channel_id, ref, roles)
    else:
        here = svc.campaign_for_channel(channel_id)
        mine = svc.list_for(user_id, roles)
        if here is not None and svc.role_of(here.id, user_id) in roles:
            camp = here
        elif here is not None:
            raise NotFound(Msg(key("leave_not_member"), campaign=screen().display_name(here.name)))
        elif len(mine) == 1:
            camp = mine[0][0]
        elif not mine:
            raise NotFound(Msg(key("leave_none")))
        else:
            raise NotFound(Msg(key("leave_choose")))
    svc.check_leave(user_id, camp.id)
    return camp


def join_action(conn, user_id, campaign_id, character_id, lang):
    """Join or request from the command or a button on the finished sheet."""
    svc = roster(conn)
    character = svc._owned(user_id, character_id, None)
    before = svc.member(campaign_id, user_id)
    status = svc.join(user_id, campaign_id, character.id)
    replaced = None
    if (status == "requested" and before is not None and before.status == "requested"
            and before.pending_character_id and int(before.pending_character_id) != character.id):
        old = svc._character(int(before.pending_character_id))
        replaced = old.name if old is not None else "?"
    camp = svc.campaign(campaign_id)
    notes = screen().notes(svc, campaign_id, character, lang)
    code = "joined" if status == "active" else "requested"
    reply = text(code, lang, name=character.name, campaign=camp.name)
    if replaced is not None:
        reply += "\n" + text("replaces", lang, old=replaced, name=character.name)
    if notes.private:
        reply += "\n" + notes.private
    gm = primary_gm_id(conn, campaign_id)
    repeated = before and before.status == "requested" and before.pending_character_id == character.id
    new_request = status == "requested" and not repeated
    notify = pings.recipients(user_id, waiting=(gm,), visible=new_request)
    post = text("post_joined" if status == "active" else "post_requested", lang, name=character.name,
                user=mention(user_id), campaign=camp.name, gm=mention(gm) if gm is not None else "")
    if replaced is not None:
        post += " " + text("post_replaces", lang, old=replaced)
    if notes.public:
        post += "\n" + notes.public
    return reply, post, notes.offers, notify


def _manages_channel(interaction, target=None):
    if not launch._universal:
        return False
    # The resolved option carries the invoking member's permissions in the target.
    perms = interaction.permissions
    if target is not None and target.id != interaction.channel_id and not perms.administrator:
        perms = getattr(target, "permissions", None)
    return bool(perms and (perms.manage_channels or perms.administrator))


async def create(cog, interaction, name, link_channel=True, **settings):
    ctx = cog.ctx(interaction)
    try:
        with get_conn(cog.db_path) as raw, one_tx(raw) as conn:
            svc = roster(conn)
            clean = " ".join(str(name or "").split())
            if interaction.guild_id and clean and lifecycle.name_taken(conn, 0, clean, interaction.guild_id):
                raise InvalidState(Msg(refusals.key("campaign_name_taken"), name=screen().display_name(clean)))
            camp = svc.create(interaction.user.id, name,
                              channel_id=ctx.channel_id if link_channel and interaction.guild_id else None,
                              guild_id=interaction.guild_id, manage_channels=_manages_channel(interaction))
            if settings:
                svc.set_rules(interaction.user.id, camp.id, **settings)
            extra = screen().created(svc, camp.id, ctx.lang)
    except CharacterError as e:
        return await replies.reply_error(interaction, e, ctx.db_path)
    linked = link_channel and interaction.guild_id
    channel = text("created_channel", ctx.lang) if linked else ""
    reply = text("created", ctx.lang, name=camp.name, id=camp.id, channel=channel)
    if extra:
        reply += "\n" + extra
    if not linked:
        return await replies.private(interaction, reply)
    forum = getattr(getattr(interaction, "channel", None), "type", None) in FORUMS
    await _channel_receipt(interaction, ctx, camp, ctx.channel_id, link=True, changed=True, forum=forum,
                           created=reply)


async def info(cog, interaction):
    ctx = cog.ctx(interaction)
    with get_conn(cog.db_path) as conn:
        svc = roster(conn)
        camp = svc.campaign_for_channel(ctx.channel_id)
        links = svc.linked_channels(camp.id) if camp else []
        notice = None
        if (thread_parent(ctx.channel_id) or screen().report_ended_channels) and str(ctx.channel_id) not in links:
            if ended := lifecycle.ended_here(conn, ctx.channel_id):
                notice = text("info_ended", ctx.lang, id=ended)
        if camp is None:
            return await replies.private(interaction, notice or text("info_none", ctx.lang))
        gm = gm_mention(conn, camp.id) or "—"
        role = svc.role_of(camp.id, interaction.user.id)
        body = screen().info(svc, camp.id, gm, role, ctx.lang)
        listing = ""
        if launch.current().campaign_rules:
            from engine.table import campaign_rules
            spec = campaign_rules.rules()
            draft = campaign_rules.saved(svc, camp.id, spec)
            listing = spec.listing(draft.values, ctx.lang, compact=True)
        assistants = [mention(user) for user, in conn.execute(
            "SELECT user_id FROM campaign_people WHERE campaign_id=? AND role=? AND status='active' ORDER BY user_id",
            (camp.id, launch.current().campaign_assistant_role))]
        playing = screen().playing(svc, camp.id, interaction.user.id, role)
        channels = [f"<#{c}>" for c in links]
    places = text("info_channels", ctx.lang, channels={"en": ", ".join(channels), "zh": "、".join(channels)})
    tail = "\n" + text("info_playing", ctx.lang, name=playing) if playing else ""
    overflow = [notice] if notice else []
    if listing:
        if len(body) + 1 + len(listing) + len(tail) <= limits.DESCRIPTION:
            body += "\n" + listing
        else:
            overflow.append(listing)
    if len(body) + 1 + len(places) + len(tail) <= limits.DESCRIPTION:
        tail = "\n" + places + tail
    else:
        overflow.append(places)
    if assistants:
        line = render("campaign_assistants", ctx.lang, users=", ".join(assistants))
        if len(body) + 1 + len(line) + len(tail) <= limits.DESCRIPTION:
            body += "\n" + line
        else:
            overflow.append(line)
    embed = discord.Embed(title=text("info_title", ctx.lang, name=camp.name)[:limits.TITLE], description=body + tail,
                          color=discord.Color.dark_purple())
    if overflow:
        return await replies.private(interaction, "\n".join(overflow), embed=embed)
    await interaction.response.send_message(embed=embed, ephemeral=True)


async def join(cog, interaction, character, campaign=None):
    ctx = cog.ctx(interaction)
    option = None
    try:
        with get_conn(cog.db_path) as conn:
            svc = roster(conn)
            if campaign is not None:
                cid = screen().join_id(svc, interaction.user.id, campaign, cog.parse_campaign)
            else:
                here = svc.campaign_for_channel(ctx.channel_id)
                if here is None:
                    raise NotFound(Msg(key("info_none")))
                cid = screen().join_number(svc, interaction.user.id, here.id)
            option = getattr(interaction, "extras", {}).get("join_option")
            chosen = screen().find(svc, interaction.user.id, character)
            option = None
        reply, post, offers, notify = press(ctx, interaction, cid, "join",
                                    lambda tx: join_action(tx, interaction.user.id, cid, chosen.id, ctx.lang),
                                    character=chosen.id)
    except CharacterError as e:
        if option:
            return await replies.private(interaction, f"{option} — {replies.error_text(e, ctx.lang, ctx.db_path)}")
        return await replies.reply_error(interaction, e, ctx.db_path)
    await replies.private(interaction, reply)
    await screen().announce_join(interaction, ctx, cid, post, offers, notify=notify)


async def panel(cog, interaction, player=None, campaign=None):
    """Open a single player's request or the current game's roster for the GM."""
    ctx = cog.ctx(interaction)
    try:
        camp = cog.resolve(interaction, campaign)
        if player:
            card, view = campaign_requests.render_request(ctx, camp.id, str(player.id))
        else:
            card, view = screen().roster(ctx, camp.id)
    except CharacterError as exc:
        return await replies.reply_error(interaction, exc, cog.db_path)
    await replies.private(interaction, "", view, embed=card)


async def invite(cog, interaction, user, campaign=None):
    ctx = cog.ctx(interaction)
    try:
        camp = cog.resolve(interaction, campaign)

        def invite_player(conn):
            svc = roster(conn)
            pending = {m.user_id: c for m, c in svc.pending(interaction.user.id, camp.id)}
            before = svc.member(camp.id, user.id)
            status = svc.invite(interaction.user.id, camp.id, user.id)
            character = pending.get(str(user.id))
            notes = (screen().notes(svc, camp.id, character, ctx.lang)
                     if status == "active" and character is not None else Notes())
            repeated = before and before.status == status
            notify = pings.recipients(interaction.user.id, waiting=(user.id,), visible=not repeated)
            return status, character, notes, notify

        status, character, notes, notify = press(ctx, interaction, camp.id, "invite", invite_player, target=user.id)
    except CharacterError as e:
        return await replies.reply_error(interaction, e, ctx.db_path)
    if status == "invited":
        reply = text("invited", ctx.lang, user=mention(user.id), campaign=camp.name)
        if "invite_quiet" in screen().words:
            with get_conn(ctx.db_path) as conn:
                if not roster(conn).linked_channels(camp.id):
                    return await replies.private(interaction, reply + "\n" + text("invite_quiet", ctx.lang, id=camp.id))
        post = text("post_invited", ctx.lang, gm=mention(interaction.user.id), user=mention(user.id), campaign=camp.name)
    else:
        reply = text("invite_approved", ctx.lang, user=mention(user.id), campaign=camp.name,
                     name=character.name if character else "?")
        post = approved_post(user.id, character, camp, notes, ctx.lang)
    if notes.private:
        reply += "\n" + notes.private
    await replies.private(interaction, reply)
    await screen().announce_join(interaction, ctx, camp.id, post, notes.offers, notify=notify)


async def leave(cog, interaction, campaign=None):
    campaign = cog.parse_campaign(campaign)
    ctx = cog.ctx(interaction)
    try:
        with get_conn(cog.db_path) as conn:
            camp = campaign_to_leave(roster(conn), interaction.user.id, ctx.channel_id, campaign)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return

    await confirm_leave(interaction, ctx, camp)


async def remove(cog, interaction, user, reason=None, campaign=None):
    ctx = cog.ctx(interaction)
    try:
        camp = cog.resolve(interaction, campaign)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return

    await confirm_remove(interaction, ctx, camp, user, reason)


async def assistant(cog, interaction, user, enabled, campaign=None):
    ctx = cog.ctx(interaction)
    try:
        camp = cog.resolve(interaction, campaign, (primary_role(),))
        if not enabled and (prepare := getattr(screen(), "assistant_removal", None)):
            from engine.discord import decisions
            # Check for consequences and, if none, remove under the same lock.
            with get_conn(cog.db_path) as conn, one_tx(conn) as tx:
                svc = roster(tx)
                svc.require_role(camp.id, interaction.user.id, (primary_role(),))
                pending = prepare(tx, ctx, camp, user.id)
                if not pending:
                    changed = svc.set_assistant(interaction.user.id, camp.id, user.id, enabled)
            if pending:
                return await decisions.send(interaction, ctx.db_path, [pending], ctx.lang)
            return await _assistant_notice(interaction, ctx, camp, user, enabled, changed)
        with get_conn(cog.db_path) as conn:
            changed = roster(conn).set_assistant(interaction.user.id, camp.id, user.id, enabled)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    return await _assistant_notice(interaction, ctx, camp, user, enabled, changed)


async def _assistant_notice(interaction, ctx, camp, user, enabled, changed):
    code = "assistant_added" if enabled else "assistant_removed"
    reply = text(code, ctx.lang, user=mention(user.id), campaign=camp.name)
    if not changed or user.id == interaction.user.id:
        return await replies.private(interaction, reply)
    targets = post_channels(ctx.db_path, camp.id, ctx.channel_id)

    def unposted():
        warning = render(screen().words.get("assistant_quiet", "un_not_notified"), ctx.lang)
        return reply + "\n" + warning

    if not targets:
        return await replies.private(interaction, unposted())
    await replies.private(interaction, reply)
    await publish(interaction, ctx.db_path, camp.id, targets, reply, ctx.lang,
                  notify=pings.recipients(interaction.user.id, waiting=(user.id,)), unposted=unposted)


async def channel(cog, interaction, link, campaign=None, target=None):
    ctx = cog.ctx(interaction)
    place = ctx.channel_id
    parent = thread_parent(place)
    if target is not None:
        guild = getattr(target, "guild_id", None) or getattr(getattr(target, "guild", None), "id", None)
        if not interaction.guild_id or guild != interaction.guild_id or getattr(target, "type", None) not in LINKABLE:
            await replies.private(interaction, text("channel_unresolved", ctx.lang))
            return
        place = target.id
        parent = target.parent_id if target.type in THREADS else None
    forum = getattr(target or getattr(interaction, "channel", None), "type", None) in FORUMS
    inherited = None
    changed = False
    try:
        camp = cog.resolve(interaction, campaign, (primary_role(),))
        with get_conn(cog.db_path) as conn:
            svc = roster(conn)
            if link:
                changed = svc.link_channel(interaction.user.id, camp.id, place, guild_id=interaction.guild_id,
                                           parent_id=parent, manage_channels=_manages_channel(interaction, target))
            else:
                try:
                    with svc.transaction():
                        review = screen().unlink_terms and screen().unlink_terms(conn, camp.id, place)
                        if not review:
                            svc.unlink_channel(interaction.user.id, camp.id, place)
                            if parent:
                                inherited = svc.campaign_for_channel(place, parent_id=parent)
                            changed = True
                    if review:
                        return await confirm_unlink(interaction, ctx, camp, place, parent, forum=forum)
                except NotFound as error:
                    # An inherited-only link belongs to the parent. Never delete it here.
                    effective = linked_channel(conn, place, parent)
                    if (getattr(error.args[0], "code", None) != refusals.key("channel_not_linked") or not effective
                            or effective[0] != camp.id or effective[1] != str(parent)):
                        raise
                    inherited = svc.campaign_for_channel(place, parent_id=parent)
    except CharacterError as e:
        if target is not None:
            reason = replies.error_text(e, ctx.lang, ctx.db_path)
            await replies.private(interaction, f"<#{place}> {reason}")
        else:
            await replies.reply_error(interaction, e, ctx.db_path)
        return
    await _channel_receipt(interaction, ctx, camp, place, link=link, changed=changed, forum=forum,
                           parent=parent, inherited=inherited)


async def _channel_receipt(interaction, ctx, camp, place, *, link, changed, forum,
                           parent=None, inherited=None, created=None):
    receipt, post = channel_messages(camp, place, ctx.lang, link=link, changed=changed, forum=forum,
                                     parent=parent, inherited=inherited)
    reply = created or receipt
    if created and forum:
        reply += "\n" + text("channel_forum", ctx.lang, channel=f"<#{place}>")
    await replies.private(interaction, reply)
    if post:
        def unposted(warning):
            return reply + "\n" + text(warning, ctx.lang, channel=f"<#{place}>")

        await publish(interaction, ctx.db_path, camp.id, post.targets, post.text, ctx.lang, post.prior_links,
                      unposted=unposted if link else None, notice=post.notice)


async def rename(cog, interaction, name, campaign=None):
    ctx = cog.ctx(interaction)
    try:
        camp = cog.resolve(interaction, campaign, (primary_role(),))
        with get_conn(cog.db_path) as conn:
            old, camp = lifecycle.rename(conn, interaction.user.id, camp.id, name,
                                         getattr(interaction, "guild_id", None))
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await replies.private(interaction, text("renamed", ctx.lang, old=old, new=camp.name))
    await announce(interaction, cog.db_path, camp.id,
                   text("post_renamed", ctx.lang, gm=mention(interaction.user.id), old=old,
                        new=camp.name), ctx.lang)


async def end(cog, interaction, campaign=None):
    ctx = cog.ctx(interaction)
    try:
        camp = cog.resolve(interaction, campaign, (primary_role(),))
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await confirm_end(interaction, ctx, camp)


CAMPAIGN = "Defaults to the linked campaign. In an unlinked place, defaults to your only eligible campaign."
SHEET = "Choose a character in this campaign’s cast."
SheetID = app_commands.Range[int, 1]


class Campaign(CampaignCogBase, group_name="campaign", group_description="Start a campaign or play a character in one."):
    parse_campaign = staticmethod(campaign_reference)

    @announcer.command(name="create", description="Start a campaign here as its GM.")
    @app_commands.describe(name="Campaign name.", link_channel=CREATE_LINK)
    async def create(self, interaction, name: str, link_channel: bool = True):
        await create(self, interaction, name, link_channel)

    @announcer.command(name="info", description="See this campaign’s GM, players and linked places.")
    async def info(self, interaction):
        await info(self, interaction)

    @announcer.command(name="join", description="Join with an invitation or ask a GM to admit your character.")
    @app_commands.describe(sheet="Your finished sheet number.", campaign="Campaign number. Omit to join here.")
    async def join(self, interaction, sheet: str, campaign: str = None):
        await join(self, interaction, sheet, campaign)

    @announcer.command(name="leave", description="Leave a campaign and keep your sheet.")
    @app_commands.describe(campaign="Campaign number. Omit to leave here or your only campaign in an unlinked place.")
    async def leave(self, interaction, campaign: str = None):
        await leave(self, interaction, campaign)

    @join.autocomplete("sheet")
    @at_channel(1)
    async def sheets(self, interaction, current: str):
        return await self.join_characters(interaction, current)

    join.autocomplete("campaign")(CampaignCogBase.invited_campaigns)
    leave.autocomplete("campaign")(CampaignCogBase.member_campaigns)


class PanelCommand:
    """The group cog has its own command copy by the time it is initialized."""
    def __init__(self, bot, db_path):
        super().__init__(bot, db_path)
        if launch.current().campaign_rules:
            self.panel.description = "Review join requests and campaign Rules."

    @announcer.command(name="panel", description="Review requests to join the campaign.")
    @app_commands.describe(player="Open this player’s request directly.", campaign=CAMPAIGN)
    async def panel(self, interaction, player: discord.User = None, campaign: str = None):
        return await panel(self, interaction, player, campaign)

    panel.autocomplete("campaign")(CampaignCogBase.gm_campaigns)


class GMCommands(PanelCommand, CampaignCogBase, group_name="gm", group_description="Manage a campaign and its players."):
    linked_refusal = "camp_linked_role"
    parse_campaign = staticmethod(campaign_reference)

    @announcer.command(name="invite", description="Invite a player. If they’ve already applied, approve their request.")
    @app_commands.describe(player="Who to invite.", campaign=CAMPAIGN)
    async def invite(self, interaction, player: discord.User, campaign: str = None):
        await invite(self, interaction, player, campaign)

    @announcer.command(name="remove", description="Remove a player, revoke an invitation or close a request.")
    @app_commands.describe(player="Who to remove.", reason="Why you’re removing them.", campaign=CAMPAIGN)
    async def remove(self, interaction, player: discord.User, reason: str = None, campaign: str = None):
        await remove(self, interaction, player, reason, campaign)

    @announcer.command(name="assistant", description="Grant or revoke the assistant GM role as primary GM.")
    @app_commands.describe(player="Who will help run the game.", enabled="True to grant, False to revoke.",
                           campaign=CAMPAIGN)
    async def assistant(self, interaction, player: discord.User, enabled: bool, campaign: str = None):
        await assistant(self, interaction, player, enabled, campaign)

    @announcer.command(name="channel", description="Link or unlink a channel, thread or whole forum as primary GM.")
    @app_commands.describe(link="True to link, False to unlink.", campaign=CAMPAIGN,
                           target="A channel, thread or forum on this server. Omit to use this place.")
    async def channel(self, interaction, link: bool = True, campaign: str = None,
                      target: app_commands.Transform[object, LinkTarget] = None):
        await channel(self, interaction, link, campaign, target)

    @announcer.command(name="rename", description="Rename a campaign as primary GM.")
    @app_commands.describe(name="New campaign name.", campaign=CAMPAIGN)
    async def rename(self, interaction, name: str, campaign: str = None):
        await rename(self, interaction, name, campaign)

    @announcer.command(name="end", description="Archive a campaign and release its characters as primary GM.")
    @app_commands.describe(campaign=CAMPAIGN)
    async def end(self, interaction, campaign: str = None):
        await end(self, interaction, campaign)

    @announcer.command(name="sheet", description="Read a cast sheet without private notes.")
    async def view_sheet(self, interaction, sheet: SheetID, campaign: str = None):
        await view_sheet(self, interaction, sheet, campaign, missing="cast_target")

    @at_channel(1)
    async def cast(self, interaction, current: str):
        try:
            cid = self.resolve(interaction, getattr(interaction.namespace, "campaign", None)).id
            with get_conn(self.db_path) as tx:
                return GMCommands.cast_choices(tx, cid, interaction.user.id, current)
        except CharacterError:
            return []

    @at_channel(1)
    async def linked_cast(self, interaction, current: str):
        with get_conn(self.db_path) as tx:
            link = linked_channel(tx, interaction.channel_id)
            return GMCommands.cast_choices(tx, link[0], interaction.user.id, current) if link else []

    @staticmethod
    def cast_choices(tx, cid, user, current):
        if not audience.is_gm(tx, cid, user):
            return []
        svc = roster(tx)
        items = [(p.character_id, svc.sheet_name(p.character_id)) for p in svc.active_participants(cid)]
        return [app_commands.Choice(name=f"#{n} {name}"[:100], value=n) for n, name in items
                if current.casefold() in f"#{n} {name}".casefold()][:25]

    view_sheet.autocomplete("sheet")(cast)
    for cmd in (invite, remove, view_sheet):
        cmd.autocomplete("campaign")(CampaignCogBase.gm_campaigns)
    for cmd in (assistant, channel, rename, end):
        cmd.autocomplete("campaign")(CampaignCogBase.primary_campaigns)
    del cmd

    async def linked_test(self, interaction, subject, options, *, character=None):
        with get_conn(self.db_path) as tx:
            link = linked_channel(tx, interaction.channel_id)
        if not link:
            return await replies.private(interaction, render(key("secret_place")))
        return await rolls.start(interaction, subject, options, character=character, campaign=link[0])
