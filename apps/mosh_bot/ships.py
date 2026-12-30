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
from moshbot import contractors, economy, enemies, engagements, fittings, repairs, ships, upkeep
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
        move = it.command.name
        data = dict(vars(it.namespace))
        data["operation"] = data.get("move")

        def available(row):
            role = ships.authority(tx, row, it.user.id)
            options = data
            if move == "fit" and role == "crew" and not data["operation"]:
                # Ship comes first. Crew can only choose resupply.
                options = dict(data, operation="resupply")
            if ships.blocked(tx, row, move, role, options, data.get("subject")):
                return False
            if move == "repair":
                work = repairs.targets(upkeep.effective(tx, row), role, data.get("covered"))
                return bool(work) and (not data.get("target") or data["target"].strip().casefold() in work)
            return True

        if move not in ("list", "pdf"):
            rows = [r for r in rows if available(r)]
        if move == "move":
            rows = [r for r in rows if course_allowed(tx, r, data)]
        choices = [(ships.title(row, plain=True), row["character_id"]) for row in rows]
        if move in (*enemies.MOVES, "list"):
            for row in opponents(tx, it, data.get("campaign")):
                if allowed(tx, row, move, data):
                    choices.append((enemies.summary(row), row["character_id"]))
        return combat.choices(choices, current)


def opponents(tx, it, campaign=None):
    active = ships.membership(tx, it.channel_id, it.user.id)
    cid = campaign or active
    if cid and (active == cid or not results.active(tx, cid)):
        return enemies.visible(tx, cid, it.user.id)
    return []


def course_allowed(tx, row, data):
    burn = data.get("fuel")
    if burn:
        spend = engagements.cost(row, burn)
        if "armed" not in row.keys():
            leaks = len(upkeep.effects(upkeep.effective(tx, row), "fuel_leak"))
            spend = max(spend, burn + leaks)
        if spend > row["fuel"]:
            return False
    if not data.get("course"):
        return True
    fight = engagements.current(tx, row["character_id"])
    if burn is not None:
        return not engagements.validate(tx, row, data, fight)
    return data["course"] == "maintain" or ships.effect(row["mdmg"]).get("code") != "navigation_offline"


def allowed(tx, row, move, data):
    if move == "list":
        return True
    if move == "adjust" and data.get("field") in economy.LIMITS:
        return False
    if row["status"] != "active" or enemies.state(row) and move not in ("adjust", "retire"):
        return False
    fight = engagements.current(tx, row["character_id"])
    if move == "move":
        pending = engagements.movement(tx, fight)
        return (fight and not engagements.closed(tx, fight) and (not pending or pending["status"] == "sealed")
                and course_allowed(tx, row, data))
    if move == "engage":
        return not fight
    if move == "retire":
        return not engagements.removal(tx, row["character_id"]) and data.get("reason") in (None, *enemies.REASONS)
    if move == "check":
        return not (data.get("purpose") or data.get("helper") or data.get("skill")
                    or data.get("helper_effects") is not None
                    or engagements.check_block(tx, row, data.get("subject"), data, True))
    return True


@at_channel(0)
async def opponents_for_open(it, current: str):
    if getattr(it.namespace, "move", None) not in (None, "open"):
        return []
    with get_conn(it.client.db_path) as tx:
        return combat.choices(((enemies.title(r), r["character_id"]) for r in opponents(tx, it)
                               if allowed(tx, r, "engage", {})), current)


@at_channel(0)
async def bands(it, current: str):
    with get_conn(it.client.db_path) as tx:
        cid = ships.membership(tx, it.channel_id, it.user.id)
        if not cid or not enemies.authority(tx, cid, it.user.id) or getattr(it.namespace, "move", None) == "end":
            return []
    return combat.choices(((b, b) for b in engagements.bands()), current) if enemies.settings() else []


def ship_number(it):
    """An unfocused integer option may still be text while the client completes another field."""
    n = getattr(it.namespace, "ship", None)
    if isinstance(n, str) and re.fullmatch(r"[0-9]{1,16}", n):
        n = int(n)
    if type(n) is int and 0 < n < 2**53:
        return n


def workshop(tx, it):
    n = ship_number(it)
    row = next((r for r in roster(tx, it) if r["character_id"] == n), None)
    if not upkeep.installed() or not row or ships.state(row) or (
            getattr(it.namespace, "covered", False) and ships.blocked(
                tx, row, "repair", ships.authority(tx, row, it.user.id), vars(it.namespace))):
        return None, None
    return upkeep.effective(tx, row), ships.authority(tx, row, it.user.id)


@at_channel(0)
async def targets(it, current: str):
    with get_conn(it.client.db_path) as tx:
        ship, role = workshop(tx, it)
        if role not in ("crew", "warden"):
            return []
        options = repairs.targets(ship, role, getattr(it.namespace, "covered", False))
        return combat.choices(((key, key) for key in options), current)


@at_channel(0)
async def issues(it, current: str):
    with get_conn(it.client.db_path) as tx:
        ship, role = workshop(tx, it)
        if role != "warden" and (role != "crew" or it.command.name != "repair"):
            return []
        return combat.choices(((f'#{r["entry"]} {r["name"]} · {r["kind"]}', r["entry"])
                               for r in ship["issues"] if (role == "warden" or r["kind"] == "minor")
                               and (not getattr(it.namespace, "covered", False) or r["kind"] == "major")), current)


@at_channel(0)
async def models(it, current: str):
    if it.command.name == "enemy":
        with get_conn(it.client.db_path) as tx:
            cid = ships.membership(tx, it.channel_id, it.user.id)
            if not enemies.settings() or not cid or not enemies.authority(tx, cid, it.user.id):
                return []
    return combat.choices(((p["name"], p["name"]) for p in (content().ships or {}).get("list", ())), current)


@at_channel(0)
async def fields(it, current: str):
    if not (n := ship_number(it)):
        return []
    with get_conn(it.client.db_path) as tx:
        enemy = next((r for r in opponents(tx, it) if r["character_id"] == n), None)
        if enemy:
            if not allowed(tx, enemy, "adjust", {}):
                return []
            keys = enemies.FIELDS
        else:
            row = next((r for r in roster(tx, it) if r["character_id"] == n), None)
            role = ships.authority(tx, row, it.user.id) if row else None
            if not row or ships.blocked(tx, row, "adjust", role, {}):
                return []
            keys = (*ships.FIELDS, *(field for field in economy.LIMITS
                                     if not ships.blocked(tx, row, "adjust", role, dict(field=field))))
    return combat.choices(((render("eco_debt_field") if k == "debt" else k.replace("_", " "), k)
                           for k in keys), current)


@at_channel(0)
async def reasons(it, current: str):
    if not (n := ship_number(it)):
        return []
    with get_conn(it.client.db_path) as tx:
        enemy = next((r for r in opponents(tx, it) if r["character_id"] == n), None)
        if enemy:
            if not allowed(tx, enemy, "retire", {}):
                return []
            values, label = enemies.REASONS, "enemy_retire_choice"
        else:
            row = next((r for r in roster(tx, it) if r["character_id"] == n), None)
            if not row or ships.blocked(tx, row, "retire", ships.authority(tx, row, it.user.id), {}):
                return []
            values, label = ships.REASONS, "ship_retire_choice"
    return combat.choices(((render(label, reason=value, ship=n), value) for value in values), current)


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
    if economy.check_options(getattr(it.namespace, "subject", None), vars(it.namespace), helping=True):
        return []
    with get_conn(it.client.db_path) as tx:
        return combat.choices(((f"#{n} {name}", n) for n, name in candidates(tx, it, True).items()), current)


@at_channel(0)
async def skills(it, current: str):
    if economy.check_options(getattr(it.namespace, "subject", None), vars(it.namespace), helping=True):
        return []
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


@at_channel(0)
async def gear(it, current: str):
    with get_conn(it.client.db_path) as tx:
        data = dict(vars(it.namespace))
        data["operation"] = data.get("move")
        n = ship_number(it)
        row = next((r for r in roster(tx, it) if r["character_id"] == n), None)
        if not row or ships.blocked(tx, row, "fit", ships.authority(tx, row, it.user.id), data):
            return []
        if data["operation"] == "remove":
            items = fittings.inventory(tx, n)
            return combat.choices(((f'#{i["item_id"]} {i["name"]}', str(i["item_id"]))
                                   for i in items if not fittings.later_upgrade(i, items)), current)
        if data["operation"] == "install":
            effective = upkeep.effective(tx, row)
            def available(item):
                kind, field = fittings.slot(item["kind"])
                if kind == "weapon" and not fittings.fits_battle(row, item):
                    return False
                if data.get("increase"):
                    effect = item.get("effect", {})
                    if effect.get("code") != "capacity" or data["increase"] > effect["per"] * row["class"]:
                        return False
                return (data.get("kind") in (None, item["kind"]) and data.get("bonus") in (None, item.get("bonus"))
                        and len(ships.items(tx, n, kind)) < effective[field])
            return combat.choices(((i["name"], i["name"]) for i in economy.installed()["fittings"]
                                   if available(i)), current)
        return []


async def change(it, ship, move, **data):
    with get_conn(it.client.db_path) as tx:
        cid = ships.membership(tx, it.channel_id, it.user.id)
        row = ships.card(tx, ship)
        if move == "retire" and ship and not cid:
            record = row or enemies.card(tx, ship)
            if record and not results.active(tx, record["campaign_id"]) and enemies.authority(
                    tx, record["campaign_id"], it.user.id) and (why := engagements.removal(tx, ship)):
                return await replies.private(it, str(why))
        if move in ("enemy", "engage", "move") and not enemies.settings():
            return await replies.private(it, render("battle_off"))
        if (not cid and (move in ("enemy", "engage", "move") or ship and not row)
                and not linked_channel(tx, it.channel_id) and lifecycle.ended_here(tx, it.channel_id)):
            return await replies.private(it, render("camp_closed"))
        if move in ("enemy", "engage") and not enemies.authority(tx, cid, it.user.id):
            return await replies.private(it, render("battle_warden"))
        other = not row and ship and next((r for r in opponents(tx, it) if r["character_id"] == ship), None)
        if other and move not in enemies.MOVES:
            return await replies.private(it, render("enemy_only"))
        if not content().ships or not cid or ship and not other and (not row or cid != row["campaign_id"]):
            if cid and ship and not row and enemies.settings():
                return await replies.private(it, render("battle_unknown"))
            return await replies.private(it, ships.unavailable(tx, it.channel_id, it.user.id, row))
    if move == "enemy":
        return await sheets.change(it, Change("enemy_new", None, (), "", dict(data, campaign=cid)), command=True)
    if not other and move == "check" and data.get("subject") == "bankruptcy" and not data.get("issue_choice"):
        from apps.mosh_bot import ship_choices
        if await ship_choices.business(it, ship, cid, data):
            return
    if other and move == "check" and data.get("subject") == "battle" and not data.get("supply_choice"):
        from apps.mosh_bot import ship_choices
        if await ship_choices.opponent(it, other, data):
            return
    if not other and move in ("fuel", "damage", "move", "fit"):
        from apps.mosh_bot import ship_choices
        if await ship_choices.offer(it, ship, cid, move, data):
            return
    if move == "new":
        return await sheets.change(it, Change("ship_new", None, (), "", dict(data, campaign=cid)), command=True)
    if move == "check":
        key = data.pop("subject")
        subject = Subject("enemy" if other else "ship", key, render("ship_check", stat=key.capitalize()), 0, {})
        result = await rolls.start(it, subject, data, character=ship, campaign=cid)
        if key == "thrusters" and enemies.settings():
            from apps.mosh_bot import battle
            battle.refresh_movement(it, result)
        return result
    return await sheets.change(it, Change("enemy" if other else "ship", ship, (), "", dict(data, move=move)),
                               command=True, campaign=cid)


def button(view, n, cid, index, label, disabled=False):
    code = f"ship:{n}:{cid}:{max(0, index)}"
    item = discord.ui.Button(label=label, custom_id=code, disabled=disabled)
    item.callback = partial(press, custom=code)
    view.add_item(item)


async def press(it, custom):
    if custom.startswith("ship:profit:"):
        from apps.mosh_bot import ship_choices
        return await ship_choices.profit(it, custom)
    if custom.startswith("ship:fight:"):
        from apps.mosh_bot import battle
        return await battle.press(it, custom)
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
        cards = opponents(tx, it, campaign)
        if ship and enemies.settings() and ships.membership(tx, it.channel_id, it.user.id) and not campaign and not any(
                row["character_id"] == ship for row in [*rows, *cards]):
            return await replies.private(it, render("battle_unknown"))
        if not rows and not cards:
            if content().ships and (active := ships.membership(tx, it.channel_id, it.user.id)) and not ship and (
                    campaign is None or campaign == active):
                return await replies.private(it, render("ship_none"))
            return await replies.private(it, ships.unavailable(
                tx, it.channel_id, it.user.id, ships.card(tx, ship), campaign=campaign))
        if not ship:
            lines = [ships.summary(upkeep.effective(tx, row)) for row in rows]
            if cards:
                lines.extend([render("enemy_list"), *(enemies.summary(r) for r in cards)])
        else:
            row = next((r for r in [*rows, *cards] if r["character_id"] == ship), None)
            if not row:
                return await replies.private(it, ships.unavailable(tx, it.channel_id, it.user.id, ships.card(tx, ship)))
            cid = row["campaign_id"]
            other = "armed" in row.keys()
            page = (enemies if other else ships).page(tx, row, it.user.id, "private")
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
                if (not other and results.active(tx, cid) and ships.authority(tx, row, it.user.id) in ("warden", "crew")):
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

    @announcer.command(name="enemy", description="Warden · prepare a private enemy card. Choose a model or enter all three stats.")
    @app_commands.autocomplete(model=models)
    @app_commands.rename(level="class")
    @app_commands.describe(output="Typed ship · fixed output or dice. Without output, defaults to unarmed.")
    async def enemy(self, interaction, name: str, model: str = None, thrusters: Score = None, battle: Score = None,
                    systems: Score = None, hull: Rating = None, level: Rating = None, output: str = None,
                    armed: bool = None, fuel: Stock = None, notes: str = ""):
        await change(interaction, None, "enemy", name=name, model=model, thrusters=thrusters, battle=battle,
                     systems=systems, hull=hull, output=output, armed=armed, fuel=fuel, notes=notes, **{"class": level})

    @announcer.command(name="engage", description="Warden · open with an enemy and band, change range or end.")
    @app_commands.autocomplete(ship=names, enemy=opponents_for_open, band=bands)
    async def engage(self, interaction, ship: Number, move: Literal["open", "range", "end"],
                     enemy: Number = None, band: str = None):
        await change(interaction, ship, "engage", operation=move, enemy=enemy, band=band)

    @announcer.command(name="move", description="Warden seals on the enemy card. Crew aboard or Warden declares on the crew ship.")
    @app_commands.autocomplete(ship=names)
    async def move(self, interaction, ship: Number, course: Literal["evade", "pursue", "maintain"], fuel: Stock):
        await change(interaction, ship, "move", course=course, fuel=fuel)

    @announcer.command(name="list", description="Read ships or a manifest privately. Supply campaign for an archive.")
    @app_commands.autocomplete(ship=names)
    async def listing(self, interaction, ship: Number = None, campaign: Number = None):
        await listing(interaction, ship, campaign)

    @announcer.command(name="check", description="Crew checks are public. Warden · secret for other enemy checks. Morale is private.")
    @app_commands.autocomplete(ship=names, helper=helpers, skill=skills)
    @app_commands.describe(helper="Warden only · sheet aboard lending the skill.", skill="One learned skill.",
                           helper_effects="Count helper conditions as well as ship-wide effects? Choose signs separately.",
                           advantage="Check only. For damage also set output_advantage.",
                           disadvantage="Check only. Include patrol craft morale on routine police duty.",
                           output_advantage="Battle damage only. Set separately if the check sign applies here too.",
                           output_disadvantage="Battle damage only. Set separately if the check sign applies here too.")
    async def check(self, interaction, ship: Number, subject: Literal["thrusters", "battle", "systems", "morale", "bankruptcy"],
                    skill: str = None, helper: Number = None, advantage: bool = False, disadvantage: bool = False,
                    helper_effects: bool = None, purpose: Literal["maintenance", "after_battle"] = None,
                    secret: bool = False, output_advantage: bool = False, output_disadvantage: bool = False):
        await change(interaction, ship, "check", subject=subject, skill=skill, helper=helper, advantage=advantage,
                     disadvantage=disadvantage, helper_effects=helper_effects, **({"secret": True} if secret else {}),
                     **({"output_advantage": True} if output_advantage else {}),
                     **({"output_disadvantage": True} if output_disadvantage else {}),
                     **({"purpose": purpose} if purpose else {}))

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

    @announcer.command(name="fit", description="Warden · fit or remove. Crew aboard or Warden · resupply in port.")
    @app_commands.autocomplete(ship=names, item=gear)
    @app_commands.describe(item="Choose gear or enter a custom name. For removal select its entry.",
                           increase="Capacity installation only. Add this many instead of using the full allowance.",
                           price="Total credits for installation or the unpriced part of resupply.")
    async def fit(self, interaction, ship: Number, move: Literal["install", "remove", "resupply"],
                  item: str = None, kind: Literal["weapon", "minor", "major"] = None, bonus: Score = None,
                  price: app_commands.Range[int, 0, 999999999999] = None, increase: app_commands.Range[int, 1, 99999] = None):
        await change(interaction, ship, "fit", operation=move, item=item, kind=kind, bonus=bonus, price=price,
                     **({"increase": increase} if increase is not None else {}))

    @announcer.command(name="distress", description="Crew aboard or Warden · send a signal, even from a wreck.")
    @app_commands.autocomplete(ship=names)
    async def distress(self, interaction, ship: Number):
        await change(interaction, ship, "distress")

    @announcer.command(name="fuel", description="Spend, buy, jump or siphon. For siphoning, amount leaves the source.")
    @app_commands.describe(source="Warden · ship or enemy number.", source_class="For an unrecorded vessel only.")
    @app_commands.autocomplete(ship=names)
    async def fuel(self, interaction, ship: Number, move: Literal["spend", "add", "jump", "cores", "siphon"], amount: Number = None,
                   reason: Literal["travel", "course", "other"] = None, source: Number = None,
                   source_class: Rating = None):
        extra = dict(source=source, source_class=source_class) if source is not None or source_class is not None else {}
        await change(interaction, ship, "fuel", operation=move, amount=amount, reason=reason, **extra)

    @announcer.command(name="set", description="Update the manifest. Warden only for name, employer and output.")
    @app_commands.autocomplete(ship=names)
    async def set_manifest(self, interaction, ship: Number, captain: str = None, cargo: str = None,
                           notes: str = None, transponder: bool = None, name: str = None, output: str = None,
                           employer: Literal["company", "military", "owner_operator", "freelancer", "none"] = None):
        extra = dict(employer=employer, output=output) if employer or output is not None else {}
        await change(interaction, ship, "set", captain=captain, cargo=cargo, notes=notes, transponder=transponder,
                     name=name, **extra)

    @announcer.command(name="adjust", description="Warden · signed correction to a stored number. For repairs use /ship repair.")
    @app_commands.autocomplete(ship=names, field=fields)
    @app_commands.describe(amount="Signed change. For debt use whole credits, e.g. -4000 to repay 4,000 credits.")
    async def adjust(self, interaction, ship: Number, field: str, amount: app_commands.Range[int, -999999999999, 999999999999]):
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
                     entry: Number = None, amount: Number = None, covered: bool = False):
        await change(interaction, ship, "repair", target=target.strip().casefold(), entry=entry, amount=amount,
                     **({"covered": True} if covered else {}))

    @announcer.command(name="retire", description="Warden · preview clearing the crew and keeping the ship as a record.")
    @app_commands.autocomplete(ship=names, reason=reasons)
    async def retire(self, interaction, ship: Number, reason: str):
        await change(interaction, ship, "retire", reason=reason)

    @announcer.command(name="pdf", description="Download the manifest privately. Give the campaign for an archive.")
    @app_commands.autocomplete(ship=names)
    async def export(self, interaction, ship: Number, campaign: Number = None):
        await pdf.ship(interaction, ship, campaign, roster)

    @announcer.command(name="import", description="Warden · preview a new ship or update the selected manifest.")
    @app_commands.autocomplete(ship=names)
    async def upload(self, interaction, file: discord.Attachment, ship: Number = None):
        await pdf.upload(interaction, file, "ship", ship)
