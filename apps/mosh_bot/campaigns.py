"""Slash signatures and the crew information on the shared campaign screens."""
from typing import Literal

import discord
from discord import app_commands

from apps.mosh_bot import pdf

from engine.discord import (
    announcer, campaign_commands, campaign_requests, decision_types, replies, rolls, sheets, waiting,
)
from engine.discord.campaign_commands import CampaignCogBase
from engine.discord.campaign_screen import Notes, NumberedSheetScreen, campaign_words
from engine.discord.channels import LinkTarget, at_channel
from engine.errors import CharacterError, InvalidState
from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.storage.connection import get_conn
from engine.table import audience
from engine.table.campaigns import campaign_reference
from engine.table.console_text import Waiting, mention
from engine.table.contracts import Change
from engine.table.roster import roster
from engine.text import limits
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed
from apps.mosh_bot import combat, downtime
from apps.mosh_bot.commands import skill_choices
from apps.mosh_bot.crew import reopen_call
from apps.mosh_bot.receipt_posts import end_cleanup, refresh_post, vitals_edits
from moshbot import accounts, campaigns, care, combat as hits, contractors, crew, death, gear, oxygen, ships, upkeep, sheet as records
from moshbot.catalogue_campaigns import CAMPAIGNS
from moshbot.content import content


CAMPAIGN = "Defaults to the linked campaign. In an unlinked place, defaults to your only eligible campaign."
SHEET = "Choose a character in this campaign’s cast."
SheetID = app_commands.Range[int, 1]


def waiting_host(it, campaign, character, start):
    from apps.mosh_bot import battle

    def feed(tx, cid, character, viewer, lang):
        roster(tx).require_gm(viewer, cid)
        for key, in campaigns.pending(tx, cid):
            ask = decision_types.read_in(tx, key)
            text = render("crew_waiting", key=key, user=ask.user, name=escape_typed(ask.name or "—"),
                          label=ask.snapshot["label"], channel=ask.channel)
            if ask.snapshot.get("note"):
                text += "\n" + ask.snapshot["note"]
            when, = tx.execute("SELECT asked_at FROM question_records WHERE question_id=?", (key,)).fetchone()
            # The call's address is set only on the public receipt, never on a private reopening.
            yield Waiting("crew_check", detail=text, asked_at=when, channel=ask.channel, public_post=ask.message)
        from engine.table.exceptions_log import waiting as exceptions
        yield from exceptions(tx, cid, viewer)
        yield from death.waiting(tx, cid)
        yield from death.waiting_steps(tx, cid)
        yield from death.waiting_to_roll(tx, cid)
        yield from ships.waiting(tx, cid)
        yield from battle.waiting(tx, cid)
        yield from contractors.waiting(tx, cid)

    return waiting.listing(it, campaign, start, feed, title="crew_waiting_title", empty="crew_none", action=battle.press)


class Campaign(CampaignCogBase, group_name="campaign", group_description="Start a campaign or play a character in one."):
    parse_campaign = staticmethod(campaign_reference)

    @announcer.command(name="create", description="Start a campaign here as its Warden.")
    @app_commands.describe(name="Campaign name.", link_channel=campaign_commands.CREATE_LINK)
    async def create(self, interaction, name: str, link_channel: bool = True):
        await campaign_commands.create(self, interaction, name, link_channel)

    @announcer.command(name="info", description="See this campaign’s Warden, players and linked places.")
    async def info(self, interaction):
        await campaign_commands.info(self, interaction)

    @announcer.command(name="join", description="Join with an invitation or ask a Warden to admit your character.")
    @app_commands.describe(sheet="Your finished sheet number.", campaign="Campaign number. Omit to join here.")
    async def join(self, interaction, sheet: str, campaign: str = None):
        await campaign_commands.join(self, interaction, sheet, campaign)

    @announcer.command(name="leave", description="Leave a campaign and keep your sheet.")
    @app_commands.describe(campaign="Campaign number. Omit to leave here or your only campaign in an unlinked place.")
    async def leave(self, interaction, campaign: str = None):
        await campaign_commands.leave(self, interaction, campaign)

    @announcer.command(name="required", description="Reopen your first unanswered check here.")
    async def required(self, interaction):
        await reopen_call(interaction)

    @join.autocomplete("sheet")
    @at_channel(1)
    async def sheets(self, interaction, current: str):
        return await self.join_characters(interaction, current)

    join.autocomplete("campaign")(CampaignCogBase.invited_campaigns)
    leave.autocomplete("campaign")(CampaignCogBase.member_campaigns)


class Warden(CampaignCogBase, group_name="warden", group_description="Manage a campaign and its players."):
    linked_refusal = "camp_linked_role"
    parse_campaign = staticmethod(campaign_reference)

    @announcer.command(name="panel", description="Review requests to join your campaign.")
    @app_commands.describe(player="Open this player’s request directly.", campaign=CAMPAIGN)
    async def panel(self, interaction, player: discord.User = None, campaign: str = None):
        return await campaign_commands.panel(self, interaction, player, campaign)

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
                    cid = self.resolve(it, campaign).id
                roster(tx).require_gm(it.user.id, cid)
                linked = linked_to_campaign(tx, it.channel_id, cid)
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
        except CharacterError as exc:
            if operation == "pay" and exc.args and getattr(exc.args[0], "code", None) == "refuse_gm":
                exc = InvalidState(Msg("warden_pay_only"))
            return await replies.reply_error(it, exc, self.db_path)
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

    @announcer.command(name="sheet", description="Read a crew sheet or a record made in this campaign, even after it ends. Private notes stay hidden.")
    @app_commands.describe(sheet="Crew sheet, contractor, horror or ship number.",
                           campaign="Campaign number. Supply it for an archive.")
    async def view_sheet(self, interaction, sheet: SheetID, campaign: str = None):
        await campaign_commands.view_sheet(self, interaction, sheet, campaign, missing="cast_target")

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
            cid = self.resolve(interaction, campaign).id
            embed, view = waiting_host(interaction, cid, None, 0)
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, self.db_path)
        return await replies.private(interaction, "", view, embed=embed)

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
            cid = self.resolve(interaction, getattr(interaction.namespace, "campaign", None)).id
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

    @announcer.command(name="pdf", description="Get a private PDF of a crew sheet you can read.")
    async def export(self, interaction, sheet: SheetID, campaign: str = None):
        await pdf.warden(self, interaction, sheet, campaign)

    for cmd in (view_sheet, export, adjust, condition, damage, gear_change, pay, close, complete):
        cmd.autocomplete("sheet")(cast)
    for cmd in (panel, invite, remove, session, waiting, withdraw, view_sheet, export, adjust, condition, damage, gear_change, pay, close, complete):
        cmd.autocomplete("campaign")(CampaignCogBase.gm_campaigns)
    for cmd in (assistant, channel, rename, end):
        cmd.autocomplete("campaign")(CampaignCogBase.primary_campaigns)
    del cmd


class CampaignScreen(NumberedSheetScreen):
    multipart_departures = True
    warn_secrets = True
    report_ended_channels = True
    standalone_posts = True
    require_request_sheet = True
    words = campaign_words(CAMPAIGNS)
    end_cleanup = staticmethod(end_cleanup)

    def leave_cleanup(self, call, character):
        return end_cleanup(call.tx, call.ask.campaign, character)

    def notes(self, svc, campaign, character, lang):
        return Notes(offers=(character.id,) if campaigns.player(svc.conn, campaign, character.id) else ())

    async def announce_join(self, interaction, ctx, campaign, post, offers, *, notify=()):
        await super().announce_join(interaction, ctx, campaign, post, offers, notify=notify)
        for character in offers:
            with get_conn(ctx.db_path) as tx:
                if not campaigns.player(tx, campaign, character):
                    continue
                edits = [edit for row, moves in death.unfinished(tx, campaign, character) if moves != ("check",)
                         for edit in vitals_edits(tx, row, row["duration_event"] or row["loss_event"])]
            for address, fields in edits:
                await refresh_post(interaction, *address, **fields)

    def leave_line(self, tx, character, campaign, lang):
        note = render("death_reopen", sheet=character) if death.carried(tx, character) else ""
        offers = ships.departure_offers(tx, campaign, character, released=True)
        carried = (note + upkeep.released(tx, campaign, character)).strip()
        return "\n".join(filter(None, (*getattr(tx, "_mosh_exit_lines", ()), offers, carried)))

    def end_lines(self, tx, campaign, lang):
        lines = [render("death_reopen", sheet=n) for n in death.released(tx, campaign)]
        if ships.lapsed(tx, campaign):
            lines.append(render("ship_offers_lapsed"))
        return [*getattr(tx, "_mosh_exit_lines", ()), *lines, *upkeep.ending(tx, campaign)]

    def confirmation_warning(self, tx, campaign, kind, target):
        leaving = target if kind != "end" else None
        seat = campaigns.seat_for(tx, campaign, leaving) if leaving is not None else None
        closing = []
        if seat or leaving is None:
            character = seat.character_id if seat else None
            if character is not None:
                closing.extend(crew.departing_calls(tx, campaign, character, preview=True))
            closing.append(accounts.closing_claims(tx, campaign, character, preview=True))
            closing.extend(care.closing(offer, character, preview=True)
                           for offer in care.unfinished(tx, campaign, character))
        return "\n".join(filter(None, (death.warning(tx, campaign, leaving), *closing,
                                       contractors.warning(tx, campaign, leaving), ships.warning(tx, campaign, leaving))))

    def end_warning(self, terms, lang):
        if count := terms.get("unrevealed"):
            return render("camp_end_secrets", n=count)
        return ""

    def info(self, svc, campaign, gm, role, lang):
        players = [f"{mention(p.user_id)} · #{p.character_id} {escape_typed(svc.sheet_name(p.character_id))}"
                   for p in svc.active_participants(campaign, roster=True)]
        number, _ = crew.session(svc.conn, campaign)
        body = render("camp_info_body", lang, gm=gm, id=campaign, number=number,
                      players=limits.fit("\n".join(players) or "—", 3000))
        if role and content().care and (air := oxygen.current(svc.conn, campaign)[1].get("oxygen")):
            body += "\n" + oxygen.summary(air)
        if role and content().care:
            body += oxygen.leaks(svc.conn, campaign)
        return body if role else body + "\n" + render("camp_info_join", lang)

    def roster(self, ctx, campaign):
        return _panel(ctx, campaign)


def _panel(ctx, cid):
    with get_conn(ctx.db_path) as tx:
        svc = roster(tx)
        camp = svc.require_gm(ctx.owner_id, cid)
        pending = svc.pending(ctx.owner_id, cid)
    return campaign_requests.request_panel(ctx, cid, camp.name, pending)
