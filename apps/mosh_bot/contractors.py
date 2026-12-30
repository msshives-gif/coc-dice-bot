"""Hiring, playing and paying campaign contractors."""
from contextvars import ContextVar
from functools import partial
import logging
from weakref import WeakValueDictionary
import re
from typing import Literal

import discord
from discord import app_commands
from discord.ext.commands import GroupCog

from engine.table import shown_ids
from engine.discord import (
    announcer, sheet_receipts, replies, roll_posts, roll_address, rolls, sheet_command, sheets,
)
from engine.discord.channels import at_channel
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import one_tx
from engine.text import limits
from engine.storage.connection import get_conn
from engine.table import audience, lifecycle, results
from engine.table.contracts import Change
from engine.table.records import Subject
from engine.text.i18n import render

from apps.mosh_bot import combat, receipt_posts
from moshbot import cards, contractors as service, ships, wages
from moshbot.content import content

# Only Discord's live controls retain editable hosts. A recovered press checks the journal.
_opening = ContextVar("opening_loyalty", default=None)


def hosts(it):
    if not hasattr(it.client, "mosh_contract_hosts"):
        it.client.mosh_contract_hosts = WeakValueDictionary()
    return it.client.mosh_contract_hosts


Number = combat.Number
Score = app_commands.Range[int, 0, 99]


def available(tx, it):
    if content().contractors:
        return service.membership(tx, it.channel_id, it.user.id)


@at_channel(0)
async def names(it, current: str):
    with get_conn(it.client.db_path) as tx:
        rows = roster(tx, it, getattr(it.namespace, "campaign", None))
        return combat.choices(((service.title(row), row["character_id"]) for row in rows), current)


@at_channel(0)
async def attacks(it, current: str):
    n = getattr(getattr(it, "namespace", None), "card", None)
    with get_conn(it.client.db_path) as tx:
        row = n and service.card(tx, n)
        if not row or row["campaign_id"] != available(tx, it) or not service.visible(tx, row, it.user.id):
            return []
        return combat.choices(((cards.weapon_line(w), w["attack_id"]) for w in cards.weapons(tx, n, True)), current)


@at_channel(0)
async def players(it, current: str):
    with get_conn(it.client.db_path) as tx:
        cid = available(tx, it)
        rows = tx.execute("SELECT user_id,character_id,name FROM campaign_cast JOIN characters USING(character_id) "
                          "WHERE campaign_id=? AND status='active' ORDER BY character_id", (cid,))
        return combat.choices(((f"#{n} {name}", user) for user, n, name in rows), current)


async def employers(it, current: str):
    return await sheet_command.owned_choices(it, current)


async def occupations(it, current: str):
    return combat.choices(((r["name"], r["name"]) for r in (content().contractors or {}).get("hire", ())), current)


async def classes(it, current: str):
    return combat.choices(((k, k) for k in (content().creation or {}).get("classes", {})), current)


async def profiles(it, current: str):
    return combat.choices(((k, k) for k in (content().combat or {}).get("weapons", {})), current)


async def pools(it, current: str):
    labels = (f'{p["dice"]}d{p["sides"]}' for p in (content().contractors or {}).get("extreme", ()))
    return combat.choices(((k, k) for k in labels), current)


def missing(tx, it, row=None, n=None):
    return ships.redirect(tx, n, it.user.id, it.channel_id) or service.unavailable(tx, it.channel_id, it.user.id, row)


def roster(tx, it, campaign=None):
    if not content().contractors:
        return []
    active = available(tx, it)
    cid = campaign or active
    if not cid and not linked_channel(tx, it.channel_id):
        cid = lifecycle.ended_here(tx, str(it.channel_id))
    if not cid or (active != cid and results.active(tx, cid)):
        return []
    rows = tx.execute(service.READ + "WHERE campaign_id=? ORDER BY character_id", (cid,))
    if audience.is_gm(tx, cid, it.user.id):
        return rows.fetchall()
    return [row for row in rows if (active == cid or row["owner"] == str(it.user.id))
            and service.visible(tx, row, it.user.id)]


async def change(it, card, move, **values):
    with get_conn(it.client.db_path) as tx:
        cid = available(tx, it)
        row = service.card(tx, card)
        if not cid or not row or cid != row["campaign_id"] or not service.visible(tx, row, it.user.id):
            await replies.private(it, missing(tx, it, row, card))
            return
        if move == "pay" and values.get("amount") is not None and (quote := wages.pending(tx, card)):
            values["request_event"] = quote["event_id"]
    data = dict(values, move=move)
    return await sheets.change(it, Change("contractor", card, (), "", data), campaign=cid, command=True)


async def roll(it, card, key, secret, advantage, disadvantage, attack=None, damage_plus=False, damage_minus=False,
               distance=None, cover=None):
    with get_conn(it.client.db_path) as tx:
        cid = available(tx, it)
        row = service.card(tx, card)
        if not cid or not row or cid != row["campaign_id"] or not service.visible(tx, row, it.user.id):
            return await replies.private(it, missing(tx, it, row, card))
    subject = Subject("contractor", key, render("contract_" + key), 0, {})
    options = dict(attack_id=attack, secret=secret, advantage=advantage, disadvantage=disadvantage,
                   damage_plus=damage_plus, damage_minus=damage_minus, distance=distance, cover=cover)
    token = _opening.set(it if secret and key == "loyalty" else None)
    try:
        return await rolls.start(it, subject, options, character=card, campaign=cid)
    finally:
        _opening.reset(token)


def button(move, key, label, *, disabled=False):
    code = f"hire:{move}:{key}"
    item = discord.ui.Button(label=label[:80], custom_id=code, disabled=disabled)
    item.callback = partial(press, custom=code)
    return item


def quote_buttons(view, item, *, payable=True):
    view.add_item(button("accept", item["event_id"], render("contract_pay", amount=item["due"]), disabled=not payable))
    view.add_item(button("decline", item["event_id"], render("contract_refuse")))


def on_event(tx, event, it):
    for previous, in tx.execute("SELECT event_id FROM mosh_wages WHERE closed_by=?", (event,)):
        receipt_posts.clear(tx, it, previous, "quote")
    first = tx.execute("""
        SELECT h.event_id FROM events h JOIN events e USING(character_id)
        JOIN mosh_contractors k USING(character_id)
        WHERE e.event_id=? AND h.kind='contract_hire' AND h.event_id<e.event_id
        AND (EXISTS (SELECT 1 FROM mosh_wages w WHERE w.event_id=e.event_id AND w.kind='salary')
             OR e.kind GLOB 'contract_*' AND (k.status!='serving' OR k.wounds>=k.max_wounds))
        AND NOT EXISTS (SELECT 1 FROM mosh_wages w WHERE w.character_id=h.character_id
                        AND w.kind='salary' AND w.event_id<e.event_id)""", (event,)).fetchone()
    if first:
        receipt_posts.clear(tx, it, first[0], "salary")
    item = tx.execute("SELECT * FROM mosh_wages WHERE event_id=? AND " + wages.OPEN, (event,)).fetchone()
    view = announcer.View(timeout=900)
    if item:
        quote_buttons(view, item)
    else:
        row = tx.execute("SELECT k.salary,k.character_id FROM mosh_contractors k JOIN events e USING(character_id) "
                         "WHERE event_id=? AND kind='contract_hire' AND hirer IS NOT NULL", (event,)).fetchone()
        if row:
            view.add_item(button("first", f"{event}:{row[0]}", render("contract_first")))
    if not view.children and tx.execute("SELECT 1 FROM mosh_wages WHERE event_id=? AND (stage='unpaid' OR amount<due)",
                                        (event,)).fetchone():
        return receipt_posts.remember(view, it.client.db_path, event, kind="shortfall")
    if view.children:
        return receipt_posts.remember(view, it.client.db_path, event, kind="quote" if item else "salary")


def override(tx, test, move="override"):
    if service.can_override(tx, test):
        return button(move, test.id, render("contract_override"))


def secret_controls(tx, test, viewer, buttons):
    if not service.loyalty(test) or not audience.is_gm(tx, test.campaign, viewer.user):
        return
    # Shared publication deliberately records only the destination. Keep its authority
    # and reveal transaction, but remember our editable public message as well.
    for i, item in enumerate(buttons):
        if item.custom_id.startswith(("jr:reveal:", "jr:repost:")):
            move = "refresh" if results.reveal_address(tx, test.id) else "reveal"
            buttons[i] = button(move, test.id, item.label, disabled=item.disabled)
    opening = _opening.get()
    if item := override(tx, test, "override" if opening else "history"):
        if opening and not item.disabled:
            item.original_roll = opening
            hosts(opening)[str(opening.client.db_path), "roll", test.id] = item
        buttons.append(item)
    if results.active(tx, test.campaign) and not results.reveal_address(tx, test.id) and tx.execute(
            "SELECT 1 FROM mosh_loyalty WHERE test_id=? AND used=1 AND cleared=0", (test.id,)).fetchone():
        buttons.append(button("clear", test.id, render("contract_clear")))
        return render("contract_clear_hint")


async def publish(it, key, cid, *, again=False, correction=False):
    posts = roll_posts.Posts(it, rolls.press)
    path, channel = posts.path, posts.channel
    if why := posts.begin_reveal(key, cid, again=again):
        return await replies.private(it, posts.publication_text(why))

    try:
        async with posts.lock(f"loyalty-{key}"):
            posts.check_reveal(key, cid)
            with get_conn(path) as tx:
                row = tx.execute("SELECT publication FROM mosh_loyalty WHERE test_id=?", (key,)).fetchone()
                test = results.recorded_test(tx, key)
                control = override(tx, test)
            data = posts.draw(key, public=True)
            if not data:
                raise sheet_receipts.DestinationChanged
            if control:
                view = announcer.View(timeout=900)
                view.add_item(control)
                data["view"] = view
            if row and row[0]:
                try:
                    await roll_address.public_message(it, channel, row[0]).edit(**data)
                    if not it.response.is_done():
                        return await replies.private(it, render("contract_refreshed", roll=test.shown))
                    return
                except discord.NotFound:
                    pass  # The original was deleted. Recover with the current reading.
            if correction:
                data["content"] = render("contract_supersedes", roll=test.shown)
            address = await posts.send_reveal(key, cid, again=again, prepared=True, embed=data["embed"],
                                              content=data["content"], view=data["view"])
            if not address:
                raise LookupError
            with get_conn(path) as conn, one_tx(conn) as tx:
                service.remember_publication(tx, test, address[1])
    except (discord.HTTPException, OSError, LookupError, sheet_receipts.DestinationChanged):
        with get_conn(path) as tx:
            shown = shown_ids.shown(tx, key)
        await replies.private(it, render("contract_retry", roll=shown))


async def listing(it, card=None, campaign=None, index=None):
    view = announcer.View(timeout=900)
    user = str(it.user.id)
    with get_conn(it.client.db_path) as tx:
        if not card:
            rows = roster(tx, it, campaign)
            lines = []
            if not rows and not available(tx, it):
                lines.append(str(missing(tx, it)))
            if not campaign and content().contractors and linked_channel(tx, it.channel_id):
                previous = lifecycle.ended_here(tx, it.channel_id)
                if previous and service.ended(tx, previous, user).code == "contract_ended":
                    if not rows and not lines:
                        lines.append(render("contract_none"))
                    lines.append(render("contract_archive", campaign=previous))
            for row in rows:
                lines.extend((service.summary(row), service.motive(tx, row, user)))
        else:
            row = service.card(tx, card)
            if not row or not content().contractors or campaign and campaign != row["campaign_id"]:
                return await replies.private(it, missing(tx, it, n=card))
            cid = row["campaign_id"]
            manager = user == row["owner"] or audience.is_gm(tx, cid, user)
            active = results.active(tx, cid)
            if (active and available(tx, it) != cid) or (not active and not manager) or not service.visible(tx, row, user):
                return await replies.private(it, missing(tx, it, row, card))
            page = service.page(tx, row, user, "private", listing=True)
            if index:
                history = next(part for part in page.sections if part.key == "history")
                pages = limits.pages(history.rows, limits.OPTIONS, measure=lambda entry: len(entry.line)+1, limit=1700)
                index = min(index, len(pages))
                lines = [page.title, f"{history.title} · {index}/{len(pages)}", *(r.line for r in pages[index-1])]
                view.add_item(button("page", f"{card}:0", render("contract_single")))
                for step, key in ((-1, "contract_previous"), (1, "contract_next")):
                    target = index + step
                    view.add_item(button("page", f"{card}:{max(1, target)}", render(key),
                                         disabled=not 1 <= target <= len(pages)))
            else:
                lines = [page.title, *page.lines, page.footer]
                for part in page.sections:
                    if part.key == "history":
                        view.add_item(button("page", f"{card}:1", part.title))
                    else:
                        lines.extend((part.title, *(entry.line for entry in part.rows)))
                if active and manager:
                    if item := wages.pending(tx, card):
                        payable = wages.can_charge(tx, row)
                        if row["hirer"] or audience.is_gm(tx, cid, user):
                            quote_buttons(view, item, payable=payable)
                    if content().creation and content().combat:
                        for i, career in enumerate(content().creation["classes"]):
                            view.add_item(button("kit", f"{card}:{i}", render("contract_loadout") + " · " + career,
                                                 disabled=service.status(row) != "serving"))
                    else:
                        view.add_item(button("kit", card, render("contract_loadout"), disabled=True))
    text = "\n".join(filter(None, lines)) or render("contract_none")
    if index is not None and len(text) <= limits.MESSAGE and getattr(getattr(it.message, "flags", None), "ephemeral", False):
        return await it.response.edit_message(content=text, view=view)
    await replies.private(it, text, view if view.children else None)


async def refresh_original(origin, key):
    # Draw as the original reader. Never copy a different Warden's private screen.
    try:
        if data := roll_posts.Posts(origin, rolls.press).draw(key):
            await origin.edit_original_response(**data)
    except (discord.HTTPException, OSError, LookupError):
        logging.getLogger(__name__).info("The original private roll reply is no longer editable")


async def press(it, custom):
    match = re.fullmatch(r"hire:(first|accept|decline|override|history|kit|page|reveal|refresh|clear):([1-9][0-9]{0,18})(?::([0-9]{1,9}))?", custom)
    if not match or int(match[2]) >= 2**63 or it.type != discord.InteractionType.component:
        return await replies.private(it, render("contract_changed"))
    source = "history" if match[1] == "history" else "post"
    move, key = ("override" if source == "history" else match[1]), int(match[2])
    if move == "page":
        return await listing(it, key, index=int(match[3] or 0))
    with get_conn(it.client.db_path) as tx:
        if move == "kit":
            book = content().creation
            if not book or not match[3] or int(match[3]) >= len(book["classes"]):
                return await replies.private(it, render("contract_changed"))
            career = tuple(book["classes"])[int(match[3])]
            return await change(it, key, "gear", loadout=career, armour=None, ap=None, dr=None,
                                beneficiary=None, notes=None)
        if move in ("reveal", "refresh", "override", "clear"):
            test = results.recorded_test(tx, key)
            if not test or not service.loyalty(test):
                return await replies.private(it, render("contract_changed"))
            if move in ("reveal", "refresh"):
                return await publish(it, key, test.campaign, again=move == "refresh")
            if (move == "override" and available(tx, it) == test.campaign and test.channel == str(it.channel_id)
                    and audience.is_gm(tx, test.campaign, it.user.id) and (prior := service.ruled(tx, test))):
                why = service.already_ruled(test, prior)
                if getattr(it.message.flags, "ephemeral", False):
                    if data := roll_posts.Posts(it, rolls.press).draw(key):
                        data["content"] = "\n".join(filter(None, (why, data["content"])))
                        return await replies.update(it, **data)
                return await replies.private(it, why)
            row = (test.character,)
        else:
            row = tx.execute("SELECT character_id FROM events WHERE event_id=? AND kind=?", (
                key, "contract_hire" if move == "first" else "contract_pay")).fetchone()
    if not row:
        return await replies.private(it, render("contract_changed"))
    if move in ("override", "clear"):
        result = await change(it, row[0], move, roll=key, source=source)
        if result and result.status == "done":
            posts = roll_posts.Posts(it, rolls.press)
            with get_conn(it.client.db_path) as tx:
                released = results.reveal_address(tx, key)
            if move == "override":
                if test.visibility == "public":
                    await posts.redraw(key, saved=True)
                elif released:
                    await publish(it, key, test.campaign, again=True, correction=True)
                if original := hosts(it).pop((str(it.client.db_path), "roll", key), None):
                    if source == "history" or not it.message.flags.ephemeral:
                        await refresh_original(original.original_roll, key)
            if getattr(getattr(it.message, "flags", None), "ephemeral", False):
                if data := posts.draw(key):
                    await it.edit_original_response(**data)
        return
    if move == "first" and match[3] is None:
        return await replies.private(it, render("contract_changed"))
    salary = int(match[3] or 0)
    result = await change(it, row[0], move, event=key, salary=salary)
    if move == "first" and result and getattr(result.why, "code", None) in (
            "contract_first_used", "contract_first_quote", "contract_first_closed", "contract_finished", "contract_dead"):
        # A late press can repair a missed edit, even on a hire predating receipt addresses.
        try:
            await it.message.edit(view=None)
        except (discord.HTTPException, OSError, LookupError):
            logging.getLogger(__name__).info("Could not retire first salary button for hire %s", key)
    return result


class Contractor(GroupCog, group_name="contractor", group_description="Hire and run contractors in this campaign."):
    def __init__(self, bot, db_path):
        self.path = db_path

    @announcer.command(name="hire", description="Preview a hire. Wardens supply a contractor without charging a character.")
    @app_commands.autocomplete(occupation=occupations, sheet=employers)
    @app_commands.describe(occupation="Omit to roll. For a custom job the Warden supplies all four numbers.",
                           sheet="Your active character. Omit for a Warden-supplied card.")
    async def hire(self, interaction, name: str, sheet: Number = None, occupation: str = None, beneficiary: str = "",
                   combat: Score = None, instinct: Score = None, wounds: app_commands.Range[int, 1, 99] = None,
                   salary: app_commands.Range[int, 0, 999999999] = None):
        it = interaction
        with get_conn(self.path) as tx:
            cid = available(tx, it)
            if not cid:
                return await replies.private(it, missing(tx, it))
            if sheet is None and not audience.is_gm(tx, cid, it.user.id):
                seat = tx.execute("SELECT character_id FROM campaign_cast WHERE campaign_id=? AND user_id=? "
                                  "AND status='active'", (cid, str(it.user.id))).fetchone()
                sheet = seat[0] if seat else None
        data = dict(campaign=cid, hirer=sheet, name=name, occupation=occupation, beneficiary=beneficiary,
                    combat=combat, instinct=instinct, wounds=wounds, salary=salary)
        return await sheets.change(it, Change("hire", None, (), "", data), command=True)

    @announcer.command(name="list", description="Read the campaign’s contractor roster or one card privately.")
    @app_commands.autocomplete(card=names)
    async def listing(self, interaction, card: Number = None, campaign: Number = None):
        await listing(interaction, card, campaign)

    @announcer.command(name="rename", description="Correct a card name and optionally its job label. Stats and pay stay unchanged.")
    @app_commands.autocomplete(card=names, occupation=occupations)
    async def rename(self, interaction, card: Number, name: str, occupation: str = None):
        await change(interaction, card, "rename", name=name, occupation=occupation)

    @announcer.command(name="check", description="Check Combat, Instinct or Loyalty. Wardens can conceal the result.")
    @app_commands.autocomplete(card=names)
    async def check(self, interaction, card: Number, subject: Literal["combat", "instinct", "loyalty"],
                    advantage: bool = False, disadvantage: bool = False, secret: bool = False):
        await roll(interaction, card, subject, secret, advantage, disadvantage)

    @announcer.command(name="attack", description="Roll Combat and damage. Mark signs for each separately.")
    @app_commands.autocomplete(card=names, attack=attacks, distance=combat.bands, cover=combat.covers)
    @app_commands.describe(distance="Required for an installed weapon. Agree reach at the table.")
    async def attack(self, interaction, card: Number, attack: Number, advantage: bool = False,
                     disadvantage: bool = False, damage_plus: bool = False, damage_minus: bool = False,
                     secret: bool = False, distance: str = None, cover: str = None):
        await roll(interaction, card, "combat", secret, advantage, disadvantage, attack, damage_plus, damage_minus,
                   distance, cover)

    @announcer.command(name="weapon", description="Add or replace an attack using a profile or name and damage.")
    @app_commands.autocomplete(card=names, attack=attacks, profile=profiles)
    async def weapon(self, interaction, card: Number, name: str = None, damage: str = None, special: str = "",
                     attack: Number = None, profile: str = None):
        await change(interaction, card, "weapon", name=name, damage=damage, special=special, attack_id=attack, profile=profile)

    @announcer.command(name="gear", description="Update equipment or beneficiary. A class loadout replaces armour and attacks.")
    @app_commands.autocomplete(card=names, loadout=classes)
    async def gear(self, interaction, card: Number, armour: str = None, ap: combat.Amount = None,
                   dr: combat.Amount = None, beneficiary: str = None, notes: str = None, loadout: str = None):
        await change(interaction, card, "gear", armour=armour, ap=ap, dr=dr, beneficiary=beneficiary,
                     notes=notes, loadout=loadout)

    @announcer.command(name="damage", description="Preview one hit. At most one Wound gets through.")
    @app_commands.autocomplete(card=names, cover=combat.covers)
    async def damage(self, interaction, card: Number, amount: combat.Amount = None, cover: str = None,
                     aa: bool = False, direct: bool = False, breaks: combat.Breaks = None):
        await change(interaction, card, "damage", amount=amount, cover=cover, aa=aa, direct=direct, breaks=breaks)

    @announcer.command(name="pay", description="Quote salary or hazard pay. Give an amount to settle less, zero for nonpayment.")
    @app_commands.autocomplete(card=names)
    @app_commands.describe(months="Salary months, or agreed hazard months. Omit to roll hazard.",
                           amount="Against the open quote or one salary month. Omit months.",
                           covered="Warden records employer payment without a charge.")
    async def pay(self, interaction, card: Number, months: app_commands.Range[int, 1, 999] = None,
                  amount: app_commands.Range[int, 0, 999999999999] = None, hazard: bool = False, covered: bool = False):
        await change(interaction, card, "pay", months=months, amount=amount, hazard=hazard, covered=covered)

    @announcer.command(name="loyalty", description="Review pay before a job increase or a Warden’s exceptional award.")
    @app_commands.autocomplete(card=names, pool=pools)
    async def loyalty(self, interaction, card: Number, reason: Literal["job", "extreme"], pool: str = None):
        await change(interaction, card, "loyalty", reason=reason, pool=pool)

    @announcer.command(name="motivation", description="Warden only. A new motive starts hidden unless shown is true.")
    @app_commands.autocomplete(card=names)
    async def motivation(self, interaction, card: Number, text: str = None, roll: bool = False,
                         shown: bool = None, clear: bool = False):
        await change(interaction, card, "motivation", text=text, roll=roll, shown=shown, clear=clear)

    @announcer.command(name="control", description="Choose a campaign player or omit to hand control back.")
    @app_commands.autocomplete(card=names, player=players)
    async def control(self, interaction, card: Number, player: str = None):
        await change(interaction, card, "control", player=player)

    @announcer.command(name="adjust", description="Warden only. Preview a signed correction.")
    @app_commands.autocomplete(card=names)
    async def adjust(self, interaction, card: Number,
                     field: Literal["combat", "instinct", "loyalty", "wounds", "max_wounds", "salary"],
                     amount: app_commands.Range[int, -999999999, 999999999]):
        await change(interaction, card, "adjust", field=field, amount=amount)

    @announcer.command(name="dismiss", description="Review pay and close a contractor card.")
    @app_commands.autocomplete(card=names)
    async def dismiss(self, interaction, card: Number):
        await change(interaction, card, "dismiss")
