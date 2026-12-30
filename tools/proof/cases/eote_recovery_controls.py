"""The new controls on fresh posts, on used posts and across restarts."""
from cases.eote_campaign import GM, cast, confirm
from cases.eote_checks import pair
from cases.eote_controls import attempt, then
from cases.eote_encounters import check, end, opening
from cases.eote_fights import card
from cases.eote_healing import hurt, injuries
from cases.eote_hit_controls import saved
from cases.eote_minions import critical, group
from cases.eote_table import enter, scalar


async def equipped(g):
    _, n = await pair(g)
    await confirm(g, "cast adjust", sheet=n, field="wounds", amount=2, reason="Fall")
    return await g.cmd("test", subject="root_binding", target=n)


async def patient(g):
    return await g.press(await equipped(g), "Confirm", feed=[4, 4, 4] + [3]*12)


async def adversary(g):
    await cast(g)
    await card(g, "nemesis")
    return await g.cmd("cast encounter", who=GM)


async def ranked(g):
    return await check(g, await opening(g))


def copy(reach, owner):
    async def draw(g):
        await reach(g)
        return await g.cmd("rolls", who=owner, roll=scalar(g, "SELECT max(test_id) FROM tests"))
    return draw


def register(add):
    def control(name, reach, key, owner="hero", values=None):
        for fresh in (False, True):
            add(name + (".fresh" if fresh else ".used"), attempt(reach, key, owner, fresh, values))

    control("open", enter, "Recovery")
    control("back", hurt, "View sheet")
    for i, key in enumerate(("Stimpack", "Repair patch", "Rest a night", "Rest a week", "A day has passed")):
        reach = then(then(hurt, "Stimpack"), "Confirm") if i == 4 else hurt
        control(str(i), reach, key)
        for press in ("Confirm", "Cancel"):
            control(f"{i}.{press}", then(reach, key), press)
    rows = then(saved, "Recovery", "peer")
    control("injury", rows, None, "peer")
    control("weekly", then(rows, None, "peer"), "Week with check", "peer")
    editor = then(group, "Edit", GM)
    control("minion", editor, "Group and wounds", GM)
    control("minion.form", editor, "Group and wounds", GM, ("3", "5", "1"))
    for name, reach, who, keys in (
            ("patient", patient, "peer", ("Apply healing", "Decline healing")),
            ("group", critical, GM, ("Apply critical to group", "Decline group critical"))):
        for i, source in enumerate((reach, copy(reach, who))):
            for key in keys:
                control(f"{name}.{i}.{key.split()[0]}", source, key, who)
    control("bare", equipped, "No proper equipment")
    control("equipped", then(equipped, "No proper equipment"), "Use proper equipment")
    control("treat", equipped, None)
    control("bonus", injuries, None, "peer")
    async def restore_menu(g):
        await opening(g)
        return await g.cmd("cast encounter", who=GM)

    async def next_menu(g):
        await end(g, await opening(g))
        return await g.cmd("cast encounter", who=GM)

    control("restore", restore_menu, "Restore here", GM)
    control("restore_offer", next_menu, "Restore here", GM)
    control("next", next_menu, "Open next encounter", GM)
    control("end", opening, "End encounter", GM)
    for key in ("Confirm", "Cancel"):
        control("ending." + key, then(opening, "End encounter", GM), key, GM)
    control("withdraw", ranked, "Withdraw initiative", GM)
    control("move", opening, "Second manoeuvre")
    for i, (reach, key) in enumerate(((adversary, "Roll initiative"), (adversary, "Second manoeuvre"),
                                      (ranked, "Withdraw initiative"))):
        control(f"choose{i}", then(reach, key, GM), None, GM)
    for name, key, reach, skill in (("start", "Roll initiative", opening, "star_sewing"),
                                    ("strain", "Recover strain", then(then(opening, "End encounter", GM), "Confirm", GM), "dream_keeping")):
        control(name, reach, key)
        control(name + ".form", reach, key, values=((skill,), "1 boo", ("Save Destiny",)))
