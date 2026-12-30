"""Care offers on the ordinary roll or journal post. Shared recovery dispatch handles old buttons."""
from functools import partial
import json
import re

import discord
from discord import app_commands

from engine.discord import announcer, replies, rolls, sheet_command, sheets
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import audience
from engine.table.contracts import Change
from engine.text.i18n import render
from moshbot import contractors
from moshbot import care, combat, gear, oxygen, sheet, wounds
from moshbot import ships
from moshbot.content import content


Number = app_commands.Range[int, 1, 9007199254740991]


def entries(group):
    async def choices(it, current: str):
        items = (content().care or {}).get(group, {})
        return [app_commands.Choice(name=v["name"], value=k) for k, v in items.items()
                if current.casefold() in (v["name"] + " " + k).casefold()][:25]
    return choices


async def start(it, sheet, group, item=None, subject=None, skill=None, advantage=False, disadvantage=False, **kwargs):
    with get_conn(it.client.db_path) as tx:
        for n in (sheet, kwargs.get("patient")):
            if why := ships.redirect(tx, n, it.user.id, it.channel_id) or contractors.redirect(tx, n, it.user.id, it.channel_id):
                return await replies.private(it, why)
    n = await sheet_command.owned_sheet(it, sheet, missing="roll_sheet", denied="roll_sheet")
    if not n:
        return
    procedure = dict(group=group, item=item, **kwargs)
    if subject:
        options = dict(skill=skill, advantage=advantage, disadvantage=disadvantage, procedure=procedure)
        return await rolls.start(it, subject, options, character=n)
    if skill or advantage or disadvantage:
        return await replies.private(it, render("care_unused"))
    return await sheets.change(it, Change("procedure", n, (), "", procedure), command=True)


async def conditions(it, current: int):
    source = await sheet_command.owned_sheet(it, getattr(it.namespace, "sheet", None) or None)
    if not source:
        return []
    n = getattr(it.namespace, "patient", None) or source
    if not isinstance(n, int) or not 0 < n < 2**53:
        return []
    with get_conn(it.client.db_path) as tx:
        link = linked_channel(tx, it.channel_id)
        if not care.eligible(tx, source, n, link and link[0], it.channel_id, it.user.id):
            return []
        rows = tx.execute("SELECT condition_id,note FROM mosh_conditions WHERE character_id=? "
                          "AND code IS NOT 'private' ORDER BY condition_id", (n,))
        return sheet_command.sheet_choices(rows, str(current or ""))


def register(bot, skills, owners, subjects):
    @bot.tree.command(name="recover", description="Daily Health Save after qualifying rest. Confirm recovery on success.")
    @app_commands.autocomplete(sheet=owners, skill=skills)
    @app_commands.describe(advantage=care.aid())
    async def recover(interaction, sheet: Number = None, skill: str = None,
                      advantage: bool = False, disadvantage: bool = False):
        return await start(interaction, sheet, "recover", subject=content().rules["recovery"]["save"],
                           skill=skill, advantage=advantage, disadvantage=disadvantage)

    @bot.tree.command(name="treat", description="Offer care to a crewmate or yourself. Roll only if the Warden calls for it.")
    @app_commands.autocomplete(sheet=owners, treatment=entries("treatments"), subject=subjects, skill=skills,
                               condition=conditions)
    @app_commands.describe(patient="Patient sheet number here. Omit for yourself.", target="Alternative effect code.",
                           condition="Choose a public entry after selecting the patient.", maximum="Agreed original score ceiling.",
                           injury="Public injury under care. Include any time or restrictions.",
                           subject="Only for a table-called check. Success offers the treatment.")
    async def treat(interaction, treatment: str, patient: Number = None, sheet: Number = None, target: str = None,
                    maximum: app_commands.Range[int, -99999999, 99999999] = None, condition: Number = None,
                    injury: app_commands.Range[str, 1, 90] = None, subject: str = None, skill: str = None,
                    advantage: bool = False, disadvantage: bool = False):
        return await start(interaction, sheet, "treatments", treatment, subject, skill, advantage, disadvantage,
                           patient=patient, target=target, maximum=maximum, condition=condition, injury=injury)

    @bot.tree.command(name="dose", description="Offer a dose. Include this dose in the count for overdose.")
    @app_commands.autocomplete(sheet=owners, drug=entries("drugs"))
    @app_commands.describe(patient="Patient sheet here. Omit for yourself.", drug=care.aid(),
                           level="Current radiation level for temporary reduction. Omit to track it by hand.")
    async def dose(interaction, drug: str, sheet: Number = None, doses: app_commands.Range[int, 1, 999] = None,
                   wound: str = None, level: app_commands.Range[int, 1, 99] = None, patient: Number = None):
        return await start(interaction, sheet, "drugs", drug, doses=doses, wound=wound, level=level, patient=patient)

    @bot.tree.command(name="hazard", description="Choose one exposure. Roll a required Save or offer the listed effect.")
    @app_commands.autocomplete(sheet=owners, hazard=entries("hazards"), skill=skills)
    @app_commands.describe(wound="Agreed Wound code with its own sign if damage could empty Health.",
                           amount="Damage only when set by the Warden.")
    async def hazard(interaction, hazard: str, sheet: Number = None, amount: app_commands.Range[int, 1, 100] = None,
                     wound: str = None, skill: str = None, advantage: bool = False, disadvantage: bool = False):
        item = care.lookup("hazards", hazard) or {}
        return await start(interaction, sheet, "hazards", hazard, item.get("save"), skill, advantage,
                           disadvantage, amount=amount, wound=wound)


def button(text, address, disabled=False):
    item = discord.ui.Button(label=text, custom_id=address, disabled=disabled)
    item.callback = partial(take, custom=address)
    return item


def controls(tx, offer, viewer=None):
    stage = offer["stage"]
    if stage in ("done", "left"):
        return
    item, n, cid = json.loads(offer["snapshot"]), offer["character_id"], offer["campaign_id"]
    enabled = care.live(tx, offer, cid, offer["channel"], n)
    if viewer:
        owner, = tx.execute("SELECT owner FROM characters WHERE character_id=?", (n,)).fetchone()
        patient = viewer.user == owner and not care.warden_only(item, stage)
        enabled = enabled and (patient or cid and audience.is_gm(tx, cid, viewer.user))
    label = care.label(item, stage)
    if stage == "apply" and care.disputed(item):
        for key in ("whole", "keep"):
            yield button(render("dock_" + key, n=item["floors"][key]),
                         f'care:{offer["event_id"]}:apply:0:0:{key}', not enabled)
        return
    if stage == "hit" and "round_up" in item:
        for amount in care.hit_amounts(item):
            yield button(f"{label} · {amount}", f'care:{offer["event_id"]}:hit:0:{amount}', not enabled)
        return
    for edge, suffix in ((0, ""), (1, " [+]"), (-1, " [−]")):
        if edge and not care.pool(item, stage):
            break
        yield button(label + suffix, f'care:{offer["event_id"]}:{stage}:{edge}', not enabled)


def on_event(tx, event):
    offer = tx.execute("SELECT * FROM mosh_care WHERE last_event=?", (event,)).fetchone()
    view = announcer.View(timeout=900)
    view.air = not offer
    if offer:
        for item in controls(tx, offer):
            view.add_item(item)
    elif content().care and (row := tx.execute("SELECT campaign_id FROM events WHERE event_id=? AND kind='oxygen'",
                                               (event,)).fetchone()):
        cid = row[0]
        version, settings = oxygen.current(tx, cid)
        air = settings["oxygen"]
        view.add_item(button(render("air_use"), f"air:{cid}:{version}", not air["total"] or not air["people"]))
    if view.children:
        return view


def columns(event, amount, book, more):
    view = announcer.View(timeout=900)
    prefix = f"care:{event}:hit:0:{amount}:"
    rows = list(book["wounds"].items())
    for code, row in rows[8:] if more else rows[:8]:
        for sign, suffix in (("", ""), ("+", " [+]"), ("-", " [−]")):
            view.add_item(button(row["name"] + suffix, prefix + code + sign))
    if len(rows) > 8 and not more:
        view.add_item(button(render("care_columns_more"), prefix + ">"))
    return view


async def take(it, custom):
    if it.type != discord.InteractionType.component:
        return await replies.private(it, render("care_closed"))
    with get_conn(it.client.db_path) as tx:
        link = linked_channel(tx, it.channel_id)
        if air := re.fullmatch(r"air:(\d{1,18}):(\d{1,18})", custom):
            cid = int(air[1])
            if not link or link[0] != cid or not audience.is_gm(tx, cid, it.user.id):
                return await replies.private(it, render("air_only"))
            data = dict(operation="oxygen", move="use", linked=True, version=int(air[2]))
            change = Change("gm", None, (), "", data)
        else:
            match = re.fullmatch(r"care:(\d{1,18}):([a-z]+):(-?1|0)"
                                 r"(?::(\d{1,18})(?::([a-z][a-z_0-9]*[+-]?|>))?)?", custom)
            offer = care.record(tx, int(match[1])) if match else None
            if not offer or offer["stage"] == "left":
                return await replies.private(it, render("care_closed"))
            cid, n = offer["campaign_id"], offer["character_id"]
            if not care.live(tx, offer, cid, it.channel_id, n):
                return await replies.private(it, render("care_closed"))
            owner, = tx.execute("SELECT owner FROM characters WHERE character_id=?", (n,)).fetchone()
            gm = bool(cid and audience.is_gm(tx, cid, it.user.id))
            if not gm and owner != str(it.user.id):
                return await replies.private(it, render("care_only"))
            data = dict(care_event=offer["event_id"], stage=match[2], edge=int(match[3]), linked=True, operation="care")
            item = json.loads(offer["snapshot"])
            if match[2] == "apply" and match[5] in ("whole", "keep"):
                data["basis"] = match[5]
            if match[2] == "hit":
                data.update(amount=int(match[4]) if match[4] else item.get("amount"), kind=item.get("wound") or match[5])
            if refusal := care.prior_step(offer, data):
                return await replies.private(it, refusal.why)
            if fill := item.get("fill"):
                if not match[4]:
                    view = announcer.View(timeout=900)
                    prefix = f'{custom}:{fill["revision"]}:'
                    view.add_item(button(render("care_used"), prefix + "used"))
                    view.add_item(button(render("care_unused_save"), prefix + "restore"))
                    text = render("care_hand", name=item["title"], where=render("care_via_" + fill["via"]),
                                  old=fill["old"], new=fill["new"])
                    return await replies.private(it, text, view)
                data.update(fill_revision=int(match[4]), decision=match[5])
            if match[2] == "hit":
                amount = data["amount"]
                if amount not in care.hit_amounts(item) or "round_up" in item and not match[4]:
                    return await replies.private(it, render("care_closed"))
                book = content().combat
                if not book:
                    return await replies.private(it, render("gear_missing"))
                suit = gear.defence(tx, n)
                if suit["pending"]:
                    return await replies.private(it, render("care_wait"))
                kind = data["kind"]
                if kind == ">" or not kind and wounds.needs_column(sheet.sheet(tx, n), suit, amount):
                    view = columns(offer["event_id"], amount, book, kind == ">")
                    return await replies.private(it, render("care_column", amount=amount), view)
                data.update(move="damage", prior=combat.hit_count(tx, n, before=offer["last_event"]))
                data["operation"] = "fight"
            change = Change("gm" if gm else "care", n, (), "", data)
            if not gm:
                cid = None
    return await sheets.change(it, change, campaign=cid, command=True)
