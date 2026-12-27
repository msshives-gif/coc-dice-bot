"""Invented table play for shared cards. Inspect every public delivery, including edits."""
from cases.im_npc import GM, attack, player, table


async def ready(g, maker=GM, *, traits="", damage=3):
    hero = await table(g)
    blade = g.last("im_weapons", "weapon_id")
    await g.cmd("combatant new", name="Lark", wounds=42, role="Pawn", weapon="Fan", damage=37, who=maker)
    n = g.number("Lark")
    await g.fill(await g.cmd("combatant profile", card=n, who=maker), "Sp 78\nTi 53", who=maker)
    await g.cmd("combatant weapon", card=n, name="Cane", score=74, skill="Kiting", damage=damage,
                traits=traits, who=maker)
    return hero, blade, n, g.last("im_weapons", "weapon_id", character_id=n)


def private_only(g):
    assert g.line["messages"] and all(m["private"] for m in g.line["messages"]), g.line["messages"]


def masked(g, *, all_copies=False):
    for msg in g.line["messages"]:
        if all_copies or not msg["private"]:
            text = str([msg.get(k) for k in ("content", "embeds", "controls")])
            assert "37 Damage" not in text and "Damage 37" not in text and "Dam 37" not in text, text
            assert "Target 78" not in text and "Target 74" not in text and "Excess 18" not in text, text


async def counter(g):
    hero, blade, n, _ = await ready(g)
    post = await attack(g, hero, blade, n, 2, 3, 4, 5, 1, 1)
    answer = await g.press(post, "Oppose: Fan", who=GM, feed=(5, 5))
    masked(g)
    number = g.last("tests", "test_id")
    await g.cmd("rolls", number=number)
    masked(g, all_copies=True)
    assert "Rill · Wounds 0 → 19" in str(g.line["messages"])
    await g.press(answer, "Apply the blow back")
    masked(g, all_copies=True)
    assert g.has("events", kind="attack_back", character_id=hero)
    await g.restart()
    for who in ("hero", "peer", GM):
        await g.cmd("rolls", who=who)
        masked(g, all_copies=True)
        await g.cmd("rolls", number=number, who=who)
        if who == GM:
            assert "37 Damage" in str(g.line["messages"])
        else:
            masked(g, all_copies=True)


async def swap(g, maker):
    hero, blade, n, _ = await ready(g, maker)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    await g.cmd("condition add", sheet=n, name="Breezy", who=maker)
    post = await attack(g, hero, blade, n, 2, 3, 4, 5, 1, 1)
    await g.press(post, "Oppose: Cane", who=GM, feed=(8, 8))
    number = g.last("tests", "test_id")
    for who in (GM, "peer"):
        view = await g.cmd("rolls", number=number, who=who)
        assert view.has("Roll the Fumble") and view.has("Apply"), g.line["messages"]
    await g.restart(view, "+1 Disadvantage · effect 2", who="peer")
    assert g.has("test_versions", test_id=number, version=2), g.line["messages"]
    view = await g.cmd("rolls", number=number, who="peer")
    await g.press(view, "Roll the Fumble", who="peer", feed=(5,))
    assert g.has("events", kind="attack_fumble", character_id=n), g.line["messages"]
    view = await g.cmd("rolls", number=number, who="peer")
    await g.press(view, "Apply", who="peer")
    assert g.has("events", kind="attack", character_id=n), g.line["messages"]
    await g.cmd("rolls", number=number)
    masked(g, all_copies=True)


async def readings(g):
    hero, blade, n, _ = await ready(g, "peer", traits="Guarded")
    post = await attack(g, hero, blade, n, 2, 3, 4, 5, 1, 1)
    await g.press(post, "Oppose: Cane", who=GM, feed=(8, 2))
    number = g.last("tests", "test_id")
    for version, who, key in ((2, GM, "Keep original dice"), (3, "peer", "Reverse again")):
        view = await g.cmd("rolls", number=number, who=who)
        await g.restart(view, key, who=who)
        assert g.has("test_versions", test_id=number, version=version), g.line["messages"]
    await g.cmd("rolls", number=number, who=GM)
    assert g.shows("82 → 28")


async def remove(g, sheet, who):
    page = await g.cmd("sheet", sheet=sheet, who=who)
    await g.press(await g.press(page, "Delete", who=who), "Confirm", who=who)
    assert not g.has("characters", character_id=sheet)


async def timeout(g, who):
    hero, _, n, cane = await ready(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    post = await attack(g, n, cane, hero, 2, 3, 4, 5, 1, 1, who="peer" if who != "peer" else GM)
    number = g.last("tests", "test_id")
    if who == "hero":
        await remove(g, n, GM)
        await g.cmd("rolls", number=number)
        assert "the target’s player" in str(g.line["messages"]) and "card’s maker" not in str(g.line["messages"])
    g.later(1801)
    if who == GM:
        await g.press(post, "No defence")
        assert g.shows("Time is up for this roll.")
        stale = await g.cmd("rolls", number=number, who="peer")
        await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
        await g.press(stale, "No answer", who="peer")
        assert g.shows("Only the attacking card’s maker")
        await g.restart(stale, "No answer", who="peer")
        assert g.shows("Only the attacking card’s maker") and not g.has("contests", state="answered")
    view = await g.cmd("rolls", number=number, who=who)
    await g.restart(view, "No answer", who=who)
    assert g.has("contests", state="answered"), g.line["messages"]
    preview = await g.cmd("rolls", number=number)
    await g.press(preview, "Apply")
    assert g.has("im_sheets", character_id=hero, wounds=8), g.line["messages"]


async def missing_target(g):
    _, _, n, cane = await ready(g)
    await g.cmd("combatant new", name="Finch", wounds=6, role="Pawn", who="peer")
    other = g.number("Finch")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    post = await attack(g, n, cane, other, 2, 3, 4, 5, 1, 1, who="peer")
    number = g.last("tests", "test_id")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    await remove(g, other, "peer")
    await g.press(post, "No defence", who="peer")
    private_only(g)
    assert g.shows("The target is gone.") and g.shows("Only the attacking card’s maker or a current campaign GM can press No answer.")
    await g.cmd("rolls", number=number, who=GM)
    assert "The target is gone" in str(g.line["messages"]), g.line["messages"]
    g.later(1801)
    await g.press(await g.cmd("rolls", number=number, who=GM), "No answer", who=GM)
    assert g.has("contests", state="answered")


async def unarmed(g):
    hero, blade, n, _ = await ready(g)
    await g.cmd("combatant weapon", card=n, entry="mittens", score=40, who=GM)
    post = await attack(g, hero, blade, n, 2, 3, 4, 5, 1, 1)
    await g.press(post, "Oppose: Mittens", who=GM, feed=(2, 8))
    await g.cmd("rolls", number=g.last("tests", "test_id"), who=GM)
    assert g.shows("Dice 28 → 82 · Disadvantage") and g.shows("Target 40")


async def unstable(g):
    hero, _, n, cane = await ready(g, "peer", traits="Rickety", damage=37)
    post = await attack(g, n, cane, hero, 8, 8, 4, 5, 1, 1, who=GM)
    number = g.last("tests", "test_id")
    await g.press(post, "No defence")
    view = await g.cmd("rolls", number=number, who="peer")
    await g.restart(view, "Roll the Fumble", who="peer", feed=(6,))
    masked(g)
    assert not g.has("im_weapons", weapon_id=cane), g.line["messages"]
    await g.cmd("rolls", number=number)
    masked(g, all_copies=True)
    assert "(37)" not in str(g.line["messages"])
    await g.cmd("rolls", number=number, who=GM)
    assert g.shows("(37)")


async def wounds(g, coat):
    hero, _, n, cane = await ready(g, traits="Fizz (1)" if coat else "")
    if coat:
        g.fixture("armoured", "Rill", "Coat", "Everywhere", 2)
    post = await attack(g, n, cane, hero, 2, 3, 4, 5, 1, 1, who=GM)
    await g.press(post, "No defence")
    number = g.last("tests", "test_id")
    preview = await g.cmd("rolls", number=number)
    for stage in ("preview", "receipt", "history"):
        if stage == "receipt":
            await g.press(preview, "Apply")
        elif stage == "history":
            await g.cmd("rolls", number=number)
        private = str([m for m in g.line["messages"] if m["private"]])
        assert ("Rill · Wounds 0 → 6" if coat else "Rill · Wounds 0 → 8") in private, private
        assert not coat or "Armour worn down · Coat" in private
        assert "Damage 8" not in private and "Target 74" not in private
    assert g.has("im_sheets", character_id=hero, wounds=6 if coat else 8)


async def defeated(g):
    hero, _, n, cane = await ready(g)
    await g.cmd("wound critical", sheet=n, location="Banner", feed=(4,), who=GM)
    await attack(g, n, cane, hero, 2, 3, 4, 5, 1, 1, who=GM)
    assert g.shows("Lark is already defeated.")
    await g.cmd("test", sheet=n, subject="Spark", feed=(3, 1), who=GM)
    assert g.shows("Lark is already defeated.") and not g.has("tests", character_id=n)


async def competing(g):
    hero, _, n, _ = await ready(g, "peer")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    a = await g.cmd("combatant profile", card=n, who=GM)
    b = await g.cmd("combatant profile", card=n, who="peer")
    await g.fill(a, "Sp 71", who=GM)
    assert any(not m["private"] and "GM <@" in m["content"] and "card saved" in m["content"]
               for m in g.line["messages"]), g.line["messages"]
    await g.fill(b, "Sp 67\nTi 49", who="peer")
    private_only(g)
    assert g.shows("Sp 67\nTi 49") and g.has("im_card_scores", character_id=n, subject="stat:Sp", score=71)
    rev = g.last("characters", "revision", character_id=n)
    await g.restart(await g.cmd("gm session", who=GM), "Confirm", who=GM)
    assert g.has("events", kind="session", character_id=hero) and not g.has("events", kind="session", character_id=n)
    assert g.has("characters", character_id=n, revision=rev)


async def standalone(g):
    await g.cmd("combatant new", name="Lark", wounds=42, role="Pawn")
    n = g.number("Lark")
    form = await g.cmd("combatant profile", card=n)
    await g.cmd("combatant weapon", card=n, name="Cane", score=74, skill="Kiting", damage=3)
    private_only(g)
    await g.fill(form, "Sp 62")
    private_only(g)
    assert g.has("im_card_scores", character_id=n, subject="stat:Sp", score=62)
    rev = g.last("characters", "revision", character_id=n)
    for cmd, extra in (("fate session", {}), ("fate other", {"use": "Chorus"})):
        assert not await g.autocomplete(cmd, "sheet", "Lark")
        await g.cmd(cmd, sheet=n, **extra)
        assert g.shows("A combatant card has no Fate.") and g.has("characters", character_id=n, revision=rev)
    await g.cmd("test", sheet=n, subject="Spark", feed=(3, 1))
    assert g.has("tests", character_id=n)


def register(add):
    for case in (counter, readings, missing_target, unarmed, unstable, defeated, competing, standalone):
        add(case.__name__, case)
    for maker in (GM, "peer"):
        add("defend." + maker, swap, maker)
    for who in (GM, "peer", "hero"):
        add("timeout." + who, timeout, who)
    add("wounds", wounds, False)
    add("wear", wounds, True)
