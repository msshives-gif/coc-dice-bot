"""A sheet penalty across rolls and a pair of resistance talents, with invented content."""
from cases.im_attacks import armed, attack, seated
from cases.im_campaign import GM
from cases.im_conditions import MAX, join
from cases.im_corruption import APPLY
from cases.im_talents import take


async def condition(g, n, who="hero"):
    await g.cmd("condition add", sheet=n, name="Giddy", who=who)


async def skills(g):
    n = g.sheet("Reed", Sp=44)
    await condition(g, n)
    for subject in ("Whistling", "Spark", "Kiting (Tails)"):
        await g.cmd("test", sheet=n, subject=subject, feed=(1, 8))
        assert g.shows("18 → 81") and g.shows("Disadvantage 1") and not g.shows("Giddy")
        await g.cmd("rolls", number=g.last("tests", "test_id"))
        assert g.shows("Giddy · +1 Disadvantage")
    await g.cmd("test", sheet=n, subject="Chiming", feed=(1, 8))
    assert g.shows("Dice 18") and g.shows("Disadvantage 0")


async def opposed(g):
    left = g.sheet("Ash", Sp=45)
    right = g.sheet("Elm", who="peer", Sp=55)
    await condition(g, left)
    await condition(g, right, "peer")
    await g.cmd("test", sheet=left, subject="Whistling", opposed=True, feed=(1, 8))
    assert g.shows("18 → 81")
    await g.cmd("answer", contest=g.last("contests", "contest_id"), sheet=right,
                subject="Whistling", who="peer", feed=(2, 7))
    assert g.shows("18 → 81") and g.shows("27 → 72")


async def melee(g):
    left, weapon = armed(g, "Ash", "hero", "brolly")
    right, _ = await seated(g, "Elm", "peer")
    await condition(g, left)
    await condition(g, right, "peer")
    post = await attack(g, left, weapon, right, 1, 8, 4, 6, 1, 1)
    assert g.shows("18 → 81") and g.shows("Disadvantage 1")
    await g.press(post, "Dodge", who="peer", feed=(2, 7))
    assert g.shows("27 → 72")


async def immediate(g):
    n = g.sheet("Reed", Sp=44)
    await condition(g, n)
    await g.cmd("campaign create", name="Hive", who=GM)
    await join(g, n)
    await g.cmd("gm test", who=GM, sheet=n, subject="Whistling", feed=(1, 8))
    assert g.shows("Giddy · +1 Disadvantage") and g.shows("18 → 81")
    post = await g.cmd("wound damage", sheet=n, amount=19)
    await g.press(post, MAX, feed=(1, 8))
    assert g.shows("18 → 81") and g.has("im_conditions", character_id=n, name="Homesick")


async def resistance(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Fl", 25)
    g.fixture("score", "Amber", "Bl", 22)
    await take(g, "Blue String", "Harbour")
    await take(g, "Pebble", feed=(12, 24))
    offer = await g.cmd("wound corruption", sheet=n, amount=8)
    roll = await g.press(offer, "Resist · Whistling", feed=(8, 1))
    assert g.shows("81 → 18") and g.shows("automatic +3")
    due = await g.press(roll, APPLY)
    assert g.has("im_corruption", character_id=n, total=7, due=1)
    roll = await g.press(due, "Test · Whistling", feed=(8, 1))
    assert g.shows("Dice 81") and g.shows("typed +0, bought +0") and g.shows("Disadvantage 0")
    number = g.last("tests", "test_id")
    await g.cmd("rolls", number=number)
    assert g.shows("Resistance talents apply only to exposure tests.") and not g.shows("Blue String")
    await g.press(roll, APPLY)
    assert g.has("im_corruption", character_id=n, total=5, due=0)
    await g.restart()
    await g.cmd("rolls", number=number)
    assert g.shows("Resistance talents apply only to exposure tests.")


async def exposure(g):
    n = g.sheet("Reed", Sp=44, Bl=22, Fl=25)
    await condition(g, n)
    offer = await g.cmd("wound corruption", sheet=n, amount=7)
    roll = await g.press(offer, "Resist · Whistling", feed=(1, 8))
    assert g.shows("18 → 81")
    due = await g.press(roll, APPLY)
    roll = await g.press(due, "Test · Whistling", feed=(2, 7))
    assert g.shows("27 → 72")
    await g.press(roll, APPLY)
    assert g.has("im_corruption", character_id=n, total=5, due=0)


async def included(g):
    n = g.sheet("Iris", Sp=45)
    await g.cmd("condition add", sheet=n, name="Dizzy")
    for subject in ("Spark", "Kiting (Tails)"):
        await g.cmd("test", sheet=n, subject=subject, feed=(1, 8))
        assert g.shows("Disadvantage 2")


async def injury(g):
    n = g.sheet("Iris", Sp=45)
    await g.cmd("wound critical", sheet=n, location="Banner", feed=(4,))
    await g.cmd("test", sheet=n, subject="Spark", feed=(1, 8))
    await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert g.shows("Inky Smear · +1 Disadvantage")
    # The GM calls for the injury penalty on this skill.
    await g.cmd("test", sheet=n, subject="Whistling", disadvantage=1, feed=(1, 8))
    assert g.shows("18 → 81") and g.shows("Disadvantage 1")


def register(add):
    for case in (skills, opposed, melee, immediate, resistance, exposure, included, injury):
        add(case.__name__, case)
