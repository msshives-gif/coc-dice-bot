"""The first game's confirmations, drawn through the shared buttons (update 10): Cancel then a restart then Confirm,
a Confirm whose terms changed, and a second press. Their stored questions keep the first game's restart model until
their family moves (docs/code/restart.md, "Confirmations")."""


async def campaign(g):
    choices = await g.autocomplete("keeper panel", "campaign", "Lamp" if g.standard else "Masks", who=g.r.K)
    return choices[0]


async def leave_cancel_restart(g):
    """Cancel withdraws the question for good: after a restart its Confirm leaves the hero in the campaign."""
    cid = await campaign(g)
    prompt = await g.cmd("campaign leave", cid)
    await g.press(prompt, "cancel_button")
    await g.restart(prompt, "confirm_button")
    await g.dead(prompt, "cancel_button", "hero", True)
    await g.cmd("campaign info")


async def leave_restart_twice(g):
    """Asked before a restart and first pressed after it, then pressed again."""
    cid = await campaign(g)
    prompt = await g.cmd("campaign leave", cid)
    await g.restart(prompt, "confirm_button")
    await g.dead(prompt, "confirm_button", "hero", True)
    await g.cmd("campaign info")


async def leave_twice(g):
    """Confirmed, then the same Confirm pressed again on its copy."""
    cid = await campaign(g)
    prompt = await g.cmd("campaign leave", cid)
    await g.press(prompt, "confirm_button")
    await g.press(prompt, "confirm_button")


async def remove_changed(g):
    """The Keeper's removal of a player who left meanwhile: the terms changed under the Confirm."""
    cid = await campaign(g)
    prompt = await g.keep("remove", {"user": g.uid("peer")}, reason="Retired", campaign=cid)
    await g.press(await g.cmd("campaign leave", cid, who="peer"), "confirm_button", "peer")
    await g.press(prompt, "confirm_button", g.r.K)


async def remove_changed_restart(g):
    """The same, with a restart between the question and its Confirm."""
    cid = await campaign(g)
    prompt = await g.keep("remove", {"user": g.uid("peer")}, reason="Retired", campaign=cid)
    await g.press(await g.cmd("campaign leave", cid, who="peer"), "confirm_button", "peer")
    await g.restart(prompt, "confirm_button", who=g.r.K)


async def luck_cancel_restart(g):
    """A hero's own Luck recovery asked again: Cancel, a restart, then Confirm."""
    await g.leave()
    g.at(g.r.rs.LOUNGE)
    await g.cmd("pulp recover", feed=(92, 4, 3))
    prompt = await g.cmd("pulp recover")
    await g.press(prompt, "cancel_button")
    await g.restart(prompt, "confirm_button")
    await g.cmd("character view")


async def luck_changed_restart(g):
    """Its terms changed (another hero selected) and the bot restarted before Confirm."""
    await g.leave()
    g.at(g.r.rs.LOUNGE)
    await g.cmd("pulp recover", feed=(92, 4, 3))
    prompt = await g.cmd("pulp recover")
    await g.cmd("character copy", g.name["hero"], "Robyn")
    await g.cmd("character select", "Robyn")
    await g.restart(prompt, "confirm_button")
    await g.cmd("character view")


def register(add):
    for name, fn in (("leave.cancel-restart-confirm", leave_cancel_restart), ("leave.restart-confirm", leave_restart_twice),
                     ("leave.again", leave_twice), ("remove.changed", remove_changed),
                     ("remove.changed-restart", remove_changed_restart)):
        add(name, fn)
        add(name + ".std", fn, std=True)
    add("luck.cancel-restart-confirm", luck_cancel_restart)
    add("luck.changed-restart", luck_changed_restart)
    add("leave.cancel-restart-confirm.zh", leave_cancel_restart, zh=True)
