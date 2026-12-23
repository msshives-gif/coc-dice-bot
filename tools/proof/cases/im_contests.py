"""Opposed tests, from tests/im_screens.py (contests): the invitation, /answer, the Answer form, spending on either side."""

ADD = "+1 SL · 1 ordinary Fate"
EXTRA = "+1 SL · 1 extra Fate"
ANSWER = "Answer an opposed roll"
OTHER = 923
HERE = 965
FACES = (8, 6)


async def contest(g):
    """An invitation answered through its form after a restart; both posts change with each spend."""
    first = await g.cmd("test", subject="Spark", opposed=True, feed=FACES)
    number = g.last("contests", "contest_id")
    await g.cmd("answer", contest=number, subject="Spark", who="peer", feed=FACES)
    g.at(OTHER)
    await g.cmd("answer", contest=number, subject="Spark", who="peer")
    g.at(HERE)
    await g.cmd("answer", contest=999, subject="Spark", who="peer")    # a number no contest has (im_screens.py:294)


async def answered_by_form(g):
    first = await g.cmd("test", subject="Spark", opposed=True, feed=FACES)
    number, opened = g.last("contests", "contest_id"), g.last("tests", "test_id")
    g.at(OTHER)
    await g.cmd("answer", contest=number, subject="Spark", who="peer")
    g.at(HERE)
    form = await g.restart(first, ANSWER, who="peer")
    second = await g.fill(form, "Spark", "", who="peer", feed=FACES)
    await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")
    await g.dead(first, ADD, "hero", True)
    await g.press(second, EXTRA, who="peer")
    await g.dead(first, ANSWER, "third", True)
    g.at(OTHER)
    await g.cmd("answer", contest=number, subject="Bell", value=50, who="third")
    await g.dead(first, ANSWER, "third", True)
    g.at(HERE)
    await g.cmd("rolls", number=opened, who="peer")
    await g.cmd("rolls", number=g.last("tests", "test_id"), who="third")


async def typed_sides(g):
    """A typed attack, an answer with every option, a typed answer through the form."""
    typed = await g.cmd("test", subject="Bells", value=38, kind="attack", opposed=True, who="third", feed=FACES)
    typed_contest = g.last("contests", "contest_id")
    other = await g.cmd("test", subject="Spark", opposed=True, feed=FACES)
    await g.autocomplete("answer", "contest", "", who="peer")
    g.at(OTHER)
    await g.autocomplete("answer", "contest", "", who="peer")
    g.at(HERE)
    await g.autocomplete("answer", "contest", "")
    await g.cmd("answer", contest=typed_contest, subject="Kiting", sheet=g.number("Birch"),
                difficulty="Sunlit", modifier=3, advantage=2, disadvantage=2, added=1, buy=1, buy_extra=1,
                who="peer", feed=FACES)
    form = await g.press(other, ANSWER, who="third")
    await g.fill(form, "Gong", "75", who="third", feed=FACES)


async def no_spend(g):
    """An answer that blocks spending, typed for a power."""
    await g.cmd("test", subject="Kiting", opposed=True, feed=FACES)
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Bell", value=52, kind="manifesting",
                no_spend=True, who="peer", feed=FACES)
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Bell", value=52, kind="manifesting",
                no_spend=True, who="third", feed=FACES)


def register(add):
    for name, fn in (("answered-by-command", contest), ("answered-by-form", answered_by_form),
                     ("typed-sides", typed_sides), ("no-spend", no_spend)):
        add(name, fn)
