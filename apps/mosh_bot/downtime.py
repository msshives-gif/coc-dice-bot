"""Owner commands and restartable receipts for time away from a job."""
from functools import partial
import re

import discord
from discord import app_commands
from discord.ext.commands import GroupCog

from engine.discord import announcer, replies, rolls, sheet_command, sheets
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import audience
from engine.table.contracts import Change
from apps.mosh_bot import death, receipt_posts
from apps.mosh_bot.commands import sheets as choices, skills as learned
from engine.text.i18n import render
from moshbot import campaigns, contractors, crew, downtime, sheet as records
from moshbot import ships
from moshbot.content import content


Amount = app_commands.Range[int, -999999999999, 999999999999]
Reason = app_commands.Range[str, 1, 80]
Sheet = app_commands.Range[int, 1]


def sheet_links(tx, it, viewer, key, view):
    """Keep the familiar editing and navigation positions as the owner gains a ledger."""
    buttons = view.children
    ledger = next((item for item in buttons if item.label == render("dock_log")), None)
    if ledger:
        view.clear_items()
        for item in buttons:
            if item is not ledger:
                view.add_item(item)
        view.add_item(ledger)
    death.sheet_button(tx, viewer, view)


def button(event, move, label):
    custom = f"dock:{event}:{move}"
    b = discord.ui.Button(label=label, custom_id=custom)
    b.callback = partial(press, custom=custom)
    return b


def controls(item, skill=None):
    stage, event = item["stage"], item["event"]
    if stage == "basis":
        for key in ("above", "current"):
            yield button(event, key, render("dock_" + key, n=item[key]))
    if stage == "quote":
        yield button(event, "pay", render("dock_confirm", cost=item["cost"]))
        yield button(event, "cancel", render("dock_decline"))
    if stage in ("service", "check", "pool"):
        label = render("dock_convert" if stage == "pool" else "dock_roll",
                       name=content().scores[item["subject"]])
        for suffix, sign in (("", ""), ("_plus", " [+]"), ("_minus", " [−]")):
            option = ":" + skill if skill else ""
            bonus = " · " + content().skills[skill]["name"] if skill else ""
            text = label + sign + bonus
            if len(text) > 80:
                text = text[:79] + "…"
            yield button(event, stage + suffix + option, text)


def on_event(tx, event, it):
    row = tx.execute("SELECT kind,character_id,campaign_id,follows FROM events WHERE event_id=?", (event,)).fetchone()
    if not row:
        return
    if row[0] in ("booking", "close", "conversion", "basis", "ruling") and row[3]:
        prior = tx.execute("SELECT kind,json_extract(reads,'$[0].id') FROM events WHERE event_id=?",
                           (row[3],)).fetchone()
        if prior[0] == "downtime":
            receipt_posts.redraw(tx, it, prior[1])
        else:
            receipt_posts.clear(tx, it, row[3], "project")
    view = announcer.View(timeout=900)
    if row[0] == "session":
        receipt_posts.replace_previous(tx, it, row[2], "session", event)
        if tx.execute("SELECT 1 FROM mosh_survivors WHERE event_id=?", (event,)).fetchone():
            view.add_item(button(event, "survived", render("dock_survived")))
            return receipt_posts.remember(view, it.client.db_path, event, kind="session")
    elif row[0] in ("port", "booking", "course", "graduate", "conversion"):
        if item := downtime.project(tx, row[1], event=event):
            for b in controls(item):
                view.add_item(b)
            if view.children:
                return receipt_posts.remember(view, it.client.db_path, event, kind="project")


def on_roll(tx, test):
    if test.history[0].record.get("downtime"):
        item = downtime.project(tx, test.character, track="leave:")
        if (item and item.get("test") == test.id and item["stage"] in ("pool", "basis")
                and tx.execute("SELECT 1 FROM events WHERE event_id=? AND kind='downtime'",
                               (item["event"],)).fetchone()):
            yield from controls(item)


async def survivor(it, event=None):
    with get_conn(it.client.db_path) as tx:
        link = linked_channel(tx, it.channel_id)
        seat = link and campaigns.Roster(tx).seat(link[0], it.user.id)
        if not seat:
            return await replies.private(it, render("dock_member"))
        event = event or crew.session(tx, link[0])[1]
    result = await submit(it, seat.character_id, "survived", event=event)
    if result and result.status == "done":
        with get_conn(it.client.db_path) as tx:
            receipt_posts.finish_session(tx, it, event)
    return result


async def press(it, custom):
    match = re.fullmatch(r"dock:([1-9][0-9]{0,18}):(survived|pay|cancel|above|current|(?:check|service|pool)"
                         r"(?:_plus|_minus)?)(?::([a-z][a-z0-9_]{0,29}))?", custom)
    if not match or int(match[1]) >= 2**63 or it.type != discord.InteractionType.component:
        return await replies.private(it, render("dock_stale"))
    event = int(match[1])
    move, _, sign = match[2].partition("_")
    if move == "survived":
        return await survivor(it, event)
    with get_conn(it.client.db_path) as tx:
        row = tx.execute("SELECT character_id,owner FROM mosh_projects JOIN characters USING(character_id) "
                         "WHERE event_id=?", (event,)).fetchone()
        if not row:
            source = tx.execute("SELECT character_id FROM events JOIN characters USING(character_id) "
                                "WHERE event_id=? AND owner=?", (event, str(it.user.id))).fetchone()
            key = downtime.settled(tx, source[0], event) if source else "dock_stale"
            return await replies.private(it, render(key))
        if row[1] != str(it.user.id) and move in ("above", "current"):
            link = linked_channel(tx, it.channel_id)
            if not link or not audience.is_gm(tx, link[0], it.user.id):
                return await replies.private(it, render("dock_rulers"))
            data = dict(operation="ruling", move=move, event=event, linked=True)
            return await sheets.change(it, Change("gm", row[0], (), "", data), campaign=link[0], command=True)
        if row[1] != str(it.user.id):
            return await replies.private(it, render("dock_owner"))
        item = downtime.project(tx, row[0], event=event)
    if move in ("check", "service") and item["stage"] == move:
        result = await rolls.start(it, item["subject"], dict(event=event, skill=match[3], advantage=sign == "plus",
                                   disadvantage=sign == "minus"), character=row[0])
        if result and result.status == "done":
            with get_conn(it.client.db_path) as tx:
                receipt_posts.clear(tx, it, event, "project")
        return result
    return await submit(it, row[0], move, event=event, edge=int(sign == "plus")-int(sign == "minus"))


async def submit(it, sheet, move, **data):
    n = await sheet_command.owned_sheet(it, sheet, missing="roll_sheet", denied="dock_owner")
    if not n:
        return
    with get_conn(it.client.db_path) as tx:
        if why := ships.redirect(tx, n, it.user.id, it.channel_id) or contractors.redirect(tx, n, it.user.id, it.channel_id):
            return await replies.private(it, why)
    if move == "grants":
        with get_conn(it.client.db_path) as tx:
            row = tx.execute("SELECT event_id FROM mosh_projects WHERE character_id=? AND stage='choose'",
                             (n,)).fetchone()
        if not row:
            return await replies.private(it, render("dock_stale"))
        data["event"] = row[0]
    return await sheets.change(it, Change("dock", n, (), "", dict(data, move=move)), command=True)


async def skills(interaction, current: str):
    """A service contract is started through its course, which says so and is found by those words too."""
    book, typed = content(), current.casefold()
    contract = (book.downtime or {}).get("service", {}).get("fixed", [None])[0]
    marked = render("dock_contract_mark")
    found = [(k, s) for k, s in book.skills.items()
             if typed in s["name"].casefold() or k == contract and typed in marked.casefold()]
    return [app_commands.Choice(name=" · ".join((s["name"], s["tier"]) + ((marked,) if k == contract else ())), value=k)
            for k, s in found][:25]


class Credits(GroupCog, group_name="credits", group_description="Credits, spending and debt."):
    def __init__(self, bot, db_path):
        self.path = db_path

    @announcer.command(name="change", description="Add or spend credits. Give a signed amount and a short private reason.")
    @app_commands.autocomplete(sheet=choices)
    async def credits(self, interaction, amount: Amount, reason: Reason, sheet: Sheet = None):
        await submit(interaction, sheet, "funds", amount=amount, reason=reason)

    @announcer.command(name="debtors", description="Change the number of significant parties owed. Use +1 or −1.")
    @app_commands.autocomplete(sheet=choices)
    async def debtors(self, interaction, amount: app_commands.Range[int, -100, 100], sheet: Sheet = None):
        await submit(interaction, sheet, "debtors", amount=amount)


class Downtime(GroupCog, group_name="downtime", group_description="Shore leave, training and session survival."):
    def __init__(self, bot, db_path):
        self.path = db_path

    @announcer.command(name="survived", description="Claim this session’s High Score point for your own survivor here.")
    async def survived(self, interaction):
        await survivor(interaction)

    @announcer.command(name="shore", description="Roll a price at the agreed port. Confirm separately to pay.")
    @app_commands.autocomplete(sheet=choices)
    @app_commands.describe(advantage="Price only. Favour a cheaper stay.", disadvantage="Price only. Favour a dearer stay.")
    async def shore(self, interaction, port: str, advantage: bool = False, disadvantage: bool = False, sheet: Sheet = None):
        await submit(interaction, sheet, "quote", port=port, edge=int(advantage)-int(disadvantage))

    @shore.autocomplete("port")
    async def ports(self, interaction, current: str):
        return [app_commands.Choice(name=p["name"], value=p["name"])
                for p in (content().downtime or {}).get("ports", ()) if current.casefold() in p["name"].casefold()]

    @announcer.command(name="allocate", description="Allocate shore leave points to one Save. Omit amount for the rest.")
    @app_commands.autocomplete(sheet=choices)
    async def improve(self, interaction, save: str, amount: app_commands.Range[int, 1, 100] = None, sheet: Sheet = None):
        await submit(interaction, sheet, "allocate", save=save, amount=amount)

    @improve.autocomplete("save")
    async def saves(self, interaction, current: str):
        return [app_commands.Choice(name=v, value=k) for k, v in content().saves.items() if current.casefold() in v.casefold()]

    @announcer.command(name="train", description="Review a course or a service contract (marked in the skill list) and confirm to start.")
    @app_commands.autocomplete(sheet=choices, skill=skills)
    async def train(self, interaction, skill: str, full_time: bool = False, sheet: Sheet = None):
        await submit(interaction, sheet, "study", skill=skill, full_time=full_time)

    @announcer.command(name="complete", description="Finish a course once the table agrees its time has passed.")
    @app_commands.autocomplete(sheet=choices, skill=skills)
    async def complete(self, interaction, skill: str, sheet: Sheet = None):
        await submit(interaction, sheet, "complete", skill=skill)

    @announcer.command(name="service", description="Choose service skills and the other Stat to lower on success.")
    @app_commands.autocomplete(sheet=choices, skill=skills, extra=skills)
    async def graduate(self, interaction, skill: str = None, extra: str = None, lower: str = None, sheet: Sheet = None):
        await submit(interaction, sheet, "grants", skill=skill, extra=extra, lower=lower)

    @graduate.autocomplete("lower")
    async def stats(self, interaction, current: str):
        return [app_commands.Choice(name=v, value=k) for k, v in content().stats.items() if current.casefold() in v.casefold()]

    @announcer.command(name="status", description="Reopen your shore leave or service rolls and saved reminders.")
    @app_commands.autocomplete(sheet=choices, skill=learned)
    @app_commands.describe(skill="One agreed learned skill. Choose a roll and sign on the returned controls.")
    async def pending(self, interaction, sheet: Sheet = None, skill: str = None):
        n = await sheet_command.owned_sheet(interaction, sheet, missing="roll_sheet", denied="dock_owner")
        if not n:
            return
        view = announcer.View(timeout=900)
        lines = []
        with get_conn(interaction.client.db_path) as tx:
            if why := ships.redirect(tx, n, interaction.user.id, interaction.channel_id) or contractors.redirect(tx, n, interaction.user.id, interaction.channel_id):
                return await replies.private(interaction, why)
            code = downtime.skill_code(skill) if skill is not None else None
            if skill is not None and (not code or code not in records.learned(tx, n).values()):
                return await replies.private(interaction, render("roll_skill"))
            for event, in tx.execute("SELECT event_id FROM mosh_projects WHERE character_id=? ORDER BY event_id", (n,)):
                item = downtime.project(tx, n, event=event)
                if code and item["stage"] not in ("check", "service"):
                    continue
                lines.append(downtime.instruction(item["stage"], item))
                for b in controls(item, code):
                    view.add_item(b)
        await replies.private(interaction, "\n".join(lines) or render("dock_stale"), view if view.children else None)
