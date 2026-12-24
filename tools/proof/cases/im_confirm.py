"""The one confirmation (update 10): where its question appears, what Cancel and Confirm leave, and how every kind
of question answers when first pressed after a restart.

One way for every kind: a question asked before a restart reads the terms it was asked on (stored with it). Its
Confirm acts when those terms still stand, asks again with the new terms when they changed, and says so when it was
cancelled or already saved. A Cancel is kept, before and after a restart."""

FACES = (8, 6)


async def amber(g):
    return await g.cmd("sheet", sheet=g.number("Amber"))


async def hazel(g):
    """Hazel with an untreated Critical Wound and Puzzled (Humming)."""
    if g.has("characters", name="Hazel"):
        n = g.number("Hazel")
    else:
        n = g.sheet()
    if not g.has("im_critical_wounds", character_id=n, treated=0):
        await g.cmd("wound critical", sheet=n, location="Banner", add=5, feed=(4,))
    if not g.has("im_conditions", character_id=n, name="Puzzled"):
        await g.cmd("condition add", sheet=n, name="Puzzled", step="Humming")
    return n


async def critical(g):
    n = await hazel(g)
    return await g.section(n, "Critical Wounds", g.last("im_critical_wounds", "critical_id", character_id=n, treated=0))


async def puzzled(g):
    n = await hazel(g)
    return await g.section(n, "Conditions", g.condition(n, "Puzzled"))


async def specialisation(g):
    n = await hazel(g)
    if not g.has("im_specialisations", character_id=n):
        g.fixture("specialisation", "Hazel", "Kiting", "Tails", "", 1)
    page = await g.section(n, "Specialisations")
    return await g.press(page, g.r.MENU, value=g.last("im_specialisations", "specialisation_id"))


async def draft(g):
    return await g.cmd("sheet", name="Hazel draft")


async def cedar(g):
    if not g.has("characters", name="Cedar"):
        await g.cmd("sheet", sheet=g.number("Amber"), name="Cedar")
    return await g.cmd("sheet", sheet=g.number("Cedar"))


async def opposed(g):
    await g.cmd("test", subject="Spark", opposed=True, feed=FACES)
    return await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", choose=85, who="peer")


async def burn(g):
    roll = await g.cmd("test", sheet=g.number("Amber"), subject="Spark", feed=FACES)
    return await g.fill(await g.press(roll, "Burn 1 Fate · choose 1–100"), "7")


async def taken(g, title, entry):
    """A row taken from its section's list, shown selected on the section."""
    picker = await g.press(await g.section(await hazel(g), title), "From the list")
    return await g.press(await g.pick(picker, entry), "Take")


async def collapsed_field(g):
    """A force field that collapsed under its Overload (p. 142): switching it on asks whether it was repaired."""
    n = await hazel(g)
    if not g.has("im_armour", character_id=n, entry="soap-bubble"):
        await taken(g, "Armour", "e:soap-bubble")
    g.fixture("collapsed", "Hazel", "soap-bubble")
    row = g.last("im_armour", "armour_id", character_id=n, entry="soap-bubble")
    return await g.press(await g.section(n, "Armour", row), "Repaired: switch on")


async def private_burn(g):
    """The burn asked from the private /rolls copy of a roll: the question replaces that copy."""
    await g.cmd("test", sheet=g.number("Amber"), subject="Spark", feed=FACES)
    copy = await g.cmd("rolls", number=g.last("tests", "test_id"))
    return await g.fill(await g.press(copy, "Burn 1 Fate · choose 1–100"), "7")


# Every kind of question there is, with how its person reaches it and who that is.
KINDS = (
    ("weapon-remove", lambda g: _press(lambda g: taken(g, "Weapons", "e:pinwheel"), "Remove")(g), "hero"),
    ("armour-remove", lambda g: _press(lambda g: taken(g, "Armour", "e:tea-cosy"), "Remove")(g), "hero"),
    ("gear-remove", lambda g: _press(lambda g: taken(g, "Gear", "e:kettle"), "Remove")(g), "hero"),
    ("field-repaired", collapsed_field, "hero"),
    ("chosen", lambda g: g.cmd("test", subject="Spark", choose=13), "hero"),
    ("restricted", lambda g: g.cmd("test", subject="Drumming", feed=FACES), "hero"),
    ("private-burn", private_burn, "hero"),
    ("critical-remove", lambda g: _press(critical, "Remove")(g), "hero"),
    ("condition-remove", lambda g: _press(puzzled, "Remove")(g), "hero"),
    ("special-remove", lambda g: _press(specialisation, "Remove")(g), "hero"),
    ("finish", lambda g: _press(draft, "Finish")(g), "hero"),
    ("delete", lambda g: _press(cedar, "Delete")(g), "hero"),
    ("other", lambda g: g.cmd("fate other", use="Anthem"), "hero"),
    ("session", lambda g: g.cmd("fate session", sheet=g.number("Amber")), "hero"),
    ("heal", lambda g: _heal(g), "hero"),
    ("burn", burn, "hero"),
    ("answer", opposed, "peer"),
)


def _press(reach, key):
    async def reached(g):
        return await g.press(await reach(g), key)
    return reached


async def _heal(g):
    """A heal that ends a condition asks first (as in im_controls.heal_prompt)."""
    if g.has("characters", name="Heather"):
        n = g.number("Heather")
        await g.cmd("wound damage", sheet=n, amount=4)
    else:
        n = g.sheet("Heather", wounds=19)
        await g.cmd("condition add", sheet=n, name="Damp")
    return await g.cmd("wound heal", sheet=n, amount=4)


def cancel_restart_confirm(reach, who):
    async def scenario(g):
        """Cancel, restart, then Confirm on the same question: it stays cancelled. Cancel again says so too."""
        prompt = await reach(g)
        await g.press(prompt, "Cancel", who=who)
        await g.restart(prompt, "Confirm", who=who)
        await g.dead(prompt, "Cancel", who, True)
    return scenario


def restart_confirm(reach, who):
    async def scenario(g):
        """Asked before a restart, first pressed after it: it acts on the terms it was asked on; a second press shows
        the saved result."""
        prompt = await reach(g)
        await g.restart(prompt, "Confirm", who=who)
        await g.dead(prompt, "Confirm", who, True)
    return scenario


async def changed_live(g):
    """The sheet changes between the question and its Confirm: the new terms are asked, in place; their Confirm acts."""
    n = await hazel(g)
    prompt = await _press(critical, "Remove")(g)
    await g.cmd("condition add", sheet=n, name="Inky")
    again = await g.press(prompt, "Confirm")
    await g.press(again, "Confirm")


async def changed_restart(g):
    """The same across a restart: the stored question reads the new terms and asks again."""
    n = await hazel(g)
    prompt = await _press(critical, "Remove")(g)
    await g.cmd("condition add", sheet=n, name="Inky")
    again = await g.restart(prompt, "Confirm")
    await g.press(again, "Confirm")


async def fate_changed_restart(g):
    """A command's question whose price no longer stands after a restart (the pool was spent meanwhile)."""
    prompt = await g.cmd("fate other", use="Anthem")
    for _ in range(3):
        await g.cmd("fate other", use="Chorus", source="extra")
    again = await g.restart(prompt, "Confirm")
    await g.press(again, "Confirm")          # the new price is paid: one Fate, once


async def gone_restart(g):
    """The row a removal names is gone by the time it is confirmed after a restart."""
    n = await hazel(g)
    prompt = await _press(puzzled, "Remove")(g)
    await g.cmd("condition remove", sheet=n, name="Puzzled")
    await g.restart(prompt, "Confirm")


async def one_screen_posted(g):
    """A removal the table is told about: the question replaces the section, Cancel puts the section back as it is
    now, and Confirm leaves one private screen (the outcome above the section) beside the one public post."""
    screen = await critical(g)
    prompt = await g.press(screen, "Remove")
    back = await g.press(prompt, "Cancel")
    prompt = await g.press(back, "Remove")
    await g.press(prompt, "Confirm")


async def one_screen_quiet(g):
    """A removal only its person sees: the same, with no post."""
    screen = await specialisation(g)
    prompt = await g.press(screen, "Remove")
    await g.press(prompt, "Confirm")


async def one_screen_page(g):
    """Delete from a page: the question replaces the page; Cancel brings the page back."""
    page = await cedar(g)
    prompt = await g.press(page, "Delete")
    await g.press(prompt, "Cancel")


async def replay_copy(g):
    """The settled question answers twice. A second question remains usable after replay."""
    prompt = await g.cmd("test", sheet=g.number("Amber"), subject="Spark", choose=13)
    await g.press(prompt, "Confirm")
    await g.restart(prompt, "Confirm")
    ask = await private_burn(g)
    await g.dead(prompt, "Confirm", "hero", True)
    await g.press(ask, "Cancel")


def register(add):
    add("roll.replay-copy", replay_copy)
    for name, reach, who in KINDS:
        add(f"{name}.cancel-restart-confirm", cancel_restart_confirm(reach, who))
        add(f"{name}.restart-confirm", restart_confirm(reach, who))
    add("changed.live", changed_live)
    add("changed.restart", changed_restart)
    add("changed.fate-restart", fate_changed_restart)
    add("gone.restart", gone_restart)
    add("one-screen.posted", one_screen_posted)
    add("one-screen.quiet", one_screen_quiet)
    add("one-screen.page", one_screen_page)
