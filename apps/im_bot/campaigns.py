"""Campaign commands, private GM review and recovery of an unanswered review."""
from functools import partial
import logging
import re
from secrets import token_hex

import discord
from discord import app_commands

from engine.discord import announcer, campaign_commands, campaign_requests, decisions, recovery, replies, sheet_open, sheets
from engine.discord.campaign_commands import CampaignCogBase
from engine.discord.campaign_screen import Screen
from engine.discord.channels import LinkTarget, at_channel
from engine.discord import rolls
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import one_tx
from engine.table import audience
from engine.table.console_text import mention
from engine.table.contracts import Change
from engine.table.records import Viewer
from engine.table.roster import roster
from engine.text import limits
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from apps.im_bot import corruption, extended, influence, patrons, standing
from imbot.catalogue_standing import STANDING
from imbot import cast, combatants, superiority, talent_requests, xp_sheet
from imbot.campaigns import review
from imbot.catalogue_campaigns import CAMPAIGNS
from imbot.content import content
from imbot.rolls import COUNT_LIMIT, MODIFIER_LIMIT, SL_LIMIT
from imbot.subjects import matching, rules_in_force
from imbot.wound_changes import AMOUNT_LIMIT


CAMPAIGN = "Defaults to the linked campaign. In an unlinked place, defaults to your only eligible campaign."
SHEET = "Choose a character in this campaign’s cast."
SheetID = app_commands.Range[int, 1]
Award = app_commands.Range[int, 1, xp_sheet.AWARD_LIMIT]
Reason = app_commands.Range[str, 1, 100]
Amount = app_commands.Range[int, 0, AMOUNT_LIMIT]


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
        await extended.channel(self, interaction, link, campaign, target)

    @announcer.command(name="rename", description="Rename a campaign as primary GM.")
    @app_commands.describe(name="New campaign name.", campaign=CAMPAIGN)
    async def rename(self, interaction, name: str, campaign: str = None):
        await campaign_commands.rename(self, interaction, name, campaign)

    @announcer.command(name="end", description="Archive a campaign and release its characters as primary GM.")
    @app_commands.describe(campaign=CAMPAIGN)
    async def end(self, interaction, campaign: str = None):
        await campaign_commands.end(self, interaction, campaign)

    async def _act(self, it, campaign, operation, sheet=None, reason="", **data):
        try:
            cid = self._resolve(it, campaign).id
            with get_conn(self.db_path) as tx:
                roster(tx).require_gm(it.user.id, cid)
                linked = cast.here(tx, it.channel_id, cid)
                if operation == "view" and audience.sheet_access(tx, it.user.id, sheet, cid) != audience.Access(
                        audience.VIEW, cid):
                    raise InvalidState(Msg("cast_target"))
        except CharacterError as exc:
            return await replies.reply_error(it, exc, self.db_path)
        if operation == "view":
            return await sheet_open.open_page(it, sheet, campaign=cid)
        if operation == "corruption":
            return await corruption.post(it, sheet, campaign=cid, explicit=campaign is not None, **data)
        change = Change("gm", sheet, (), reason, dict(data, operation=operation, linked=linked,
                                                     explicit=campaign is not None))
        await sheets.change(it, change, command=True, campaign=cid)

    @announcer.command(name="superiority", description=CAMPAIGNS["sup_command"])
    @app_commands.describe(amount=CAMPAIGNS["sup_input"], campaign=CAMPAIGN)
    @app_commands.choices(action=[app_commands.Choice(name=CAMPAIGNS["sup_do_" + key], value=key)
                                 for key in ("prepare", "fight", "end", "set", "raise", "lower", "gain", "loss",
                                             "surprise", "surprised")])
    async def set_superiority(self, interaction, action: str,
                              amount: app_commands.Range[int, 0, 999999999] = None, campaign: str = None):
        await self._act(interaction, campaign, "superiority", action=action, amount=amount)

    @announcer.command(name="sheet", description="Read a cast member’s sheet privately.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN)
    async def view_sheet(self, interaction, sheet: SheetID, campaign: str = None):
        await self._act(interaction, campaign, "view", sheet)

    @announcer.command(name="award", description="Award XP. The reason goes on the sheet and is public here only if linked to this campaign.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN, amount="XP earned.", reason="What they earned it for.")
    async def award(self, interaction, sheet: SheetID, amount: Award, reason: Reason, campaign: str = None):
        await self._act(interaction, campaign, "xp_award", sheet, reason, amount=amount)

    @announcer.command(name="award-all", description="Award XP to all. The reason goes on each sheet and is public here only if linked to this campaign.")
    @app_commands.describe(campaign=CAMPAIGN, amount="XP for each character.", reason="What they earned it for.")
    async def award_all(self, interaction, amount: Award, reason: Reason, campaign: str = None):
        await self._act(interaction, campaign, "xp_award", reason=reason, amount=amount)

    @announcer.command(name="take-back", description="Take back a character’s latest XP award from this campaign.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN)
    async def take_back(self, interaction, sheet: SheetID, campaign: str = None):
        await self._act(interaction, campaign, "refund", sheet)

    @announcer.command(name="session", description="Start a new session for the whole cast.")
    @app_commands.describe(campaign=CAMPAIGN)
    async def session(self, interaction, campaign: str = None):
        await self._act(interaction, campaign, "session")

    @announcer.command(name="damage", description="Apply damage to a cast member after Armour and any force field.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN, amount="Damage remaining.",
                           location="Where it struck. Omit to roll if needed.", critical_hit="Was it a Critical Hit?")
    async def damage(self, interaction, sheet: SheetID, amount: Amount, location: str = None,
                     critical_hit: bool = False, campaign: str = None):
        await self._act(interaction, campaign, "damage", sheet, amount=amount, location=location, critical=critical_hit)

    @announcer.command(name="critical", description="Roll a Critical Wound for a cast member.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN, location="Where it struck. Omit to roll.",
                           add="Added to the severity roll.")
    async def critical(self, interaction, sheet: SheetID, location: str = None, add: Amount = 0, campaign: str = None):
        await self._act(interaction, campaign, "critical", sheet, location=location, add=add)

    @announcer.command(name="heal", description="Heal a cast member’s Wounds.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN, amount="Wounds healed.")
    async def heal(self, interaction, sheet: SheetID, amount: app_commands.Range[int, 1, AMOUNT_LIMIT],
                   campaign: str = None):
        await self._act(interaction, campaign, "heal", sheet, amount=amount)

    @announcer.command(name="treat", description="Mark a cast member’s Critical Wound treated.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN, critical="Critical Wound number on that sheet.")
    async def treat(self, interaction, sheet: SheetID, critical: SheetID, campaign: str = None):
        await self._act(interaction, campaign, "treat", sheet, row=critical)

    @announcer.command(name="condition", description="Give a cast member a condition or set its step.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN, name="The condition.", step="Set this step instead.",
                           source="What caused it.", until="When it ends.")
    async def condition(self, interaction, sheet: SheetID, name: str, step: str = None, source: str = None,
                        until: str = None, campaign: str = None):
        await self._act(interaction, campaign, "condition", sheet, name=name, grade=step, source=source, until=until)

    @announcer.command(name="remove-condition", description="Remove a condition from a cast member.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN, name="The condition.")
    async def remove_condition(self, interaction, sheet: SheetID, name: str, campaign: str = None):
        await self._act(interaction, campaign, "uncondition", sheet, name=name)

    @announcer.command(name="fumble", description="Roll a Fumble for a cast member.")
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN)
    async def fumble(self, interaction, sheet: SheetID, campaign: str = None):
        await self._act(interaction, campaign, "fumble", sheet)

    @announcer.command(name="test", description=render("npc_secret_hint"))
    @app_commands.describe(sheet=render("npc_secret_card"), subject="Characteristic, skill or specialisation on this sheet.",
                           difficulty="Difficulty. Leave blank for the usual difficulty.",
                           modifier="Other change to the target, positive or negative.",
                           advantage="Number of Advantage sources.", disadvantage="Number of Disadvantage sources.",
                           added="Total SL adjustment.", influence=STANDING["standing_secret_option"])
    @app_commands.autocomplete(influence=standing.secret)
    async def test(self, interaction, sheet: SheetID, subject: str, difficulty: str = None,
                   modifier: app_commands.Range[int, -MODIFIER_LIMIT, MODIFIER_LIMIT] = 0,
                   advantage: app_commands.Range[int, 0, COUNT_LIMIT] = 0,
                   disadvantage: app_commands.Range[int, 0, COUNT_LIMIT] = 0,
                   added: app_commands.Range[int, -SL_LIMIT, SL_LIMIT] = 0, influence: str = None):
        with get_conn(self.db_path) as tx:
            link = linked_channel(tx, interaction.channel_id)
        if not link:
            return await replies.private(interaction, render("secret_place"))
        await rolls.start(interaction, subject, dict(concealed=True, difficulty=difficulty or content().default,
                          **({"influence": influence} if influence is not None else {}),
                          modifier=modifier, advantage=advantage, disadvantage=disadvantage, added=added),
                          character=sheet, campaign=link[0])

    @test.autocomplete("difficulty")
    async def difficulties(self, interaction, current: str):
        return _matching(content().difficulties, current)

    @test.autocomplete("subject")
    @at_channel(1)
    async def subjects(self, interaction, current: str):
        n = interaction.namespace.sheet
        viewer = Viewer(str(interaction.user.id), n)
        with get_conn(self.db_path) as tx, one_tx(tx, dry=True):
            link = linked_channel(tx, interaction.channel_id)
            if not link or not audience.is_gm(tx, link[0], viewer.user) or not cast.secret_target(tx, link[0], n):
                return []
            choices = matching(tx, current.strip().casefold(), viewer, "private", n, "check")
        return [app_commands.Choice(name=o.label[:100], value=o.key) for o in choices]

    @test.autocomplete("sheet")
    @at_channel(1)
    async def test_sheets(self, interaction, current: str):
        with get_conn(self.db_path) as tx:
            link = linked_channel(tx, interaction.channel_id)
            if not link or not audience.is_gm(tx, link[0], interaction.user.id):
                return []
            choices = self._choices(cast.sheets(tx, link[0]), current)
            for n, name in tx.execute("SELECT DISTINCT character_id,name FROM im_card_scores JOIN characters "
                                      "USING(character_id) ORDER BY character_id"):
                if current.casefold() in f"{n} {name}".casefold() and combatants.campaign(tx, n) == link[0]:
                    choices.append(app_commands.Choice(name=f"#{n} · {name}"[:100], value=n))
            return choices[:25]

    @at_channel(1)
    async def cast_choices(self, interaction, current: str):
        try:
            cid = self._resolve(interaction, interaction.namespace.campaign).id
            with get_conn(self.db_path) as tx:
                roster(tx).require_gm(interaction.user.id, cid)
                rows = cast.sheets(tx, cid)
        except CharacterError:
            return []
        return self._choices(rows, current)

    @staticmethod
    def _choices(rows, current):
        return [app_commands.Choice(name=f"#{n} · {name}"[:100], value=n)
                for n, name, owner, player, finished, variant in rows
                if owner == player and finished and variant == "im" and current.casefold() in f"{n} {name}".casefold()][:25]

    @damage.autocomplete("location")
    @critical.autocomplete("location")
    async def locations(self, interaction, current: str):
        return _matching(content().hit_locations, current)

    @condition.autocomplete("name")
    @remove_condition.autocomplete("name")
    async def conditions(self, interaction, current: str):
        return _matching(content().conditions, current)

    @condition.autocomplete("step")
    async def grades(self, interaction, current: str):
        return _matching(content().grades, current)

    @announcer.command(name="talents", description="Review a waiting talent purchase. Defaults to the oldest.")
    @app_commands.describe(request="Request number from the post.", campaign=CAMPAIGN)
    async def talents(self, interaction, request: SheetID = None, campaign: str = None):
        try:
            cid = self._resolve(interaction, campaign).id
            await show_request(interaction, request, cid)
        except CharacterError as exc:
            await replies.reply_error(interaction, exc, self.db_path)

    @announcer.command(name="influence", description=STANDING["standing_gm_command"])
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN, checked=STANDING["standing_checked_hint"],
                           faction=STANDING["standing_faction_hint"],
                           contact=STANDING["standing_contact_hint"], rating=STANDING["standing_rating_hint"],
                           temporary=STANDING["standing_temp_hint"], remove=STANDING["standing_remove_hint"])
    async def change_influence(self, interaction, sheet: SheetID, faction: str = None, rating: int = None,
                               contact: str = None, temporary: int = None, remove: bool = False,
                               campaign: str = None, checked: bool = False):
        await self._act(interaction, campaign, "standing", sheet, faction=faction, rating=rating, contact=contact,
                        temporary=temporary, remove=remove, checked=checked)

    @announcer.command(name="mission", description=STANDING["standing_mission_command"])
    @app_commands.describe(campaign=CAMPAIGN, mission=STANDING["standing_mission_hint"])
    async def mission(self, interaction, mission: str, campaign: str = None):
        await self._act(interaction, campaign, "standing_mission", mission=mission)

    @announcer.command(name="corruption", description=corruption.description)
    @app_commands.describe(sheet=SHEET, campaign=CAMPAIGN, **corruption.describe, **corruption.row_help)
    async def exposure(self, interaction, sheet: SheetID, amount: corruption.Amount = None,
                       modifier: app_commands.Range[int, -MODIFIER_LIMIT, MODIFIER_LIMIT] = 0, campaign: str = None,
                       correction: bool = False, kind: str = None, name: str = None, summary: str = None,
                       row: SheetID = None, remove: bool = False):
        await self._act(interaction, campaign, "corruption", sheet, amount=amount, modifier=modifier,
                        correction=correction, kind=kind, name=name, summary=summary, row=row, remove=remove)

    targeted = (change_influence, view_sheet, award, take_back, damage, critical, heal, treat, condition, remove_condition, fumble, exposure)
    for cmd in targeted:
        cmd.autocomplete("sheet")(cast_choices)
    for cmd in (panel, talents, invite, remove, award_all, session, mission, set_superiority, *targeted):
        cmd.autocomplete("campaign")(CampaignCogBase.gm_campaigns)
    for cmd in (assistant, channel, rename, end):
        cmd.autocomplete("campaign")(CampaignCogBase.primary_campaigns)
    del cmd, targeted


async def recover_requests(bot):
    """Reconcile before a stranded request can block a standalone sheet's picker."""
    with get_conn(bot.db_path) as conn:
        keys = conn.execute("SELECT question_id FROM question_records WHERE kind=? AND status='open'",
                            (talent_requests.KIND,)).fetchall()
        for key, in keys:
            try:
                with one_tx(conn) as tx:
                    ask = decisions.read_in(tx, key)
                    if not ask or ask.status != "open":
                        continue
                    if ask.snapshot is None:
                        raise ValueError
                    talent_requests.reconcile(tx, ask)
            except Exception as error:
                logging.getLogger(__name__).warning("Request %s: %s", key, type(error).__name__)


async def show_request(it, number, cid=None):
    path, user = it.client.db_path, str(it.user.id)
    with get_conn(path) as conn, one_tx(conn) as tx:
        if cid is not None:
            roster(tx).require_gm(user, cid)
        ids = [key for key, in tx.execute(
            "SELECT question_id FROM question_records WHERE kind=? AND status='open' AND "
            "((? IS NULL AND user_id=?) OR campaign_id=?) ORDER BY question_id",
            (talent_requests.KIND, cid, user, cid))]
        view = None
        text = render("request_none")
        if ids and (number is None or number in ids):
            ask = decisions.read_in(tx, number or ids[0])
            talent_requests.validate(tx, ask, it.channel_id)
            text = talent_requests.reconcile(tx, ask)
            if not text:
                text = talent_requests.review(tx, ask)
                view = decisions.View(path, [ask], "en", viewer=user)
            ids.remove(ask.key)
            if ids:
                text += "\n" + render("request_other", numbers=", ".join(f"#{key}" for key in ids))
    await replies.private(it, text, view)


def _talent_draw(ask, viewer, lang):
    if str(viewer) == ask.user:
        choices = (decisions.Choice("withdraw", render("request_withdraw"), "danger"),)
    else:
        refuse = render("request_refuse")
        reason = decisions.Field("reason", render("request_reason"), required=False, max_length=100)
        choices = (decisions.Choice("approve", render("request_approve"), "success"),
                   decisions.Choice("refuse", refuse, "danger", form=decisions.Form(refuse, (reason,))))
    return decisions.Drawn("", choices)


def _talent_answer(call):
    text, post, stored = talent_requests.decide(call.action_call, call.ask, call.choice, call.typed.get("reason", ""))
    notice = decisions.Post.capture(call.tx, call.ask.campaign, call.channel, post)
    return decisions.Outcome(text, (notice,), stored=stored)


def _talent_end(ask, lang):
    if ask.answer == "approved" and ask.answered_by:
        return render("request_approved", gm=mention(ask.answered_by))
    if (ask.answer or "").startswith(("failed:", "refused:")):
        return ask.answer.partition(":")[2]
    if ask.answer in ("released", "taken", "withdraw"):
        key = "withdrawn" if ask.answer == "withdraw" else ask.answer
        return render("request_" + key, talent=escape_markdown(ask.snapshot["label"]))
    return render("action_already")


def talent_decisions():
    return (decisions.Kind(talent_requests.KIND, audience.ACTOR_OR_GM, _talent_draw,
                           still=lambda tx, ask, user: None, answer=_talent_answer,
                           waiting_label=lambda ask, viewer, lang: None, action=lambda ask: {},
                           validate=talent_requests.validate, portable=True, ended=_talent_end),)


def _matching(names, current):
    return [app_commands.Choice(name=name, value=name) for name in names if current.casefold() in name.casefold()][:25]


class CampaignScreen(Screen):
    warn_secrets = True
    report_ended_channels = True
    standalone_posts = True
    require_request_sheet = True
    words = {key.removeprefix("camp_"): key for key in CAMPAIGNS}
    words.update(channel_unresolved="channel_unresolved", cancel="action_cancel", cancelled="action_cancelled")

    def leave_line(self, tx, character, campaign, lang):
        return "\n".join(talent_requests.cancellations(tx, campaign, character))

    def end_warning(self, terms, lang):
        if count := terms.get("unrevealed"):
            return render("camp_end_secrets", n=count)
        return ""

    def end_lines(self, tx, campaign, lang):
        return talent_requests.cancellations(tx, campaign)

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
        body += "\n" + superiority.panel(svc.conn, campaign)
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

    def roster(self, ctx, campaign):
        return _panel(ctx, campaign)


def _panel(ctx, cid):
    with get_conn(ctx.db_path) as tx:
        svc = roster(tx)
        camp = svc.require_gm(ctx.owner_id, cid)
        pending = svc.pending(ctx.owner_id, cid)
        requests = influence.panel_link(tx, cid)
        state = superiority.panel(tx, cid, log=True)
    lines, options = [], []
    for index, (member, sheet) in enumerate(pending[:25], 1):
        name = sheet.name if sheet else "—"
        lines.append(render("camp_applicant", ctx.lang, index=index, player=mention(member.user_id),
                            name=escape_markdown(name)))
        title = render("camp_application", ctx.lang, index=index, name=name)
        options.append(discord.SelectOption(label=title[:100], value=member.user_id))
    if len(pending) > 25:
        lines.append(render("camp_panel_more", ctx.lang))
    card = discord.Embed(title=render("camp_panel", ctx.lang, name=camp.name),
                         description=limits.fit("\n".join(lines) or render("camp_panel_none", ctx.lang),
                                                limits.DESCRIPTION),
                         color=discord.Color.dark_purple())
    card.add_field(name=render("sup_help"), value=state, inline=False)
    if not options and not requests:
        return card, None
    view = announcer.View(timeout=900)
    if requests:
        view.add_item(requests)
    if not options:
        return card, view
    menu = discord.ui.Select(placeholder=render("camp_select", ctx.lang), options=options,
                             custom_id=f"panel:{cid}:{ctx.owner_id}:{ctx.channel_id}:{token_hex(6)}")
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
    if custom.startswith("corruption:"):
        return await replies.private(it, render("corr_expired"))
    if custom.startswith("inf:"):
        return await influence.reopen(it, custom)
    if custom.startswith("patron:"):
        return await patrons.reopen(it, custom)
    ctx = CampaignScreen().context(it.client.db_path, it)
    panel = re.fullmatch(r"panel:([0-9]{1,19}):([0-9]+):([0-9]+)(?::[0-9a-f]{12})?", custom)  # new on every draw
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
