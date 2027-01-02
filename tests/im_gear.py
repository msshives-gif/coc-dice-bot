"""Weapons, armour and gear at the table. im_screens.py runs these in its own interpreter, after im_wounds.

Values come from the invented fixture; the rules from the pages named. Tide 52 and Bloom 43 give a limit of
5 + 4 = 9 (p. 122). Sections are opened directly, by their place, rather than by walking the pages.
"""
import __main__ as kit
import asyncio
import json

import discord

from engine.discord import recovery, sheets, sheet_viewer
from engine.storage.connection import get_conn
from imbot import gear_changes
from engine.discord.controls import bare, stamped
from im_wounds import condition_id, execute, one, press, say, section, sheet, whole
from roll_screen_game import click, key, restart, submit


def last(table, column, n):
    return one(f"SELECT max({column}) FROM {table} WHERE character_id={n}")


async def section_of(bot, n, page):
    """A gear or specialisation section: its page and section keys are the same."""
    it = kit.message(bot)
    await sheets.show(it, n, key="rows", place=sheet_viewer.Place(page, page))
    return whole(it)


async def page_of(bot, n, title):
    it = kit.message(bot)
    await sheets.show(it, n, place=sheet_viewer.Place(title.lower(), ""))
    page = whole(it)
    assert f"**{title}**" in page["body"], page["body"]
    return page


async def pick(bot, view, value):
    """Choose an option by its value in the select that holds it."""
    it = kit.message(bot)
    it.message = kit.SimpleNamespace(flags=kit.SimpleNamespace(ephemeral=True))
    select, = [item for item in view["view"].children
               if isinstance(item, discord.ui.Select) and any(o.value == value for o in item.options)]
    select._values = [value]
    await select.callback(it)
    return whole(it)


async def take(bot, n, page, entry):
    card = await pick(bot, await press(bot, await section_of(bot, n, page), "From the list"), "e:" + entry)
    return card, await press(bot, card, "Take")


async def form(bot, view, label, *values):
    return whole(await submit(bot, await press(bot, view, label), *values))


async def weapons(bot):
    """From the list, ammunition, reload, a table roll, typed by hand, fittings (pp. 126, 132–138; W31, W32, W36)."""
    n = sheet()
    listing = await press(bot, await section_of(bot, n, "weapons"), "From the list")
    for part in ("Pinwheel · Kiting (Tails) · Dam 7 · Garden · Mag 3 · 41 solars · Dear", "Rolled Newspaper",
                 "Soda Bottle"):
        assert part in listing["body"], listing["body"]
    only = await pick(bot, listing, "c:Paper")
    assert "Rolled Newspaper" in only["body"] and "Pinwheel" not in only["body"], only["body"]
    card = await pick(bot, listing, "e:pinwheel")
    for part in ("**Pinwheel** · Clockwork", "Fizz (5): Bubbles over", "Rolls on Confetti.", "one spare magazine"):
        assert part in card["body"], card["body"]
    # A write between drawing the card and pressing Take: nothing is added (the card showed an older sheet).
    await say(bot, n, "condition add", name="Puzzled")
    stale = await press(bot, card, "Take")
    assert stale["body"].startswith("Something changed.") and last("im_weapons", "weapon_id", n) is None, stale["body"]
    _, taken = await take(bot, n, "weapons", "pinwheel")
    w = last("im_weapons", "weapon_id", n)
    assert f"▸ #{w} Pinwheel · Kiting (Tails) · Dam 7 · Garden · Mag 3/3, 1 spare · Fizz (5), Smudge (Inky)" \
        in taken["body"], taken["body"]
    # Glitter Pellets: +3 Damage, Horizon, half the magazine (rounded up), Fizz kept at the higher rating (W36),
    # Smudge gone from this weapon only (W37). The loaded rounds come down to fit, and the answer says so.
    loaded = await form(bot, taken, "Ammunition", "3", "3", "1", "Glitter Pellets", "1")
    for part in (f"▸ #{w} Pinwheel · Kiting (Tails) · Dam 10 · Horizon · Mag 2/2, 1 spare · Fizz (5)\n",
                 "Glitter Pellets: Hard to sweep up.", "Rounds loaded came down from 3 to 2 to fit the magazine."):
        assert part in loaded["body"], (part, loaded["body"])
    # Full: Reload is shown greyed. A press that still arrives (a copy drawn earlier) gets the game's own answer.
    assert kit.button(loaded["view"], "Reload").disabled
    assert "already full" in (await press(bot, loaded, "Reload"))["body"]
    assert "already full" in whole(await kit.command(bot, "reload", sheet=n, weapon=w))["body"]
    execute(f"UPDATE im_weapons SET loaded=1 WHERE weapon_id={w}")      # a shot: no longer full
    assert not kit.button((await kit.choose(bot, loaded, w))["view"], "Reload").disabled
    execute(f"UPDATE im_weapons SET loaded=0 WHERE weapon_id={w}")
    # Several sheets, none chosen: the weapon number finds its sheet, as a wound number does for /wound treat.
    text = whole(await kit.command(bot, "reload", weapon=w))
    assert text["body"].startswith(f"Hazel · Pinwheel (#{w}) reloaded: 2 loaded, 0 spare left."), text
    # p. 137: a multiplied magazine takes that many spares to fill.
    execute(f"UPDATE im_weapons SET loaded=0, spares=2, modifications='spare-spring' WHERE weapon_id={w}")
    assert "has 2 spare magazines; filling it takes 3" in whole(await kit.command(bot, "reload", sheet=n, weapon=w))["body"]
    execute(f"UPDATE im_weapons SET spares=3 WHERE weapon_id={w}")
    assert "reloaded: 5 loaded, 0 spare left" in await say(bot, n, "reload", weapon=w)
    execute(f"UPDATE im_weapons SET modifications='', loaded=2 WHERE weapon_id={w}")
    it = kit.message(bot)
    it.namespace = kit.SimpleNamespace(sheet=None)
    assert [c.name for c in await kit.commands._weapons(it, "pin")] == [f"#{w} · Pinwheel · 2 loaded · 0 spare"]
    # Switched off, the type's powered trait goes (W32).
    off = await press(bot, await kit.choose(bot, loaded, w), "Switch off")
    assert "Switched off: without Fizz." in off["body"] and "Switch on" in str(off["view"].children), off["body"]
    # PG 80: the table roll is posted for the table, kept on the row, and not rolled again until cleared.
    kit.roll(6)
    rolled = await press(bot, off, "Roll Confetti")
    assert "Pinwheel (#%d) · Confetti · rolled 6" % w in rolled["posted"] and "Gold paper" in rolled["posted"], rolled
    assert "Rolled: Confetti 6: Gold. Type what it changes under Traits and fittings (traits, qualities) or Edit " \
        "(Damage, range)." in rolled["body"], rolled["body"]
    again = await press(bot, off, "Roll Confetti")
    assert "Roll Confetti" not in str(rolled["view"].children) and again["body"].startswith("Something changed."), again
    assert one(f"SELECT rolled FROM im_weapons WHERE weapon_id={w}") == "Confetti 6: Gold"  # rolled once
    cleared = await press(bot, rolled, "Clear the roll")
    assert "the roll (Confetti 6: Gold) is cleared" in cleared["posted"], cleared
    # Typed by hand: the parser reads only complete forms.
    for typed in (("Umbrella", "", "Kiting(", "2", ""), ("Umbrella", "", "Kiting", "3+", "")):
        assert "Nothing on this form was saved" in (await form(bot, cleared, "Type a weapon", *typed))["body"]
    added = await form(bot, cleared, "Type a weapon", "Umbrella", "", "kiting (tails)", "2+Ti", "")
    u = last("im_weapons", "weapon_id", n)
    assert f"▸ #{u} Umbrella · Kiting (Tails) · Dam 2+TiB = 7 · no traits" in added["body"], added["body"]
    bad = (await form(bot, added, "Traits and fittings", "Wobbly", "", "", "0", ""))["body"]
    assert "Check the trait Wobbly: unknown trait." in bad and "> Traits · Wobbly" in bad, bad
    # p. 137: a fitting the weapon cannot take is refused with what it fits; one the GM may allow is kept, flagged.
    unknown = (await form(bot, added, "Traits and fittings", "", "", "Spoon", "0", ""))["body"]
    assert "fits: Brass Funnel (Anything with a spout); Spare Spring (Clockwork); Hat Pin. Nothing" in unknown, unknown
    refused = await form(bot, added, "Traits and fittings", "", "", "Brass Funnel", "0", "")
    assert "It fits: Anything with a spout. Nothing on this form was saved." in refused["body"], refused["body"]
    assert "can be given only once" in (await form(bot, added, "Traits and fittings", "", "Feathered, feathered", "", "0", ""))["body"]
    fitted = await form(bot, added, "Traits and fittings", "fizz (2), sticky", "gilded, Gilded", "Hat Pin", "0", "")
    for part in (f"▸ #{u} Umbrella · Kiting (Tails) · Dam 2+TiB = 7 · Fizz (5), Sticky\n+4 SL on tests with it.",
                 "Gilded: Shines", "Hat Pin: Pokes through anything soft.", "Fitting takes an afternoon"):
        assert part in fitted["body"], (part, fitted["body"])
    # Rounds typed into a weapon with no magazine are refused, not dropped; a magazine is 1 or more.
    assert "has no magazine" in (await form(bot, fitted, "Ammunition", "", "5", "0", "", "1"))["body"]
    assert "from 1 to 1000" in (await form(bot, fitted, "Ammunition", "0", "", "0", "", "1"))["body"]
    # p. 138: a fitting the book leaves to the GM stays, flagged, once the weapon is not one it lists.
    ranged = await form(bot, fitted, "Edit", "Umbrella", "", "kiting (tails)", "2+Ti", "Garden")
    assert "Hat Pin is not listed for this weapon. Keep it only if the GM allows it." in ranged["body"], ranged["body"]
    # p. 133: a new magazine with a half-magazine load arrives holding half; cleared, its rounds go with it.
    half = await form(bot, ranged, "Ammunition", "4", "", "0", "Glitter Pellets", "1")
    assert f"Mag 2/2, 0 spare" in half["body"], half["body"]
    gone = await form(bot, half, "Ammunition", "", "2", "0", "Glitter Pellets", "1")
    assert f"Magazine #{u} → —" in gone["body"] and "None" not in gone["body"] and "came down" not in gone["body"], gone["body"]
    # PG 85: an item that recharges comes with no spare and is marked recharged; a quality it always has is on it,
    # and the weight its table prints already counts it (W30). Its usual ammunition comes loaded (W42).
    _, kazoo = await take(bot, n, "weapons", "kazoo")
    z = last("im_weapons", "weapon_id", n)
    for part in (f"▸ #{z} Kazoo · Kiting (Tails) · Dam 5 · Horizon · Charge 2/2", "Feathered: Lighter",
                 "Encumbrance 3", "Glitter Pellets: Hard to sweep up.", "Clockwork weapons: Wind it up"):
        assert part in kazoo["body"], (part, kazoo["body"])
    assert kit.button(kazoo["view"], "Mark recharged").disabled  # taken full: shown greyed, nothing to recharge
    # PG 89: a table rolled for each use is posted every time, and nothing is kept on the weapon.
    kit.roll(3)
    pop = await press(bot, kazoo, "Roll Fizzles")
    assert f"Kazoo (#{z}) · Fizzles · rolled 3\n**Pop**\nOne big pop." in pop["posted"] and "Edit" not in pop["posted"], pop
    assert "Roll Fizzles" in str(pop["view"].children) and one(f"SELECT rolled FROM im_weapons WHERE weapon_id={z}") == ""
    ammunition = await press(bot, pop, "Ammunition")
    assert ammunition.children[4].description == "How many of this weapon you carry. Each one counts towards Encumbrance."
    plain = whole(await submit(bot, ammunition, "2", "2", "0", "Plain Pellets", "1"))
    assert "Loaded: Plain Pellets." in plain["body"] and ": —" not in plain["body"], plain["body"]
    execute(f"UPDATE im_weapons SET loaded=1 WHERE weapon_id={z}")
    assert not kit.button((await kit.choose(bot, plain, z))["view"], "Mark recharged").disabled
    # p. 130: a launcher fires what it is loaded with; that item's Damage and traits, the launcher's range.
    sling_card, sling = await take(bot, n, "weapons", "catapult")
    assert "It fires a grenade or missile: choose which" in sling_card["body"] and "Taken loaded" not in sling_card["body"]
    c = last("im_weapons", "weapon_id", n)
    assert "It fires what it is loaded with" in sling["body"]
    typo = (await form(bot, sling, "Ammunition", "2", "2", "0", "Sodda Bottle", "1"))["body"]
    assert "Sodda Bottle is not a load this weapon takes by the lists. It takes: Soda Bottle." in typo, typo
    fired = await form(bot, sling, "Ammunition", "2", "2", "0", "Soda Bottle", "1")
    assert f"▸ #{c} Catapult · Kiting (Tails) · Dam – · Horizon · Mag 2/2, 0 spare · Smudge (Damp)\nFires: Soda Bottle." \
        in fired["body"] and "Shake it before throwing." in fired["body"], fired["body"]
    return bot, n, w, loaded


async def load(bot):
    """The load's conditions (p. 122, W43): held by the load, never inferred from a source; the table sees them."""
    n = sheet()
    _, kettles = await take(bot, n, "gear", "kettle")
    k = last("im_gear", "gear_id", n)

    async def kettle(view, count):
        return await form(bot, await kit.choose(bot, view, k), "Edit", "Kettle", count, "4", "")

    over = await kettle(kettles, "3")
    assert "Condition: Inky (Speckled)" in over["posted"] and "Encumbrance 12 / 9" in over["posted"], over
    twice = await kettle(over, "5")
    assert "Condition: Damp (Dewy)" in twice["posted"], twice
    # The GM raises it; the load cannot be argued away by removing what it holds.
    await say(bot, n, "condition add", name="Damp")
    held = await press(bot, await section(bot, n, "Conditions", condition_id(n, "Inky")), "Remove")
    assert "Inky (Speckled) stays while the load holds it" in held["body"] and "Confirm" not in str(held["view"]), held
    page = await page_of(bot, n, "Gear")
    assert "Inky (Speckled), from the load:" in page["body"] and "Damp (Soaked), from the load:" in page["body"], page["body"]
    # A worn bag raises the limit to 14 (p. 143): 21 is not above twice it. Damp was raised, so it stays.
    _, bags = await take(bot, n, "gear", "satchel")
    assert "The load no longer holds Damp; it stays for its other cause." in bags["posted"], bags
    _, bags = await take(bot, n, "gear", "satchel")
    assert "but only one worn bag counts" in bags["body"], bags["body"]  # W44
    assert "Enc 2 each · worn, counts 1 each" in bags["body"], bags["body"]  # p. 122
    light = await kettle(bags, "2")
    assert "Condition removed: Inky (Speckled)" in light["posted"], light
    # A score edit moves the limit, and the table sees what that does. Inky was added by hand, with no source: the
    # load holds it too while over, and lets it stay after (never inferred from the blank source).
    await say(bot, n, "condition add", name="Inky")
    menu = await press(bot, whole(await kit.command(bot, "sheet", sheet=n)), "Edit")
    weak = whole(await submit(bot, await press(bot, menu, "Characteristics"), "Tide: 2\nBloom: 43\nFlint: 61"))
    assert "Inky was already on the sheet; the load now holds it too." in weak["posted"] and "Tide → 2" in weak["body"], weak
    blank = whole(await submit(bot, await press(bot, menu, "Characteristics"), "Tide: \nBloom: 43\nFlint: 61"))
    assert "The limit can't be worked out (Tide blank): Inky stays from the load until it can." in blank["posted"], blank
    strong = whole(await submit(bot, await press(bot, menu, "Characteristics"), "Tide: 52\nBloom: 43\nFlint: 61"))
    assert "The load no longer holds Inky; it stays for its other cause." in strong["posted"], strong
    # The blank edit, read again now that Tide is filled in, still names what was blank.
    raw = one(f"SELECT lines FROM events WHERE character_id={n} AND kind='correct' ORDER BY event_id DESC LIMIT 1 OFFSET 1")
    with get_conn(kit.DB) as tx:
        told = gear_changes.tell_event(tx, n, json.loads(raw))
    assert any("Encumbrance 10. The limit needs Tide." in line for line in told), told
    money = await form(bot, bags, "Solars and sundries", "40", "0")
    assert "Solars → 40" in money["body"] and not money["posted"], money


async def armour(bot):
    """Armour by location (p. 125, W15: every piece worn there adds up); a powered suit's Strength (p. 140, G7);
    one force field (p. 142)."""
    n = sheet()
    for entry in ("tea-cosy", "woolly-hat", "boiler-suit", "tray", "soap-bubble"):
        _, section = await take(bot, n, "armour", entry)
    page = await page_of(bot, n, "Armour")
    for part in ("Banner · 7", "Drum · 8", "Lantern · 7", "Spool · 8", "Sticky: Leaves a mark",  # W15: all add
                 "Hisses while the boiler is lit.", "Tray · Brim 3 when braced",
                 "Soap Bubble · Protection 2d6+1, Overload 7 · on"):
        assert part in page["body"], (part, page["body"])
    gear_page = await page_of(bot, n, "Gear")
    # G7 (pp. 140, 214): the suit's Strength counts for Maximum Wounds too: StrB 7 + 2 x TB 4 + WilB 6 = 21, said so.
    it = kit.message(bot)
    await sheets.show(it, n, key="page", place=sheet_viewer.Place("wounds", ""))
    assert "0 / 21 (with Boiler Suit on: +20 Strength)" in whole(it)["body"], whole(it)["body"]
    # Worn: 2 + 1 + 0 (the suit, switched on) + 1 + 1. Tide 52 + 20 while the suit is on: StrB 7, limit 7 + 4 = 11.
    assert "Encumbrance · 5 / 11" in gear_page["body"] and "+20 Strength from Boiler Suit" in gear_page["body"], gear_page["body"]
    suit = one(f"SELECT armour_id FROM im_armour WHERE character_id={n} AND entry='boiler-suit'")
    selected = await kit.choose(bot, section, suit)
    assert "weapon Damage and Maximum Wounds. Strength tests do not count it" in selected["body"]
    off = await press(bot, selected, "Switch off")
    assert "Boiler Suit (#%d) switched off." % suit in off["body"]
    assert "Maximum Wounds 21 → 19: Boiler Suit switched off" in off["body"]
    on = await press(bot, off, "Switch on")
    assert "Maximum Wounds 19 → 21: Boiler Suit switched on" in on["body"]
    execute(f"UPDATE im_sheets SET wounds=20 WHERE character_id={n}")
    carried = await press(bot, on, "Take off")
    assert "Maximum Wounds 21 → 19: Boiler Suit taken off" in carried["body"]
    worn = await press(bot, carried, "Wear")
    assert "Maximum Wounds 19 → 21: Boiler Suit put on" in worn["body"]
    off = await press(bot, worn, "Switch off")
    it = kit.message(bot)
    await sheets.show(it, n, key="page", place=sheet_viewer.Place("wounds", ""))
    assert "Boiler Suit switched off" in whole(it)["body"], whole(it)["body"]
    # A typed force field is a row of its own, and waits off while another is on.
    assert "type it on a row of its own" in (await form(bot, await kit.choose(bot, off, one(
        f"SELECT armour_id FROM im_armour WHERE character_id={n} AND entry='tea-cosy'")), "Fittings and damage",
        "", "", "1d4 / 3", ""))["body"]
    glow = await form(bot, off, "Type armour", "Glow", "", "", "0", "")
    g = last("im_armour", "armour_id", n)
    assert f"#{g} Glow · no armour value yet" in glow["body"], glow["body"]
    lit = await form(bot, await kit.choose(bot, glow, g), "Fittings and damage", "", "", "1d4 / 3", "")
    assert "Glow stays off while Soap Bubble is on: one force field at a time." in lit["body"], lit["body"]
    assert one(f"SELECT count(*) FROM im_armour WHERE character_id={n} AND protection<>'' AND powered=1") == 1
    hat = one(f"SELECT armour_id FROM im_armour WHERE character_id={n} AND entry='woolly-hat'")
    torn = (await form(bot, await kit.choose(bot, lit, hat), "Fittings and damage", "", "Banner", "", ""))["body"]
    assert "separated by semicolons, such as Banner 2; Drum 1. Nothing on this form was saved." in torn, torn
    await form(bot, await kit.choose(bot, lit, hat), "Fittings and damage", "Creaky", "Banner 1", "", "")
    page = await page_of(bot, n, "Armour")
    # Creaky: −3 to a minimum of 1 (it still adds, W15); 1 more lost on the Banner.
    assert "Banner · 5" in page["body"] and "Lantern · 6" in page["body"], page["body"]
    assert f"#{hat} Woolly Hat · Top · 1 · worn · Enc 3\n" in page["body"]
    # Astra 12. Copying a collapsed field still requires the repair decision.
    execute(f"UPDATE im_armour SET powered=0,collapsed=1 WHERE character_id={n} AND entry='soap-bubble'")
    await kit.command(bot, "sheet", sheet=n, name="Hazel’s twin")
    twin = one("SELECT max(character_id) FROM characters")
    field = one(f"SELECT armour_id FROM im_armour WHERE character_id={twin} AND entry='soap-bubble' AND collapsed")
    copy = await kit.choose(bot, await section_of(bot, twin, "armour"), field)
    question = await press(bot, copy, "Repaired: switch on")
    assert "repair" in question["body"].lower() and "Confirm" in kit.names(question), question
    copy = await section_of(bot, twin, "armour")
    twin_suit = one(f"SELECT armour_id FROM im_armour WHERE character_id={twin} AND entry='boiler-suit'")
    on = await press(bot, await kit.choose(bot, copy, twin_suit), "Switch on")
    removal = await press(bot, on, "Remove")
    removed = await press(bot, removal, "Confirm")
    assert "Maximum Wounds 21 → 19: Boiler Suit removed" in removed["body"], removed
    execute(f"DELETE FROM characters WHERE character_id={twin}")
    assert one(f"SELECT count(*) FROM im_armour WHERE character_id={twin}") == 0
    print("Armour page", page["body"], sep="\n")


async def specialisations(bot):
    """Specialisations sit on a section: Add, Edit on the selected row, Remove (pp. 91–92)."""
    n = sheet(Sp=40)
    section = await section_of(bot, n, "special")
    added = await form(bot, section, "Add a specialisation", "Kiting", "Tails", "", "3")
    row = one(f"SELECT specialisation_id FROM im_specialisations WHERE character_id={n}")
    assert f"▸ #{row} Kiting (Tails) · 55 (Kiting 40 + 3 × 5)" in added["body"], added["body"]
    assert f"Added specialisation #{row}: Kiting (Tails), advances 3." in added["body"], added["body"]
    edit = await press(bot, added, "Edit")
    assert edit.children[3].description == "0–4. Clear it for zero."  # the form is filled in: clearing means zero
    edited = whole(await submit(bot, edit, "Kiting", "Tails", "", "1"))
    assert f"▸ #{row} Kiting (Tails) · 45" in edited["body"], edited["body"]
    # Remove asks first, as a weapon's, a condition's or a Critical Wound's does.
    ask = await press(bot, edited, "Remove")
    assert ask["body"].startswith(f"Remove specialisation #{row} Kiting (Tails)?"), ask["body"]
    gone = whole(await kit.press(bot, ask, "Confirm"))
    assert "Removed specialisation #%d." % row in gone["body"] and "No specialisations." in gone["body"], gone["body"]


async def restarted(bot, n, w, loaded):
    """The Weapons section and the picker after a restart: navigation comes back, writes do not."""
    section = await kit.choose(bot, loaded, w)
    listing = await press(bot, section, "From the list")
    card = await pick(bot, listing, "e:rolled-newspaper")
    bot = await restart(bot)
    again = whole(await click(bot, key(section, "Reload")))
    assert again["body"].startswith("This screen timed out or the bot restarted. Nothing was saved by this press.\nPlease start again.\n"), again["body"]
    assert f"▸ #{w} Pinwheel" in again["body"]
    back = whole(await click(bot, key(card, "Take")))
    assert "Nothing was saved by this press." in back["body"] and "**Rolled Newspaper**" in back["body"], back["body"]
    assert one(f"SELECT count(*) FROM im_weapons WHERE character_id={n} AND entry='rolled-newspaper'") == 0
    it = kit.message(bot)
    it.type = discord.InteractionType.component
    select, = [i for i in listing["view"].children if isinstance(i, discord.ui.Select)
               and any(o.value.startswith("e:") for o in i.options)]
    it.data = dict(custom_id=stamped(bare(select.custom_id)), component_type=3, values=["e:soda-bottle"])
    bot.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    assert "**Soda Bottle**" in whole(it)["body"]
    return bot


async def check(bot):
    await specialisations(bot)
    bot, n, w, loaded = await weapons(bot)
    await load(bot)
    await armour(bot)
    return await restarted(bot, n, w, loaded)
