"""Campaign decisions before and after restart, including the old pair, Resume and the expiry sweep."""
from functools import partial


async def campaign(g):
    choices = await g.autocomplete("keeper panel", "campaign", "Lamp" if g.standard else "Masks", who=g.r.K)
    return choices[0]


async def leave_stranger(g):
    """Someone else presses the hero's private Confirm and Cancel: refused privately; the hero's Confirm still acts."""
    cid = await campaign(g)
    prompt = await g.cmd("campaign leave", cid)
    await g.press(prompt, "confirm_button", "peer")
    await g.press(prompt, "cancel_button", "peer")
    await g.press(prompt, "confirm_button")
    await g.cmd("campaign info")


async def leave_elsewhere(g):
    """The hero's Confirm pressed from another channel is refused; from its own channel it acts."""
    cid = await campaign(g)
    prompt = await g.cmd("campaign leave", cid)
    here = g.ch
    g.at(g.r.rs.LOUNGE)
    await g.press(prompt, "confirm_button")
    g.at(here)
    await g.press(prompt, "confirm_button")


async def leave_twice_delivered(g):
    """Discord delivers the same Confirm twice: it acts once and the second delivery says it was saved."""
    cid = await campaign(g)
    prompt = await g.cmd("campaign leave", cid)
    await g.press(prompt, "confirm_button")
    await g.again("hero", same=True)
    await g.cmd("campaign info")


async def cancel_then_stranger_restart(g):
    """After a Cancel and a restart, someone else's press of either button is refused, the hero's says cancelled."""
    cid = await campaign(g)
    prompt = await g.cmd("campaign leave", cid)
    await g.press(prompt, "cancel_button")
    await g.restart(prompt, "cancel_button", who="peer")
    await g.dead(prompt, "confirm_button", "hero", True)


async def end_restart(g):
    """The Keeper's end asked before a restart and confirmed after it: the campaign ends and its channel is told."""
    cid = await campaign(g)
    prompt = await g.keep("end", campaign=cid)
    await g.restart(prompt, "confirm_button", who=g.r.K)
    await g.dead(prompt, "confirm_button", g.r.K, True)


async def end_cancel_restart(g):
    """The Keeper's end cancelled, then its Confirm after a restart: still running."""
    cid = await campaign(g)
    prompt = await g.keep("end", campaign=cid)
    await g.press(prompt, "cancel_button", g.r.K)
    await g.restart(prompt, "confirm_button", who=g.r.K)
    await g.keep("panel", campaign=cid)


async def remove_restart(g):
    """The Keeper's removal asked before a restart and confirmed after it."""
    cid = await campaign(g)
    prompt = await g.keep("remove", {"user": g.uid("peer")}, reason="Retired", campaign=cid)
    await g.restart(prompt, "confirm_button", who=g.r.K)
    await g.dead(prompt, "cancel_button", g.r.K, True)


async def old_post(g, kind, button):
    """Press each historical control as a stranger, elsewhere, then as its owner."""
    who = "hero" if kind == "leave" else g.r.K
    post = await g.perform(who, dict(legacy_prompt=dict(kind=kind, resume=button == 0)))
    await g.restart()
    await g.dead(post, button, "peer", True, components=True)
    here = g.ch
    g.at(g.r.rs.LOUNGE)
    await g.dead(post, button, who, True, components=True)
    g.at(here)
    fresh = await g.dead(post, button, who, True, components=True)
    if button == "cancel_button":
        await g.dead(post, "confirm_button", who, True, components=True)
    else:
        await g.press(fresh, "confirm_button", who)
        await g.dead(fresh, "confirm_button", who, True)


async def expired(g, kind, legacy):
    who = "hero" if kind == "leave" else g.r.K
    if legacy:
        post = await g.perform(who, dict(legacy_prompt=dict(kind=kind, resume=False)))
        resume = await g.perform(who, dict(legacy_prompt=dict(kind=kind, resume=True)))
    elif kind == "leave":
        post = await g.cmd("campaign leave")
    elif kind == "remove":
        post = await g.keep("remove", {"user": g.uid("hero")})
    else:
        post = await g.keep("end")
    g.age_questions()
    await g.restart()
    for button in ("confirm_button", "cancel_button"):
        await g.dead(post, button, who, True, components=True)
    if legacy:
        await g.dead(resume, 0, who, True, components=True)


def register(add):
    for name, fn in (("leave.stranger", leave_stranger), ("leave.elsewhere", leave_elsewhere),
                     ("leave.delivered-twice", leave_twice_delivered),
                     ("leave.cancel-stranger-restart", cancel_then_stranger_restart),
                     ("end.restart-confirm", end_restart), ("end.cancel-restart-confirm", end_cancel_restart),
                     ("remove.restart-confirm", remove_restart)):
        add(name, fn)
    add("end.restart-confirm.std", end_restart, std=True)
    for kind in ("leave", "remove", "end"):
        for action, button in (("confirm", "confirm_button"), ("cancel", "cancel_button"), ("resume", 0)):
            add(f"old.{kind}.{action}", partial(old_post, kind=kind, button=button))
        add(f"old.{kind}.expired", partial(expired, kind=kind, legacy=True))
        add(f"{kind}.expired", partial(expired, kind=kind, legacy=False))
    add("old.end.confirm.zh", partial(old_post, kind="end", button="confirm_button"), zh=True)
