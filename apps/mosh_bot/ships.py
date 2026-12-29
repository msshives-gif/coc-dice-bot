"""Campaign manifests, play and private history."""
from functools import partial
import re
from typing import Literal

import discord
from discord import app_commands
from discord.ext.commands import GroupCog

from engine.discord import announcer, replies, rolls, sheets
from engine.discord.channels import at_channel
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import audience, lifecycle, results
from engine.table.contracts import Change
from engine.table.records import Subject
from engine.text import limits
from engine.text.i18n import render

from apps.mosh_bot import combat, pdf
from moshbot import contractors, ships, upkeep
from moshbot.content import content

Number = combat.Number
Rating = app_commands.Range[int, 0, 9]
Score = app_commands.Range[int, 0, 99]
Stock = app_commands.Range[int, 0, 9999]
Count = app_commands.Range[int, 0, 99999]


def roster(tx, it, campaign=None):
    active = ships.membership(tx, it.channel_id, it.user.id)
    cid = campaign or active
    if not content().ships or not cid or active != cid and results.active(tx, cid):
        return []
    return [row for row in tx.execute(ships.READ + "WHERE campaign_id=? ORDER BY character_id", (cid,))
            if ships.authority(tx, row, it.user.id)]


@at_channel(0)
async def names(it, current: str):
    with get_conn(it.client.db_path) as tx:
        rows = roster(tx, it, getattr(it.namespace, "campaign", None))
        if it.command.name == "damage":
            rows = [r for r in rows if not ships.state(r) and ships.authority(tx, r, it.user.id) == "warden"]
        return combat.choices(((ships.title(row, plain=True), row["character_id"]) for row in rows), current)


def workshop(tx, it):
    n = getattr(it.namespace, "ship", None)
    row = next((r for r in roster(tx, it) if r["character_id"] == n), None)
    if not upkeep.installed() or not row or ships.state(row):
        return None, None
    return upkeep.effective(tx, row), ships.authority(tx, row, it.user.id)


@at_channel(0)
async def targets(it, current: str):
    with get_conn(it.client.db_path) as tx:
        ship, role = workshop(tx, it)
        if role not in ("crew", "warden"):
            return []
        options = []
        if any(role == "warden" or i["kind"] == "minor" for i in ship["issues"]):
            options.append("issue")
        if role == "warden":
            if ship["hull"] < ship["max_hull"]:
                options.append("hull")
            if ship["mdmg"]:
                options.append("megadamage")
        return combat.choices(((key, key) for key in options), current)


@at_channel(0)
async def issues(it, current: str):
    with get_conn(it.client.db_path) as tx:
        ship, role = workshop(tx, it)
        if role != "warden" and (role != "crew" or it.command.name != "repair"):
            return []
        return combat.choices(((f'#{r["entry"]} {r["name"]} · {r["kind"]}', r["entry"])
                               for r in ship["issues"] if role == "warden" or r["kind"] == "minor"), current)


async def models(it, current: str):
    return combat.choices(((p["name"], p["name"]) for p in (content().ships or {}).get("list", ())), current)


async def fields(it, current: str):
    return combat.choices(((k.replace("_", " "), k) for k in ships.FIELDS), current)


def candidates(tx, it, helper=False):
    cid = ships.membership(tx, it.channel_id, it.user.id)
    if not cid or not content().ships:
        return {}
    gm = audience.is_gm(tx, cid, it.user.id)
    if helper:
        row = ships.card(tx, getattr(it.namespace, "ship", None))
        return ships.aboard(tx, row)[0] if row and row["campaign_id"] == cid and gm else {}
    return {n: name for n, name, owner in tx.execute("SELECT character_id,name,owner FROM campaign_cast "
            "JOIN characters USING(character_id) WHERE campaign_id=? AND status='active'", (cid,))
            if (gm or owner == str(it.user.id)) and ships.living(tx, cid, n)}


@at_channel(0)
async def cast(it, current: str):
    with get_conn(it.client.db_path) as tx:
        return combat.choices(((f"#{n} {name}", n) for n, name in candidates(tx, it).items()), current)


@at_channel(0)
async def helpers(it, current: str):
    with get_conn(it.client.db_path) as tx:
        return combat.choices(((f"#{n} {name}", n) for n, name in candidates(tx, it, True).items()), current)


@at_channel(0)
async def skills(it, current: str):
    from apps.mosh_bot.commands import skill_choices
    with get_conn(it.client.db_path) as tx:
        n = getattr(it.namespace, "helper", None)
        if n:
            if n not in candidates(tx, it, True):
                return []
        else:
            cid = ships.membership(tx, it.channel_id, it.user.id)
            if not cid or audience.is_gm(tx, cid, it.user.id):
                return []
            n = next(iter(candidates(tx, it)), None)
        return skill_choices(tx, n, current) if n else []


@at_channel(0)
async def hires(it, current: str):
    with get_conn(it.client.db_path) as tx:
        cid = ships.membership(tx, it.channel_id, it.user.id)
        if not cid or not content().ships:
            return []
        gm = audience.is_gm(tx, cid, it.user.id)
        rows = tx.execute(contractors.READ + "WHERE campaign_id=? ORDER BY character_id", (cid,))
        return combat.choices(((contractors.title(r), r["character_id"]) for r in rows
                               if contractors.status(r) == "serving" and
                               (gm or str(it.user.id) in (r["controller"], r["owner"]))), current)


async def change(it, ship, move, **data):
    with get_conn(it.client.db_path) as tx:
        cid = ships.membership(tx, it.channel_id, it.user.id)
        row = ships.card(tx, ship)
        if not content().ships or not cid or ship and (not row or cid != row["campaign_id"]):
            return await replies.private(it, ships.unavailable(tx, it.channel_id, it.user.id, row))
    if move in ("fuel", "damage"):
        from apps.mosh_bot import ship_choices
        if await ship_choices.offer(it, ship, cid, move, data):
            return
    if move == "new":
        return await sheets.change(it, Change("ship_new", None, (), "", dict(data, campaign=cid)), command=True)
    if move == "check":
        key = data.pop("subject")
        subject = Subject("ship", key, render("ship_check", stat=key.capitalize()), 0, {})
        return await rolls.start(it, subject, data, character=ship, campaign=cid)
    return await sheets.change(it, Change("ship", ship, (), "", dict(data, move=move)), command=True, campaign=cid)


def button(view, n, cid, index, label, disabled=False):
    code = f"ship:{n}:{cid}:{max(0, index)}"
    item = discord.ui.Button(label=label, custom_id=code, disabled=disabled)
    item.callback = partial(press, custom=code)
    view.add_item(item)


async def press(it, custom):
    if same := re.fullmatch(r"ship:same:([1-9]\d{0,18}):([1-9]\d{0,8})", custom):
        if int(same[1]) < 2**63:
            return await change(it, int(same[1]), "issue", operation="strike", entry=int(same[2]), same=True)
    match = re.fullmatch(r"ship:(\d{1,19}):(\d{1,19}):(on|off|\d{1,9})", custom)
    if not match or max(int(match[1]), int(match[2])) >= 2**63:
        return await replies.private(it, render("ship_place"))
    n, cid, index = int(match[1]), int(match[2]), match[3]
    if index in ("on", "off"):
        return await change(it, n, "set", transponder=index == "on")
    return await listing(it, n, cid, int(index))


async def listing(it, ship=None, campaign=None, index=None):
    view = announcer.View(timeout=900)
    with get_conn(it.client.db_path) as tx:
        if not campaign and not ship and not linked_channel(tx, it.channel_id):
            campaign = lifecycle.ended_here(tx, it.channel_id)
        rows = roster(tx, it, campaign)
        if not rows:
            if content().ships and (active := ships.membership(tx, it.channel_id, it.user.id)) and not ship and (
                    campaign is None or campaign == active):
                return await replies.private(it, render("ship_none"))
            return await replies.private(it, ships.unavailable(
                tx, it.channel_id, it.user.id, ships.card(tx, ship), campaign=campaign))
        if not ship:
            lines = [ships.summary(upkeep.effective(tx, row)) for row in rows]
        else:
            row = next((r for r in rows if r["character_id"] == ship), None)
            if not row:
                return await replies.private(it, ships.unavailable(tx, it.channel_id, it.user.id, ships.card(tx, ship)))
            cid = row["campaign_id"]
            page = ships.page(tx, row, it.user.id, "private")
            history = page.sections[0]
            if index and history.rows:
                pages = limits.pages(history.rows, limits.OPTIONS, measure=lambda entry: len(entry.line)+1, limit=1650)
                index = min(index, len(pages))
                lines = [page.title, f"{history.title} · {index}/{len(pages)}", *(r.line for r in pages[index-1])]
                button(view, ship, cid, 0, render("ship_title"))
                for step, key in ((-1, "contract_previous"), (1, "contract_next")):
                    target = index + step
                    button(view, ship, cid, max(1, target), render(key), not 1 <= target <= len(pages))
            else:
                lines = [page.title, *page.lines, page.footer]
                button(view, ship, cid, 1, history.title, not history.rows)
                if (results.active(tx, cid) and ships.authority(tx, row, it.user.id) in ("warden", "crew")):
                    move = "off" if row["transponder"] else "on"
                    label = render("ship_switch_off" if row["transponder"] else "ship_switch_on")
                    code = f"ship:{ship}:{cid}:{move}"
                    item = discord.ui.Button(label=label, custom_id=code, disabled=bool(ships.state(row)))
                    item.callback = partial(press, custom=code)
                    view.add_item(item)
    text = "\n".join(filter(None, lines))
    if index is not None and len(text) <= limits.MESSAGE and getattr(getattr(it.message, "flags", None), "ephemeral", False):
        return await it.response.edit_message(content=text, view=view)
    return await replies.private(it, text, view if view.children else None)


class Ship(GroupCog, group_name="ship", group_description="Campaign ships, manifests and checks."):
    def __init__(self, bot, db_path):
        self.path = db_path

    @announcer.command(name="new", description="Warden · preview a ship from the list or type the three Stats.")
    @app_commands.autocomplete(model=models)
    @app_commands.describe(condition="Roll starting issues at Confirm. Choose False to set them by hand.",
                           crew="Typed ship · crew capacity. Leave it out if not known yet.")
    @app_commands.rename(level="class")
    async def new(self, interaction, name: str, model: str = None, make: str = None, thrusters: Score = None,
                  battle: Score = None, systems: Score = None, hull: Rating = None, crew: Count = None,
                  level: Rating = None, jump: Rating = None, fuel: Stock = None, cores: Stock = 0, captain: str = None,
                  condition: bool = True):
        await change(interaction, None, "new", name=name, model=model, make=make, thrusters=thrusters,
                     battle=battle, systems=systems, hull=hull, crew=crew, jump=jump, fuel=fuel, cores=cores,
                     captain=captain, **{"class": level}, **({} if condition else {"condition": False}))

    @announcer.command(name="list", description="Read ships or a manifest privately. Supply campaign for an archive.")
    @app_commands.autocomplete(ship=names)
    async def listing(self, interaction, ship: Number = None, campaign: Number = None):
        await listing(interaction, ship, campaign)

    @announcer.command(name="check", description="Roll publicly. Choose signs for the ship and agree on any helper effects.")
    @app_commands.autocomplete(ship=names, helper=helpers, skill=skills)
    @app_commands.describe(helper="Warden only · sheet aboard lending the skill.", skill="One learned skill.",
                           helper_effects="Count helper conditions as well as ship-wide effects? Choose signs separately.")
    async def check(self, interaction, ship: Number, subject: Literal["thrusters", "battle", "systems"],
                    skill: str = None, helper: Number = None, advantage: bool = False, disadvantage: bool = False,
                    helper_effects: bool = None, purpose: Literal["maintenance", "after_battle"] = None):
        await change(interaction, ship, "check", subject=subject, skill=skill, helper=helper, advantage=advantage,
                     disadvantage=disadvantage, helper_effects=helper_effects, **({"purpose": purpose} if purpose else {}))

    @announcer.command(name="crew", description="Board or leave. Omit the target for your own sheet.")
    @app_commands.autocomplete(ship=names, sheet=cast, card=hires)
    @app_commands.describe(others="Warden · set the total unlisted people aboard with board. Use zero to clear.")
    async def crew(self, interaction, ship: Number, move: Literal["board", "leave"], sheet: Number = None,
                   card: Number = None, others: Count = None):
        await change(interaction, ship, "crew", operation=move, sheet=sheet, card=card, others=others)

    @announcer.command(name="damage", description="Warden · preview one hit. Give an amount or dice such as 2d6.")
    @app_commands.autocomplete(ship=names)
    async def damage(self, interaction, ship: Number, amount: Number = None, dice: str = None, advantage: bool = False,
                     disadvantage: bool = False, reason: str = None):
        await change(interaction, ship, "damage", amount=amount, dice=dice, advantage=advantage,
                     disadvantage=disadvantage, reason=reason)

    @announcer.command(name="fuel", description="Spend or add fuel by amount. Jump uses a core instead.")
    @app_commands.autocomplete(ship=names)
    async def fuel(self, interaction, ship: Number, move: Literal["spend", "add", "jump"], amount: Number = None,
                   reason: Literal["travel", "course", "other"] = None):
        await change(interaction, ship, "fuel", operation=move, amount=amount, reason=reason)

    @announcer.command(name="set", description="Update the manifest. Only Wardens may rename the ship.")
    @app_commands.autocomplete(ship=names)
    async def set_manifest(self, interaction, ship: Number, captain: str = None, cargo: str = None,
                           notes: str = None, transponder: bool = None, name: str = None):
        await change(interaction, ship, "set", captain=captain, cargo=cargo, notes=notes, transponder=transponder, name=name)

    @announcer.command(name="adjust", description="Warden · signed correction to a stored number. For repairs use /ship repair.")
    @app_commands.autocomplete(ship=names, field=fields)
    async def adjust(self, interaction, ship: Number, field: str, amount: app_commands.Range[int, -999999999, 999999999]):
        await change(interaction, ship, "adjust", field=field, amount=amount)

    @announcer.command(name="issue", description="Warden · manage issues, set starting wear or dismiss a mistaken report prompt.")
    @app_commands.autocomplete(ship=names, entry=issues)
    @app_commands.describe(face="Add by table face, or give kind and name instead.",
                           entry="Open issue to strike or worsen.")
    async def issue(self, interaction, ship: Number, move: Literal["add", "strike", "worsen", "start", "manual", "dismiss_report"],
                    entry: Number = None, face: Score = None, kind: Literal["minor", "major"] = None,
                    name: str = None):
        await change(interaction, ship, "issue", operation=move, entry=entry, face=face, kind=kind, name=name)

    @announcer.command(name="repair", description="Fix an issue by entry. Wardens can also repair Hull or Megadamage by amount.")
    @app_commands.autocomplete(ship=names, target=targets, entry=issues)
    @app_commands.describe(target="Choose the ship first. Crew aboard can repair minor issues.")
    async def repair(self, interaction, ship: Number, target: str,
                     entry: Number = None, amount: Number = None):
        await change(interaction, ship, "repair", target=target.strip().casefold(), entry=entry, amount=amount)

    @announcer.command(name="retire", description="Warden · preview clearing the crew and keeping the ship as a record.")
    @app_commands.autocomplete(ship=names)
    async def retire(self, interaction, ship: Number, reason: Literal["sold", "lost", "abandoned", "other"]):
        await change(interaction, ship, "retire", reason=reason)

    @announcer.command(name="pdf", description="Download the manifest privately. Give the campaign for an archive.")
    @app_commands.autocomplete(ship=names)
    async def export(self, interaction, ship: Number, campaign: Number = None):
        await pdf.ship(interaction, ship, campaign, roster)

    @announcer.command(name="import", description="Warden · preview a new ship or update the selected manifest.")
    @app_commands.autocomplete(ship=names)
    async def upload(self, interaction, file: discord.Attachment, ship: Number = None):
        await pdf.upload(interaction, file, "ship", ship)
