"""The dice edges and the contest rules tests/im_table.py checks at the journal, here through the commands a player
types (test_automatic, test_limits, test_contest_edges, test_two_burns, test_recompare, test_typed_sides). A d100 is
two d10 faces, tens then units; a face of 10 reads as 0, so 02 is (10, 2) and 00 is (10, 10)."""


async def automatic(g):
    """The lowest and highest throws against targets below 0, inside and above 100, as test_automatic feeds them;
    a typed attack's double near 100. The rulings are the tests' and the code's; this case reads them, cites none."""
    for value, faces in ((-1, (10, 2)), (5, (10, 5)), (110, (9, 6)), (110, (10, 10)), (44, (10, 1))):
        await g.cmd("test", subject="Gong", value=value, feed=faces)
    await g.cmd("test", subject="Gong", value=110, kind="attack", feed=(9, 9))
    await g.cmd("test", subject="Spark", feed=(10, 10))


async def readings(g):
    """One Disadvantage and one Advantage on the same faces reversed; doubles on each test kind."""
    await g.cmd("test", subject="Spark", disadvantage=1, feed=(2, 8))
    await g.cmd("test", subject="Spark", advantage=1, feed=(8, 2))
    for kind in ("ordinary", "attack", "manifesting"):
        await g.cmd("test", subject="Bell", value=50, kind=kind, feed=(3, 3))
        await g.cmd("test", subject="Bell", value=50, kind=kind, feed=(7, 7))


async def contest_edges(g):
    """test_contest_edges' sides through /answer: equal SL with different targets, equal targets, zero SL each way."""
    await g.cmd("test", subject="Spark", opposed=True, feed=(4, 1))
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", who="peer", feed=(4, 6))
    await g.cmd("test", subject="Gong", value=31, opposed=True, who="third", feed=(3, 1))
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", modifier=2, who="peer",
                feed=(3, 1))
    await g.cmd("test", subject="Gong", value=31, opposed=True, who="third", feed=(3, 1))
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Gong", value=31, feed=(3, 1))


async def two_burns(g):
    """test_two_burns through the screens: both sides burn Fate to choose a number (the contest_cancel text)."""
    await g.cmd("test", subject="Spark", opposed=True, feed=(8, 6))
    opened = g.last("tests", "test_id")
    first = await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", choose=7, who="peer")
    await g.press(first, "Confirm", who="peer")
    roll = await g.cmd("rolls", number=opened)
    prompt = await g.fill(await g.press(roll, "Burn 1 Fate · choose 1–100"), "7")
    await g.press(prompt, "Confirm")


async def many_versions(g):
    """Eleven typed SL changes, each on the newest copy, until the post leaves the earliest out (roll_omitted)."""
    post = await g.cmd("test", subject="Spark", feed=(7, 4))
    for value in range(1, 12):
        post = await g.fill(await g.press(post, "Set added SL"), str(value % 5))


async def recompare(g):
    """A spend on either side redraws both posts and compares again (tests/im_table.py::test_recompare)."""
    first = await g.cmd("test", subject="Spark", opposed=True, feed=(5, 10))
    second = await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", who="peer",
                         feed=(5, 10))
    await g.press(second, "+1 SL · 1 ordinary Fate", who="peer")
    await g.press(first, "+1 SL · 1 ordinary Fate")
    await g.press(first, "+1 SL · 1 extra Fate")


def register(add):
    for name, fn in (("automatic", automatic), ("readings", readings), ("contest-edges", contest_edges),
                     ("two-burns", two_burns), ("many-versions", many_versions), ("recompare", recompare)):
        add(name, fn)
