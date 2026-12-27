"""Card magazines. Check deliveries as well as stored counts, including edits of earlier posts."""
import re

from cases.im_card_rolls import private_only, remove
from cases.im_controls import five
from cases.im_npc import GM, attack, player, table

DICE = (2, 3, 4, 5, 1, 1)


async def private_counts(g, play):
    perform = g.perform

    async def check(*args, **kwargs):
        result = await perform(*args, **kwargs)
        for message in g.line["messages"]:
            if message.get("private") is False:
                text = str([message.get(k) for k in ("content", "embeds", "controls", "files")])
                assert not re.search(r"(?<!\d)(?:857|856|855|841|853|852)(?!\d)|Magazine |round\(s\)|Ammo by hand", text), text
        return result

    g.perform = check
    await play(g)


async def setup(g):
    target = await table(g)
    await g.cmd("combatant new", name="Finch", role="Pawn", wounds=41, who=GM)
    return target, g.number("Finch")


async def typed(g, card, name, **options):
    await g.cmd("combatant weapon", who=GM, card=card, score=841, name=name, damage=3, skill="Kiting",
                distance="Hill", **options)
    gun = g.last("im_weapons", "weapon_id", character_id=card, name=name)
    assert gun, g.line["messages"]
    return gun


async def singles(g):
    target, n = await setup(g)
    free = await typed(g, n, "Foil")
    await attack(g, n, free, target, *DICE, who=GM)
    assert not g.has("im_card_magazines", weapon_id=free)
    gun = await typed(g, n, "Pip", capacity=2)
    full = await g.cmd("combatant list", card=n, who=GM)
    assert full.get("Reload")[2].disabled and g.shows("Ammo by hand.") and g.shows("Magazine 2/2.")
    post = await attack(g, n, gun, target, *DICE, who=GM)
    assert g.has("im_card_magazines", weapon_id=gun, loaded=1), g.line["messages"]
    result = await g.restart(post, "No defence")
    await g.press(result, "Decline")
    assert g.has("im_card_magazines", weapon_id=gun, loaded=1)
    await attack(g, n, gun, target, *DICE, who=GM)
    number = g.last("tests", "test_id")
    empty = await attack(g, n, gun, target, who=GM)
    assert g.shows("Pip is empty") and empty.has("Reload"), g.line["messages"]
    assert g.last("tests", "test_id") == number and g.has("im_card_magazines", weapon_id=gun, loaded=0)
    g.later(1801)
    late = await g.cmd("rolls", number=number, who=GM)
    await g.press(late, "No answer", who=GM)
    assert g.has("im_card_magazines", weapon_id=gun, loaded=0)
    full = await g.press(empty, "Reload", who=GM)
    private_only(g)
    assert full.get("Reload")[2].disabled and g.has("im_card_magazines", weapon_id=gun, loaded=2)
    await g.press(empty, "Reload", who=GM)
    assert g.shows("already full")
    await g.cmd("reload", weapon=free, who=GM)
    assert g.shows("No magazine")
    await typed(g, n, "Quill", weapon=free, capacity=853)
    assert not g.has("im_weapons", weapon_id=free)
    await g.cmd("combatant disarm", card=n, weapon=gun, who=GM)
    assert not g.has("im_card_magazines", weapon_id=gun)


async def modes(g):
    target, n = await setup(g)
    await g.cmd("combatant weapon", card=n, score=65, entry="peashooter", who=GM)
    gun = g.last("im_weapons", "weapon_id", character_id=n)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    for options, left in (({}, 6), (dict(volley="advantage", overcharge=True), 2), (dict(burst=True), 1)):
        post = await attack(g, n, gun, target, *DICE, who="peer", **options)
        assert post.has("Dodge") and g.has("im_card_magazines", weapon_id=gun, loaded=left), g.line["messages"]
    short = await attack(g, n, gun, target, who="peer", volley="spread")
    assert g.shows("Magazine has 1. This attack needs 2. Press Reload in /combatant list") and short.has("Reload")
    await g.cmd("reload", weapon=gun)
    assert g.shows("maker") and not g.shows("Magazine")
    await g.press(short, "Reload", who="peer")
    private_only(g)
    assert g.has("im_card_magazines", weapon_id=gun, loaded=6) and g.shows("Magazine 6/6.")
    await g.again("peer", same=True)
    await attack(g, n, gun, target, *DICE, who=GM, volley="spread")
    stale = await g.cmd("combatant list", card=n, who="peer")
    assert g.shows("Magazine 4/6.")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    await g.press(stale, "Reload", who="peer")
    assert g.shows("maker") and not g.shows("Magazine")
    await g.cmd("combatant list", card=n, who="peer")
    assert not g.shows("Magazine")
    assert g.has("im_card_magazines", weapon_id=gun, loaded=4)
    await g.cmd("reload", weapon=gun, who=GM)
    assert g.has("im_card_magazines", weapon_id=gun, loaded=6)


async def copies(g):
    target, n = await setup(g)
    gun = await typed(g, n, "Speck", capacity=857)
    await attack(g, n, gun, target, *DICE, who=GM)
    view = await g.cmd("combatant list", card=n, who=GM)
    assert g.shows("Magazine 856/857.")
    paused = await g.press(view, "Count by hand", who=GM)
    private_only(g)
    assert paused.has("Resume counting") and not paused.has("Reload")
    await attack(g, n, gun, target, *DICE, who=GM)
    await g.cmd("sheet", sheet=n, name="Cloud", who=GM)
    copy = g.number("Cloud")
    assert g.has("im_card_magazines", character_id=copy, manual=1, loaded=857)
    await g.press(paused, "Resume counting", who=GM)
    private_only(g)
    assert g.shows("Magazine 856/857.")
    post = await attack(g, n, gun, target, *DICE, who=GM)
    replacement = await typed(g, n, "Pip", weapon=gun, capacity=853)
    assert any(not m["private"] and "card saved" in m["content"] for m in g.line["messages"])
    assert not g.has("im_card_magazines", weapon_id=gun)
    await g.press(view, "Reload", who=GM)
    assert g.shows("No magazine")
    await g.press(post, "No defence")
    assert g.has("im_card_magazines", weapon_id=replacement, loaded=853)
    await attack(g, n, replacement, target, *DICE, who=GM)
    number = g.last("tests", "test_id")
    await remove(g, n, GM)
    assert not g.has("im_card_magazines", character_id=n)
    assert g.has("im_card_magazines", character_id=copy, manual=1, loaded=857)
    await g.cmd("rolls", number=number, who=GM)
    assert not g.shows("round(s)")


async def confirm(g):
    target, n = await setup(g)
    await g.cmd("combatant weapon", card=n, score=42, entry="pinwheel", who=GM)
    gun = g.last("im_weapons", "weapon_id", character_id=n)
    await g.cmd("condition add", sheet=n, name="Tangled", who=GM)
    ask = await attack(g, n, gun, target, who=GM)
    await g.press(ask, "Cancel", who=GM)
    assert g.has("im_card_magazines", weapon_id=gun, loaded=3)
    ask = await attack(g, n, gun, target, who=GM)
    post = await g.press(ask, "Confirm", who=GM, feed=(8, 8, 4, 5, 1, 1))
    await g.again(GM, same=True)
    assert g.has("im_card_magazines", weapon_id=gun, loaded=2), g.line["messages"]
    number = g.last("tests", "test_id")
    await g.press(post, "No defence")
    view = await g.cmd("rolls", number=number, who=GM)
    await g.press(view, "Roll the Fumble", who=GM, feed=(3,))
    assert g.has("events", kind="attack_fumble", character_id=n)
    assert g.has("im_card_magazines", weapon_id=gun, loaded=2)


async def replace(g):
    target, n = await setup(g)
    gun = await typed(g, n, "Pip", capacity=6)
    await attack(g, n, gun, target, *DICE, who=GM)
    view = await g.cmd("combatant list", card=n, who=GM)
    await g.press(view, "Count by hand", who=GM)
    await g.cmd("combatant weapon", card=n, weapon=gun, score=67, entry="peashooter", who=GM)
    gun = g.last("im_weapons", "weapon_id", character_id=n)
    assert g.has("im_card_magazines", weapon_id=gun, loaded=5, manual=1)
    small = await typed(g, n, "Bead", weapon=gun, capacity=2)
    assert g.has("im_card_magazines", weapon_id=small, loaded=2, manual=1)
    await typed(g, n, "Foil", weapon=small)
    await g.cmd("combatant list", card=n, who=GM)
    assert g.shows("Ammo by hand.") and not g.has("im_card_magazines", character_id=n)


async def last_shot(g):
    target, n = await setup(g)
    gun = await typed(g, n, "Pip", capacity=1)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    await g.cmd("condition add", sheet=n, name="Tangled", who=GM)
    early = await attack(g, n, gun, target, who=GM)
    later = await attack(g, n, gun, target, who="peer")
    await g.press(later, "Confirm", who="peer", feed=DICE)
    assert g.has("im_card_magazines", weapon_id=gun, loaded=0)
    await g.press(early, "Confirm", who=GM)
    assert not g.shows("Press Reload here")
    private_only(g)
    empty = await attack(g, n, gun, target, who=GM)
    assert g.shows(f"Pip is empty. Press Reload in /combatant list card:{n}.") and empty.has("Reload"), g.line["messages"]
    private_only(g)


async def elsewhere(g):
    target, n = await setup(g)
    gun = await typed(g, n, "Pip", capacity=2)
    assert any(not m["private"] and "card saved" in m["content"] for m in g.line["messages"])
    await attack(g, n, gun, target, *DICE, who=GM)
    g.at(923)
    view = await g.cmd("reload", weapon=gun, who=GM)
    private_only(g)
    assert g.shows("Magazine 2/2.")
    await g.press(view, "Count by hand", who=GM)
    private_only(g)
    assert g.has("im_card_magazines", weapon_id=gun, manual=1)
    await typed(g, n, "Dew")
    private_only(g)
    await g.fill(await g.cmd("combatant profile", card=n, who=GM), "Sp 73", who=GM)
    private_only(g)
    assert g.has("im_card_scores", character_id=n, score=73)


async def explicit(g):
    target, n = await setup(g)
    gun = await typed(g, n, "Pip", capacity=2)
    await attack(g, n, gun, target, *DICE, who=GM)
    other = g.last("im_weapons", "weapon_id", character_id=target)
    await g.cmd("reload", weapon=other, sheet=n, who=GM)
    assert g.shows("No magazine on that row."), g.line["messages"]
    await g.cmd("reload", weapon=gun, sheet=n, who=GM)
    assert g.shows("Magazine 2/2.")


async def controls(g, key):
    target, n = await setup(g)
    entry = "kazoo" if key == "Mark recharged" else "pinwheel"
    await g.cmd("combatant weapon", card=n, score=65, entry=entry, who=GM)
    gun = g.last("im_weapons", "weapon_id", character_id=n)
    other = await typed(g, n, "Dew", capacity=857)

    async def reach(g):
        if key in ("Reload", "Mark recharged"):
            await attack(g, n, gun, target, *DICE, who=GM)
        screen = await g.cmd("combatant list", card=n, who=GM)
        if key == "Resume counting" and screen.has("Count by hand"):
            return await g.press(screen, "Count by hand", who=GM)
        if key == "Count by hand" and screen.has("Resume counting"):
            return await g.press(screen, "Resume counting", who=GM)
        return screen

    await five(g, reach, key, owner=GM, value=str(other) if key == "Choose a magazine" else None)


def register(add):
    for case in (singles, modes, copies, confirm, replace, last_shot, elsewhere, explicit):
        add(case.__name__, private_counts, case)
    for key in ("Reload", "Mark recharged", "Count by hand", "Resume counting", "Choose a magazine"):
        add(key.split()[0], controls, key)
