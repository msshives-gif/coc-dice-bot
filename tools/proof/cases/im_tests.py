"""Tests and the Fate spent on them, from tests/im_screens.py (check, offers, cross_roll_spending, waiting_answer,
outside, long_post). The fixture gives Amber (hero) and Birch (peer) Spark 44 and Fate 9/9/6, as its make_sheet does."""

ADD = "+1 SL · 1 ordinary Fate"
EXTRA = "+1 SL · 1 extra Fate"
BURN = "Burn 1 Fate · choose 1–100"
REROLL = "Reroll · 1 ordinary Fate"
OTHER = 923
FULL = dict(subject="Kiting", difficulty="Stormy", modifier=-20, advantage=1, disadvantage=2, added=-1, buy=1,
            buy_extra=1)
HERE = 965
FACES = (8, 6)      # tests/im_screens.py's dice: 86, reversed 68


async def full_test(g):
    """A test with every option; /rolls for the roller and for someone else."""
    await g.cmd("test", subject="Kiting", sheet=g.number("Amber"), difficulty="Stormy", modifier=-20, advantage=1,
                disadvantage=2, added=-1, buy=1, buy_extra=1, feed=FACES)
    await g.cmd("rolls")
    number = g.last("tests", "test_id")
    await g.cmd("rolls", number=number)
    await g.cmd("rolls", number=number, who="peer")
    await g.cmd("rolls", who="peer")


async def offers(g):
    """Every offer on one post: a restart, the wrong person, another channel, the reversal, the typed SL, the
    extra point paid twice from one press, the reroll and the burn with its confirmation after a restart."""
    post = await g.cmd("test", subject="Kiting", sheet=g.number("Amber"), difficulty="Stormy", modifier=-20,
                       advantage=1, disadvantage=2, added=-1, buy=1, buy_extra=1, feed=FACES)
    await g.restart(post, ADD, who="peer")
    g.at(OTHER)
    await g.dead(post, ADD, "hero", True)
    g.at(HERE)
    kept = await g.dead(post, "Keep original dice", "hero", True)
    again = await g.press(kept, "Reverse again")
    form = await g.press(again, "Set added SL")
    typed = await g.fill(form, "1")
    await g.dead(post, ADD, "hero", True)              # the offer the restart's post showed, now out of date
    paid = await g.press(typed, EXTRA)
    await g.again("hero", same=True)                   # the same press delivered twice
    await g.press(typed, EXTRA)                         # the same control once more
    rerolled = await g.press(paid, REROLL, feed=FACES)
    form = await g.press(rerolled, BURN)
    prompt = await g.fill(form, "7")
    await g.restart(prompt, "Confirm", who="peer")
    g.at(OTHER)
    await g.dead(prompt, "Confirm", "hero", True)
    g.at(HERE)
    await g.dead(prompt, "Confirm", "hero", True)
    second = await g.cmd("test", subject="Spark", feed=FACES)
    await g.press(second, "Reroll · 1 extra Fate", feed=FACES)
    await g.press(second, ADD)


async def cross_roll_spending(g):
    """tests/im_screens.py::cross_roll_spending: from 5/5/0, each spend on the newest copy of its post; the copies
    left behind, the burn's form and its decision go out of date; the pool runs dry and the old offer refuses."""
    n = g.number("Amber")
    g.fixture("fate", "Amber", 5, 5, 0)
    first, second, third = [await g.cmd("test", sheet=n, subject="Spark", feed=FACES) for _ in range(3)]
    decision = await g.fill(await g.press(third, BURN), "7")
    newest = await g.press(first, REROLL, feed=FACES)            # 5/4/0
    await g.press(second, ADD)                                   # 5/3/0
    await g.press(second, ADD)                                   # the same copy again: out of date
    await g.press(third, BURN)                                   # out of date
    await g.press(decision, "Confirm")                           # out of date, nothing burned
    for _ in range(2):
        newest = await g.press(newest, ADD)                      # 5/2/0, 5/1/0
    a = await g.cmd("test", sheet=n, subject="Spark", feed=FACES)
    number = g.last("tests", "test_id")
    b = await g.cmd("test", sheet=n, subject="Spark", feed=FACES)
    await g.press(b, ADD)                                        # 5/0/0
    await g.press(a, ADD)                                        # not enough Fate
    await g.cmd("rolls", number=number)
    await g.press(await g.cmd("fate session", sheet=n), "Confirm")


async def waiting_answer(g):
    """An answer waiting for its confirmation goes out of date when the first side burns a point."""
    first = await g.cmd("test", subject="Spark", opposed=True, feed=FACES)
    pending = await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", choose=85, who="peer")
    form = await g.press(first, BURN)
    prompt = await g.fill(form, "1")
    await g.press(prompt, "Confirm")
    await g.press(pending, "Confirm", who="peer")


async def outside(g):
    """A chosen number, a blocked spend, a restricted subject, and the confirmations they ask."""
    question = await g.cmd("test", subject="Drumming", choose=12, no_spend=True)
    await g.press(question, "Confirm")
    question = await g.cmd("test", subject="Drumming", feed=FACES)
    await g.press(question, "Confirm", feed=FACES)
    question = await g.cmd("test", subject="Spark", choose=13)
    await g.press(question, "Confirm")
    await g.cmd("test", subject="Bell", value=50, kind="attack", who="third", feed=(3, 3))
    await g.cmd("test", subject="Bell", value=50, kind="manifesting", who="third", feed=(3, 3))
    await g.cmd("test", subject="Bell", who="third")


async def legacy(g):
    """Rolls saved under other rules (tests/im_screens.py:441-452): the owner sees every reading; anyone else sees
    the latest only. A roll with two throws, the offers roll with its burn, and a contest with one side marked."""
    n = g.number("Amber")
    await g.cmd("test", subject="Spark", sheet=n, feed=FACES)            # 86 fails
    two = g.last("tests", "test_id")
    await g.press(await g.cmd("rolls", number=two), REROLL, feed=(7, 4))  # 74: the superseded 86 must not leak
    post = await g.cmd("test", sheet=n, feed=FACES, **FULL)
    burned = g.last("tests", "test_id")
    kept = await g.press(post, "Keep original dice")
    again = await g.press(kept, "Reverse again")
    typed = await g.fill(await g.press(again, "Set added SL"), "1")
    await g.press(await g.fill(await g.press(typed, BURN), "7"), "Confirm")
    first = await g.cmd("test", subject="Spark", opposed=True, sheet=n, feed=FACES)
    side = g.last("tests", "test_id")
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", who="peer", feed=(5, 5))
    answer = g.last("tests", "test_id")
    g.fixture("rules", 777, g.stored("roll", two), g.stored("roll", burned), g.stored("roll", side))
    for number in (two, burned):
        for who in ("hero", "peer", "third"):
            await g.cmd("rolls", number=number, who=who)
    for who in ("peer", "third", "hero"):
        await g.cmd("rolls", number=answer, who=who)                  # the current side opens the marked other


async def expired(g):
    """Thirty minutes after the last roll the offers close and the answer window closes (im_screens.py:340-353):
    the contest's own number typed as the filter at the window's last second, then one second later."""
    waiting = await g.cmd("test", subject="Spark", opposed=True, feed=FACES)
    number = g.stored("contest", g.last("contests", "contest_id"))
    g.later(1799)                                       # this step is the window's last second
    await g.autocomplete("answer", "contest", number, who="third")
    await g.autocomplete("answer", "contest", number, who="third")      # one second later
    await g.press(waiting, "Answer an opposed roll", who="peer")
    await g.press(waiting, ADD)
    await g.cmd("rolls", number=g.last("tests", "test_id"))


async def long_post(g):
    """tests/im_screens.py::long_post: two sheets with one 70-character name, two full payment lists and doubles
    on both sides; each side names its sheet by number."""
    amber, birch = g.number("Amber"), g.number("Birch")
    g.fixture("rename", "Amber", "A" * 70)
    g.fixture("rename", "Birch", "A" * 70)
    g.fixture("fate", "A" * 70, 12, 12, 8)
    g.fixture("rename", "A" * 70, "A" * 69 + "x")       # the fate fixture finds sheets by name: one at a time
    g.fixture("fate", "A" * 70, 12, 12, 8)
    g.fixture("rename", "A" * 69 + "x", "A" * 70)
    options = dict(subject="Kiting", difficulty="Stormy", advantage=1, disadvantage=17, added=-4, buy=10,
                   buy_extra=7, modifier=-45)
    await g.cmd("test", opposed=True, sheet=amber, feed=(3, 3), **options)
    await g.cmd("answer", contest=g.last("contests", "contest_id"), sheet=birch, who="peer", feed=(3, 3), **options)


async def refusals(g):
    """Someone else's sheet, no sheet at all, a value with a sheet, and a subject and a sheet that disagree."""
    birch = g.number("Birch")
    await g.cmd("sheet", sheet=birch)
    await g.cmd("fate session", sheet=birch)
    await g.cmd("fate other", use="Chorus", sheet=birch)
    await g.cmd("test", subject="Spark", sheet=birch)
    await g.cmd("test", subject="Spark", who="third")
    await g.cmd("test", subject="Spark", sheet=g.number("Amber"), value=50)
    await g.cmd("sheet", sheet=g.number("Amber"), name="Cedar")
    amber_spark = await g.autocomplete("test", "subject", "Spark")
    await g.cmd("test", subject=amber_spark[0], sheet=g.number("Cedar"))


async def suggestions(g):
    """The subject suggestions' own refusals (tests/im_screens.py:193-205): one sheet and a word, an empty query
    capped at 25, a typed value that leaves nothing to suggest, and someone else's sheet in the sheet option."""
    await g.autocomplete("test", "subject", "kit")
    await g.autocomplete("test", "subject", "")
    await g.autocomplete("test", "subject", "", value=44)
    await g.autocomplete("answer", "subject", "Spark", value=44)
    await g.autocomplete("test", "subject", "", sheet=g.number("Birch"))
    await g.autocomplete("answer", "subject", "", sheet=g.number("Birch"))


def register(add):
    for name, fn in (("full", full_test), ("offers", offers), ("cross-roll", cross_roll_spending),
                     ("waiting-answer", waiting_answer), ("outside", outside), ("legacy", legacy),
                     ("expired", expired), ("long-post", long_post), ("refusals", refusals),
                     ("suggestions", suggestions)):
        add(name, fn)
