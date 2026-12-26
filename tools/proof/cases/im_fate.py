"""Fate outside a test, from tests/im_screens.py (outside): /fate other and /fate session, with restarts."""


async def other_use(g):
    """A confirmation asked before a restart pays after it, on the terms it was asked on; a fresh one pays; each pool
    pays until it is empty."""
    prompt = await g.cmd("fate other", use="Anthem")
    await g.restart(prompt, "Confirm")
    prompt = await g.cmd("fate other", use="Anthem")
    await g.press(prompt, "Confirm")
    await g.cmd("fate other", use="Chorus", source="now")
    for _ in range(6):
        await g.cmd("fate other", use="Chorus", source="extra")
    for _ in range(9):
        await g.cmd("fate other", use="Chorus")


async def session(g):
    """A new session after a restart, pressed twice: one refill."""
    await g.cmd("fate other", use="Chorus", source="now")
    prompt = await g.cmd("fate session", sheet=g.number("Amber"))
    assert g.shows(f"**Amber** (#{g.number('Amber')})")
    await g.restart(prompt, "Confirm")
    await g.dead(prompt, "Confirm", "hero", True)
    await g.cmd("sheet", sheet=g.number("Amber"))
    await g.cmd("test", subject="Spark", feed=(8, 6))     # a roll saved after the session names its event


async def melody(g):
    """Each named use of the populated content, and a use with no sheet to pay from."""
    for i in (0, 7, 15):
        await g.cmd("fate other", use=f"Melody {i}")                    # both pools hold points: asks which
        await g.cmd("fate other", use=f"Melody {i}", source="now")
        await g.cmd("fate other", use=f"Melody {i}", source="extra")
    await g.cmd("fate other", use="Chorus", who="third")


def register(add):
    for name, fn in (("other", other_use), ("session", session), ("melody", melody)):
        add(name, fn)
