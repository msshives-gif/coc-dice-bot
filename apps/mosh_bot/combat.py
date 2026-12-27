"""Options on a Stat Check and the separate damage confirmation."""
from typing import Literal

from discord import app_commands

from engine.discord import replies, rolls, sheet_command as entry, sheets
from engine.storage.connection import get_conn
from engine.table.contracts import Change
from engine.text.i18n import render
from moshbot import combat, gear
from moshbot.content import content


Breaks = Literal["armour", "cover", "both"]
Amount = app_commands.Range[int, 0, 99999999]
Number = app_commands.Range[int, 1]
Move = Literal["take weapon", "wear armour", "weapon", "armour", "points", "doff", "counts", "manual", "resume",
               "reload", "remove", "property", "bleeding", "bleed", "keep", "reduce",
               "effect", "effect_plus", "effect_minus"]


def choices(items, current):
    return [app_commands.Choice(name=label[:100], value=value) for label, value in items
            if current.casefold() in label.casefold()][:25]


async def bands(it, current: str):
    return choices(((k, k) for k in (content().combat or {}).get("ranges", ())), current)


async def covers(it, current: str):
    return choices(((gear.describe(row, plain=True), k) for k, row in (content().combat or {}).get("cover", {}).items()), current)


async def types(it, current: str):
    return choices(((f'{row["name"]} · {k}{sign}', k + sign)
                    for sign in ("", "+", "-") for k, row in (content().combat or {}).get("wounds", {}).items()), current)


async def weapons(it, current: str):
    n = await entry.owned_sheet(it, getattr(it.namespace, "sheet", None) or None)
    if not n:
        return []
    with get_conn(it.client.db_path) as tx:
        return choices(((f"#{wid} {gear.describe(item, plain=True)}", wid) for wid, item in gear.weapons(tx, n).items()), current)


def damage_options(fn):
    return app_commands.describe(
        kind="Choose signs separately for each Wound column. Append + or - and join two codes with &.",
        amount="Damage before protection. Omit for a direct Wound.",
        aa="Anti-armour hit. Destroys worn armour even on zero damage.",
        direct="One direct Wound instead of damage.",
        cover="Applicable cover. With anti-armour decide whether cover applies first.",
        breaks="At combined AP choose what breaks. Otherwise leave blank.")(fn)


def register(bot, skills, owners):
    @bot.tree.command(name="attack", description="Use your sheet weapon. Apply damage separately with /damage.")
    @app_commands.autocomplete(sheet=owners, weapon=weapons, distance=bands, cover=covers, skill=skills)
    @app_commands.describe(weapon="Weapon number on your sheet.", distance="Actual range. Agree reach before rolling.",
                           cover="Applicable target cover. Re-enter it on /damage.",
                           skill="Relevant learned skill.", advantage=render("roll_advantage"),
                           disadvantage=render("roll_disadvantage"), damage_plus=render("hit_plus"),
                           damage_minus=render("hit_minus"))
    async def attack(interaction, weapon: Number, distance: str, sheet: Number = None, cover: str = None,
                     skill: str = None, advantage: bool = False, disadvantage: bool = False,
                     damage_plus: bool = False, damage_minus: bool = False):
        number = await entry.owned_sheet(interaction, sheet, missing="roll_sheet", denied="roll_sheet")
        if not number:
            return
        if not content().combat:
            return await replies.private(interaction, render("gear_missing"))
        options = dict(weapon=weapon, distance=distance, cover=cover, skill=skill, advantage=advantage,
                       disadvantage=disadvantage, damage_plus=damage_plus, damage_minus=damage_minus)
        return await rolls.start(interaction, content().combat["stat"], options, character=number)

    @bot.tree.command(name="damage", description="Preview a hit on your own character. Confirm to apply.")
    @app_commands.autocomplete(sheet=owners, kind=types, cover=covers)
    @damage_options
    async def damage(interaction, kind: str, amount: Amount = None, sheet: Number = None, cover: str = None,
                     aa: bool = False, direct: bool = False, breaks: Breaks = None):
        n = await entry.owned_sheet(interaction, sheet, missing="roll_sheet", denied="roll_sheet")
        if n:
            data = dict(move="damage", kind=kind, amount=amount, cover=cover, aa=aa, direct=direct, breaks=breaks)
            with get_conn(interaction.client.db_path) as tx:
                data["prior"] = combat.hit_count(tx, n)
            return await sheets.change(interaction, Change("damage", n, (), "", data), command=True)
