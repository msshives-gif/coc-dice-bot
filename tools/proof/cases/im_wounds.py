"""Wounds, Critical Wounds and conditions, from tests/im_wounds.py: each of its checks as a scenario.

Each makes its own sheet, Hazel, with the scores of tests/im_wounds.py::SCORES (maximum 19, allowance 4)."""


async def say(g, n, path, *faces, **options):
    return await g.cmd(path, sheet=n, feed=faces, **options)


async def fill(g, page, label, *values):
    return await g.fill(await g.press(page, label), *values)


async def play(g):
    """One evening: damage past the maximum, Dying, healing, treatment, conditions, a Fumble, typed rows, a restart."""
    n = g.sheet()
    await say(g, n, "wound damage", amount=14)
    await say(g, n, "wound damage", 4, amount=8, location="Drum")
    await g.wounds_page(n)
    for _ in range(4):
        await say(g, n, "wound damage", 7, 1, amount=3)
    await say(g, n, "condition add", name="Giddy", step="Soaked")
    other = g.sheet("Holly")
    await say(g, other, "wound critical", 4, location="Banner")
    await say(g, n, "wound treat", critical=g.last("im_critical_wounds", "critical_id"))
    await say(g, n, "wound treat", critical=999)                       # a number no wound has (im_wounds.py:118)
    for _ in range(4):
        await say(g, n, "condition add", name="Puzzled")
    await say(g, n, "condition add", name="Puzzled", step="Humming")
    await say(g, n, "condition remove", name="Puzzled")
    await g.cmd("fumble", feed=(4,))
    wounds = await g.section(n, "Critical Wounds")
    await fill(g, wounds, "Add a Critical Wound", "Nowhere", "4", "", "")
    typed = await fill(g, wounds, "Add a Critical Wound", "lantern", "4", "yes", "by hand")
    prompt = await g.press(typed, "Remove")
    await g.press(prompt, "Confirm")
    await after_restart(g, n)


async def after_restart(g, n):
    page = await g.section(n, "Conditions", g.condition(n, "Damp"))
    await g.restart()
    again = None
    for label in ("Gain again", "Remove"):
        again = await g.dead(page, label, "hero", True)
    form = await g.press(again, "Edit")
    await g.fill(form, "Damp", "Soaked", "rain", "noon")


async def earlier_overage(g):
    """p. 215 margin: the excess is this Damage beyond the maximum. Wounds already above it are not."""
    n = g.sheet(wounds=30)
    await say(g, n, "wound damage", 1, amount=1, location="Banner")
    n = g.sheet("Hazel 2", wounds=30)
    await say(g, n, "wound critical", 1, location="Banner")
    await say(g, n, "wound heal", amount=2)


async def blank_scores(g):
    """pp. 88, 214: without the maximum nobody knows whether a hit brings a Critical Wound."""
    n = g.sheet(Ti=None, Bl=None)
    await say(g, n, "wound damage", amount=50)
    await say(g, n, "wound critical", 4, location="Drum")


async def lowered_score(g):
    """p. 214: a lower score or a typed counter can reach the maximum, pass it or bring Dying."""
    n = g.sheet(wounds=17)
    g.fixture("wounds", "Hazel", "Drum", 5, "wood-4", 2, 0)
    menu = await g.press(await g.cmd("sheet", sheet=n), "Edit")
    await fill(g, menu, "Characteristics 1 · Spark", "", "52", "", "13", "61")
    await fill(g, menu, "Characteristics 1 · Spark", "", "52", "", "", "61")
    n = g.sheet("Hazel 2")
    menu = await g.press(await g.cmd("sheet", sheet=n), "Edit")
    await fill(g, menu, "Wounds", "19")
    await fill(g, menu, "Wounds", "99")


async def stale_section(g):
    """An old message acts only on what it showed, and two presses are not two gains."""
    n = g.sheet()
    await say(g, n, "condition add", name="Inky")
    row = g.condition(n, "Inky")
    old = await g.section(n, "Conditions", row)
    await fill(g, old, "Edit", "Puzzled", "Humming", "", "")
    for label in ("Gain again", "Remove"):
        await g.press(old, label)
    now = await g.section(n, "Conditions", row)
    await g.press(now, "Gain again")
    await g.again("hero", same=True)  # a second delivery (tests/im_wounds.py sends both at once; the tape is in order)
    await g.press(now, "Gain again")   # and a second press of the same control
    await say(g, n, "wound critical", 4, location="Banner")
    old = await g.section(n, "Critical Wounds", g.last("im_critical_wounds", "critical_id"))
    await fill(g, old, "Edit", "Drum", "5", "", "")
    await g.press(old, "Mark treated")


async def further_damage(g):
    """pp. 359, 361: an untreated wound can say what any further Damage there does."""
    n = g.sheet()
    await say(g, n, "wound critical", 4, location="Drum", add=8)
    await g.wounds_page(n)
    await say(g, n, "wound damage", amount=1, location="Drum")
    await say(g, n, "wound damage", amount=1)
    await say(g, n, "wound damage", amount=1, location="Spool")
    await say(g, n, "wound damage", amount=40, location="Drum")
    await say(g, n, "wound treat", critical=g.last("im_critical_wounds", "critical_id"))
    await say(g, n, "wound treat", critical=g.last("im_critical_wounds", "critical_id"))   # already treated
    await say(g, n, "wound damage", 1, amount=1, location="Drum")


async def barred_healing(g):
    """p. 356: a condition that pushed someone past the maximum changes, and can bar healing."""
    n = g.sheet(wounds=19)
    await say(g, n, "condition add", name="Damp")
    await say(g, n, "wound damage", 1, amount=1, location="Banner")
    ask = await say(g, n, "wound heal", amount=4)
    await g.press(ask, "Confirm")
    await say(g, n, "wound heal", amount=1)
    await g.section(n, "Conditions", g.condition(n, "Damp"))


async def treatment(g):
    """pp. 219, 356: treatment may end what a wound gave. The bot names what is still on the sheet."""
    n = g.sheet()
    await say(g, n, "wound critical", 4, location="Banner", add=5)
    w = g.last("im_critical_wounds", "critical_id")
    await say(g, n, "condition add", name="Homesick")
    await say(g, n, "wound treat", critical=w)
    chosen = await g.section(n, "Critical Wounds", w)
    chosen = await g.press(chosen, "Mark untreated")
    await fill(g, chosen, "Edit", "Banner", "9", "yes", "")


async def gained_again(g):
    """p. 356: a condition lasts as its cause says, so a second gain keeps what is known of the first."""
    n = g.sheet()
    await say(g, n, "condition add", name="Inky", source="a leaky pen", until="sunrise")
    await say(g, n, "condition add", name="Inky")
    await say(g, n, "wound critical", 4, location="Banner")
    await say(g, n, "wound critical", 4, location="Banner")


async def edited_entry(g):
    """pp. 214–215, 358–361: a correction to another table row says what a fresh roll of it would."""
    n = g.sheet()
    g.fixture("wounds", "Hazel", "Drum", 5, "wood-4", 4, 0)
    g.fixture("wounds", "Hazel", "Drum", 5, "wood-4", 1, 1)
    chosen = await g.section(n, "Critical Wounds", g.last("im_critical_wounds", "critical_id"))
    chosen = await fill(g, chosen, "Edit", "Drum", "5", "no", "")
    chosen = await fill(g, chosen, "Edit", "Banner", "9", "no", "")
    await fill(g, chosen, "Edit", "Banner", "12", "no", "")
    await g.wounds_page(n)


async def gained_page(g):
    """A section is found by name, so a sheet that gains a page keeps its open screens."""
    n = g.sheet()
    await say(g, n, "condition add", name="Inky")
    page = await g.section(n, "Conditions", g.condition(n, "Inky"))
    g.fixture("specialisation", "Hazel", "Whistling", "Lilt", "", 1)
    await g.press(page, "Gain again")
    form = await g.press(page, "Edit")
    await g.restart()
    await g.dead(page, "View sheet", "hero", True)
    await g.dead(form, "form", "hero", True)


async def posts_name_the_sheet(g):
    n = g.sheet("Juniper", wounds=5)
    twin = g.sheet("Juniper")
    await say(g, n, "wound heal", amount=22)
    await say(g, twin, "condition add", name="Giddy")
    await say(g, n, "wound critical", 4, location="Banner")
    await g.autocomplete("wound treat", "critical", "smear", sheet=n)


async def many_rows(g):
    """Every row stays reachable, and the longest row number survives a restart."""
    n = g.sheet()
    g.fixture("wounds", "Hazel", "Banner", 4, "cloth-3", 250, 0)
    page = await fill(g, await g.section(n, "Critical Wounds"), "Add a Critical Wound", "Drum", "1", "", "")
    g.fixture("highest", "Hazel")
    page = await g.section(n, "Critical Wounds")
    while page.has("Next"):           # the window that holds the largest row
        page = await g.press(page, "Next")
    await g.restart()
    await g.dead(page, g.r.MENU, "hero", True, value=2**63 - 1)


async def copied_sheet(g):
    n = g.sheet()
    await say(g, n, "wound critical", 4, location="Banner", add=5)
    await g.cmd("sheet", sheet=n, name="Hazel’s twin")
    await g.wounds_page(g.number("Hazel’s twin"))


def register(add):
    for name, fn in (("play", play), ("earlier-overage", earlier_overage), ("blank-scores", blank_scores),
                     ("lowered-score", lowered_score), ("stale-section", stale_section),
                     ("further-damage", further_damage), ("barred-healing", barred_healing),
                     ("treatment", treatment), ("gained-again", gained_again), ("edited-entry", edited_entry),
                     ("gained-page", gained_page), ("posts-name-the-sheet", posts_name_the_sheet),
                     ("many-rows", many_rows), ("copied-sheet", copied_sheet)):
        add(name, fn)
