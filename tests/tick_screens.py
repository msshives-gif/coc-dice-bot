"""A host whose list is ticked several at a time (a loom winding reels), on the made-up game's shelf."""
import __main__ as kit
import asyncio
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import discord

from engine.discord import picker, pick_sources, recovery, replies
from engine.discord.controls import stamped
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table.ticks import Many

LIMITS = {"most": 4, "least": 0}
faults = {}


def _saved(tx, character):
    row = tx.execute("SELECT colour FROM tucks WHERE owner=? AND colour LIKE 'skein:%' ORDER BY id DESC LIMIT 1",
                     (character,)).fetchone()
    return tuple(key for key in row[0][6:].split(",") if key) if row else ()


def revision(tx, character):
    return tx.execute("SELECT count(*) FROM tucks WHERE owner=? AND colour LIKE 'skein:%'", (character,)).fetchone()[0]


def skeins(tx, character, viewer):
    """The shelf's reels, ticked up to a bound and saved together; what was saved last is ticked."""
    picks = kit.shelf(tx, "reels", character, viewer)
    return replace(picks, title="The loom", many=Many(LIMITS["most"], LIMITS["least"], _saved(tx, character), "Wind"))


def take(tx, viewer, keys, kind, revision):
    assert kind == "choose" and isinstance(keys, tuple)
    if faults.get("knot"):
        raise CharacterError("Knotted.")
    tx.execute("INSERT INTO tucks(owner, colour) VALUES (?, ?)", (viewer.character, "skein:" + ",".join(keys)))
    return keys


async def taken(it, character, keys):
    await replies.screen(it, "Wound: " + (", ".join(keys) or "none"))


async def back(it, character):
    await replies.screen(it, "The loom.")


picker.host(pick_sources.Host("loom", "skeins", revision, take, taken, back, many=True))


def loom(user):
    with get_conn(kit.DB) as conn, one_tx(conn) as tx:
        number = tx.execute("INSERT INTO characters(owner,name,variant) VALUES (?, 'Loom', 'tucked')",
                            (str(user),)).lastrowid
        tx.execute("INSERT INTO hems(owner,fringe,trim,sewn) VALUES (?, '', '', 0)", (number,))
        return number


def rows(number):
    return kit.query(f"SELECT colour FROM tucks WHERE owner={number} ORDER BY id")


def menu(view):
    found, = [item for item in view.children if isinstance(item, discord.ui.Select)
              and item.options and item.options[0].value.startswith("e:")]
    return found


def ticked(view):
    return [option.value[2:] for option in menu(view).options if option.default]


async def tick(bot, view, *values):
    """The page's menu pressed with these values (keys, or raw values with their prefix)."""
    it = kit.interaction(bot)
    select = menu(view)
    select._values = [value if ":" in value else f"e:{value}" for value in values]
    if await view.interaction_check(it):
        await select.callback(it)
    return kit.answer(it)


async def opened(bot, number):
    it = kit.interaction(bot)
    await picker.open_host(it, number, "loom")
    return kit.answer(it)


async def restored(bot, custom, values=None):
    it = kit.interaction(bot)
    it.message = SimpleNamespace(created_at=bot.started_at - timedelta(seconds=1))
    it.type = discord.InteractionType.component
    it.data = {"custom_id": stamped(custom), "component_type": 2 if values is None else 3,
               **({} if values is None else {"values": values})}
    bot.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    return kit.answer(it)


async def check(bot):
    """Empty, ticks across pages, categories and a search, the bound, invalid values, a list or revision changed
    before Save, the game's refusal, a lowered bound, and every kind of old control after a restart."""
    number, shelf = loom(kit.USER), dict(kit.SHELF)
    # Nothing ticked, and saving none is a real choice.
    text, first = await opened(bot, number)
    assert text.startswith("**The loom**\nDusty.\nReel 1 cotton") and "Ticked: 0 of up to 4." in text, text
    assert "Tick entries in the menu. Ticks on other pages are kept." in text and "1/3" in text, text
    assert (menu(first).min_values, menu(first).max_values, ticked(first)) == (0, 4, [])
    assert kit.button(first, "Clear ticks").disabled and not kit.button(first, "Wind").disabled
    assert (await kit.press(bot, first, "Wind"))[0] == "Wound: none" and rows(number) == [("skein:",)]
    # A page's press replaces that page's ticks only, across pages, a category and a search.
    _, view = await opened(bot, number)
    text, view = await tick(bot, view, "reel-1", "reel-2")
    assert "✅ Reel 1 cotton" in text and "✅ Reel 2 silk" in text and "Ticked: 2 of up to 4." in text, text
    assert "Also ticked" not in text and not kit.button(view, "Clear ticks").disabled
    text, second = await kit.press(bot, view, "Next")
    assert "Also ticked, not shown here: Reel 1 cotton, Reel 2 silk" in text and menu(second).max_values == 2, text
    text, second = await tick(bot, second, "reel-30")
    text, view = await kit.press(bot, second, "Previous")
    assert ticked(view) == ["reel-1", "reel-2"] and "Also ticked, not shown here: Reel 30 linen" in text, text
    text, view = await tick(bot, view, "reel-1")
    assert "Ticked: 2 of up to 4." in text and ticked(view) == ["reel-1"], text
    text, silk = await kit.chosen(bot, view, "c:silk")
    assert "Category: Silk" in text and "Also ticked, not shown here: Reel 1 cotton, Reel 30 linen" in text, text
    _, silk = await tick(bot, silk, "reel-5")
    _, view = await kit.chosen(bot, silk, "c:")
    form = await kit.press(bot, view, "Search")
    kit.set_input(form.words, "spindle")
    it = kit.interaction(bot)
    await form.on_submit(it)
    text, found = kit.answer(it)
    assert "1 found for “spindle”." in text and "Ticked: 3 of up to 4." in text, text
    text, found = await tick(bot, found, "reel-7")
    assert "Ticked: 4 of up to 4." in text and "Reel 5 silk" in text, text
    # At the bound, a page without ticks greys its menu; a press that still arrives, or an invalid value, changes nothing.
    _, view = await kit.press(bot, found, "Clear search")
    _, view = await kit.press(bot, view, "Next")
    text, last = await kit.press(bot, view, "Next")
    assert menu(last).disabled, text
    assert await tick(bot, last, "reel-55") == ("⚠️ At most 4 can be ticked. Untick one first.", None)
    for value in ("reel-1", "c:silk"):
        text, view = await tick(bot, last, value)
        assert "couldn’t process this control" in text and view is None, text
    # An entry gone from the list, then the saved choice changed elsewhere, before Save: nothing is written.
    del kit.SHELF["reel-7"]
    text, again = await kit.press(bot, last, "Wind")
    assert text.startswith("Something changed. Check the new details.") and "**The loom**" in text and "Ticked: 3 of up to 4." in text, text
    assert "No longer on the list, so not ticked: reel-7" in text and rows(number) == [("skein:",)], text
    kit.SHELF.clear()
    kit.SHELF.update(shelf)
    with get_conn(kit.DB) as tx, tx:
        tx.execute("INSERT INTO tucks(owner, colour) VALUES (?, 'skein:reel-9')", (number,))
    text, again = await kit.press(bot, again, "Wind")
    assert text.startswith("Something changed.") and len(rows(number)) == 2, text
    assert ticked(again) == ["reel-9"]
    _, again = await tick(bot, again, "reel-1")
    _, again = await kit.press(bot, again, "Next")
    _, again = await tick(bot, again, "reel-30")
    _, again = await kit.press(bot, again, "Previous")
    _, again = await tick(bot, again, "reel-1", "reel-5")
    faults["knot"] = True
    assert (await kit.press(bot, again, "Wind"))[0] == "⚠️ Knotted." and len(rows(number)) == 2
    faults.clear()
    assert (await kit.press(bot, again, "Wind"))[0] == "Wound: reel-1, reel-30, reel-5"
    assert (await kit.press(bot, again, "Wind"))[0] == "⚠️ This was already saved." and len(rows(number)) == 3
    # A lowered bound: the saved ticks are shown over it, may be unticked one press at a time, never added to.
    LIMITS.update(most=1, least=1)
    text, view = await opened(bot, number)
    assert "Ticked: 3 of 1." in text and "Untick 2 before saving (at most 1)." in text and kit.button(view, "Wind").disabled
    text, view = await tick(bot, view, "reel-5")
    assert "Untick 1 before saving (at most 1)." in text and ticked(view) == ["reel-5"], text
    assert (await tick(bot, view, "reel-5", "reel-2"))[0] == "⚠️ At most 1 can be ticked. Untick one first."
    text, view = await kit.press(bot, view, "Clear ticks")
    assert "Ticked: 0 of 1." in text and "Tick 1 more to save (at least 1)." in text and kit.button(view, "Wind").disabled
    LIMITS.update(most=4, least=0)
    # After a restart an old control writes nothing, applies no tick, and says when unsaved ticks were lost.
    _, clean = await opened(bot, number)
    _, dirty = await tick(bot, clean, "reel-1", "reel-2")
    restart = await kit.boot()
    before = rows(number)
    lost = "Ticks that were not saved were cleared. The saved choice is ticked below."
    text, view = await restored(restart, kit.button(dirty, "Next").custom_id)
    assert text.startswith("This screen timed out or the bot restarted. Nothing was saved by this press.") and lost in text and "1/3" in text, text
    assert ticked(view) == ["reel-1", "reel-5"] and not kit.button(view, "Wind").disabled
    for custom, values in ((menu(dirty).custom_id, ["e:reel-1"]), (kit.button(dirty, "Wind").custom_id, None)):
        text, view = await restored(restart, custom, values)
        assert lost in text and ticked(view) == ["reel-1", "reel-5"], text
    for custom, values in ((kit.button(clean, "Next").custom_id, None), (menu(clean).custom_id, [])):
        text, view = await restored(restart, custom, values)
        assert text.startswith("This screen timed out or the bot restarted. Nothing was saved by this press.") and lost not in text and view, text
    categories, = [item for item in clean.children if isinstance(item, discord.ui.Select) and item is not menu(clean)]
    text, view = await restored(restart, categories.custom_id, ["c:silk"])
    assert "Category: Silk" in text and "no longer available" not in text and ticked(view) == ["reel-5"], text
    assert rows(number) == before
    await restart.close()
    import screen_regressions
    for case in screen_regressions.PICK:
        await case(bot, number)
