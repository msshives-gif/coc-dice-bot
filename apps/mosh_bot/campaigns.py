"""Slash signatures and the crew information on the shared campaign screens."""
from typing import Literal

import discord
from discord import app_commands

from engine.discord import (
    announcer, campaign_commands, campaign_requests, decision_types, replies, rolls, sheet_open, sheets,
)
from engine.discord.campaign_commands import CampaignCogBase
from engine.discord.campaign_screen import Screen
from engine.discord.channels import LinkTarget, at_channel
from engine.errors import CharacterError, InvalidState
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import audience
from engine.table.campaign_actions import review
from engine.table.console_text import mention
from engine.table.contracts import Change
from engine.table.roster import roster
from engine.text import limits
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from apps.mosh_bot import combat, downtime
from apps.mosh_bot.commands import skill_choices
from apps.mosh_bot.crew import reopen_call
from moshbot import campaigns, combat as hits, contractors, crew, death, gear, oxygen, ships, sheet as records
from moshbot.catalogue_campaigns import CAMPAIGNS
from moshbot.content import content


CAMPAIGN = "Defaults to the linked campaign. In an unlinked place, defaults to your only eligible campaign."
SHEET = "Choose a character in this campaign’s cast."
SheetID = app_commands.Range[int, 1]


def _reference(value):
    """Accept the displayed #number. An invalid choice must never select the local campaign by default."""
    if value is None:
        return None
    number = value.strip().removeprefix("#")
    if number.isdecimal() and len(number) <= 19 and int(number) < 2**63:
        return number
    return "?"  # the shared resolver's non-numeric refusal


class Campaign(CampaignCogBase, group_name="campaign", group_description="Start a campaign or play a character in one."):
    @announcer.command(name="create", description="Start a campaign here as its Warden.")
    @app_commands.describe(name="Campaign name.", link_channel="Link this channel or thread. Defaults to True.")
    async def create(self, interaction, name: str, link_channel: bool = True):
        await campaign_commands.create(self, interaction, name, link_channel)

    @announcer.command(name="info", description="See this campaign’s Warden, players and linked places.")
    async def info(self, interaction):
        await campaign_commands.info(self, interaction)

    @announcer.command(name="join", description="Join with an invitation or ask a Warden to admit your character.")
    @app_commands.describe(sheet="Your finished sheet number.", campaign="Campaign number. Omit to join here.")
    async def join(self, interaction, sheet: str, campaign: str = None):
        await campaign_commands.join(self, interaction, sheet, _reference(campaign))

    @announcer.command(name="leave", description="Leave a campaign and keep your sheet.")
    @app_commands.describe(campaign="Campaign number. Omit to leave here or your only campaign in an unlinked place.")
    async def leave(self, interaction, campaign: str = None):
        await campaign_commands.leave(self, interaction, _reference(campaign))

    @announcer.command(name="required", description="Reopen your first unanswered check here.")
    async def required(self, interaction):
        await reopen_call(interaction)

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


class Warden(CampaignCogBase, group_name="warden", group_description="Manage a campaign and its players."):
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

    @announcer.command(name="assistant", description="Grant or revoke the assistant Warden role as primary Warden.")
    @app_commands.describe(player="Who will help run the game.", enabled="True to grant, False to revoke.",
                           campaign=CAMPAIGN)
    async def assistant(self, interaction, player: discord.User, enabled: bool, campaign: str = None):
        await campaign_commands.assistant(self, interaction, player, enabled, campaign)

    @announcer.command(name="channel", description="Link or unlink a channel, thread or whole forum as primary Warden.")
    @app_commands.describe(link="True to link, False to unlink.", campaign=CAMPAIGN,
                           target="A channel, thread or forum on this server. Omit to use this place.")
    async def channel(self, interaction, link: bool = True, campaign: str = None,
                      target: app_commands.Transform[object, LinkTarget] = None):
        await campaign_commands.channel(self, interaction, link, campaign, target)

    @announcer.command(name="rename", description="Rename a campaign as primary Warden.")
    @app_commands.describe(name="New campaign name.", campaign=CAMPAIGN)
    async def rename(self, interaction, name: str, campaign: str = None):
        await campaign_commands.rename(self, interaction, name, campaign)

    @announcer.command(name="end", description="Archive a campaign and release its characters as primary Warden.")
    @app_commands.describe(campaign=CAMPAIGN)
    async def end(self, interaction, campaign: str = None):
        await campaign_commands.end(self, interaction, campaign)

    async def _act(self, it, campaign, operation, sheet=None, **values):
        try:
            with get_conn(self.db_path) as tx:
                if operation == "call":
                    link = linked_channel(tx, it.channel_id)
                    if not link or not audience.is_gm(tx, link[0], it.user.id):
                        raise InvalidState(Msg("crew_wrong_place"))
                    cid = link[0]
                else:
                    cid = self._resolve(it, campaign).id
                roster(tx).require_gm(it.user.id, cid)
                linked = campaigns.here(tx, it.channel_id, cid)
                if operation == "oxygen" and values["move"] in ("use", "effort"):
                    values["version"] = oxygen.current(tx, cid)[0]
                if operation == "fight" and values.get("move") in ("damage", "bleed"):
                    values["prior"] = hits.hit_count(tx, sheet)
                if operation == "fight" and gear.payment(values["move"]):
                    if not campaigns.player(tx, cid, sheet):
                        raise InvalidState(Msg("cast_target"))
                    values["cost_revision"] = records.sheet(tx, sheet)["revision"]
                if operation == "withdraw":
                    pending = crew.outstanding(tx, cid, values["question"])
                    if not pending:
                        raise InvalidState(Msg("crew_gone"))
                    sheet = pending[0]
                if operation == "view" and not campaigns.player(tx, cid, sheet):
                    raise InvalidState(Msg("cast_target"))
        except CharacterError as exc:
            return await replies.reply_error(it, exc, self.db_path)
        if operation == "view":
            return await sheet_open.open_page(it, sheet, campaign=cid)
        change = Change("gm", sheet, (), "", dict(values, operation=operation, linked=linked))
        return await sheets.change(it, change, command=True, campaign=cid)

    @announcer.command(name="pay", description="Sign a credit change for one character or the entire cast.")
    @app_commands.describe(sheet="Omit to pay or charge every active character.", reason="Public reason.")
    async def pay(self, interaction, amount: downtime.Amount, reason: downtime.Reason,
                  sheet: SheetID = None, campaign: str = None):
        await self._act(interaction, campaign, "pay", sheet, move="funds", amount=amount, reason=reason)

    @announcer.command(name="close", description="Close an unused paid stay or an unfinished course without a refund.")
    @app_commands.describe(skill="Give the course skill. Omit for a paid stay awaiting its Save.")
    @app_commands.autocomplete(skill=downtime.skills)
    async def close(self, interaction, sheet: SheetID, skill: str = None, campaign: str = None):
        await self._act(interaction, campaign, "close", sheet, skill=skill)

    @announcer.command(name="complete", description="Sign the completion of a member’s course or service term.")
    @app_commands.autocomplete(skill=downtime.skills)
    async def complete(self, interaction, sheet: SheetID, skill: str, campaign: str = None):
        await self._act(interaction, campaign, "graduate", sheet, skill=skill)

    @announcer.command(name="oxygen", description="Set, roll or adjust oxygen, charge a day or extra exertion.")
    @app_commands.describe(people="Breathing people. Omit to reuse. Exclude sleepers and non-breathers.",
                           amount="Set total, signed adjustment, capacity for roll, or number exerting. Omit for use.")
    async def air(self, interaction, move: Literal["set", "roll", "adjust", "use", "effort"],
                  people: app_commands.Range[int, 0, 999999] = None,
                  amount: app_commands.Range[int, -999999999, 999999999] = None,
                  advantage: bool = False, disadvantage: bool = False, campaign: str = None):
        return await self._act(interaction, campaign, "oxygen", move=move, people=people, amount=amount,
                               advantage=advantage, disadvantage=disadvantage)

    @announcer.command(name="sheet", description="Read a crew sheet without private notes.")
    async def view_sheet(self, interaction, sheet: SheetID, campaign: str = None):
        await self._act(interaction, campaign, "view", sheet)

    @announcer.command(name="adjust", description="Preview a signed change to a counter or score.")
    @app_commands.describe(amount="Signed change, e.g. −2 to take away two points.",
                           loss="Stat or Save to reduce if Stress exceeds the cap.", campaign=CAMPAIGN,
                           whole="Allow Minimum Stress below its debtor contribution. Only the remainder reverses.")
    async def adjust(self, interaction, sheet: SheetID, field: str, amount: app_commands.Range[int, -99999999, 99999999],
                     loss: str = None, campaign: str = None, whole: bool = False):
        for key, op in (("debtors", "debt"), ("survived", "score")):
            if field.casefold() in (key, render("field_" + key).casefold()):
                return await self._act(interaction, campaign, op, sheet, move=key, amount=amount)
        await self._act(interaction, campaign, "adjust", sheet, field=field, amount=amount, loss=loss,
                        **({"whole": True} if whole else {}))

    @adjust.autocomplete("field")
    async def fields(self, interaction, current: str):
        choices = [(render("field_" + key), key) for key in (*records.COUNTERS, "debtors", "survived")]
        choices.extend((name, "score:" + code) for code, name in content().scores.items())
        return [app_commands.Choice(name=name, value=value) for name, value in choices
                if current.casefold() in name.casefold()]

    @announcer.command(name="condition", description="Add a public reminder or remove a non-private condition by number.")
    async def condition(self, interaction, sheet: SheetID, note: app_commands.Range[str, 1, 140] = None,
                        remove: SheetID = None, campaign: str = None):
        await self._act(interaction, campaign, "condition", sheet, note=note, remove=remove)

    @announcer.command(name="damage", description="Preview and sign damage on a cast character.")
    @combat.damage_options
    async def damage(self, interaction, sheet: SheetID, kind: str, amount: combat.Amount = None, cover: str = None,
                     aa: bool = False, direct: bool = False, breaks: combat.Breaks = None, campaign: str = None):
        await self._act(interaction, campaign, "fight", sheet, move="damage", kind=kind, amount=amount,
                        cover=cover, aa=aa, direct=direct, breaks=breaks)

    @announcer.command(name="gear", description="Sign a gear change, Bleeding round or Wound choice.")
    @app_commands.describe(item="Listed item for take or wear. For typed gear enter a new name.",
                           weapon="Weapon number on the cast sheet.", count="Current shots, Bleeding rate or Wound face.",
                           magazine="Capacity. Append hand to pause tracking.", damage="Dice or number. Append AA if needed.",
                           wound="Wound code for a typed weapon or Bleeding round.")
    async def gear_change(self, interaction, sheet: SheetID, move: combat.Move, weapon: SheetID = None,
                          item: str = None, count: combat.Amount = None, ap: combat.Amount = None,
                          dr: combat.Amount = None, distance: str = None, damage: str = None, wound: str = None,
                          magazine: str = None, special: str = None, score: str = None, campaign: str = None):
        group = "weapons" if move == "take weapon" else "armour"
        if move in ("take weapon", "wear armour"):
            move = "take"
        elif move == "keep":
            move = f"keep_{count}"
        elif move == "reduce":
            move = gear.reduction_key(score)
        values = dict(weapon=weapon, group=group, item=item, gear_name=item, shots=count, bleeding=count,
                      ap=ap, dr=dr, damage=damage, distance=distance, magazine=magazine,
                      special=special, wound=wound, kind=wound)
        await self._act(interaction, campaign, "fight", sheet, move=move,
                        **{k: v for k, v in values.items() if v is not None})

    @gear_change.autocomplete("item")
    async def equipment(self, interaction, current: str):
        group = {"take weapon": "weapons", "wear armour": "armour"}.get(getattr(interaction.namespace, "move", ""))
        return combat.choices(((k, k) for k in (content().combat or {}).get(group, {})), current)

    @gear_change.autocomplete("distance")
    async def ranges(self, interaction, current: str):
        return await combat.bands(interaction, current)

    @damage.autocomplete("cover")
    async def covers(self, interaction, current: str):
        return await combat.covers(interaction, current)

    @damage.autocomplete("kind")
    @gear_change.autocomplete("wound")
    async def types(self, interaction, current: str):
        return await combat.types(interaction, current)

    @announcer.command(name="session", description="Start a session and refresh the crew’s class uses.")
    async def session(self, interaction, campaign: str = None):
        await self._act(interaction, campaign, "session")

    @announcer.command(name="panic", description="Call for a required Panic Check here.")
    async def panic(self, interaction, sheet: SheetID):
        await self._act(interaction, None, "call", sheet)

    @announcer.command(name="waiting", description="See called checks and sealed Death Saves, with their channels.")
    async def waiting(self, interaction, campaign: str = None):
        try:
            cid = self._resolve(interaction, campaign).id
            with get_conn(self.db_path) as tx:
                roster(tx).require_gm(interaction.user.id, cid)
                lines = []
                for key, in campaigns.pending(tx, cid):
                    ask = decision_types.read_in(tx, key)
                    lines.append(render("crew_waiting", key=key, user=ask.user, name=escape_markdown(ask.name or "—"),
                                        label=ask.snapshot["label"], channel=ask.channel))
                    if ask.snapshot.get("note"):
                        lines.append(ask.snapshot["note"])
                lines.extend(death.waiting(tx, cid))
                lines.extend(ships.waiting(tx, cid))
                lines.extend(contractors.waiting(tx, cid))
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, self.db_path)
        return await replies.private(interaction, "\n".join(lines) or render("crew_none"))

    @announcer.command(name="withdraw", description="Withdraw one unanswered check. See /warden waiting for its number.")
    @app_commands.describe(call="The call number in /warden waiting.", campaign=CAMPAIGN)
    async def withdraw(self, interaction, call: app_commands.Range[int, 1], campaign: str = None):
        await self._act(interaction, campaign, "withdraw", question=call)

    @announcer.command(name="test", description="Roll a concealed Stat Check or Save here. Settle effects by hand.")
    async def test(self, interaction, sheet: SheetID, subject: str, skill: str = None,
                   advantage: bool = False, disadvantage: bool = False,
                   bonus: app_commands.Range[int, 1, 999] = None, reason: app_commands.Range[str, 1, 60] = None):
        with get_conn(self.db_path) as tx:
            link = linked_channel(tx, interaction.channel_id)
        if not link:
            return await replies.private(interaction, render("secret_place"))
        await rolls.start(interaction, subject, dict(concealed=True, skill=skill, advantage=advantage,
                          disadvantage=disadvantage, bonus=bonus, reason=reason), character=sheet, campaign=link[0])

    @gear_change.autocomplete("score")
    @test.autocomplete("subject")
    @adjust.autocomplete("loss")
    async def scores(self, interaction, current: str):
        return [app_commands.Choice(name=name, value=code) for code, name in content().scores.items()
                if current.casefold() in name.casefold()]

    @test.autocomplete("skill")
    @at_channel(1)
    async def skills(self, interaction, current: str):
        n = getattr(interaction.namespace, "sheet", None)
        with get_conn(self.db_path) as tx:
            link = linked_channel(tx, interaction.channel_id)
            if (not link or not audience.is_gm(tx, link[0], interaction.user.id)
                    or not campaigns.player(tx, link[0], n)):
                return []
            return skill_choices(tx, n, current)

    @at_channel(1)
    async def cast(self, interaction, current: str):
        try:
            cid = self._resolve(interaction, getattr(interaction.namespace, "campaign", None)).id
            with get_conn(self.db_path) as tx:
                return self._choices(tx, cid, interaction.user.id, current)
        except CharacterError:
            return []

    @panic.autocomplete("sheet")
    @test.autocomplete("sheet")
    @at_channel(1)
    async def linked_cast(self, interaction, current: str):
        with get_conn(self.db_path) as tx:
            link = linked_channel(tx, interaction.channel_id)
            return self._choices(tx, link[0], interaction.user.id, current) if link else []

    @staticmethod
    def _choices(tx, cid, user, current):
        if not audience.is_gm(tx, cid, user):
            return []
        svc = roster(tx)
        items = [(p.character_id, svc.sheet_name(p.character_id)) for p in svc.active_participants(cid)]
        return [app_commands.Choice(name=f"#{n} {name}"[:100], value=n) for n, name in items
                if current.casefold() in f"#{n} {name}".casefold()][:25]

    for cmd in (view_sheet, adjust, condition, damage, gear_change, pay, close, complete):
        cmd.autocomplete("sheet")(cast)
    for cmd in (panel, invite, remove, session, waiting, withdraw, view_sheet, adjust, condition, damage, gear_change, pay, close, complete):
        cmd.autocomplete("campaign")(CampaignCogBase.gm_campaigns)
    for cmd in (assistant, channel, rename, end):
        cmd.autocomplete("campaign")(CampaignCogBase.primary_campaigns)
    del cmd


class CampaignScreen(Screen):
    warn_secrets = True
    report_ended_channels = True
    standalone_posts = True
    require_request_sheet = True
    words = {key.removeprefix("camp_"): key for key in CAMPAIGNS}
    words.update(channel_unresolved="channel_unresolved", cancel="action_cancel", cancelled="action_cancelled")

    def confirmation_warning(self, tx, campaign, kind, target):
        leaving = target if kind != "end" else None
        return "\n".join(filter(None, (death.warning(tx, campaign, leaving), contractors.warning(tx, campaign, leaving),
                                       ships.warning(tx, campaign, leaving))))

    def end_warning(self, terms, lang):
        if count := terms.get("unrevealed"):
            return render("camp_end_secrets", n=count)
        return ""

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
        players = [f"{mention(p.user_id)} · #{p.character_id} {escape_markdown(svc.sheet_name(p.character_id))}"
                   for p in svc.active_participants(campaign, roster=True)]
        number, _ = crew.session(svc.conn, campaign)
        body = render("camp_info_body", lang, gm=gm, id=campaign, number=number,
                      players=limits.fit("\n".join(players) or "—", 3000))
        if role and content().care and (air := oxygen.current(svc.conn, campaign)[1].get("oxygen")):
            body += "\n" + oxygen.summary(air)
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
    return campaign_requests.request_panel(ctx, cid, camp.name, pending)
