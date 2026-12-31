"""Campaign-only commands. Every write rechecks the role, cast and link under lock."""
import json
from typing import Literal

from discord import app_commands
from engine.discord import announcer, decision_types, replies, sheets
from engine.discord.campaign_commands import CampaignCogBase, GMCommands, SheetID
from engine.discord.campaign_screen import TableScreen, campaign_words, text
from engine.storage import questions
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import audience, pings
from engine.table.console_text import mention
from engine.table.contracts import Change
from engine.table.records import Post
from engine.table.roster import primary_role
from engine.text.post_text import escape_typed
from engine.text.i18n import render
from apps.eote_bot import checks, encounters, pdf
from apps.eote_bot.commands import Short
from engine.discord.channels import at_channel
from eotebot import campaigns as policy, cards, destiny, healing, hits
from eotebot.catalogue_campaigns import CAMPAIGNS
from eotebot.catalogue_fights import FIGHTS
from eotebot.content import content


Reason = app_commands.Range[str, 1, 100]
Total = app_commands.Range[int, 0, 999]


def departing_work(tx, campaign, character):
    for test, due in hits.decisions(tx, campaign, departing=character):
        names = [render("retire_part_hit" if p == 1 else "retire_part_injury", part=p) for p in due if p]
        if 0 in due:
            names.append(render("away_purchase"))
        yield render("away_roll", number=test.shown, channel=test.channel, work=", ".join(names))
    for test, _ in healing.decisions(tx, campaign, departing=character):
        yield render("away_roll", number=test.shown, channel=test.channel, work=render("away_healing"))


class CampaignScreen(TableScreen):
    words = campaign_words(CAMPAIGNS)

    end_cleanup = unlink_cleanup = staticmethod(encounters.cleanup)
    multipart_departures = True

    def confirmation_warning(self, tx, campaign, kind, target):
        notice = destiny.release_notice(tx, campaign, preview=True, leaving=None if kind == "end" else target)
        seat = policy.Roster(tx).seat(campaign, target) if kind != "end" else None
        if seat:
            return "\n".join(filter(None, (notice, *departing_work(tx, campaign, seat.character_id))))
        return notice

    def leave_line(self, tx, character, campaign, lang):
        return "\n".join(filter(None, (destiny.release_notice(tx, campaign), *departing_work(tx, campaign, character))))

    def end_lines(self, tx, campaign, lang):
        notice = destiny.release_notice(tx, campaign)
        return [notice] if notice else []

    def seatless_line(self, tx, campaign, lang):
        return destiny.release_notice(tx, campaign)

    def assistant_removal(self, tx, ctx, camp, target):
        if policy.Roster(tx).role_of(camp.id, target) != "assistant":
            return  # The ordinary role change supplies the refusal.
        snapshot = removal_terms(tx, camp, str(target))
        if snapshot["warning"]:
            return questions.ask(tx, "campaign.assistant", json.dumps(snapshot), self.gm_audience,
                                 campaign=camp.id, user=ctx.owner_id, channel=ctx.channel_id)

    def unlink_terms(self, tx, campaign, place):
        decisions = hits.closing(tx, campaign, place)
        terms = {"decisions": [[f"#{n}", mask] for n, mask in decisions.items()]} if decisions else {}
        from eotebot import encounters as fights, healing
        if row := fights.current(tx, campaign, place):
            terms["encounter"] = row["encounter_id"]
        if patients := healing.closing(tx, campaign, place):
            terms["patients"] = patients
        return terms

    def end_terms(self, tx, campaign):
        return self.unlink_terms(tx, campaign, None)

    def end_warning(self, terms, lang):
        lines = [super().end_warning(terms, lang)]
        if terms.get("encounter"):
            lines.append(render("enc_closing"))
        if patients := terms.get("patients"):
            lines.append(render("care_closing", rolls=", ".join(patients)))
        if decisions := terms.get("decisions"):
            lines.append(render("fight_closing", numbers=", ".join(n for n, _ in decisions)))
        return "\n".join(filter(None, lines))

    def unlink_warning(self, terms, lang):
        return render("fight_unlink", channel=terms["place"], campaign=terms["name"]) + "\n" + self.end_warning(terms, lang)


def removal_terms(tx, camp, target):
    return dict(target=target, name=camp.name, warning=destiny.release_notice(tx, camp.id, preview=True, leaving=target))


def assistant_decisions():
    def draw(ask, viewer, lang):
        terms = ask.snapshot
        prompt = render("dest_remove_assistant", user=mention(terms["target"]), campaign=escape_typed(terms["name"]))
        choices = decision_types.confirmation(text("confirm", lang), text("cancel", lang), danger=True)
        return decision_types.Drawn("\n".join(filter(None, (prompt, terms["warning"]))), choices)

    def still(tx, ask, presser):
        svc = policy.Roster(tx)
        camp, _ = svc.require_role(ask.campaign, presser, (primary_role(),))
        target = ask.snapshot["target"]
        svc.require_role(ask.campaign, target, ("assistant",))
        terms = removal_terms(tx, camp, target)
        if terms != ask.snapshot:
            return decision_types.Changed(terms)

    def answer(call):
        cid, terms = call.ask.campaign, call.ask.snapshot
        target = terms["target"]
        policy.Roster(call.tx).set_assistant(call.presser, cid, target, False)
        reply = text("assistant_removed", call.lang, user=mention(target), campaign=terms["name"])
        if released := destiny.release_notice(call.tx, cid):
            reply += "\n" + released
        notice = Post(reply, cid, notify=pings.recipients(call.presser, waiting=(target,)))
        return decision_types.Outcome(reply, (notice,))

    return (decision_types.Kind("campaign.assistant", audience.ACTOR_IF_GM, draw, still, answer,
                                waiting_label=lambda ask, viewer, lang: None,
                                again=lambda ask, terms, lang: terms),)


async def change(it, operation, *, character=None, **data):
    with get_conn(it.client.db_path) as tx:
        link = linked_channel(tx, it.channel_id)
    if not link:
        return await replies.private(it, render("dest_link"))
    kind = "award" if operation == "award" else "gm" if character else "counts"
    move = Change(kind, character, (), "", dict(data, operation=operation))
    return await sheets.change(it, move, command=True, campaign=link[0])


class Cast(CampaignCogBase, group_name="cast", group_description="Open encounters, make cards, award experience and sign cast changes."):
    @announcer.command(name="encounter", description="Open an encounter in this linked channel.")
    async def encounter(self, interaction):
        await encounters.open_card(interaction)

    @announcer.command(name="card", description=FIGHTS["fight_create"])
    async def card(self, interaction, name: str, kind: Literal["rival", "nemesis", "minion"]):
        if kind == "minion" and not content().recovery:
            return await replies.private(interaction, render("recovery_missing"))
        if not content().combat:
            return await replies.private(interaction, render("fight_missing"))
        return await sheets.start(interaction, name, kind, limit=None)

    @announcer.command(name="award", description="Award experience to every active player or just one sheet.")
    async def award(self, interaction, amount: app_commands.Range[int, 1, 999999999], reason: Reason,
                    sheet: SheetID = None):
        await change(interaction, "award", character=sheet, amount=amount, reason=reason)

    award.autocomplete("sheet")(GMCommands.linked_cast)

    @announcer.command(name="adjust", description="Sign a change to wounds, strain, available experience or credits.")
    async def adjust(self, interaction, sheet: SheetID, field: Literal["wounds", "strain", "experience", "credits"],
                     amount: app_commands.Range[int, -999999999, 999999999], reason: Reason):
        await change(interaction, "adjust", character=sheet, field=field, amount=amount, reason=reason)

    adjust.autocomplete("sheet")(GMCommands.linked_cast)


class GM(GMCommands, group_name="gm", group_description="Manage the campaign, cast and Destiny."):
    @announcer.command(name="pdf", description="Export a cast sheet privately without personal notes.")
    async def export(self, interaction, sheet: SheetID, campaign: str = None):
        await pdf.cast(self, interaction, sheet, campaign)

    export.autocomplete("sheet")(GMCommands.cast)
    export.autocomplete("campaign")(CampaignCogBase.gm_campaigns)

    @announcer.command(name="session", description="Start a session with one Force die per player. Reset Destiny.")
    async def session(self, interaction):
        await self.linked_test(interaction, render("dest_roll"), {"session": True})

    @announcer.command(name="test", description="Conceal a cast skill check or your own typed pool until Reveal.")
    @app_commands.describe(adjustments=render("opt_adjustments"), against=render("opt_secret_against"),
                           helper=render("opt_helper"),
                           destiny="Spend dark to upgrade your own ability or oppose the selected character.",
                           target="Target of your typed check. Player reservations wait for an open /test.")
    async def test(self, interaction, subject: Short, sheet: SheetID = None, difficulty: str = None,
                   adjustments: str = None, reason: Short = None, pool: str = None, destiny: bool = False, target: SheetID = None,
                   against: str = None, helper: SheetID = None):
        selected = await checks.selection(interaction, against, difficulty, pool, target, helper, secret=True)
        if selected is None:
            return
        _, terms = selected
        if sheet is not None and pool is not None:
            return await replies.private(interaction, render("roll_conflict"))
        if not sheet and pool is None:
            return await replies.private(interaction, render("cast_missing"))
        options = dict(concealed=True, difficulty=difficulty, adjustments=adjustments,
                       reason=reason, pool=pool,
                       destiny=destiny, target=target, **terms)
        with get_conn(self.db_path) as tx:
            options.update(policy.check_table(tx, interaction.channel_id, interaction.user.id))
        await self.linked_test(interaction, subject, options, character=sheet)

    @test.autocomplete("against")
    @at_channel(1)
    async def opponents(self, interaction, current: str):
        return checks.choices(interaction, current, secret=True)

    test.autocomplete("helper")(GMCommands.linked_cast)

    @test.autocomplete("difficulty")
    async def levels(self, interaction, current: str):
        return await checks.levels(interaction, current)

    @test.autocomplete("subject")
    async def skills(self, interaction, current: str):
        if (choices := checks.fear_skills(interaction, current)) is not None:
            return choices
        return [app_commands.Choice(name=v["label"], value=k) for k, v in content().skills.items()
                if current.casefold() in v["label"].casefold()][:25]

    @test.autocomplete("sheet")
    @at_channel(1)
    async def records(self, interaction, current: str):
        from engine.discord.sheet_command import sheet_choices

        choices = await self.linked_cast(interaction, current)
        with get_conn(self.db_path) as tx:
            table = policy.check_table(tx, interaction.channel_id, interaction.user.id)
            if table.get("role") in ("gm", "assistant"):
                choices.extend(sheet_choices(cards.listed(tx, table["cid"]), current))
        return choices[:25]

    test.autocomplete("target")(GMCommands.linked_cast)


class Destiny(CampaignCogBase, group_name="destiny", group_description="Review and spend campaign Destiny."):
    @announcer.command(name="set", description="Set both sides of the Destiny pool and sign the correction.")
    async def correct(self, interaction, light: Total, dark: Total, reason: Reason):
        await change(interaction, "set", light=light, dark=dark, reason=reason)

    @announcer.command(name="responders", description="Choose who can spend against an NPC. Primary GM only.")
    @app_commands.describe(answers="Allow one answer from the side or one from each eligible player.")
    async def responders(self, interaction, players: Literal["any", "target"],
                         answers: Literal["side", "player"] = None):
        await change(interaction, "rule", responders=players, answers=answers)

    @announcer.command(name="view", description="Review Destiny, reservations and recent changes. Give a number for an archive.")
    async def view(self, interaction, campaign: SheetID = None):
        with get_conn(self.db_path) as tx:
            link = linked_channel(tx, interaction.channel_id)
            text = destiny.view(tx, campaign or (link and link[0]), interaction.user.id)
        await replies.private(interaction, text)

    if policy.STORY_SPENDS:
        @announcer.command(name="story", description="With GM approval, flip one point for a story effect.")
        async def story(self, interaction, reason: Reason):
            await change(interaction, "story", reason=reason)

    if policy.RESERVE_NEXT_CHECK:
        @announcer.command(name="reserve", description="Oppose the next check. GMs choose a sheet. Players omit it.")
        async def reserve(self, interaction, sheet: SheetID = None):
            await change(interaction, "reserve", sheet=sheet)

        reserve.autocomplete("sheet")(GMCommands.linked_cast)

    @announcer.command(name="withdraw", description="Release your reservation. GMs choose a sheet. Players omit it.")
    async def withdraw(self, interaction, sheet: SheetID = None):
        await change(interaction, "withdraw", sheet=sheet)

    withdraw.autocomplete("sheet")(GMCommands.linked_cast)
